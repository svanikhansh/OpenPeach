"""invsqrt stage: guarded generic optimisation passes for any invsqrt circuit (.kmx or .kmb).

Run inside the notebook's kickmix subprocess. Entry point: ``cmd_invsqrt_optimize(a) -> dict``.

Passes (each kept only if the official verifier screen passes and the cost strictly drops):

* ``mbu``    Toffoli peephole driven by exhaustive classical simulation (every legal x):
             a CCX whose target provably holds ``a AND b`` before the gate (an uncompute) becomes
             ``HMR t -> m; CZ a b if m`` (measurement-based uncompute, 0 Toffolis, exact phase fixup);
             a CCX/CCZ/CSWAP with a control that is constant 0 on every executed shot is deleted;
             one with a control that is constant 1 becomes CX/CZ/SWAP.
             No qubit is ever reset with R: every cleared qubit provably holds the product being removed.
* ``merge``  register allocation: two scratch qubits whose occupied op ranges (non-zero in some shot,
             or touched by an op) never overlap are merged into one, lowering Q.
* ``rot``    rotation refit: the phase is ``D(x) + sum_i a_i b_i(x)`` with ``b_i(x)`` the (deterministic)
             value of the rotated qubit, so the minimum verifier margin is a linear program in the
             rotation angles. The pass re-fits all angles to maximise the minimum margin (larger synthesis
             eps, fewer T per rotation) and greedily drops rotations while the LP stays feasible and the
             verifier's cost formula improves.

The packed simulator (64 shots per uint64 word, every x in 1..3,133,452) follows the kickmix semantics
documented in the QCC Circuit Atlas ``kmsim`` (asteriospanoras, Apache-2.0): HMR gives phase (-1)^(m v) and
clears the qubit; an op runs when every pushed condition bit and its own ``if`` bit are 1.

Licence: Apache-2.0. Inputs it is typically applied to: the Syed Asad Ali -> Moran Zavdi -> Atakan Aldemir
36-qubit lineage (Atlas 19ac00a3), Tony Li's 39-qubit build (with Geremie Yeo's divider, jackvd's carry
transplant) and orecord's generator. Those circuits keep their own notices.
"""
from __future__ import annotations

import io
import json
import math
import os
import sys
import time
from fractions import Fraction
from pathlib import Path

import numpy as np

MAX_X = 3133452
WIDTH = 22
MASK64 = (1 << 64) - 1
TOFF = ('CCX', 'CCZ', 'CSWAP')
ONES = np.uint64(MASK64)


# ------------------------------------------------------------------------------------------- environment

def _setup_paths():
    comp = os.environ.get('VQCC_COMP')
    if not comp:
        local = Path(__file__).resolve().parents[2] / 'data' / 'competition'
        comp = str(local) if local.is_dir() else None
    if comp:
        comp = Path(comp)
        extra = [str(comp / 'verifiers')]
        if sys.platform.startswith('linux'):
            extra.insert(0, str(comp / 'kickmix'))
        for p in reversed(extra):
            if p not in sys.path:
                sys.path.insert(0, p)


def _km():
    _setup_paths()
    import kickmix as km
    return km


# ------------------------------------------------------------------------------------------- kmx text model

class Op:
    __slots__ = ('name', 'qs', 'bs', 'cond', 'num')

    def __init__(self, name, qs=(), bs=(), cond=None, num=None):
        self.name, self.qs, self.bs, self.cond, self.num = name, tuple(qs), tuple(bs), cond, num

    @classmethod
    def parse(cls, line):
        t = line.split()
        cond = None
        if 'if' in t:
            i = t.index('if')
            cond = int(t[i + 1][1:])
            t = t[:i]
        qs, bs, num = [], [], None
        for a in t[1:]:
            if a[0] == 'q' and a[1:].isdigit():
                qs.append(int(a[1:]))
            elif a[0] == 'b' and a[1:].isdigit():
                bs.append(int(a[1:]))
            else:
                num = a
        return cls(t[0], qs, bs, cond, num)

    def text(self):
        parts = [self.name] + [f'q{q}' for q in self.qs] + [f'b{b}' for b in self.bs]
        if self.num is not None:
            parts.append(self.num)
        if self.cond is not None:
            parts += ['if', f'b{self.cond}']
        return ' '.join(parts)

    def copy(self, **kw):
        o = Op(self.name, self.qs, self.bs, self.cond, self.num)
        for k, v in kw.items():
            setattr(o, k, v)
        return o


class Prog:
    """Header lines (APPEND_TO_REGISTER / REGISTER) + ops."""

    def __init__(self, header, ops):
        self.header, self.ops = list(header), list(ops)

    @classmethod
    def from_text(cls, text):
        header, ops = [], []
        for line in text.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith('APPEND_TO_REGISTER') or s.startswith('REGISTER'):
                header.append(s)
            else:
                ops.append(Op.parse(s))
        return cls(header, ops)

    @classmethod
    def load(cls, path):
        path = str(path)
        if path.endswith('.kmx'):
            return cls.from_text(Path(path).read_text())
        km = _km()
        buf = io.BytesIO()
        km.Circuit.from_file(path, format='kmb').to_file(buf, format='kmx')
        return cls.from_text(buf.getvalue().decode())

    def text(self):
        return '\n'.join(self.header + [o.text() for o in self.ops]) + '\n'

    def x_qubits(self):
        regs = {}
        names = {}
        for h in self.header:
            t = h.split()
            if t[0] == 'APPEND_TO_REGISTER':
                regs.setdefault(t[2], []).append(int(t[1][1:]))
            else:
                names[t[2].strip('"')] = t[1]
        return regs[names.get('x', 'r0')]

    def num_qubits(self):
        m = max((max(o.qs) for o in self.ops if o.qs), default=-1)
        return max(m, max(self.x_qubits())) + 1

    def used_qubits(self):
        s = set(self.x_qubits())
        for o in self.ops:
            s.update(o.qs)
        return s

    def max_bit(self):
        m = -1
        for o in self.ops:
            if o.bs:
                m = max(m, max(o.bs))
            if o.cond is not None:
                m = max(m, o.cond)
        return m

    def copy(self):
        return Prog(self.header, [o.copy() for o in self.ops])

    def save_kmb(self, out):
        km = _km()
        c = km.Circuit(self.text())
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        c.to_file(str(out), format='kmb')
        return c


def frac_of(num):
    return Fraction(num)


def half_turns_units(num):
    """Exact half-turn text -> nearest 2^-64-turn unit (mod 1 turn), as the verifier rounds."""
    n, d = Fraction(num).as_integer_ratio()
    return (((n << 64) // d + 1) >> 1) & MASK64


def half_turns_to_units_exact(half_turns):
    """Verifier rounding of a simulator phase (half turns, Fraction or float) to 2^-64-turn units."""
    n, d = Fraction(half_turns).as_integer_ratio()
    return (((n << 64) // d + 1) >> 1) & MASK64


def is_rotation(num):
    """Verifier class 'rotation': not a multiple of 1/4 half-turn."""
    return Fraction(num) % Fraction(1, 4) != 0


def units_to_half_turn_text(units):
    """Units of 2^-64 turns (0 <= u < 2^64) -> exact decimal half-turn string (dyadic, exact)."""
    f = Fraction(int(units) % (1 << 64), 1 << 63)
    if f == 0:
        return '0'
    # exact decimal expansion of a dyadic rational
    n, d = f.numerator, f.denominator
    k = d.bit_length() - 1  # d = 2^k
    digits = n * 5 ** k
    s = str(digits).rjust(k + 1, '0')
    out = s[:-k] + '.' + s[-k:] if k else s
    return out.rstrip('0').rstrip('.')


# ------------------------------------------------------------------------------------------- packed simulator

def x_planes(xs, width=WIDTH):
    """(width, W) uint64 bit planes of the inputs xs (len multiple of 64)."""
    out = np.empty((width, len(xs) // 64), dtype=np.uint64)
    for i in range(width):
        bits = ((xs >> i) & 1).astype(np.uint8)
        out[i] = np.packbits(bits, bitorder='little').view(np.uint64)
    return out


def unpack(plane, n):
    return np.unpackbits(plane.view(np.uint8), bitorder='little')[:n].astype(bool)


def popcount(plane):
    return int(np.bitwise_count(plane).sum())


class Trace:
    """Result of a packed simulation."""


def simulate(prog: Prog, xs=None, seed=0, analyse=True):
    """Simulate prog on every x in xs (default all legal x). Returns a Trace with:

    ok_restore, dirty (scratch qubits non-zero at the end), bad_reset, phase (uint64 per shot),
    toff_mean, n_rot_mean, rot_planes {op index: plane}, rot_ops, and (if analyse) per-op facts:
      nz_after[k] = set of qubits non-zero (in some active... any shot) after op k among touched ones,
      ccx_facts[k] = dict for Toffoli-like ops.
    """
    if xs is None:
        xs = np.arange(1, MAX_X + 1, dtype=np.int64)
    n = len(xs)
    pad = (-n) % 64
    xs_p = np.concatenate([xs, np.full(pad, xs[0], dtype=xs.dtype)]) if pad else xs
    W = len(xs_p) // 64
    valid = np.full(W, ONES, dtype=np.uint64)
    if pad:
        last = np.zeros(64, dtype=np.uint8)
        last[:64 - pad] = 1
        valid[-1] = np.packbits(last, bitorder='little').view(np.uint64)[0]

    nq = prog.num_qubits()
    xq = prog.x_qubits()
    q = np.zeros((nq, W), dtype=np.uint64)
    q[xq] = x_planes(xs_p)
    # bit liveness: free a bit's plane after its last use
    last_use = {}
    for k, o in enumerate(prog.ops):
        for b in o.bs:
            last_use[b] = k
        if o.cond is not None:
            last_use[o.cond] = k
    bits = {}
    zero = np.zeros(W, dtype=np.uint64)
    rng = np.random.default_rng(seed)
    neg = np.zeros(W, dtype=np.uint64)
    zpow = []  # (op index, units, plane, is_rotation)
    stack = []
    toff = 0
    nrot = 0
    tlike = 0
    bad_reset = 0
    nz = {}  # (k, q) -> bool non-zero after op k (only for touched qubits)
    facts = {}
    full = valid
    cur_act = None

    def getb(b):
        return bits.get(b, zero)

    for k, o in enumerate(prog.ops):
        name = o.name
        if name == 'PUSH_CONDITION':
            stack.append(o.cond)
            cur_act = None
            continue
        if name == 'POP_CONDITION':
            stack.pop()
            cur_act = None
            continue
        if stack or o.cond is not None:
            act = full.copy()
            for c in stack:
                act &= getb(c)
            if o.cond is not None:
                act &= getb(o.cond)
        else:
            act = full
        qs = o.qs
        if analyse and name in TOFF:
            facts[k] = _toffoli_facts(o, q, act, nq)
        if name == 'CX':
            q[qs[1]] ^= q[qs[0]] & act
        elif name == 'X':
            q[qs[0]] ^= act
        elif name == 'CCX':
            q[qs[2]] ^= q[qs[0]] & q[qs[1]] & act
            toff += popcount(act & valid) if act is not full else n
        elif name == 'CZ':
            neg ^= q[qs[0]] & q[qs[1]] & act
        elif name == 'Z':
            neg ^= q[qs[0]] & act
        elif name == 'CCZ':
            neg ^= q[qs[0]] & q[qs[1]] & q[qs[2]] & act
            toff += popcount(act & valid) if act is not full else n
        elif name == 'SWAP':
            d = (q[qs[0]] ^ q[qs[1]]) & act
            q[qs[0]] ^= d
            q[qs[1]] ^= d
        elif name == 'CSWAP':
            d = (q[qs[1]] ^ q[qs[2]]) & act & q[qs[0]]
            q[qs[1]] ^= d
            q[qs[2]] ^= d
            toff += popcount(act & valid) if act is not full else n
        elif name == 'NEG':
            neg ^= act
        elif name == 'HMR':
            m = rng.integers(0, 1 << 63, size=W, dtype=np.uint64) ^ (rng.integers(0, 2, size=W, dtype=np.uint64) << np.uint64(63))
            neg ^= m & q[qs[0]] & act
            q[qs[0]] &= ~act
            b = o.bs[0]
            bits[b] = (getb(b) & ~act) | (m & act)
        elif name == 'R':
            bad_reset += popcount(q[qs[0]] & act & valid)
            q[qs[0]] &= ~act
        elif name == 'Z_POW':
            fr = Fraction(o.num)
            u = half_turns_units(o.num)
            plane = q[qs[0]] & act
            rot = fr % Fraction(1, 4) != 0
            if fr % 2 == 1:
                neg ^= plane
            elif fr % 2 != 0:
                zpow.append((k, u, plane.copy(), rot))
            cnt = popcount(act & valid) if act is not full else n
            if rot:
                nrot += cnt
            elif fr % Fraction(1, 2) != 0:
                tlike += cnt
        elif name == 'BIT_STORE0':
            bits[o.bs[0]] = getb(o.bs[0]) & ~act
        elif name == 'BIT_STORE1':
            bits[o.bs[0]] = getb(o.bs[0]) | act
        elif name == 'BIT_INVERT':
            bits[o.bs[0]] = getb(o.bs[0]) ^ act
        elif name in ('INFO_TAG', 'DEBUG_PRINT'):
            pass
        else:
            raise ValueError(f'unsupported op {name}')
        if analyse:
            for qq in qs:
                nz[(k, qq)] = bool(q[qq].any())
        for b in list(o.bs) + ([o.cond] if o.cond is not None else []):
            if last_use.get(b) == k and b in bits and not any(b == c for c in stack):
                del bits[b]

    tr = Trace()
    tr.n = n
    x_back = np.zeros(len(xs_p), dtype=np.int64)
    for i, qi in enumerate(xq):
        x_back |= unpack(q[qi], len(xs_p)).astype(np.int64) << i
    tr.ok_restore = bool(np.array_equal(x_back[:n], xs))
    scratch = [i for i in range(nq) if i not in set(xq)]
    tr.dirty = [i for i in scratch if (q[i] & valid).any()]
    tr.bad_reset = bad_reset
    ph = unpack(neg, n).astype(np.uint64) << np.uint64(63)
    for (_, u, plane, _rot) in zpow:
        ph = ph + unpack(plane, n).astype(np.uint64) * np.uint64(u)
    tr.phase = ph
    tr.zpow = [(k, u, unpack(p, n), r) for (k, u, p, r) in zpow]
    tr.toff_mean = toff / n
    tr.n_rot_mean = nrot / n
    tr.t_like_mean = tlike / n
    tr.nz = nz
    tr.ok_bits = True
    tr.facts = facts
    tr.nq = nq
    return tr


def _toffoli_facts(o, q, act, nq):
    """Facts about a Toffoli-like op over its active shots (exhaustive over the simulated x)."""
    qs = o.qs
    nact = popcount(act)
    f = dict(nact=nact)
    if nact == 0:
        return f
    c0, c1 = q[qs[0]], q[qs[1]]

    def never(plane):
        return not bool((plane & act).any())

    f['c0_zero'], f['c1_zero'] = never(c0), never(c1)
    f['c0_one'], f['c1_one'] = never(~c0), never(~c1)
    f['c0_le_c1'] = never(c0 & ~c1)   # c0 -> c1, so c0 & c1 == c0
    f['c1_le_c0'] = never(c1 & ~c0)
    f['disjoint'] = never(c0 & c1)    # product always 0
    if o.name == 'CSWAP':
        f['swap_same'] = never(q[qs[1]] ^ q[qs[2]])
        return f
    prod = c0 & c1
    if o.name == 'CCX':
        f['clears'] = never(q[qs[2]] ^ prod)
        f['t_zero_before'] = never(q[qs[2]])
    if o.name in ('CCX', 'CCZ'):
        # the product equals (or is the complement of) another wire's current value
        eq = None
        for w in range(nq):
            if w in qs[:2] or (o.name == 'CCX' and w == qs[2]) or (o.name == 'CCZ' and w == qs[2]):
                continue
            d = (q[w] ^ prod) & act
            if not d.any():
                eq = (w, 0)
                break
            if not ((~d) & act).any():
                eq = (w, 1)
                break
        f['prod_eq'] = eq
    return f


def reference(xs, precision_bits=24):
    rs = [math.isqrt((1 << 130) // int(x)) for x in xs.tolist()]
    target = np.array([((r + 1) >> 1) & MASK64 for r in rs], dtype=np.uint64)
    tol = np.array([min(r >> (precision_bits + 1), 1 << 63) for r in rs], dtype=np.uint64)
    return target, tol


_REF = {}


def ref_all():
    if 'all' not in _REF:
        xs = np.arange(1, MAX_X + 1, dtype=np.int64)
        # vectorised exact enough: compute with integer isqrt in chunks via Python ints is ~3 s; cache.
        _REF['all'] = reference(xs)
    return _REF['all']


def rotation_t(eps):
    return 0.56 * math.log2(1 / eps) + 5.3


def model_cost(nq, toff_mean, t_base, n_rot, margin_units):
    """Verifier formula. margin_units = min(tol - |err|) in 2^-64 turns."""
    if n_rot:
        if margin_units <= 0:
            return math.inf, None
        eps = math.pi * margin_units / 2 ** 64 / n_rot
        t = t_base + n_rot * rotation_t(eps)
    else:
        eps, t = None, t_base
    return nq * (toff_mean + t / 4), eps


def evaluate(prog, seed=0, xs=None):
    """Simulate and apply the verifier's pass criteria and cost formula (model)."""
    tr = simulate(prog, xs=xs, seed=seed)
    if xs is None:
        target, tol = ref_all()
    else:
        target, tol = reference(xs)
    err = (tr.phase - target).view(np.int64)
    used = np.abs(err).view(np.uint64)
    slack = tol.astype(np.int64) - used.astype(np.int64)  # used <= 2^63 safe for passing circuits
    margin = int(slack.min())
    t_base = tr.t_like_mean
    ok = tr.ok_restore and not tr.dirty and tr.bad_reset == 0 and margin >= 0
    cost, eps = model_cost(tr.nq, tr.toff_mean, t_base, tr.n_rot_mean, margin) if ok else (math.inf, None)
    worst = float((used.astype(np.float64) / tol.astype(np.float64)).max())
    return dict(ok=bool(ok), cost=cost, qubits=tr.nq, toffoli=tr.toff_mean, rotations=tr.n_rot_mean,
                t_base=t_base, margin_units=margin, eps=eps, worst_ratio=worst,
                restore=tr.ok_restore, dirty=tr.dirty, bad_reset=tr.bad_reset), tr




# ------------------------------------------------------------------------------------------- rotation LP

def signed_units(u):
    u = int(u) % (1 << 64)
    return u - (1 << 64) if u >= 1 << 63 else u


class RotModel:
    """Linear phase model over all x: err(x) = err0(x) + sum_i B[x, i] * delta_i (2^-64-turn units)."""

    def __init__(self, prog, tr, target, tol):
        rot = [(k, u, plane) for (k, u, plane, r) in tr.zpow if r]
        self.ks = [k for k, _, _ in rot]
        self.angle = np.array([signed_units(u) for _, u, _ in rot], dtype=np.int64)
        self.B = np.stack([p for _, _, p in rot], axis=1).astype(np.uint8) if rot else np.zeros((tr.n, 0), np.uint8)
        self.err0 = (tr.phase - target).view(np.int64).copy()
        self.tol = tol.astype(np.int64)
        self.n_rot_exec = tr.n_rot_mean
        # how often each rotation is executed (all unconditioned in known circuits): per-rotation count
        self.R = len(rot)

    def error(self, delta):
        e = self.err0.copy()
        for i, d in enumerate(np.asarray(delta, dtype=np.int64)):
            if d:
                e += self.B[:, i].astype(np.int64) * np.int64(d)
        return e

    def margin(self, delta):
        return int((self.tol - np.abs(self.error(delta))).min())

    def solve(self, fixed=None, iters=40, init_rows=20000, scale=2.0 ** 20, log=None, bound=2.0 ** 34, seed=0):
        """Maximise the min margin over delta (free rotations), with delta[i] fixed for i in `fixed`.

        Returns (delta int64 array, exact margin)."""
        from scipy.optimize import linprog
        fixed = dict(fixed or {})
        R = self.R
        free = [i for i in range(R) if i not in fixed]
        Bf = self.B[:, free]
        base = self.err0.astype(np.float64)
        for i, v in fixed.items():
            base = base + self.B[:, i].astype(np.float64) * float(v)
        tol = self.tol.astype(np.float64)
        # rows: + side (err <= tol - m) and - side (-err <= tol - m)
        delta = np.zeros(len(free))
        e = base.copy()
        cand = set()
        sl_p = tol - e
        sl_m = tol + e
        cand.update(np.argsort(sl_p)[:init_rows].tolist())
        cand.update(np.argsort(sl_m)[:init_rows].tolist())
        rng = np.random.default_rng(seed)
        cand.update(rng.choice(len(base), size=min(len(base), 3 * init_rows), replace=False).tolist())
        # one row per distinct bit pattern of the free rotations (cheap coverage of rare patterns)
        if free:
            keys = np.packbits(self.B[:, free], axis=1)
            _, first = np.unique(keys, axis=0, return_index=True)
            if len(first) <= 200000:
                cand.update(first.tolist())
        best = None
        for it in range(iters):
            rows = np.array(sorted(cand))
            Br = Bf[rows].astype(np.float64)
            A1 = np.hstack([Br, np.ones((len(rows), 1))])
            b1 = tol[rows] - base[rows]
            A2 = np.hstack([-Br, np.ones((len(rows), 1))])
            b2 = tol[rows] + base[rows]
            A = np.vstack([A1, A2])
            b = np.concatenate([b1, b2]) / scale
            c = np.zeros(len(free) + 1)
            c[-1] = -1.0
            bounds = [(-bound / scale, bound / scale)] * len(free) + [(None, None)]
            res = linprog(c, A_ub=A, b_ub=b, bounds=bounds, method='highs')
            if res.status != 0:
                if log is not None:
                    log.append(f'lp status {res.status}: {res.message}')
                break
            d = np.rint(res.x[:-1] * scale)
            full = np.zeros(R, dtype=np.int64)
            for j, i in enumerate(free):
                full[i] = int(d[j])
            for i, v in fixed.items():
                full[i] = int(v)
            sl = self.tol - np.abs(self.error(full))
            m = int(sl.min())
            lp_m = res.x[-1] * scale
            if best is None or m > best[1]:
                best = (full, m)
            viol = np.flatnonzero(sl < lp_m - 2 * scale * 1e-6 - 64)
            if log is not None:
                log.append((it, len(rows), float(lp_m), m, len(viol)))
            if len(viol) == 0:
                break
            worst = viol[np.argsort(sl[viol])[:5000]]
            n0 = len(cand)
            cand.update(worst.tolist())
            if len(cand) == n0:
                break
        return best


def rotation_cost(nq, toff, t_base, n_rot, margin):
    return model_cost(nq, toff, t_base, n_rot, margin)[0]


# ------------------------------------------------------------------------------------------- pass: peephole / MBU

def _wrap(o, body):
    """Ops replacing `o`: keep o's own `if` condition by wrapping in PUSH/POP when needed."""
    if o.cond is None:
        return body
    return [Op('PUSH_CONDITION', cond=o.cond)] + body + [Op('POP_CONDITION')]


def peephole_rewrites(prog, tr, min_exec=0.0):
    """List of (op index, replacement ops, Toffolis saved per shot, reason) from exhaustive facts.

    Every rewrite is an exact identity on all simulated (x, measurement) branches of the op."""
    out = []
    next_bit = prog.max_bit() + 1
    for k, f in sorted(tr.facts.items()):
        o = prog.ops[k]
        nact = f['nact']
        if nact == 0:
            continue  # never executed: costs nothing, leave it
        save = nact / tr.n
        if save <= min_exec:
            continue
        a, b = o.qs[0], o.qs[1]
        rep, why = None, None
        if o.name == 'CSWAP':
            if f['c0_zero'] or f['swap_same']:
                rep, why = [], 'cswap-noop'
            elif f['c0_one']:
                rep, why = _wrap(o, [Op('SWAP', o.qs[1:])]), 'cswap-const1'
        elif o.name in ('CCX', 'CCZ'):
            t = o.qs[2]
            two = 'CX' if o.name == 'CCX' else 'CZ'
            if f['c0_zero'] or f['c1_zero'] or f['disjoint']:
                rep, why = [], 'product-zero'
            elif f['c0_one'] or f['c1_le_c0']:
                rep, why = _wrap(o, [Op(two, (b, t))]), 'product=c1'
            elif f['c1_one'] or f['c0_le_c1']:
                rep, why = _wrap(o, [Op(two, (a, t))]), 'product=c0'
            elif f.get('prod_eq') is not None:
                w, inv = f['prod_eq']
                body = [Op(two, (w, t))] + ([Op('X' if o.name == 'CCX' else 'Z', (t,))] if inv else [])
                rep, why = _wrap(o, body), 'product=wire'
            elif o.name == 'CCX' and f.get('clears'):
                m = next_bit
                next_bit += 1
                body = [Op('HMR', (t,), (m,)), Op('CZ', (a, b), cond=m)]
                if o.cond is not None:
                    body = [Op('PUSH_CONDITION', cond=o.cond), Op('HMR', (t,), (m,)), Op('CZ', (a, b), cond=m),
                            Op('POP_CONDITION')]
                rep, why = body, 'mbu-uncompute'
        if rep is not None:
            out.append((k, rep, save, why))
    return out


def apply_rewrites(prog, rewrites):
    new = prog.copy()
    rmap = {k: rep for k, rep, _, _ in rewrites}
    ops = []
    for k, o in enumerate(new.ops):
        if k in rmap:
            ops.extend(r.copy() for r in rmap[k])
        else:
            ops.append(o)
    new.ops = ops
    return new


# ------------------------------------------------------------------------------------------- pass: qubit merge

def occupancy(prog, tr):
    """occ[q, k] = qubit q is non-zero in some shot before/after op k, or op k touches it."""
    nq, K = tr.nq, len(prog.ops)
    xq = set(prog.x_qubits())
    occ = np.zeros((nq, K), dtype=bool)
    state = np.array([q in xq for q in range(nq)])
    start = np.full(nq, -1)
    for q in range(nq):
        if state[q]:
            start[q] = 0
    for k, o in enumerate(prog.ops):
        for q in o.qs:
            if start[q] < 0:
                start[q] = k
            occ[q, k] = True
            now = tr.nz[(k, q)]
            if not now and start[q] >= 0:
                occ[q, start[q]:k + 1] = True
                start[q] = -1
            elif now and start[q] < 0:
                start[q] = k
    for q in range(nq):
        if start[q] >= 0:
            occ[q, start[q]:] = True
    return occ


def merge_plan(prog, tr):
    """Greedy colouring of scratch qubits by occupancy overlap. Returns {old qubit: new qubit}."""
    occ = occupancy(prog, tr)
    xq = prog.x_qubits()
    xs = set(xq)
    scratch = [q for q in range(tr.nq) if q not in xs and occ[q].any()]
    scratch.sort(key=lambda q: -int(occ[q].sum()))
    colours = []  # list of (occupancy union, [members])
    for q in scratch:
        for c in colours:
            if not (c[0] & occ[q]).any():
                c[0] |= occ[q]
                c[1].append(q)
                break
        else:
            colours.append([occ[q].copy(), [q]])
    # new numbering: x qubits keep their indices; scratch colours fill the remaining indices from 0 upwards
    free = [i for i in range(len(xq) + len(colours)) if i not in xs]
    mapping = {q: q for q in xq}
    for idx, (_, members) in zip(free, colours):
        for q in members:
            mapping[q] = idx
    return mapping, len(xq) + len(colours)


def apply_mapping(prog, mapping):
    new = prog.copy()
    for o in new.ops:
        o.qs = tuple(mapping[q] for q in o.qs)
    return new


# ------------------------------------------------------------------------------------------- pass: rotations

def set_rotation_angles(prog, model, delta, drop=()):
    new = prog.copy()
    drop = set(drop)
    keep = []
    for i, k in enumerate(model.ks):
        o = new.ops[k]
        if i in drop:
            o.name = 'DROP'
            continue
        u = (int(model.angle[i]) + int(delta[i])) % (1 << 64)
        o.num = units_to_half_turn_text(u)
    new.ops = [o for o in new.ops if o.name != 'DROP']
    return new


def rotation_search(prog, tr, info, budget_s, log, drop_all=False):
    """LP refit of all rotation angles, then greedy drops. Returns (prog, modelled cost) or None."""
    target, tol = ref_all()
    M = RotModel(prog, tr, target, tol)
    if M.R == 0:
        return None
    # the per-x bit pattern must be deterministic: re-simulate with another measurement seed
    tr2 = simulate(prog, seed=12345, analyse=False)
    rot2 = [p for (k, u, p, r) in tr2.zpow if r]
    if not all(np.array_equal(M.B[:, i].astype(bool), rot2[i]) for i in range(M.R)) or \
            not np.array_equal(tr.phase, tr2.phase):
        log.append('rot: rotation bits or phase depend on measurement outcomes; skipped')
        return None
    t0 = time.monotonic()
    nq, toff, tb = info['qubits'], info['toffoli'], info['t_base']
    per_rot = M.n_rot_exec / M.R

    def cost(nrot, m):
        return model_cost(nq, toff, tb, nrot * per_rot, m)[0] if m > 0 else math.inf

    best_delta, best_m = M.solve()
    best_drop = []
    best_c = cost(M.R, best_m)
    log.append(f'rot: refit margin {info["margin_units"]} -> {best_m}, cost {info["cost"]:.2f} -> {best_c:.2f}')
    improved = True
    while improved and time.monotonic() - t0 < budget_s:
        improved = False
        order = sorted((i for i in range(M.R) if i not in best_drop), key=lambda i: abs(M.angle[i]))
        for i in order:
            if time.monotonic() - t0 > budget_s:
                break
            fixed = {j: -int(M.angle[j]) for j in best_drop + [i]}
            res = M.solve(fixed=fixed)
            if res is None or res[1] <= 0:
                log.append(f'rot: drop #{i} (angle {int(M.angle[i])} units) infeasible')
                if not drop_all:
                    break  # tried smallest first; a larger one is (almost always) infeasible too
                continue
            c = cost(M.R - len(best_drop) - 1, res[1])
            log.append(f'rot: drop #{i} margin {res[1]} cost {c:.2f}')
            if c < best_c:
                best_delta, best_m, best_c = res[0], res[1], c
                best_drop = best_drop + [i]
                improved = True
                break
    if best_c >= info['cost']:
        return None
    return set_rotation_angles(prog, M, best_delta, best_drop), best_c


# ------------------------------------------------------------------------------------------- verifier screen

def screen(path, workers=None, salt=''):
    """Official verifier, every legal x once (3,133,452 shots)."""
    km = _km()
    from invsqrt import verify_submission_invsqrt as IV
    c = km.Circuit.from_file(str(path), format='kmx' if str(path).endswith('.kmx') else 'kmb')
    spec = IV.ProblemSpecInvSqrt.for_n_p(10, shots_per_x=1)
    t0 = time.monotonic()
    try:
        r = IV.verify(c, spec, salt=salt, max_workers=workers, batch_size=12)
    except Exception as e:  # noqa: BLE001 (the verifier raises on failure)
        return dict(status='FAIL', error=str(e)[:400], wall_seconds=time.monotonic() - t0)
    r = {k: (float(v) if isinstance(v, (np.floating,)) else v) for k, v in r.items()}
    r['wall_seconds'] = time.monotonic() - t0
    return r


# ------------------------------------------------------------------------------------------- entry point

def _summary(r):
    return {k: r[k] for k in ('ok', 'cost', 'qubits', 'toffoli', 'rotations', 't_base', 'margin_units', 'eps',
                              'worst_ratio')}


def cmd_invsqrt_optimize(a):
    """Guarded invsqrt optimiser.

    a = {'path': input .kmb/.kmx (never modified), 'out': output .kmb, 'budget_s': seconds (default 1800),
         'workers': verifier processes, 'passes': list from ['peephole', 'merge', 'rot'] (default all),
         'screen': run the official screen on every accepted pass (default True),
         'work': scratch dir for candidate files (default: next to out),
         'min_gain': smallest modelled cost drop worth a new file (default 1.0),
         'rot_drop_all': try dropping every rotation, not only up to the first infeasible one (default False)}

    Returns a JSON-safe dict: changed, before/after (modelled), screen_before/screen_after (official, when run),
    per-pass log. `out` always holds the winner (the input re-encoded as .kmb when nothing was accepted)."""
    t_start = time.monotonic()
    budget = float(a.get('budget_s', 1800))
    workers = a.get('workers')
    passes = a.get('passes') or ['peephole', 'merge', 'rot']
    do_screen = a.get('screen', True)
    min_gain = float(a.get('min_gain', 1.0))  # modelled cost units; below this, Toffoli sampling noise dominates
    out = Path(a['out'])
    work = Path(a.get('work') or (out.parent / 'invsqrt_stage_work'))
    work.mkdir(parents=True, exist_ok=True)
    log = []

    def left():
        return budget - (time.monotonic() - t_start)

    prog = Prog.load(a['path'])
    info, tr = evaluate(prog)
    before = _summary(info)
    log.append(f'input: modelled cost {info["cost"]:.3f}, Q={info["qubits"]}, T={info["toffoli"]:.3f}, '
               f'rot={info["rotations"]}, ok={info["ok"]}')
    result = dict(stage='invsqrt', input=str(a['path']), before=before, passes=[], log=log)
    if not info['ok']:
        log.append('input fails the modelled check; passes skipped')
    cur, cur_info, cur_tr = prog, info, tr
    screen_cur = None

    def accept(name, cand, extra):
        nonlocal cur, cur_info, cur_tr, screen_cur
        c_info, c_tr = evaluate(cand)
        entry = dict(name=name, modelled_before=cur_info['cost'], modelled_after=c_info['cost'],
                     ok=c_info['ok'], **extra)
        if not c_info['ok'] or not c_info['cost'] < cur_info['cost'] - min_gain:
            entry['accepted'] = False
            entry['reason'] = 'modelled check failed' if not c_info['ok'] else f'drop below min_gain={min_gain}'
            result['passes'].append(entry)
            return False
        if do_screen:
            p = work / f'cand_{name}.kmb'
            cand.save_kmb(p)
            scr = screen(p, workers)
            entry['screen'] = {k: scr.get(k) for k in ('status', 'score', 'toffoli_count', 'rotation_eps',
                                                      'num_qubits', 'error', 'wall_seconds')}
            if screen_cur is None:
                p0 = work / 'cand_input.kmb'
                cur.save_kmb(p0)
                screen_cur = screen(p0, workers)
                result['screen_before'] = {k: screen_cur.get(k) for k in ('status', 'score', 'toffoli_count',
                                                                          'rotation_eps', 'num_qubits')}
            ref = screen_cur['score'] if screen_cur.get('status') == 'PASS' else math.inf
            if scr.get('status') != 'PASS' or not scr['score'] < ref:
                entry['accepted'] = False
                entry['reason'] = 'official screen failed or no strict drop'
                result['passes'].append(entry)
                return False
            screen_cur = scr
        entry['accepted'] = True
        result['passes'].append(entry)
        cur, cur_info, cur_tr = cand, c_info, c_tr
        log.append(f'{name}: accepted, modelled {entry["modelled_before"]:.3f} -> {entry["modelled_after"]:.3f}')
        return True

    if info['ok']:
        if 'peephole' in passes and left() > 60:
            # iterate: a rewrite can expose another
            for rnd in range(4):
                rw = peephole_rewrites(cur, cur_tr)
                log.append(f'peephole round {rnd}: {len(rw)} rewrites '
                           f'({sum(s for _, _, s, _ in rw):.3f} Toffolis/shot)')
                if not rw or left() < 60:
                    break
                cand = apply_rewrites(cur, rw)
                kinds = {}
                for _, _, s, why in rw:
                    kinds[why] = kinds.get(why, 0) + s
                if not accept(f'peephole{rnd}', cand, dict(rewrites=len(rw), kinds=kinds)):
                    break
        if 'merge' in passes and left() > 60:
            mapping, nq_new = merge_plan(cur, cur_tr)
            log.append(f'merge: {cur_tr.nq} -> {nq_new} qubits possible')
            if nq_new < cur_tr.nq:
                accept('merge', apply_mapping(cur, mapping), dict(qubits_after=nq_new))
        if 'rot' in passes and left() > 120:
            res = rotation_search(cur, cur_tr, cur_info, max(0.0, left() - 90), log,
                                  drop_all=bool(a.get('rot_drop_all', False)))
            if res is not None:
                accept('rot', res[0], dict(modelled_target=res[1]))
            else:
                log.append('rot: no improving refit/drop found')

    changed = cur is not prog
    if changed:
        cur.save_kmb(out)
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        if str(a['path']).endswith('.kmb'):
            out.write_bytes(Path(a['path']).read_bytes())
        else:
            prog.save_kmb(out)
    result.update(changed=changed, out=str(out), after=_summary(cur_info),
                  screen_after=({k: screen_cur.get(k) for k in ('status', 'score', 'toffoli_count', 'rotation_eps',
                                                                 'num_qubits')} if screen_cur else None),
                  wall_seconds=time.monotonic() - t_start)
    return json.loads(json.dumps(result, default=lambda v: float(v) if isinstance(v, np.floating) else
                                 int(v) if isinstance(v, np.integer) else str(v)))


if __name__ == '__main__':
    print(json.dumps(cmd_invsqrt_optimize(json.loads(sys.argv[1]))))
