# Copyright 2026 OpenSalt contributors. Licensed under the Apache License, Version 2.0.
# Syed Asad Ali is the original builder of the chemistry loader compiler lineage; this is an
# independent implementation benchmarked against the public loaders.
"""Loader synthesis for dfthcsos: ``words ^= g(a)`` with ``g = prev XOR cur`` for ANY target.

Construction ("block-Moebius XOR oracle"), exact for every target and every measurement outcome:

* The 11 address bits are split into LOW (l bits) and HIGH (11 - l bits). All monomials of the LOW bits of
  degree >= 2 are computed once into clean ancillas (one Toffoli each, m_S = m_{S - max} * x_max).
* The HIGH bits are split in two halves whose minterms (literal products) are stored likewise.
* For each HIGH pattern alpha that contains a real address (a < NV), the flag t_alpha = [HIGH == alpha] is
  one Toffoli of two stored minterms, into an ancilla. On that block every output bit is a function
  F_{alpha,j}(LOW), i.e. a GF(2) combination of LOW monomials (Moebius transform; addresses >= NV are
  don't-cares, filled with 0). The constant parts are fanned out from t_alpha by CX (0 Toffolis); the
  non-constant parts span a space of rank r_alpha, and each basis element B costs one Toffoli
  P = t_alpha * B(LOW) into a temporary ancilla, fanned out to the outputs by CX and cleared by
  measurement (HMR + CZ fix-up on its two controls, 0 Toffolis).
* Every stored ancilla is uncomputed the same way, in reverse order.

Toffolis = (#LOW monomials) + (#stored HIGH minterms) + (#blocks) + sum_alpha r_alpha. The LOW set is chosen
by a small search over bit subsets under the ancilla budget (128 - 11 - brot*J by default).
"""
from __future__ import annotations

import itertools
import random
import time

import numpy as np

from .check import check_loader


def header(J: int, brot: int = 7, nsel: int = 11) -> list[str]:
    lines = [f'APPEND_TO_REGISTER q{i} r0' for i in range(nsel)] + ['REGISTER r0 "selection"']
    for j in range(J):
        base = nsel + brot * j
        lines += [f'APPEND_TO_REGISTER q{base + b} r{j + 1}' for b in range(brot)]
        lines.append(f'REGISTER r{j + 1} "word_{j}"')
    return lines


class _Emitter:
    """Gate emission with an ancilla pool. Affine forms are (tuple_of_qubits, const)."""

    def __init__(self, first_free: int, cap: int = 128):
        self.lines: list[str] = []
        self.free: list[int] = []
        self.next = first_free
        self.cap = cap
        self.peak = first_free
        self.toffoli = 0

    def alloc(self) -> int:
        if self.free:
            return self.free.pop()
        q = self.next
        self.next += 1
        self.peak = max(self.peak, self.next)
        if self.next > self.cap:
            raise RuntimeError('qubit cap exceeded')
        return q

    def release(self, q: int) -> None:
        self.free.append(q)

    def build(self, form):
        """Put an affine form on a qubit; returns (qubit, undo_lines)."""
        qs, c = form
        if len(qs) == 1 and not c:
            return qs[0], []
        s = self.alloc()
        ops = [f'CX q{q} q{s}' for q in qs] + (['X q%d' % s] if c else [])
        self.lines += ops
        return s, ops

    def unbuild(self, q, ops):
        if ops:
            self.lines += ops[::-1]
            self.release(q)

    def and_into(self, fa, fb, t):
        """t ^= fa * fb (t must be |0> for a later measurement uncompute)."""
        qa, ua = self.build(fa)
        qb, ub = self.build(fb)
        self.lines.append(f'CCX q{qa} q{qb} q{t}')
        self.toffoli += 1
        return qa, ua, qb, ub

    def mbu(self, t, qa, qb):
        """Clear t holding qa*qb by X-basis measurement with the exact CZ phase fix-up."""
        self.lines += [f'HMR q{t} b0', f'CZ q{qa} q{qb} if b0']

    def mbu_forms(self, t, fa, fb):
        qa, ua = self.build(fa)
        qb, ub = self.build(fb)
        self.mbu(t, qa, qb)
        self.unbuild(qb, ub)
        self.unbuild(qa, ua)


def _moebius(vals: np.ndarray, l: int) -> np.ndarray:
    """ANF coefficients over GF(2) of truth tables (last axis has 2**l entries)."""
    a = vals.copy()
    for i in range(l):
        step = 1 << i
        a = a.reshape(a.shape[:-1] + (-1, 2, step))
        a[..., 1, :] ^= a[..., 0, :]
        a = a.reshape(a.shape[:-3] + (-1,))
    return a


def _rank_and_combos(vecs):
    """Row-reduce python-int vectors; returns (basis list, combos) with vecs[j] = XOR of basis[r] for r in combos[j]."""
    piv = {}  # pivot bit -> (vec, combo over basis indices)
    basis = []
    combos = []
    for v in vecs:
        c = 0
        x = v
        while x:
            h = x.bit_length() - 1
            if h in piv:
                bv, bc = piv[h]
                x ^= bv
                c ^= bc
            else:
                idx = len(basis)
                basis.append(x)
                piv[h] = (x, 1 << idx)
                c ^= (1 << idx)  # v = basis[idx] ^ (the basis vectors already in c)
                x = 0
        combos.append(c)
    return basis, combos


def _plan(g_bits: np.ndarray, nv: int, nsel: int, low: tuple, high: tuple, care=None):
    """Cost and per-block decomposition for a LOW/HIGH split. g_bits: (nv, nout) uint8."""
    l = len(low)
    nout = g_bits.shape[1]
    blocks = {}
    a = np.arange(nv)
    hi_val = np.zeros(nv, dtype=np.int64)
    for i, b in enumerate(high):
        hi_val |= ((a >> b) & 1) << i
    lo_val = np.zeros(nv, dtype=np.int64)
    for i, b in enumerate(low):
        lo_val |= ((a >> b) & 1) << i
    total = 0
    for alpha in np.unique(hi_val):
        rows = np.nonzero(hi_val == alpha)[0]
        tt = np.zeros((nout, 1 << l), dtype=np.uint8)
        tt[:, lo_val[rows]] = g_bits[rows].T
        anf = _moebius(tt, l)  # (nout, 2**l)
        const = anf[:, 0].copy()
        rest = anf.copy()
        rest[:, 0] = 0
        vecs = [int.from_bytes(np.packbits(r, bitorder='little').tobytes(), 'little') for r in rest]
        basis, combos = _rank_and_combos(vecs)
        blocks[int(alpha)] = dict(const=const, basis=basis, combos=combos, any=bool(const.any() or basis))
        total += len(basis) + (1 if blocks[int(alpha)]['any'] else 0)
    return total, blocks


def _split_high(high):
    h = len(high)
    h1 = h // 2
    return high[:h1], high[h1:]


def _minterm_count(bits):
    n = len(bits)
    if n <= 1:
        return 0
    # stored: all minterms of every prefix of length >= 2
    return sum(1 << m for m in range(2, n + 1))


def _cost(nsel, low, high, block_cost):
    l = len(low)
    lowmono = (1 << l) - l - 1
    h1, h2 = _split_high(high)
    return lowmono + _minterm_count(h1) + _minterm_count(h2) + block_cost


def _ancillas(low, high):
    l = len(low)
    h1, h2 = _split_high(high)
    return (1 << l) - l - 1 + _minterm_count(h1) + _minterm_count(h2) + 4


def compile_loader(prev, cur, care=None, budget_s=60, seed=0, J=None, brot=7, ancilla_budget=None,
                   verify=True) -> str:
    """Kickmix text of a loader with words ^= prev ^ cur (address-only XOR oracle), exact for any target.

    ``care`` (NV, J*brot) bool is accepted; bits with care False are currently loaded exactly as well (the
    construction does not yet exploit them). ``ancilla_budget`` defaults to 128 - 11 - brot*J.
    """
    prev = np.asarray(prev, dtype=np.int64)
    cur = np.asarray(cur, dtype=np.int64)
    nv, Jt = prev.shape
    J = Jt if J is None else J
    assert J == Jt
    nsel = (nv - 1).bit_length()
    first = nsel + brot * J
    if ancilla_budget is None:
        ancilla_budget = 128 - first
    g = prev ^ cur
    g_bits = np.stack([(g[:, j] >> b) & 1 for j in range(J) for b in range(brot)], axis=1).astype(np.uint8)
    rng = random.Random(seed)
    deadline = time.monotonic() + max(0.5, budget_s * 0.5)
    bits = list(range(nsel))
    cands = []
    for l in range(1, nsel):
        cands.append(tuple(range(l)))
        cands.append(tuple(range(nsel - l, nsel)))
    best = None
    tried = set()

    def consider(low):
        nonlocal best
        low = tuple(sorted(low))
        if low in tried:
            return
        tried.add(low)
        high = tuple(b for b in bits if b not in low)
        if _ancillas(low, high) > ancilla_budget:
            return
        bc, blocks = _plan(g_bits, nv, nsel, low, high)
        c = _cost(nsel, low, high, bc)
        if best is None or c < best[0]:
            best = (c, low, high, blocks)

    for low in cands:
        consider(low)
    while time.monotonic() < deadline:
        l = rng.randint(3, min(7, nsel - 1))
        consider(rng.sample(bits, l))
        if len(tried) > 3000:
            break
    if best is None:
        raise RuntimeError('no LOW/HIGH split fits the ancilla budget')
    _, low, high, blocks = best
    text = _emit(g_bits, nv, nsel, J, brot, low, high, blocks)
    if verify:
        r = check_loader(text, prev, cur)
        if not r['ok']:
            raise RuntimeError(f'internal error: synthesized loader failed the exact check: {r["errors"][:3]}')
    return text


def _emit(g_bits, nv, nsel, J, brot, low, high, blocks):
    nout = J * brot
    out_q = [nsel + i for i in range(nout)]  # output bit j*brot+b -> qubit nsel + brot*j + b
    em = _Emitter(nsel + nout)
    l = len(low)
    stored = []  # (t, fa, fb) in compute order

    # LOW monomials: mono[mask over low indices] -> qubit
    mono = {}
    for i, b in enumerate(low):
        mono[1 << i] = b
    for m in range(1, 1 << l):
        if m & (m - 1) == 0:
            continue
        top = m.bit_length() - 1
        rest = m ^ (1 << top)
        t = em.alloc()
        fa, fb = ((mono[rest],), 0), ((mono[1 << top],), 0)
        em.and_into(fa, fb, t)
        # undo build ops immediately (single qubits: none)
        stored.append((t, fa, fb))
        mono[m] = t

    # HIGH minterms for each half: dict pattern(over the half) -> form
    def minterms(half):
        n = len(half)
        if n == 0:
            return {0: ((), 1)}
        forms = {0: ((half[0],), 1), 1: ((half[0],), 0)}  # literal forms
        for i in range(1, n):
            new = {}
            for pat, f in forms.items():
                for bit in (0, 1):
                    lit = ((half[i],), 1 - bit)
                    t = em.alloc()
                    qa, ua, qb, ub = em.and_into(f, lit, t)
                    em.unbuild(qb, ub)
                    em.unbuild(qa, ua)
                    stored.append((t, f, lit))
                    new[pat | (bit << i)] = ((t,), 0)
            forms = new
        return forms

    h1, h2 = _split_high(high)
    m1 = minterms(h1)
    m2 = minterms(h2)
    n1 = len(h1)

    for alpha in sorted(blocks):
        blk = blocks[alpha]
        if not blk['any']:
            continue
        f1 = m1[alpha & ((1 << n1) - 1)]
        f2 = m2[alpha >> n1]
        if f1 == ((), 1):
            fa_flag, fb_flag, t = None, None, None
            tq_form = f2
        elif f2 == ((), 1):
            tq_form = f1
            t = None
        else:
            t = em.alloc()
            qa, ua, qb, ub = em.and_into(f1, f2, t)
            em.unbuild(qb, ub)
            em.unbuild(qa, ua)
            tq_form = ((t,), 0)
        tq, utq = em.build(tq_form)
        for r, bvec in enumerate(blk['basis']):
            qs = tuple(mono[m] for m in range(1, 1 << l) if (bvec >> m) & 1)
            fb = (qs, 0)
            p = em.alloc()
            qb, ub = em.build(fb)
            em.lines.append(f'CCX q{tq} q{qb} q{p}')
            em.toffoli += 1
            for j in range(nout):
                if (blk['combos'][j] >> r) & 1:
                    em.lines.append(f'CX q{p} q{out_q[j]}')
            em.mbu(p, tq, qb)
            em.unbuild(qb, ub)
            em.release(p)
        for j in range(nout):
            if blk['const'][j]:
                em.lines.append(f'CX q{tq} q{out_q[j]}')
        em.unbuild(tq, utq)
        if t is not None:
            em.mbu_forms(t, f1, f2)
            em.release(t)

    for t, fa, fb in reversed(stored):
        em.mbu_forms(t, fa, fb)
        em.release(t)
    return '\n'.join(header(J, brot, nsel) + em.lines) + '\n'


# ------------------------------------------------------------------------------------- local improvement

def improve_loader(text, prev, cur, deadline=None) -> str:
    """Exact span peephole of an existing loader: a CCX whose product already lies in the GF(2) span of the
    other qubits' current values (on all 2*NV shots) is replaced by CX/X gates. Returns the improved text
    (or the input if nothing changed or the rewrite fails the exact check)."""
    from .check import bit_masks, parse_registers
    prev = np.asarray(prev, dtype=np.int64)
    cur = np.asarray(cur, dtype=np.int64)
    nv, J = prev.shape
    ns = 2 * nv
    ALL = (1 << ns) - 1
    lines = text.splitlines()
    regs = parse_registers(lines)
    sel = regs['selection']
    words = [regs[f'word_{j}'] for j in range(J)]
    brot = len(words[0])
    v = {}
    for i, m in enumerate(bit_masks(np.concatenate([np.arange(nv)] * 2), len(sel))):
        v[sel[i]] = m
    for j, reg in enumerate(words):
        for b, m in enumerate(bit_masks(np.concatenate([prev[:, j], cur[:, j]]), brot)):
            v[reg[b]] = m
    out = []
    changed = 0
    for line in lines:
        t = line.split()
        if not t:
            continue
        op = t[0]
        if op in ('APPEND_TO_REGISTER', 'REGISTER') or 'if' in t or op in ('Z', 'CZ', 'CCZ', 'NEG'):
            out.append(line)
            continue
        qs = [int(x[1:]) for x in t[1:] if x.startswith('q')]
        if op == 'X':
            v[qs[0]] = v.get(qs[0], 0) ^ ALL
        elif op == 'CX':
            v[qs[1]] = v.get(qs[1], 0) ^ v.get(qs[0], 0)
        elif op == 'SWAP':
            v[qs[0]], v[qs[1]] = v.get(qs[1], 0), v.get(qs[0], 0)
        elif op in ('HMR', 'R'):
            v[qs[0]] = 0
        elif op == 'CCX' and (deadline is None or time.monotonic() < deadline):
            p = v.get(qs[0], 0) & v.get(qs[1], 0)
            combo = _span_combo(v, p, qs[2], ALL)
            if combo is not None:
                for name in sorted(combo, key=str):
                    out.append(f'X q{qs[2]}' if name == 'ONE' else f'CX q{name} q{qs[2]}')
                v[qs[2]] = v.get(qs[2], 0) ^ p
                changed += 1
                continue
            v[qs[2]] = v.get(qs[2], 0) ^ p
        elif op == 'CCX':
            v[qs[2]] = v.get(qs[2], 0) ^ (v.get(qs[0], 0) & v.get(qs[1], 0))
        else:
            return text
        out.append(line)
    if not changed:
        return text
    new = '\n'.join(out) + '\n'
    if check_loader(new, prev, cur)['ok']:
        return new
    return text


def _span_combo(v, p, exclude, ALL):
    if p == 0:
        return set()
    piv = {}
    for name, vec in [('ONE', ALL)] + [(q, m) for q, m in v.items() if q != exclude and m]:
        combo = {name}
        while vec:
            hb = vec.bit_length() - 1
            if hb not in piv:
                piv[hb] = (vec, combo)
                break
            bv, bc = piv[hb]
            vec ^= bv
            combo = combo ^ bc
    combo = set()
    x = p
    while x:
        hb = x.bit_length() - 1
        if hb not in piv:
            return None
        bv, bc = piv[hb]
        x ^= bv
        combo ^= bc
    return combo
