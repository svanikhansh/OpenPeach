# Copyright 2026 OpenSalt contributors. Licensed under the Apache License, Version 2.0.
# The HIGH/LOW cross-tensor view, the five bit5^bit6 invariant helpers and the polarization pairing
# (a1 + b2)(a2 + b1) follow Syed Asad Ali's dfthcsos high-subspace emitter (Apache-2.0); this is an
# independent, target-generic implementation.
"""Cross-tensor loader synthesis with invariant helpers and an output-basis (shared product) search.

For ``words ^= g(a)``, ``g = prev ^ cur``, with the address split into LOW (bits 0..lb-1) and HIGH (the rest):

1. **Invariant helpers.** Every word-bit combination ``c`` with ``c . g == 0`` on all addresses holds the same
   function ``c . prev == c . cur`` before and after the loader. A CX network moves each such combination onto
   one of its own bits (the pivot) for the whole loader, at 0 Toffolis and 0 ancillas: the pivot needs no update
   and is a free high-degree control. The network is undone at the end (exact, since ``c . cur == c . prev``).
2. **Output-basis search.** Further CX transforms ``g_j <- g_j ^ g_k`` among word bits are kept when they lower
   the summed product cost (the invariant case is the cost-0 extreme). This is where outputs share products.
3. **Caches.** All HIGH monomials present among the addresses (one AND each) and the full LOW Boolean algebra
   (helpers whose LOW part separates count as free LOW functions, so fewer ANDs) are stored in clean
   ancillas. Every separable function u(HIGH) ^ v(LOW) is then a CX combination of live qubits.
4. **Products.** Each output slice F_j (HIGH x LOW) is reduced modulo separable functions to rank r_j,
   F_j = sep + sum_i a_i(HIGH) b_i(LOW); each pair of terms costs ONE Toffoli,
   (a1 ^ b2)(a2 ^ b1) = a1 b1 ^ a2 b2 ^ (a1 a2) ^ (b1 b2), whose last two parts are separable (free),
   and is applied straight into the word bit (no ancilla, no uncompute).
5. Caches are cleared by X-basis measurement with exact CZ fix-ups (no R of garbage), in reverse order.

Toffolis = #HIGH monomials of degree >= 2 + #LOW ANDs + sum_j ceil(r_j / 2).
"""
from __future__ import annotations

import numpy as np

from .check import check_loader
from .synth import _Emitter, header

CONST = -1   # signal id of the constant-1 function


def _tt(bits) -> int:
    """Truth table (python int, bit a = value at address a) of a 0/1 array over the addresses."""
    b = np.packbits(np.asarray(bits, dtype=np.uint8), bitorder='little')
    return int.from_bytes(b.tobytes(), 'little')


class _Span:
    """GF(2) span of signal truth tables with coordinates (a frozenset of signal ids, CONST for 1)."""

    def __init__(self):
        self.piv = {}   # pivot bit -> (vector, combo)

    def reduce(self, v, combo=frozenset()):
        while v:
            p = v.bit_length() - 1
            if p not in self.piv:
                return v, combo
            pv, pc = self.piv[p]
            v ^= pv
            combo = combo ^ pc
        return 0, combo

    def add(self, v, sid) -> bool:
        r, c = self.reduce(v, frozenset([sid]))
        if not r:
            return False
        self.piv[r.bit_length() - 1] = (r, c)
        return True

    def express(self, v):
        """Signal ids whose XOR is v, or None when v is outside the span."""
        r, c = self.reduce(v)
        return None if r else c


def _nullspace(vecs):
    """Basis of {c : XOR_{b in c} vecs[b] == 0} as bitmasks over len(vecs), in reduced form (each pivot, the
    highest bit of its vector, appears in no other vector)."""
    piv = {}
    null = []
    for i, v in enumerate(vecs):
        c = 1 << i
        while v:
            p = v.bit_length() - 1
            if p not in piv:
                piv[p] = (v, c)
                break
            pv, pc = piv[p]
            v ^= pv
            c ^= pc
        if not v:
            null.append(c)
    # reduced row echelon on the null vectors (pivot = highest bit)
    rows = []
    for c in null:
        for r in rows:
            if c >> (r.bit_length() - 1) & 1:
                c ^= r
        if c:
            p = c.bit_length() - 1
            rows = [r ^ c if r >> p & 1 else r for r in rows]
            rows.append(c)
    return rows


class _Slices:
    """Per-output HIGH x LOW slice ranks modulo separable functions."""

    def __init__(self, nv, lb):
        self.nv, self.lb = nv, lb
        self.L = 1 << lb
        self.nh = -(-nv // self.L)
        self.last = nv - (self.nh - 1) * self.L          # valid LOW values in the last HIGH row
        self.ones = (1 << self.L) - 1

    def rows(self, t: int):
        L = self.L
        return [(t >> (h * L)) & self.ones for h in range(self.nh)]

    def decompose(self, t: int):
        """(r, F0, basis b_i (LOW ints), coords per row (u(h), mask over basis)) with
        row_h = F0 ^ u(h) * ones ^ XOR_{i in mask_h} b_i on every valid LOW position."""
        rows = self.rows(t)
        F0 = rows[0]
        piv = {}                       # LOW span of the differences, the all-ones vector first
        basis = []

        def red(v, c):
            while v:
                p = v.bit_length() - 1
                if p not in piv:
                    return v, c
                pv, pc = piv[p]
                v ^= pv
                c ^= pc
            return 0, c

        piv[self.L - 1] = (self.ones, 1)          # coordinate bit 0 = the ones vector (u)
        coords = []
        full = rows if self.last == self.L else rows[:-1]
        for d in (r ^ F0 for r in full):
            v, c = red(d, 0)
            if v:
                basis.append(v)
                piv[v.bit_length() - 1] = (v, 1 << len(basis))
                c ^= 1 << len(basis)
                v = 0
            coords.append(c)
        if self.last != self.L:          # partial last row: only `last` LOW positions are real
            d = rows[-1] ^ F0
            valid = (1 << self.last) - 1
            gens = [self.ones] + basis
            c = _solve_masked(gens, d, valid)
            if c is None:
                basis.append(d & valid)
                c = 1 << len(basis)
            coords.append(c)
        return len(basis), F0, basis, coords

    def rank(self, t: int) -> int:
        return self.decompose(t)[0]


def _solve_masked(gens, target, mask):
    """Coefficients x (bitmask over gens) with XOR x_i gens_i == target on the bits of mask, or None."""
    piv = {}
    for i, g in enumerate(gens):
        v, c = g & mask, 1 << i
        while v:
            p = v.bit_length() - 1
            if p not in piv:
                piv[p] = (v, c)
                break
            pv, pc = piv[p]
            v ^= pv
            c ^= pc
    v, c = target & mask, 0
    while v:
        p = v.bit_length() - 1
        if p not in piv:
            return None
        pv, pc = piv[p]
        v ^= pv
        c ^= pc
    return c


def plan_cost(prev, cur, lb=4, brot=7, search=True):
    """Toffoli estimate and plan summary without emitting (used by the CLI and the tests)."""
    return _plan(prev, cur, lb, brot, search)[0]


def _plan(prev, cur, lb, brot, search):
    prev = np.asarray(prev, dtype=np.int64)
    cur = np.asarray(cur, dtype=np.int64)
    nv, J = prev.shape
    nsel = (nv - 1).bit_length()
    nout = J * brot
    g = prev ^ cur
    G = [_tt((g[:, j] >> b) & 1) for j in range(J) for b in range(brot)]
    P = [_tt((prev[:, j] >> b) & 1) for j in range(J) for b in range(brot)]
    S = _Slices(nv, lb)

    # 1. invariant helpers: reduced null combinations, pivot = highest bit of each
    transforms = []                     # (src, dst): CX word src -> word dst at the start, undone at the end
    helpers = {}                        # output index -> truth table it holds during the loader
    for c in _nullspace(G):
        p = c.bit_length() - 1
        h = 0
        for b in range(nout):
            if c >> b & 1:
                h ^= P[b]
                if b != p:
                    transforms.append((b, p))
        helpers[p] = h
    T = list(G)
    for b, p in transforms:
        T[p] ^= T[b]
    assert all(T[p] == 0 for p in helpers)

    # 2. output-basis search: g_j <- g_j ^ g_k when it lowers ceil(r/2) (pivots stay fixed)
    live = [j for j in range(nout) if j not in helpers]
    cost = {j: (S.rank(T[j]) + 1) // 2 for j in live}
    shared = 0
    if search:
        improved = True
        while improved:
            improved = False
            for j in live:
                for k in live:
                    if j == k or cost[j] == 0:
                        continue
                    t = T[j] ^ T[k]
                    c = (S.rank(t) + 1) // 2
                    if c < cost[j]:
                        transforms.append((k, j))
                        T[j] = t
                        cost[j] = c
                        shared += 1
                        improved = True
    products = sum(cost.values())
    nhm = sum(1 for m in range(S.nh) if bin(m).count('1') >= 2)
    low_ands = (1 << lb) - 1 - lb   # upper bound; helpers lower it at emit time
    info = dict(lb=lb, helpers=len(helpers), shared_transforms=shared, products=products, high_ands=nhm,
                low_ands_max=low_ands, slice_ranks={j: S.rank(T[j]) for j in live})
    return products + nhm + low_ands, (nv, J, nsel, nout, G, P, T, S, transforms, helpers, info)


def compile_tensor(prev, cur, J=None, brot=7, lb=4, search=True, verify=True, cap=128):
    """Kickmix text of an exact loader built by the cross-tensor construction (see the module docstring)."""
    _, (nv, Jt, nsel, nout, G, P, T, S, transforms, helpers, info) = _plan(prev, cur, lb, brot, search)
    assert J is None or J == Jt
    J = Jt
    ALL = (1 << nv) - 1
    out_q = [nsel + i for i in range(nout)]
    em = _Emitter(nsel + nout, cap=cap)
    span = _Span()
    fn = {}                                    # signal id (qubit) -> truth table
    span.add(ALL, CONST)
    addr = [_tt((np.arange(nv) >> i) & 1) for i in range(nsel)]
    for i in range(nsel):
        fn[i] = addr[i]
        span.add(addr[i], i)

    for b, p in transforms:                    # word-basis change (helpers + shared transforms)
        em.lines.append(f'CX q{out_q[b]} q{out_q[p]}')
    for p, h in helpers.items():
        fn[out_q[p]] = h
        span.add(h, out_q[p])

    def form(combo):
        qs = tuple(sorted(q for q in combo if q != CONST))
        return qs, int(CONST in combo)

    stored = []                                # (t, fa, fb) in compute order

    def and_new(fa, fb, value):
        t = em.alloc()
        qa, ua, qb, ub = em.and_into(fa, fb, t)
        em.unbuild(qb, ub)
        em.unbuild(qa, ua)
        stored.append((t, fa, fb))
        fn[t] = value
        span.add(value, t)
        return t

    # 3a. HIGH cache: monomial m (over the HIGH bits) present iff some valid HIGH value h has h & m == m
    hq = {1 << i: lb + i for i in range(nsel - lb)}
    for m in range(1, S.nh):
        if m & (m - 1) == 0:
            continue
        top = 1 << (m.bit_length() - 1)
        hq[m] = and_new(((hq[m ^ top],), 0), ((hq[top],), 0), fn[hq[m ^ top]] & fn[hq[top]])

    # 3b. LOW algebra: low functions available as combos; helpers count when their LOW part separates
    L = 1 << lb
    low_of = lambda v: sum(1 << a for a in range(nv) if v >> (a & (L - 1)) & 1)   # LOW int -> truth table
    lowspan = _Span()
    lowspan.add((1 << L) - 1, CONST)
    lowforms = {}                               # id -> (LOW int, signal combo)
    for i in range(lb):
        li = sum(1 << x for x in range(L) if x >> i & 1)
        lowforms[('b', i)] = (li, frozenset([i]))
        lowspan.add(li, ('b', i))
    for p, h in helpers.items():
        rows = S.rows(h)
        v = rows[0]
        sep = all((r ^ v) in (0, (1 << L) - 1) for r in (rows if S.last == L else rows[:-1]))
        if not sep:
            continue
        combo = span.express(h ^ low_of(v))      # the HIGH part u(h): in the HIGH cache span
        if combo is None:
            continue
        lowforms[('h', p)] = (v, combo ^ frozenset([out_q[p]]))
        lowspan.add(v, ('h', p))
    while len(lowspan.piv) < L:
        ids = list(lowforms)
        done = False
        for x in range(len(ids)):
            for y in range(x + 1, len(ids)):
                vx, cx = lowforms[ids[x]]
                vy, cy = lowforms[ids[y]]
                v = vx & vy
                if lowspan.reduce(v)[0]:
                    t = and_new(form(cx), form(cy), low_of(v))
                    lowforms[('a', t)] = (v, frozenset([t]))
                    lowspan.add(v, ('a', t))
                    done = True
                    break
            if done:
                break
        if not done:
            raise RuntimeError('LOW algebra cannot be completed')

    def express(v):
        c = span.express(v)
        if c is None:
            raise RuntimeError('internal: separable function outside the cache span')
        return form(c)

    # 4. products straight into the word bits, then the separable remainder by CX
    for j in range(nout):
        if j in helpers or not T[j]:
            continue
        r, F0, basis, coords = S.decompose(T[j])
        a = [0] * r                               # HIGH functions (truth tables)
        for h, c in enumerate(coords):
            for i in range(r):
                if c >> (i + 1) & 1:
                    a[i] |= ((1 << L) - 1) << (h * L)
        a = [x & ALL for x in a]
        b = [low_of(x) for x in basis]
        acc = 0
        for i in range(0, r, 2):
            if i + 1 < r:
                X, Y = a[i] ^ b[i + 1], a[i + 1] ^ b[i]
            else:
                X, Y = a[i], b[i]
            qa, ua = em.build(express(X))
            qb, ub = em.build(express(Y))
            em.lines.append(f'CCX q{qa} q{qb} q{out_q[j]}')
            em.toffoli += 1
            em.unbuild(qb, ub)
            em.unbuild(qa, ua)
            acc ^= X & Y
        qs, c = express(T[j] ^ acc)
        em.lines += [f'CX q{q} q{out_q[j]}' for q in qs] + ([f'X q{out_q[j]}'] if c else [])

    # 5. clear the caches (reverse order) and undo the word-basis change
    for t, fa, fb in reversed(stored):
        em.mbu_forms(t, fa, fb)
        em.release(t)
    for b, p in reversed(transforms):
        em.lines.append(f'CX q{out_q[b]} q{out_q[p]}')
    text = '\n'.join(header(J, brot, nsel) + em.lines) + '\n'
    if verify:
        rc = check_loader(text, prev, cur)
        if not rc['ok']:
            raise RuntimeError(f'internal error: tensor loader failed the exact check: {rc["errors"][:3]}')
    return text
