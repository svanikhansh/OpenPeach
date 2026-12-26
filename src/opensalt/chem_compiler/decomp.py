# Copyright 2026 OpenSalt contributors. Licensed under the Apache License, Version 2.0.
# The HIGH/LOW cross-tensor view, the invariant helpers and the polarization product (a1 ^ b2)(a2 ^ b1)
# follow Syed Asad Ali's dfthcsos high-subspace emitter (Apache-2.0); this is an independent emitter for
# externally supplied decompositions.
"""Loader emitter for an explicit product decomposition of the HIGH x LOW x output tensor.

Same skeleton as :func:`tensor.compile_tensor` (invariant-helper transforms, HIGH monomial cache, LOW cache,
caches cleared by X-basis measurement with exact CZ fix-ups, transforms undone), but the products come from a
decomposition file instead of the per-slice rank plan:

* product t = (a1(h) ^ b2(l)) * (a2(h) ^ b1(l)), with a1, a2 arbitrary HIGH functions and b1, b2 arbitrary LOW
  functions (each factor is an XOR of cached qubits), XORed into the live outputs w_t. With |w_t| == 1 it is a
  CCX straight into that word bit; with |w_t| > 1 it is computed into a free ancilla (1 Toffoli), CX'd into every
  word bit of w_t and cleared by HMR + a conditioned CZ on the two factor wires (0 Toffolis). When no ancilla is
  free under the qubit cap, the CX sandwich ``w_k ^= w_0; w_0 ^= P; w_k ^= w_0`` does the same fan-out with no
  ancilla.
* each live output's residual T_j ^ XOR_{t : j in w_t} P_t must lie in the span of the cached qubits (every
  separable u(h) ^ v(l), plus the helper pivots) on the valid addresses; it is applied by CX (0 Toffolis).
  A residual outside that span raises :class:`NotSeparable`.

Toffolis = #HIGH monomials (69 for nv = 1219) + #LOW ANDs + R (a product that is identically 0 or already in the
cache span costs 0 and is counted in ``info['free_products']``).

Formats (decomposition JSON): ``{"slot": k, "R": n, "products": [{"a1": "<hex, bit h>", "b1": <int, bit l>,
"a2": "<hex>", "b2": <int>, "w": [indices into live]}, ...]}``; ``live`` (optional) must equal the emitter's
live outputs (word bits that are not helper pivots, in bit-id order 7*word + bit).

CLI: ``python -m opensalt.chem_compiler.decomp --npz submission.npz --slot K --decomp FILE [--out FILE.kmb]``.
"""
from __future__ import annotations

import argparse
import json
import sys

import numpy as np

from . import tensor
from .check import check_loader
from .synth import _Emitter, header
from .tensor import CONST, _Span, _tt


class NotSeparable(ValueError):
    """A live output's residual after the products is not separable (not in the cache span)."""


# ------------------------------------------------------------------------------------------- formats

def _parse_fn(x) -> int:
    if isinstance(x, str):
        return int(x, 16) if x else 0
    return int(x)


def normalize_products(decomp, nh, L, nlive):
    """Validated product list [(a1, b1, a2, b2, w_tuple)] with ints; raises ValueError on a bad entry."""
    prods = decomp['products'] if isinstance(decomp, dict) else decomp
    out = []
    for i, p in enumerate(prods):
        try:
            a1, a2 = _parse_fn(p['a1']), _parse_fn(p.get('a2', 0))
            b1, b2 = _parse_fn(p['b1']), _parse_fn(p.get('b2', 0))
            w = tuple(int(x) for x in p['w'])
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f'product {i}: malformed entry {p!r} ({e})') from None
        for name, v, lim in (('a1', a1, nh), ('a2', a2, nh), ('b1', b1, L), ('b2', b2, L)):
            if v < 0 or v >> lim:
                raise ValueError(f'product {i}: {name} has bits beyond {lim}')
        if not w:
            raise ValueError(f'product {i}: empty output set w')
        if len(set(w)) != len(w) or min(w) < 0 or max(w) >= nlive:
            raise ValueError(f'product {i}: w must be distinct indices in 0..{nlive - 1}, got {list(w)}')
        out.append((a1, b1, a2, b2, w))
    if isinstance(decomp, dict) and 'R' in decomp and int(decomp['R']) != len(out):
        raise ValueError(f'R = {decomp["R"]} but {len(out)} products listed')
    return out


def load_decomposition(path) -> dict:
    with open(path) as f:
        d = json.load(f)
    if 'products' not in d:
        raise ValueError(f'{path}: no "products" field')
    return d


def save_decomposition(decomp: dict, path) -> None:
    with open(path, 'w') as f:
        json.dump(decomp, f)


def load_tensor(path) -> dict:
    with open(path) as f:
        t = json.load(f)
    for key in ('nv', 'lb', 'nh', 'L', 'live', 'T'):
        if key not in t:
            raise ValueError(f'{path}: tensor file lacks {key!r}')
    if len(t['T']) != len(t['live']) or any(len(r) != t['nh'] for r in t['T']):
        raise ValueError(f'{path}: T must be len(live) x nh')
    return t


def residuals(tens: dict, decomp) -> list:
    """Per live output: residual rows (nh LOW ints, masked to the valid addresses) after the products."""
    nv, L, nh = tens['nv'], tens['L'], tens['nh']
    ones = (1 << L) - 1
    last = nv - (nh - 1) * L
    valid = [ones] * (nh - 1) + [(1 << last) - 1]
    prods = normalize_products(decomp, nh, L, len(tens['live']))
    R = [[r & valid[h] for h, r in enumerate(row)] for row in tens['T']]
    for a1, b1, a2, b2, w in prods:
        for h in range(nh):
            x = ones if a1 >> h & 1 else 0
            y = ones if a2 >> h & 1 else 0
            row = ((x ^ b2) & (y ^ b1)) & valid[h]
            if row:
                for i in w:
                    R[i][h] ^= row
    return R


def _separable(rows, valid) -> bool:
    v = rows[0]
    for h, r in enumerate(rows):
        d = (r ^ v) & valid[h]
        if d and d != valid[h]:
            return False
    return True


def check_decomposition(tens: dict, decomp) -> dict:
    """Exact (v1: every valid entry is care) check of a decomposition against a tensor file, without emitting.
    Returns dict(ok, R, bad = live indices whose residual is not separable u(h) ^ v(l))."""
    nv, L, nh = tens['nv'], tens['L'], tens['nh']
    last = nv - (nh - 1) * L
    valid = [(1 << L) - 1] * (nh - 1) + [(1 << last) - 1]
    if 'live' in decomp and list(decomp['live']) != list(tens['live']):
        raise ValueError('decomposition live list differs from the tensor file')
    res = residuals(tens, decomp)
    bad = [i for i, rows in enumerate(res) if not _separable(rows, valid)]
    return dict(ok=not bad, R=len(normalize_products(decomp, nh, L, len(tens['live']))), bad=bad)


# --------------------------------------------------------------------------- tensor.py's own plan as a decomp

def decomposition_from_tensorpy(prev, cur, lb=4, brot=7) -> dict:
    """tensor.py's per-slice plan (search=False) in the decomposition format: within each live output's slice,
    rank-one terms (a_i, b_i) are paired (a1, b1, a2, b2) = (a_i, b_i, a_{i+1}, b_{i+1}) (an odd last term has
    a2 = b2 = 0), w = [that output]. Same products, same pairing as compile_tensor(search=False)."""
    _, (nv, J, nsel, nout, G, P, T, S, transforms, helpers, info) = tensor._plan(prev, cur, lb, brot, False)
    live = [j for j in range(nout) if j not in helpers]
    prods = []
    for i, j in enumerate(live):
        if not T[j]:
            continue
        r, F0, basis, coords = S.decompose(T[j])
        a = [0] * r
        for h, c in enumerate(coords):
            for x in range(r):
                if c >> (x + 1) & 1:
                    a[x] |= 1 << h
        for x in range(0, r, 2):
            if x + 1 < r:
                prods.append(dict(a1=format(a[x], 'x'), b1=basis[x], a2=format(a[x + 1], 'x'), b2=basis[x + 1],
                                  w=[i]))
            else:
                prods.append(dict(a1=format(a[x], 'x'), b1=basis[x], a2='0', b2=0, w=[i]))
    return dict(source='tensorpy-nosearch', R=len(prods), live=live, products=prods)


# --------------------------------------------------------------------------------------------- emitter

def emit_decomposition(prev, cur, decomp, brot=7, lb=4, cap=128, fanout='ancilla', inplace=True):
    """(kickmix text, info) for a decomposition; see the module docstring. ``fanout`` = 'ancilla' (fall back to
    the CX sandwich only when no qubit is free under ``cap``) or 'sandwich'. ``inplace`` builds a multi-qubit
    factor on one of its own cached qubits (restored right after) instead of a scratch ancilla."""
    prev = np.asarray(prev, dtype=np.int64)
    cur = np.asarray(cur, dtype=np.int64)
    _, (nv, J, nsel, nout, G, P, T, S, transforms, helpers, pinfo) = tensor._plan(prev, cur, lb, brot, False)
    live = [j for j in range(nout) if j not in helpers]
    if isinstance(decomp, dict) and 'live' in decomp and list(decomp['live']) != live:
        raise ValueError(f'decomposition live list {decomp["live"]} differs from the target\'s {live}')
    L = S.L
    prods = normalize_products(decomp, S.nh, L, len(live))
    ALL = (1 << nv) - 1
    addr_np = np.arange(nv)
    low_tt = [_tt((addr_np & (L - 1)) == x) for x in range(L)]
    high_tt = [_tt((addr_np >> lb) == h) for h in range(S.nh)]

    def H(mask):
        v = 0
        while mask:
            h = mask.bit_length() - 1
            v ^= high_tt[h]
            mask ^= 1 << h
        return v

    def Lo(mask):
        v = 0
        for x in range(L):
            if mask >> x & 1:
                v ^= low_tt[x]
        return v

    out_q = [nsel + i for i in range(nout)]
    em = _Emitter(nsel + nout, cap=cap)
    span = _Span()
    span.add(ALL, CONST)
    addr = [_tt((addr_np >> i) & 1) for i in range(nsel)]
    for i in range(nsel):
        span.add(addr[i], i)
    for b, p in transforms:                    # word-basis change (invariant helpers only)
        em.lines.append(f'CX q{out_q[b]} q{out_q[p]}')
    for p, h in helpers.items():
        span.add(h, out_q[p])

    def form(combo):
        qs = tuple(sorted(q for q in combo if q != CONST))
        return qs, int(CONST in combo)

    stored = []

    def and_new(fa, fb, value):
        t = em.alloc()
        qa, ua, qb, ub = em.and_into(fa, fb, t)
        em.unbuild(qb, ub)
        em.unbuild(qa, ua)
        stored.append((t, fa, fb))
        span.add(value, t)
        return t

    # HIGH cache: every monomial m < nh of degree >= 2 (one AND each)
    hq = {1 << i: lb + i for i in range(nsel - lb)}
    hval = {1 << i: addr[lb + i] for i in range(nsel - lb)}
    for m in range(1, S.nh):
        if m & (m - 1) == 0:
            continue
        top = 1 << (m.bit_length() - 1)
        hval[m] = hval[m ^ top] & hval[top]
        hq[m] = and_new(((hq[m ^ top],), 0), ((hq[top],), 0), hval[m])
    high_ands = len(stored)

    # LOW algebra (as compile_tensor): helpers whose LOW part separates count as free LOW functions
    low_of = lambda v: Lo(v)                     # noqa: E731
    lowspan = _Span()
    lowspan.add((1 << L) - 1, CONST)
    lowforms = {}
    for i in range(lb):
        li = sum(1 << x for x in range(L) if x >> i & 1)
        lowforms[('b', i)] = (li, frozenset([i]))
        lowspan.add(li, ('b', i))
    for p, h in helpers.items():
        rows = S.rows(h)
        v = rows[0]
        if not all((r ^ v) in (0, (1 << L) - 1) for r in (rows if S.last == L else rows[:-1])):
            continue
        combo = span.express(h ^ low_of(v))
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
    low_ands = len(stored) - high_ands

    def express(v):
        c = span.express(v)
        if c is None:
            raise RuntimeError('internal: factor outside the cache span')
        return form(c)

    def build_pair(fx, fy):
        """Put the two factor forms on two distinct qubits; returns (qx, qy, undo)."""
        ops, allocs = [], []

        def one(f, other):
            qs, c = f
            if len(qs) == 1 and not c:
                return qs[0]
            cands = [q for q in qs if q not in other] if inplace else []
            if cands:
                p = cands[0]
            else:
                p = em.alloc()
                allocs.append(p)
            o = [f'CX q{q} q{p}' for q in qs if q != p] + ([f'X q{p}'] if c else [])
            em.lines.extend(o)
            ops.extend(o)
            return p

        qx = one(fx, set(fy[0]))
        qy = one(fy, set(fx[0]) | {qx})

        def undo():
            em.lines.extend(ops[::-1])
            for s in allocs:
                em.release(s)
        return qx, qy, undo

    contrib = [0] * len(live)
    n_free = n_zero = n_anc = n_sand = 0
    for a1, b1, a2, b2, w in prods:
        X = H(a1) ^ Lo(b2)
        Y = H(a2) ^ Lo(b1)
        Pv = X & Y
        for i in w:
            contrib[i] ^= Pv
        if not Pv:
            n_zero += 1
            continue
        if span.express(Pv) is not None:   # already a cache combination: the residual CX's apply it
            n_free += 1
            continue
        qx, qy, undo = build_pair(express(X), express(Y))
        tgt = [out_q[live[i]] for i in w]
        if len(tgt) == 1:
            em.lines.append(f'CCX q{qx} q{qy} q{tgt[0]}')
        elif fanout == 'ancilla' and (em.free or em.next < cap):
            p = em.alloc()
            em.lines.append(f'CCX q{qx} q{qy} q{p}')
            em.lines += [f'CX q{p} q{q}' for q in tgt]
            em.mbu(p, qx, qy)
            em.release(p)
            n_anc += 1
        else:
            w0, rest = tgt[0], tgt[1:]
            em.lines += [f'CX q{w0} q{q}' for q in rest]
            em.lines.append(f'CCX q{qx} q{qy} q{w0}')
            em.lines += [f'CX q{w0} q{q}' for q in rest]
            n_sand += 1
        em.toffoli += 1
        undo()

    bad = []
    for i, j in enumerate(live):
        c = span.express(T[j] ^ contrib[i])
        if c is None:
            bad.append(i)
            continue
        qs, k = form(c)
        em.lines += [f'CX q{q} q{out_q[j]}' for q in qs] + ([f'X q{out_q[j]}'] if k else [])
    if bad:
        raise NotSeparable(f'residual not separable for live outputs {bad} (bit ids {[live[i] for i in bad]})')

    for t, fa, fb in reversed(stored):
        em.mbu_forms(t, fa, fb)
        em.release(t)
    for b, p in reversed(transforms):
        em.lines.append(f'CX q{out_q[b]} q{out_q[p]}')
    text = '\n'.join(header(J, brot, nsel) + em.lines) + '\n'
    info = dict(R=len(prods), toffoli=em.toffoli, high_ands=high_ands, low_ands=low_ands,
                products_emitted=len(prods) - n_free - n_zero, free_products=n_free, zero_products=n_zero,
                fanout_ancilla=n_anc, fanout_sandwich=n_sand, qubits=em.peak, live=live)
    return text, info


def compile_decomposition(prev, cur, decomp, brot=7, lb=4, cap=128, verify=True, **kw) -> str:
    """Kickmix text of the exact loader for ``decomp`` (see :func:`emit_decomposition`)."""
    text, info = emit_decomposition(prev, cur, decomp, brot=brot, lb=lb, cap=cap, **kw)
    if verify:
        rc = check_loader(text, prev, cur)
        if not rc['ok']:
            raise RuntimeError(f'internal error: decomposition loader failed the exact check: {rc["errors"][:3]}')
    return text


# ------------------------------------------------------------------------------------------------- CLI

def main(argv=None) -> int:
    from . import spec
    ap = argparse.ArgumentParser(prog='python -m opensalt.chem_compiler.decomp')
    ap.add_argument('--npz', required=True, help='submission.npz with angle_words (the loader targets)')
    ap.add_argument('--slot', type=int, required=True)
    ap.add_argument('--decomp', help='decomposition JSON (default: tensor.py\'s own plan)')
    ap.add_argument('--out', help='write the loader here (.kmb, or kickmix text otherwise)')
    ap.add_argument('--J', type=int, default=5)
    ap.add_argument('--brot', type=int, default=7)
    ap.add_argument('--fanout', choices=('ancilla', 'sandwich'), default='ancilla')
    a = ap.parse_args(argv)
    spec.setup_paths()
    with np.load(a.npz, allow_pickle=False) as z:
        words = np.asarray(z['angle_words'])
    prev, cur = spec.loader_targets(words, a.slot, J=a.J, brot=a.brot)
    d = load_decomposition(a.decomp) if a.decomp else decomposition_from_tensorpy(prev, cur, brot=a.brot)
    text, info = emit_decomposition(prev, cur, d, brot=a.brot, fanout=a.fanout)
    rc = check_loader(text, prev, cur)
    info.pop('live')
    print(json.dumps(dict(slot=a.slot, ok=rc['ok'], toffoli_per_pass=rc['toffoli_mean'], qubits_used=rc['qubits'],
                          errors=rc['errors'][:3], emitter=info)))
    if a.out and rc['ok']:
        if a.out.endswith('.kmb'):
            spec.write_kmb(text, a.out)
        else:
            with open(a.out, 'w') as f:
                f.write(text)
    return 0 if rc['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
