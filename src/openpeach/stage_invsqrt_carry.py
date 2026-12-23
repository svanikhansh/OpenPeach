"""invsqrt carry/fix-up stage: phase-resynthesis passes on any invsqrt circuit (.kmx or .kmb).

Run inside the notebook's kickmix subprocess. Entry point: ``cmd_invsqrt_carry(a) -> dict``.

Mechanism (generic, works on our regenerated circuit; no public ops, blocks or angles are used):

A measurement-based uncompute ``HMR q -> m`` leaves the phase ``(-1)^(m v)`` (v = the erased value). The
fix-up that cancels it is a set of phase-only pieces conditioned on m. When v is not a product of two live
wires, circuits recompute it (a carry chain, Toffolis at probability 1/2, 1/4, 1/8 ...) or pay it with
T gates spread over time. The passes here delete such a piece and pay the *same* phase function with
Clifford gates (Z, CZ, S, conditioned on the same classical bits) at some op where the phase is a quadratic
form in the wires present then ("delayed / early phase payment"). Correctness is checked exhaustively over
every legal x (and several measurement seeds), then by the official verifier.

Passes:
* ``region``  wire-identity regions (the state of every wire is equal before and after, per shot) that cost
              Toffolis and only add a +-1 phase. The phase function F(x, bits) is fitted over GF(2) as a
              quadratic form in the wires at some op (and the classical bits the region reads); the region is
              replaced by CZ/Z gates at that op.
* ``tfix``    T-like Z_POW fix-ups conditioned on a measurement bit: the summed phase (eighth turns) is
              re-expressed with S/CZ/Z gates (Clifford) at one op, when possible.

The packed simulator follows the kickmix semantics as documented in asteriospanoras' QCC Circuit Atlas
``kmsim`` (Apache-2.0), as in ``stage_invsqrt``. Inputs this is typically applied to: the Syed Asad Ali ->
Moran Zavdi -> Atakan Aldemir 36-qubit lineage (Atlas 19ac00a3); those circuits keep their own notices.
Licence: Apache-2.0.
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import numpy as np

try:  # package import (tests) or flat import (notebook subprocess)
    from . import stage_invsqrt as SI
except ImportError:  # pragma: no cover
    import stage_invsqrt as SI

Op, Prog = SI.Op, SI.Prog
MAX_X = SI.MAX_X
ONES = np.uint64((1 << 64) - 1)
U63 = np.uint64(1 << 63)
NONLIN = ('CCX', 'CSWAP', 'HMR', 'R')
PHASE_OPS = ('Z', 'CZ', 'CCZ', 'NEG', 'Z_POW')


# ------------------------------------------------------------------------------------------- packed simulator

class Sim:
    """Packed classical simulator with per-shot phase (2^-64-turn units) and hooks.

    Semantics identical to ``stage_invsqrt.simulate``: an op runs on a shot when every pushed condition bit
    and its own ``if`` bit are 1; HMR gives phase (-1)^(m v), clears the qubit and writes m."""

    def __init__(self, prog, xs, seed=0, nq=None):
        self.prog = prog
        self.xs = np.asarray(xs, dtype=np.int64)
        n = len(self.xs)
        pad = (-n) % 64
        xp = np.concatenate([self.xs, np.full(pad, self.xs[0])]) if pad else self.xs
        self.n, self.W = n, len(xp) // 64
        self.nq = nq or prog.num_qubits()
        self.q = np.zeros((self.nq, self.W), dtype=np.uint64)
        self.q[prog.x_qubits()] = SI.x_planes(xp)
        self.bits = {}
        self.zero = np.zeros(self.W, dtype=np.uint64)
        self.full = np.full(self.W, ONES, dtype=np.uint64)
        self.rng = np.random.default_rng(seed)
        self.phase = np.zeros(n, dtype=np.uint64)      # per-shot phase units (mod 2^64)
        self.stack = []
        self.toff = 0.0
        self.tlike = 0.0
        self.rot = 0.0
        self.bad_reset = 0

    def getb(self, b):
        return self.bits.get(b, self.zero)

    def act_of(self, o):
        if not self.stack and o.cond is None:
            return self.full
        a = self.full.copy()
        for c in self.stack:
            a &= self.getb(c)
        if o.cond is not None:
            a &= self.getb(o.cond)
        return a

    def _cnt(self, act):
        return SI.popcount(act) if act is not self.full else self.W * 64

    def _addph(self, plane, units):
        if units:
            self.phase += SI.unpack(plane, self.n).astype(np.uint64) * np.uint64(units)

    def step(self, o):
        name, qs, q = o.name, o.qs, self.q
        if name == 'PUSH_CONDITION':
            self.stack.append(o.cond)
            return
        if name == 'POP_CONDITION':
            self.stack.pop()
            return
        act = self.act_of(o)
        if name == 'CX':
            q[qs[1]] ^= q[qs[0]] & act
        elif name == 'X':
            q[qs[0]] ^= act
        elif name == 'CCX':
            q[qs[2]] ^= q[qs[0]] & q[qs[1]] & act
            self.toff += self._cnt(act)
        elif name == 'CZ':
            self._addph(q[qs[0]] & q[qs[1]] & act, 1 << 63)
        elif name == 'Z':
            self._addph(q[qs[0]] & act, 1 << 63)
        elif name == 'CCZ':
            self._addph(q[qs[0]] & q[qs[1]] & q[qs[2]] & act, 1 << 63)
            self.toff += self._cnt(act)
        elif name == 'SWAP':
            d = (q[qs[0]] ^ q[qs[1]]) & act
            q[qs[0]] ^= d
            q[qs[1]] ^= d
        elif name == 'CSWAP':
            d = (q[qs[1]] ^ q[qs[2]]) & act & q[qs[0]]
            q[qs[1]] ^= d
            q[qs[2]] ^= d
            self.toff += self._cnt(act)
        elif name == 'NEG':
            self._addph(act, 1 << 63)
        elif name == 'HMR':
            m = self.rng.integers(0, 1 << 63, size=self.W, dtype=np.uint64) ^ \
                (self.rng.integers(0, 2, size=self.W, dtype=np.uint64) << np.uint64(63))
            self._addph(m & q[qs[0]] & act, 1 << 63)
            q[qs[0]] &= ~act
            b = o.bs[0]
            self.bits[b] = (self.getb(b) & ~act) | (m & act)
        elif name == 'R':
            self.bad_reset += SI.popcount(q[qs[0]] & act)
            q[qs[0]] &= ~act
        elif name == 'Z_POW':
            u = SI.half_turns_units(o.num)
            self._addph(q[qs[0]] & act, u)
            if SI.is_rotation(o.num):
                self.rot += self._cnt(act)
            elif u % (1 << 62):
                self.tlike += self._cnt(act)
        elif name == 'BIT_STORE0':
            self.bits[o.bs[0]] = self.getb(o.bs[0]) & ~act
        elif name == 'BIT_STORE1':
            self.bits[o.bs[0]] = self.getb(o.bs[0]) | act
        elif name == 'BIT_INVERT':
            self.bits[o.bs[0]] = self.getb(o.bs[0]) ^ act
        elif name in ('INFO_TAG', 'DEBUG_PRINT'):
            pass
        else:
            raise ValueError(f'unsupported op {name}')

    def run(self, hook=None, start=0, stop=None):
        ops = self.prog.ops
        stop = len(ops) if stop is None else stop
        for k in range(start, stop):
            if hook is not None:
                hook(k, self)
            self.step(ops[k])
        if hook is not None and stop == len(ops):
            hook(stop, self)
        return self


def xs_sample(n, seed=0):
    """n distinct legal x: the edges (1, 2, 3, 4, MAX_X) plus a random sample."""
    rng = np.random.default_rng(seed)
    edge = np.array([1, 2, 3, 4, 5, 8, 16, MAX_X - 1, MAX_X], dtype=np.int64)
    rest = rng.choice(np.arange(6, MAX_X), size=n - len(edge), replace=False)
    return np.unique(np.concatenate([edge, rest])).astype(np.int64)


# ------------------------------------------------------------------------------------------- program structure

def stack_depths(prog):
    """depth[k] = condition-stack depth before op k (len = n_ops + 1)."""
    d = [0]
    for o in prog.ops:
        x = d[-1] + (1 if o.name == 'PUSH_CONDITION' else -1 if o.name == 'POP_CONDITION' else 0)
        d.append(x)
    return np.array(d)


def bit_events(prog):
    """Per bit: sorted list of (op index, 'w'|'r')."""
    ev = {}
    for k, o in enumerate(prog.ops):
        if o.name in ('HMR',):
            ev.setdefault(o.bs[0], []).append((k, 'w'))
        elif o.name in ('BIT_INVERT', 'BIT_STORE0', 'BIT_STORE1'):
            ev.setdefault(o.bs[0], []).append((k, 'rw'))
        if o.cond is not None:
            ev.setdefault(o.cond, []).append((k, 'r'))
    return ev


def toffoli_weights(prog, xs=None, seed=0):
    """Expected executed Toffoli-likes per op over all x (float array)."""
    xs = np.arange(1, MAX_X + 1, dtype=np.int64) if xs is None else xs
    s = Sim(prog, xs, seed)
    per = np.zeros(len(prog.ops))
    ops = prog.ops
    for k, o in enumerate(ops):
        if o.name in ('CCX', 'CCZ', 'CSWAP'):
            before = s.toff
            s.step(o)
            per[k] = (s.toff - before)
        else:
            s.step(o)
    return per / s.n


# ------------------------------------------------------------------------------------------- GF(2) solver

def gf2_solve_many(cols, Y):
    """Solve sum_j c_j cols[j] = Y[i] over GF(2) for every right-hand side Y[i].

    cols: (J, R) bool (one row of samples per monomial), Y: (K, R) bool.
    Returns a list of K entries: a 0/1 coefficient vector (free variables 0) or None if inconsistent."""
    cols = np.asarray(cols, dtype=bool)
    Y = np.asarray(Y, dtype=bool).reshape(-1, cols.shape[1])
    J, R = cols.shape
    K = len(Y)
    A = np.concatenate([cols, Y], axis=0).T                    # R x (J+K)
    P = np.ascontiguousarray(np.packbits(A, axis=1, bitorder='little'))
    piv_rows, piv_cols = [], []
    r = 0

    def colbit(j):
        return (P[:, j >> 3] >> np.uint8(j & 7)) & np.uint8(1)

    for j in range(J):
        if r >= R:
            break
        cb = colbit(j)
        cand = np.flatnonzero(cb[r:])
        if len(cand) == 0:
            continue
        p = cand[0] + r
        if p != r:
            P[[r, p]] = P[[p, r]]
            cb = colbit(j)
        rows = np.flatnonzero(cb)
        rows = rows[rows != r]
        if len(rows):
            P[rows] ^= P[r]
        piv_rows.append(r)
        piv_cols.append(j)
        r += 1
    out = []
    for i in range(K):
        yb = colbit(J + i)
        if yb[r:].any():
            out.append(None)
            continue
        c = np.zeros(J, dtype=np.uint8)
        for pr, pc in zip(piv_rows, piv_cols):
            c[pc] = yb[pr]
        out.append(c)
    return out


def gf2_solve(cols, y):
    """Solve sum_j c_j cols[j] = y over GF(2); a 0/1 vector or None."""
    return gf2_solve_many(cols, np.asarray(y, dtype=bool)[None, :])[0]


# ------------------------------------------------------------------------------------------- phase pieces

def _unpack(planes, n):
    return np.unpackbits(np.ascontiguousarray(planes).view(np.uint8), axis=-1, bitorder='little')[..., :n].astype(bool)


def _tlike(o):
    return o.name == 'Z_POW' and SI.half_turns_units(o.num) % (1 << 62) != 0


class Piece:
    """A set of ops whose summed phase is a +-1 function F(x, bits) and whose net action on every wire is the
    identity (a contiguous wire-identity region, or a group of diagonal ops). Deleting it and inserting
    Clifford ops with the same phase at op `at` keeps the circuit's action."""

    def __init__(self, kind, ops_idx, cost, guards, reads, depth):
        self.kind, self.ops_idx, self.cost = kind, list(ops_idx), float(cost)
        self.guards = list(guards)   # bits that condition every op of the piece (stack + own cond)
        self.reads = list(reads)     # other external bits the piece reads
        self.depth = depth           # stack depth at the piece's first op
        self.fit = None              # (at, monomials) once fitted

    @property
    def span(self):
        return self.ops_idx[0], self.ops_idx[-1] + 1


def _stack_at(prog):
    """stack[k] = tuple of pushed bits before op k."""
    st, out = [], []
    for o in prog.ops:
        out.append(tuple(st))
        if o.name == 'PUSH_CONDITION':
            st.append(o.cond)
        elif o.name == 'POP_CONDITION':
            st.pop()
    out.append(tuple(st))
    return out


def _bit_safe(prog, events, a, b):
    """Bits written inside [a, b) are not read after b (before being rewritten), so deleting the ops is safe."""
    written = set()
    for k in range(a, b):
        o = prog.ops[k]
        if o.name == 'HMR' or o.name.startswith('BIT_'):
            written.add(o.bs[0])
    for bit in written:
        for (k, kind) in events.get(bit, []):
            if k < b:
                continue
            if kind == 'w':
                break
            return False      # read (or read-modify-write) after the region
    return True


def _piece_bits(prog, stacks, idx):
    """(guards common to all ops, other external bits read) for the ops idx."""
    written, reads, guards = set(), [], None
    for k in idx:
        o = prog.ops[k]
        if o.name in ('PUSH_CONDITION', 'POP_CONDITION'):
            if o.name == 'PUSH_CONDITION' and o.cond not in written and o.cond not in reads:
                reads.append(o.cond)
            continue
        conds = set(stacks[k]) | ({o.cond} if o.cond is not None else set())
        guards = conds if guards is None else guards & conds
        for c in conds:
            if c not in written and c not in reads:
                reads.append(c)
        if o.name == 'BIT_INVERT' and o.bs[0] not in written and o.bs[0] not in reads:
            reads.append(o.bs[0])
        if o.name == 'HMR' or o.name.startswith('BIT_'):
            written.add(o.bs[0])
    guards = sorted(guards or ())
    return guards, [r for r in reads if r not in guards]


def find_regions(prog, per, xs, seed=0, max_len=4000, max_pairs=6):
    """Wire-identity regions [a, b) that cost Toffolis (sample-based; exhaustively re-checked later)."""
    import hashlib
    H = []
    Sim(prog, xs, seed).run(lambda k, s: H.append(hashlib.blake2b(s.q.tobytes(), digest_size=8).digest()))
    stacks = _stack_at(prog)
    depth = np.array([len(s) for s in stacks])
    cum = np.concatenate([[0.0], np.cumsum(per)])
    bad = np.zeros(len(prog.ops) + 1, dtype=np.int64)
    for k, o in enumerate(prog.ops):
        if _tlike(o) or o.name == 'R':
            bad[k + 1] = 1
    cbad = np.cumsum(bad)
    events = bit_events(prog)
    pos = {}
    for k, h in enumerate(H):
        pos.setdefault(h, []).append(k)
    out = []
    for L in pos.values():
        for i in range(len(L) - 1):
            for j in range(i + 1, min(len(L), i + 1 + max_pairs)):
                a, b = L[i], L[j]
                c = cum[b] - cum[a]
                if c <= 1e-12 or b - a > max_len or cbad[b] - cbad[a]:
                    continue
                if depth[a] != depth[b] or depth[a:b + 1].min() < depth[a] or stacks[a] != stacks[b]:
                    continue
                if not _bit_safe(prog, events, a, b):
                    continue
                g, r = _piece_bits(prog, stacks, range(a, b))
                out.append(Piece('region', range(a, b), c, g, r, depth[a]))
    # nested variants around the same Toffolis differ only by free ops: keep the tightest and the widest
    tk = np.flatnonzero(per > 0)
    by = {}
    for p in out:
        a, b = p.span
        key = tuple(tk[np.searchsorted(tk, a):np.searchsorted(tk, b)])
        by.setdefault(key, []).append(p)
    keep = []
    for group in by.values():
        group.sort(key=lambda p: p.span[1] - p.span[0])
        keep.append(group[0])
        if len(group) > 1:
            keep.append(group[-1])
    return keep


def find_tgroups(prog, per=None, xs=None, seed=0):
    """Non-rotation Z_POW fix-ups (T and S) conditioned on the same bit version, with no pushed stack, that
    contain at least one T-like gate. Cost = T count x P(bit) / 4 Toffoli-equivalents (P from a sample)."""
    stacks = _stack_at(prog)
    ver = {}
    groups = {}
    for k, o in enumerate(prog.ops):
        if o.name == 'HMR' or o.name.startswith('BIT_'):
            ver[o.bs[0]] = k
        if o.name == 'Z_POW' and not SI.is_rotation(o.num) and o.cond is not None and not stacks[k]:
            key = (o.cond, ver.get(o.cond, -1))
            groups.setdefault(key, []).append(k)
    groups = {key: idx for key, idx in groups.items() if any(_tlike(prog.ops[k]) for k in idx)}
    prob = {}
    if groups:
        xs = xs_sample(2048, 4) if xs is None else xs
        want = {idx[0]: key for key, idx in groups.items()}

        def hook(k, s):
            if k in want:
                prob[want[k]] = SI.popcount(s.getb(prog.ops[k].cond)) / s.n
        Sim(prog, xs, seed).run(hook)
    out = []
    for key, idx in groups.items():
        nt = sum(_tlike(prog.ops[k]) for k in idx)
        p = Piece('tgroup', idx, 0.25 * prob.get(key, 0.5) * nt, [key[0]], [], 0)
        p.n_t = nt
        out.append(p)
    return out


# ------------------------------------------------------------------------------------------- fitting

def _monomials(live, nbits):
    """Monomial list: (bit index or -1, wire tuple) with up to two wires; one extra bit at most."""
    base = [()] + [(i,) for i in live] + [(i, j) for ii, i in enumerate(live) for j in live[ii + 1:]]
    out = [(-1, m) for m in base]
    for b in range(nbits):
        out += [(b, m) for m in base]
    return out


def _mono_cols(mons, Q, Bt, rows):
    cols = np.empty((len(mons), int(rows.sum())), dtype=bool)
    Qr = Q[:, rows]
    Br = Bt[:, rows] if len(Bt) else Bt
    one = np.ones(cols.shape[1], dtype=bool)
    for t, (b, m) in enumerate(mons):
        c = one.copy()
        for i in m:
            c &= Qr[i]
        if b >= 0:
            c &= Br[b]
        cols[t] = c
    return cols


def fit_pieces(prog, pieces, xs, seed=0, delay=0, max_rows=1400, log=None, deadline=None):
    """Fit every piece's phase as a GF(2) quadratic form (wires x <=1 extra bit) at its start, or at a later
    op within `delay` ops (stack depth 0, guard/read bits unchanged since the piece). Sets piece.fit."""
    ops = prog.ops
    stacks = _stack_at(prog)
    bound = sorted({k + 1 for k, o in enumerate(ops) if o.name in NONLIN or o.cond is not None
                    or o.name in ('PUSH_CONDITION', 'POP_CONDITION')})
    bw = {}
    for k, o in enumerate(ops):
        if o.name == 'HMR' or o.name.startswith('BIT_'):
            bw.setdefault(o.bs[0], []).append(k)
    import bisect
    need_ph, need_q = set(), set()
    cand_t = {}
    for p in pieces:
        a, b = p.span
        if p.kind == 'region':
            need_ph.update((a, b))
        else:
            for k in p.ops_idx:
                need_ph.update((k, k + 1))
        bits = set(p.guards) | set(p.reads)
        # the bits must hold the same value at the payment point as at the piece: no write in between
        last_w = max([w for bt in bits for w in bw.get(bt, []) if w < a] or [-1])
        next_w = min([w for bt in bits for w in bw.get(bt, []) if w >= b] or [len(ops) + 1])
        ts = [a] if p.kind == 'region' else []
        if delay or p.kind != 'region':
            win = delay if delay else 4000
            lo, hi = max(last_w + 1, a - win), min(next_w, b + win)
            i0 = bisect.bisect_left(bound, lo)
            for t in bound[i0:]:
                if t > hi:
                    break
                if stacks[t] or (p.kind == 'region' and a <= t < b) or t == a:
                    continue
                ts.append(t)
        # nearest payment points first
        ts = ts[:1] + sorted(ts[1:], key=lambda t: min(abs(t - a), abs(t - b)))
        cand_t[id(p)] = ts
        need_q.update(ts)
    snap_q, snap_ph, snap_b = {}, {}, {}
    allbits = sorted({bt for p in pieces for bt in p.guards + p.reads})

    def hook(k, s):
        if k in need_ph:
            snap_ph[k] = s.phase.copy()
        if k in need_q:
            snap_q[k] = _unpack(s.q, s.n)
            snap_b[k] = {bt: _unpack(s.bits[bt], s.n) for bt in allbits if bt in s.bits}
    s = Sim(prog, xs, seed).run(hook)
    n = s.n
    zero = np.zeros(n, dtype=bool)
    fitted = 0
    for p in pieces:
        if deadline is not None and time.monotonic() > deadline:
            break
        if p.kind == 'region':
            F = snap_ph[p.span[1]] - snap_ph[p.span[0]]
        else:
            F = np.zeros(n, dtype=np.uint64)
            for k in p.ops_idx:
                F += snap_ph[k + 1] - snap_ph[k]
        if (F % np.uint64(1 << 63)).any():
            continue
        y = (F >> np.uint64(63)).astype(bool)
        for t in cand_t[id(p)]:
            Q = snap_q[t]
            bmap = snap_b[t]
            g = np.ones(n, dtype=bool)
            for bt in p.guards:
                g &= bmap.get(bt, zero)
            if (y & ~g).any():
                break            # phase outside the guard: not of the form guard * G
            if g.sum() < 64:
                break
            live = [i for i in range(Q.shape[0]) if Q[i][g].any() and not Q[i][g].all()]
            rd = [bt for bt in p.reads][:3]
            Bt = np.array([bmap.get(bt, zero) for bt in rd]) if rd else np.zeros((0, n), dtype=bool)
            mons = _monomials(live, len(rd))
            rows = g.copy()
            ix = np.flatnonzero(rows)
            want = max(max_rows, len(mons) + 300)
            if len(ix) < len(mons) + 200:
                continue
            if len(ix) > want:
                rows[:] = False
                rows[np.random.default_rng(len(ix)).choice(ix, want, replace=False)] = True
            sol = gf2_solve(_mono_cols(mons, Q, Bt, rows), y[rows])
            if sol is None:
                continue
            # hold-out check on all sampled shots
            pred = np.zeros(n, dtype=bool)
            cols = _mono_cols(mons, Q, Bt, np.ones(n, dtype=bool))
            for j in np.flatnonzero(sol):
                pred ^= cols[j]
            if not np.array_equal(pred & g, y):
                continue
            p.fit = (t, [(rd[b] if b >= 0 else None, m) for (b, m), c in zip(mons, sol) if c])
            fitted += 1
            break
    if log is not None:
        log.append(f'fit: {fitted}/{len(pieces)} pieces have a Clifford phase form')
    return [p for p in pieces if p.fit is not None]


def clifford_ops(p, stack_here):
    """Ops paying piece p's phase at its fit point: PUSH guards not already on the stack."""
    at, terms = p.fit
    push = [g for g in p.guards if g not in stack_here]
    body = []
    for bit, m in terms:
        if len(m) == 0:
            o = [Op('NEG')]
            body += [Op('PUSH_CONDITION', cond=bit)] + o + [Op('POP_CONDITION')] if bit is not None else o
        elif len(m) == 1:
            body.append(Op('Z', (m[0],), cond=bit))
        else:
            body.append(Op('CZ', m, cond=bit))
    return [Op('PUSH_CONDITION', cond=g) for g in push] + body + [Op('POP_CONDITION') for _ in push]


def apply_pieces(prog, pieces):
    """Delete each piece's ops and insert its Clifford payment before op `at`."""
    stacks = _stack_at(prog)
    drop = set()
    ins = {}
    for p in pieces:
        drop.update(p.ops_idx)
        at = p.fit[0]
        ins.setdefault(at, []).extend(clifford_ops(p, stacks[at] if at == p.span[0] else ()))
    new = []
    for k, o in enumerate(prog.ops):
        if k in ins:
            new.extend(ins[k])
        if k not in drop:
            new.append(o.copy())
    if len(prog.ops) in ins:
        new.extend(ins[len(prog.ops)])
    return Prog(prog.header, new)


def select_disjoint(pieces):
    """Greedy: highest cost first; pieces may not overlap or insert inside another chosen piece."""
    chosen, used = [], []
    for p in sorted(pieces, key=lambda p: -p.cost):
        a, b = p.span
        at = p.fit[0]
        ok = True
        for (c, d, at2) in used:
            if a < d and c < b:
                ok = False
            if c < at < d or a < at2 < b:
                ok = False
        if ok:
            chosen.append(p)
            used.append((a, b, at))
    return chosen


# ------------------------------------------------------------------------------------------- exhaustive model

def evaluate_fast(prog, seed=0):
    """All-x model (verifier pass criteria and cost formula) without per-op facts. Returns (info, phase)."""
    tr = SI.simulate(prog, seed=seed, analyse=False)
    target, tol = SI.ref_all()
    err = (tr.phase - target).view(np.int64)
    used = np.abs(err).view(np.uint64)
    margin = int((tol.astype(np.int64) - used.astype(np.int64)).min())
    ok = tr.ok_restore and not tr.dirty and tr.bad_reset == 0 and margin >= 0
    cost, eps = SI.model_cost(tr.nq, tr.toff_mean, tr.t_like_mean, tr.n_rot_mean, margin) if ok else (math.inf, None)
    info = dict(ok=bool(ok), cost=cost, qubits=tr.nq, toffoli=tr.toff_mean, rotations=tr.n_rot_mean,
                t_base=tr.t_like_mean, margin_units=margin, eps=eps, restore=tr.ok_restore,
                dirty=list(tr.dirty), bad_reset=tr.bad_reset)
    return info, tr.phase


def same_action(prog, phase0, seeds=(0, 7)):
    """Exhaustive check: every legal x, several measurement seeds; final phase identical to phase0, x
    restored, scratch clean, no reset. Returns (ok, info of the first seed)."""
    info0 = None
    for s in seeds:
        info, ph = evaluate_fast(prog, seed=s)
        if info0 is None:
            info0 = info
        if not (info['restore'] and not info['dirty'] and info['bad_reset'] == 0 and np.array_equal(ph, phase0)):
            return False, info
    return True, info0


# ------------------------------------------------------------------------------------------- verifier

def verify(path, workers=None, shots_per_x=1, salt=''):
    """Official verifier: shots_per_x=1 is the screen (3.13M shots), 64 the full check (200.5M shots)."""
    km = SI._km()
    from invsqrt import verify_submission_invsqrt as IV
    c = km.Circuit.from_file(str(path), format='kmx' if str(path).endswith('.kmx') else 'kmb')
    spec = IV.ProblemSpecInvSqrt.for_n_p(10, shots_per_x=shots_per_x)
    t0 = time.monotonic()
    try:
        r = IV.verify(c, spec, salt=salt, max_workers=workers, batch_size=12 if shots_per_x == 1 else 256)
    except Exception as e:  # noqa: BLE001 (the verifier raises on failure)
        return dict(status='FAIL', error=str(e)[:400], wall_seconds=time.monotonic() - t0)
    r = {k: (float(v) if isinstance(v, np.floating) else v) for k, v in r.items()}
    r['wall_seconds'] = time.monotonic() - t0
    return r


# ------------------------------------------------------------------------------------------- passes

def run_pass(name, prog, phase0, info0, xs, log, delay=0, deadline=None, max_single=40):
    """One phase-resynthesis pass. Returns (candidate prog or None, entry dict)."""
    per = toffoli_weights(prog, xs=xs)
    if name == 'region':
        pieces = find_regions(prog, per, xs)
    elif name == 'tgroup':
        pieces = find_tgroups(prog, per, xs)
    else:
        raise ValueError(name)
    entry = dict(name=name, toffoli_before=info0['toffoli'], toffoli_after=info0['toffoli'],
                 cost_before=info0['cost'], cost_after=info0['cost'], pieces=len(pieces), accepted=False)
    log.append(f'{name}: {len(pieces)} candidate pieces ({sum(p.cost for p in pieces):.2f} Toffoli-eq/shot, overlapping)')
    if not pieces:
        entry['reason'] = 'no candidate pieces'
        return None, entry
    fitted = fit_pieces(prog, pieces, xs, delay=delay, log=log, deadline=deadline)
    chosen = select_disjoint(fitted)
    entry['fitted'] = len(fitted)
    entry['chosen'] = len(chosen)
    entry['modelled_saving_sample'] = float(sum(p.cost for p in chosen))
    if not chosen:
        entry['reason'] = 'no piece has a Clifford phase form (sample fit)'
        return None, entry
    cand = apply_pieces(prog, chosen)
    ok, info = same_action(cand, phase0)
    if not ok:
        # sample fits can miss rare inputs: keep only pieces that pass the exhaustive check on their own
        good = []
        for p in sorted(chosen, key=lambda p: -p.cost)[:max_single]:
            if deadline is not None and time.monotonic() > deadline:
                break
            if same_action(apply_pieces(prog, [p]), phase0, seeds=(0,))[0]:
                good.append(p)
        log.append(f'{name}: {len(good)}/{len(chosen)} pieces pass alone on every x')
        if not good:
            entry['reason'] = 'every fitted piece fails the exhaustive all-x check'
            return None, entry
        cand = apply_pieces(prog, good)
        ok, info = same_action(cand, phase0)
        if not ok:
            entry['reason'] = 'combined pieces fail the exhaustive check'
            return None, entry
        chosen = good
    entry.update(toffoli_after=info['toffoli'], cost_after=info['cost'], chosen=len(chosen),
                 kinds=[dict(span=list(map(int, p.span)), at=int(p.fit[0]), cost=round(p.cost, 4),
                             terms=len(p.fit[1])) for p in chosen[:50]])
    return cand, entry


def cmd_invsqrt_carry(a):
    """Guarded invsqrt phase-resynthesis stage.

    a = {'path': input .kmb/.kmx (never modified), 'out': output .kmb, 'budget_s': seconds (default 1800),
         'workers': verifier processes, 'passes': from ['region', 'tgroup'] (default both),
         'delay': ops a payment may move away from its piece (default 600; 0 = in place only),
         'sample': sample size for discovery (default 6144), 'screen': official screen (default True),
         'verify': official 200M-shot check of an improved candidate (default False), 'min_gain': cost units}

    Returns changed, before/after (exhaustive model), passes [{name, toffoli_before, toffoli_after, accepted,
    reason, ...}], screen_before/screen_after, verify (when run). `out` always holds the winner."""
    t0 = time.monotonic()
    budget = float(a.get('budget_s', 1800))
    deadline = t0 + budget
    workers = a.get('workers')
    passes = a.get('passes') or ['region', 'tgroup']
    delay = int(a.get('delay', 600))
    min_gain = float(a.get('min_gain', 1.0))
    out = Path(a['out'])
    log = []
    prog = Prog.load(a['path'])
    info0, phase0 = evaluate_fast(prog)
    result = dict(stage='invsqrt_carry', input=str(a['path']), before=info0, passes=[], log=log)
    xs = xs_sample(int(a.get('sample', 6144)), 1)
    cur, cur_info = prog, info0
    if info0['ok']:
        for name in passes:
            if time.monotonic() > deadline - 60:
                result['passes'].append(dict(name=name, accepted=False, reason='budget'))
                continue
            try:
                cand, entry = run_pass(name, cur, phase0, cur_info, xs, log, delay=delay, deadline=deadline - 60)
            except Exception as e:  # noqa: BLE001 (a failing pass keeps the previous winner)
                cand, entry = None, dict(name=name, accepted=False, reason=f'error: {e!r}'[:300])
            if cand is not None:
                c_info, _ = evaluate_fast(cand)
                if c_info['ok'] and c_info['cost'] < cur_info['cost'] - min_gain:
                    entry['accepted'] = True
                    entry['reason'] = 'exhaustive model: same phase on every x, lower cost'
                    cur, cur_info = cand, c_info
                else:
                    entry['reason'] = f'model cost {c_info["cost"]:.3f} not below {cur_info["cost"]:.3f} - {min_gain}'
            result['passes'].append(entry)
    else:
        log.append('input fails the model check; passes skipped')
    changed = cur is not prog
    out.parent.mkdir(parents=True, exist_ok=True)
    if changed and a.get('screen', True):
        cand_path = out.with_name(out.stem + '_cand.kmb')
        cur.save_kmb(cand_path)
        in_path = out.with_name(out.stem + '_input.kmb')
        prog.save_kmb(in_path)
        s0 = verify(in_path, workers)
        s1 = verify(cand_path, workers)
        keys = ('status', 'score', 'toffoli_count', 'rotation_eps', 'num_qubits', 'error', 'wall_seconds')
        result['screen_before'] = {k: s0.get(k) for k in keys}
        result['screen_after'] = {k: s1.get(k) for k in keys}
        if s1.get('status') != 'PASS' or not s1['score'] < (s0.get('score') or math.inf):
            log.append('official screen failed or no strict drop: candidate rejected')
            changed = False
        elif a.get('verify'):
            v = verify(cand_path, workers, shots_per_x=64)
            result['verify'] = {k: v.get(k) for k in keys}
            if v.get('status') != 'PASS' or not v['score'] < info0['cost']:
                log.append('official full verify failed or no strict drop: candidate rejected')
                changed = False
    if changed:
        cur.save_kmb(out)
    elif str(a['path']).endswith('.kmb'):
        out.write_bytes(Path(a['path']).read_bytes())
        cur_info = info0
    else:
        prog.save_kmb(out)
        cur_info = info0
    result.update(changed=changed, out=str(out), after=cur_info, wall_seconds=time.monotonic() - t0)
    return json.loads(json.dumps(result, default=lambda v: float(v) if isinstance(v, np.floating) else
                                 int(v) if isinstance(v, np.integer) else str(v)))


if __name__ == '__main__':
    print(json.dumps(cmd_invsqrt_carry(json.loads(sys.argv[1]))))
