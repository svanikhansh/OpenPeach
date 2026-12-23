"""Optimal expected Toffoli cost of the invsqrt uncompute adders as a pebble game (analysis only).

Model (see docs/stage_invsqrt_adder.md). In-place ripple adder, carries c1..cN, c0 always available.
  compute c_i  : needs c_{i-1} on a wire and a free slot; 1 Toffoli (times the branch probability).
                 The first computation of c_i also writes sum bit i (forward progress f).
  erase c_i    : HMR, free. With probability 1/2 it leaves a phase (-1)^{c_i} to pay.
  pay (-1)^c_i : free (Clifford) while c_i or c_{i-1} is on a wire, since c_i = ab + c_{i-1}(a+b).
  top          : one more Toffoli that needs c_N (writes the top sum bit, no slot).
Variants: a dirty (borrowed) 4th slot (`dirty`), or a 4th clean slot that costs C Toffolis each time it
is acquired (erase a held value, rebuild it later: `acquire`).

Credits: temporary-AND / measurement-based uncompute (Gidney, arXiv:1709.06648); dirty-ancilla toggling
(Haner, Roetteler, Svore, arXiv:1611.07995); in-place ripple adders (Cuccaro et al., quant-ph/0410184).

Usage: python tools/invsqrt_adder_dp.py   (prints the table in docs/stage_invsqrt_adder.md, ~1 min)
"""
from __future__ import annotations


def _iterate(keys, moves, goal):
    V = {s: 0.0 if s == goal else 1e18 for s in keys}
    M = {s: moves(s) for s in keys}
    while True:
        changed = 0
        for s in keys:
            best = V[s]
            for c, outs in M[s]:
                v = c + sum(p * V[t] for p, t in outs)
                if v < best - 1e-12:
                    best = v
            if best < V[s] - 1e-12:
                V[s] = best
                changed += 1
        if not changed:
            return V


def clean(N, k, top=True):
    """k clean carry slots."""
    return acquire(N, k, None, top)


def acquire(N, k, C, top=True):
    """k clean slots, plus (if C is not None) a further clean slot obtainable at cost C per acquisition."""
    FULL = N + (1 if top else 0)
    extra = 0 if C is None else 1

    def pres(P, i):
        return i == 0 or (P >> (i - 1)) & 1

    def norm(P, O):
        for i in range(1, N + 1):
            if (O >> (i - 1)) & 1 and (pres(P, i) or pres(P, i - 1)):
                O &= ~(1 << (i - 1))
        return O

    keys = [(P, A, O, f) for P in range(1 << N) for A in range(extra + 1) if bin(P).count('1') <= k + A
            for O in range(1 << N) if not O & P and norm(P, O) == O for f in range(FULL + 1)]

    def moves(s):
        P, A, O, f = s
        n, out = bin(P).count('1'), []
        if extra and A == 0:
            out.append((C, [(1.0, (P, 1, O, f))]))
        if A == 1 and n <= k:
            out.append((0.0, [(1.0, (P, 0, O, f))]))
        for i in range(1, N + 1):
            if not pres(P, i) and pres(P, i - 1) and n < k + A and i <= f + 1:
                P2 = P | (1 << (i - 1))
                out.append((1.0, [(1.0, (P2, A, norm(P2, O), max(f, i)))]))
            if pres(P, i):
                P2 = P & ~(1 << (i - 1))
                out.append((0.0, [(0.5, (P2, A, norm(P2, O), f)),
                                  (0.5, (P2, A, norm(P2, O | (1 << (i - 1))), f))]))
        if top and f == N and pres(P, N):
            out.append((1.0, [(1.0, (P, A, O, N + 1))]))
        return out

    return _iterate(keys, moves, (0, 0, 0, FULL))[(0, 0, 0, 0)]


def dirty(N, k, top=True, use=2.0, erase=1.0):
    """k clean slots plus one borrowed dirty slot. A carry in the dirty slot cannot be erased by HMR
    (erase = 1 Toffoli with c_{i-1} present) and used as a control it needs the toggle pair (use = 2)."""
    FULL = N + (1 if top else 0)

    def pres(P, i):
        return i == 0 or (P >> (i - 1)) & 1

    def norm(P, D, O):
        for i in range(1, N + 1):
            if (O >> (i - 1)) & 1 and (pres(P, i) or pres(P, i - 1) or D == i or (D and D == i - 1)):
                O &= ~(1 << (i - 1))
        return O

    keys = [(P, D, O, f) for P in range(1 << N) if bin(P).count('1') <= k for D in range(N + 1)
            if not (D and pres(P, D)) for O in range(1 << N) if not O & P and norm(P, D, O) == O
            for f in range(FULL + 1)]

    def moves(s):
        P, D, O, f = s
        n, out = bin(P).count('1'), []
        for i in range(1, N + 1):
            if pres(P, i) or D == i or i > f + 1:
                continue
            f2 = max(f, i)
            if n < k:
                P2 = P | (1 << (i - 1))
                if pres(P, i - 1):
                    out.append((1.0, [(1.0, (P2, D, norm(P2, D, O), f2))]))
                elif D and D == i - 1:
                    out.append((use, [(1.0, (P2, D, norm(P2, D, O), f2))]))
            if D == 0 and pres(P, i - 1):
                out.append((1.0, [(1.0, (P, i, norm(P, i, O), f2))]))
        for i in range(1, N + 1):
            if pres(P, i):
                P2 = P & ~(1 << (i - 1))
                out.append((0.0, [(0.5, (P2, D, norm(P2, D, O), f)),
                                  (0.5, (P2, D, norm(P2, D, O | (1 << (i - 1))), f))]))
        if D and pres(P, D - 1):
            out.append((erase, [(1.0, (P, 0, norm(P, 0, O), f))]))
        if top and f == N and (pres(P, N) or D == N):
            out.append((1.0 if pres(P, N) else use, [(1.0, (P, D, O, N + 1))]))
        return out

    return _iterate(keys, moves, (0, 0, 0, FULL))[(0, 0, 0, 0)]


if __name__ == '__main__':
    print('N | 3 clean | 4 clean | 5 clean | unlimited | 3 + dirty | 3 + 4th at C=0.5 | C=1 | C=2')
    for N in range(3, 9):
        row = [clean(N, 3), clean(N, 4), clean(N, 5), clean(N, N), dirty(N, 3),
               acquire(N, 3, 0.5), acquire(N, 3, 1.0), acquire(N, 3, 2.0)]
        print(N, '|', ' | '.join(f'{v:.3f}' for v in row), flush=True)
