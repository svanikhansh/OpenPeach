"""OpenSalt dqi research: cost models for a NEW Reed-Solomon syndrome decoder (Benchmark II).

Model only. Nothing here emits or edits a circuit; docs/track_dqi_ideas.md is the write-up.

What it contains (pure Python; numpy only for the weight distribution):

* ``cost`` / ``ratio``              the score R * Q^2 * T and its ratio to the public 3.0463e11.
* ``weight_distribution``           the verifier's w_k^2 law (k = 0..35) and the R(eps+) table.
* ``SmallField`` / ``TowerField``    GF(2^k) and towers GF((2^k)^n) with exact arithmetic.
* ``bilinear_*``                     explicit GF(2)-bilinear multiplication algorithms (lists of
                                     (u, v, w) bit masks; one Toffoli per term) built by evaluation at
                                     rational points of P^1 over the base field, then checked against
                                     the field multiplication.  This reproduces the ranks the public
                                     blocks use: GF(2^12) = 42 (GF(8)^4, 7 x 6) and GF(2^24) = 99
                                     (GF(16)^6, 11 x 9), plus GF(2^6) = 15 and others.
* ``euclid_point_model``             Toffolis of an in-place, Lambda-only Euclid when every quotient
                                     shear is applied by evaluation (42 Toffolis per output point), and the
                                     saving from sharing q(p) between remainder and cofactor (pair formula).
* ``blocked_euclid_model``           b Euclid steps per block, applied as one 2x2 matrix in evaluation
                                     form with free measurement-based erasure; Toffolis and qubits.
* ``hgcd_points``                    a half-GCD recurrence count, to show the crossover is far above n = 70.
* ``ideas``                          the table in docs/track_dqi_ideas.md (Q, T, cost, ratio per idea).

Numbers marked [M] in the doc are measured (public census / verifier), [C] computed here, [P] from papers,
[G] guesses.  Licence: Apache-2.0.
"""
from __future__ import annotations

import math
import random

# ------------------------------------------------------------------------------------------- the score

R0 = 1.1912604648115832           # R(eps+) at 0 failures in 102,400 shots, delta = 2^-128   [C]
Q0 = 900                          # public dqi (J5, a245d193)                                  [M]
T0 = 315_701                      # mean executed Toffolis per shot, default salt              [M]
COST0 = 3.0463e11                 # verifier score of the public dqi                           [M]
PUBLIC_PHASES = dict(forward=126_609, loop=44_275, reverse=144_882)   # Tony/J5 census, per shot [M]


def cost(Q: float, T: float, R: float = R0) -> float:
    """Benchmark II score: R(eps+) * Q^2 * T."""
    return R * Q * Q * T


def ratio(Q: float, T: float, R: float = R0) -> float:
    """Cost relative to the public dqi (3.0463e11)."""
    return cost(Q, T, R) / COST0


def T_budget(target_ratio: float, Q: float, R: float = R0) -> float:
    """Largest mean Toffoli count that reaches ``target_ratio`` at width Q."""
    return target_ratio * COST0 / (R * Q * Q)


def weight_distribution(m: int = 4095, l: int = 35, b: int = 12, r: int = 2016):
    """P(k) = w_k^2 from the verifier (principal eigenvector of the DQI tridiagonal matrix)."""
    import numpy as np
    q = 1 << b
    k = np.arange(l + 1, dtype=float)
    off = np.sqrt(k[1:] * (m - k[1:] + 1))
    d = (q - 2 * r) / math.sqrt(r * (q - r))
    _, vecs = np.linalg.eigh(np.diag(k * d) + np.diag(off, 1) + np.diag(off, -1))
    w = np.abs(vecs[:, -1])
    return (w / np.linalg.norm(w)) ** 2


def repetition_factor(failures: int, shots: int = 102_400, log2_delta: float = -128.0) -> float:
    """R(eps+) for a given failure count, using the verifier's Clopper-Pearson bound (pure Python)."""
    log_delta = log2_delta * math.log(2.0)
    if failures == 0:
        eps = -math.expm1(log_delta / shots)
    else:
        lgam = math.lgamma

        def log_tail(p):  # log P(X <= failures), X ~ Bin(shots, p)
            terms = [lgam(shots + 1) - lgam(j + 1) - lgam(shots - j + 1) + j * math.log(p)
                     + (shots - j) * math.log1p(-p) for j in range(failures + 1)]
            mx = max(terms)
            return mx + math.log(sum(math.exp(t - mx) for t in terms))
        lo, hi = failures / shots, 1.0
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if log_tail(mid) > log_delta:
                lo = mid
            else:
                hi = mid
        eps = hi
    return math.log(2.0) / -math.log(0.5 + 2.0 * math.sqrt(eps))


# ------------------------------------------------------------------------------------------- fields

def _clmul(a: int, b: int) -> int:
    r = 0
    while b:
        if b & 1:
            r ^= a
        a <<= 1
        b >>= 1
    return r


def _parity(x: int) -> int:
    return bin(x).count('1') & 1


class SmallField:
    """GF(2^k) in the polynomial basis modulo ``poly`` (bit i = coefficient of x^i)."""

    POLYS = {1: 0b11, 2: 0b111, 3: 0b1011, 4: 0b10011, 6: 0b1000011, 12: 0x1053}

    def __init__(self, k: int, poly: int | None = None):
        self.k, self.bits = k, k
        self.poly = poly or self.POLYS[k]
        self.size = 1 << k

    def mul(self, a: int, b: int) -> int:
        r = _clmul(a, b)
        for i in range(2 * self.k - 2, self.k - 1, -1):
            if r >> i & 1:
                r ^= self.poly << (i - self.k)
        return r

    def elements(self):
        return range(self.size)

    def pow(self, a: int, e: int) -> int:
        r = 1
        while e:
            if e & 1:
                r = self.mul(r, a)
            a = self.mul(a, a)
            e >>= 1
        return r

    def inv(self, a: int) -> int:
        if a == 0:
            raise ZeroDivisionError
        return self.pow(a, self.size - 2)


class TowerField:
    """B[y]/F(y) for a base field B (SmallField or TowerField) and a monic irreducible F of degree n.

    Elements are ints of n * B.bits bits; coefficient i occupies bits [i * B.bits, (i + 1) * B.bits).
    """

    def __init__(self, base, n: int, F: list | None = None, seed: int = 1):
        self.base, self.n = base, n
        self.bits = n * base.bits
        self.size = 1 << self.bits
        self.F = F or find_irreducible(base, n, seed)      # coefficients F[0..n], F[n] = 1

    def split(self, a: int):
        m = (1 << self.base.bits) - 1
        return [(a >> (i * self.base.bits)) & m for i in range(self.n)]

    def join(self, cs) -> int:
        r = 0
        for i, c in enumerate(cs):
            r |= c << (i * self.base.bits)
        return r

    def mul(self, a: int, b: int) -> int:
        B = self.base
        prod = _pmul(B, self.split(a), self.split(b))
        return self.join(_pmod(B, prod, self.F))

    def pow(self, a, e):
        r = self.join([1] + [0] * (self.n - 1))
        while e:
            if e & 1:
                r = self.mul(r, a)
            a = self.mul(a, a)
            e >>= 1
        return r

    def inv(self, a):
        return self.pow(a, self.size - 2)

    def elements(self):
        return range(self.size)


def _pmul(B, a, b):
    out = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        if x:
            for j, y in enumerate(b):
                if y:
                    out[i + j] ^= B.mul(x, y)
    return out


def _pmod(B, a, F):
    """a mod F over B (F monic), returned with len(F) - 1 coefficients."""
    a = list(a)
    n = len(F) - 1
    for i in range(len(a) - 1, n - 1, -1):
        c = a[i]
        if c:
            for j in range(n + 1):
                a[i - n + j] ^= B.mul(c, F[j])
    return (a + [0] * n)[:n]


def _ptrim(a):
    a = list(a)
    while a and a[-1] == 0:
        a.pop()
    return a


def _pdivmod(B, a, b):
    a, b = _ptrim(a), _ptrim(b)
    inv = B.inv(b[-1])
    q = [0] * max(1, len(a) - len(b) + 1)
    while len(a) >= len(b) and a:
        c = B.mul(a[-1], inv)
        s = len(a) - len(b)
        q[s] = c
        for j, y in enumerate(b):
            a[s + j] ^= B.mul(c, y)
        a = _ptrim(a)
    return q, a


def _pgcd(B, a, b):
    a, b = _ptrim(a), _ptrim(b)
    while b:
        _, r = _pdivmod(B, a, b)
        a, b = b, r
    return a


def _ppowmod(B, base_poly, e, F):
    r = [1]
    x = list(base_poly)
    while e:
        if e & 1:
            r = _pmod(B, _pmul(B, r, x), F)
        x = _pmod(B, _pmul(B, x, x), F)
        e >>= 1
    return r


def find_irreducible(B, n: int, seed: int = 1):
    """Random monic irreducible polynomial of degree n over B (Rabin's test)."""
    rng = random.Random(seed)
    q = B.size
    primes = [p for p in range(2, n + 1) if n % p == 0 and all(p % d for d in range(2, p))]
    y = [0, 1]
    while True:
        F = [rng.randrange(q) for _ in range(n)] + [1]
        if F[0] == 0:
            continue
        # y^(q^n) == y mod F
        if _ptrim([u ^ v for u, v in zip(_ppowmod(B, y, q ** n, F), [0, 1] + [0] * (n - 2))]):
            continue
        ok = True
        for p in primes:
            h = _ppowmod(B, y, q ** (n // p), F)
            h = list(h) + [0] * (n - len(h))
            h[1] ^= 1
            if len(_pgcd(B, F, h)) > 1:
                ok = False
                break
        if ok:
            return F


# ------------------------------------------------------------------------- bilinear algorithms (ranks)

def apply_bilinear(alg, a: int, b: int) -> int:
    """Evaluate a GF(2)-bilinear algorithm: XOR of w over terms with parity(u&a) * parity(v&b)."""
    r = 0
    for u, v, w in alg:
        if _parity(u & a) and _parity(v & b):
            r ^= w
    return r


_POLYMUL = {   # binary polynomial products of k-coefficient polynomials, M(1..3) = 1, 3, 6 terms
    1: [(0b1, 0b1, 0b1)],
    2: [(0b01, 0b01, 0b011), (0b10, 0b10, 0b110), (0b11, 0b11, 0b010)],
    3: [(0b001, 0b001, 0b00111), (0b010, 0b010, 0b01110), (0b100, 0b100, 0b11100),
        (0b011, 0b011, 0b00010), (0b101, 0b101, 0b00100), (0b110, 0b110, 0b01000)],
}


def polymul_alg(k: int):
    """Bilinear algorithm for the product of two k-coefficient binary polynomials (Karatsuba for k = 4)."""
    if k in _POLYMUL:
        return _POLYMUL[k]
    if k == 4:   # (a0 + a1 x^2)(b0 + b1 x^2) with 2-coefficient halves: 3 * M(2) = 9
        terms = []
        for u, v, w in _POLYMUL[2]:
            # P0 = a0*b0, P2 = a1*b1, P1 = (a0+a1)(b0+b1) on 2-coefficient halves;
            # c = P0 + x^2 (P0 + P1 + P2) + x^4 P2
            terms.append((u, v, w ^ (w << 2)))                          # P0
            terms.append((u << 2, v << 2, (w << 2) ^ (w << 4)))         # P2
            terms.append((u | (u << 2), v | (v << 2), w << 2))          # P1: forms on a0 + a1
        return terms
    raise ValueError(k)


def small_field_alg(F: SmallField):
    """GF(2^k) multiplication: polynomial product then (free, linear) reduction modulo F.poly."""
    alg = []
    for u, v, w in polymul_alg(F.k):
        red = 0
        for i in range(2 * F.k - 1):
            if w >> i & 1:
                red ^= F.mul(1 << min(i, F.k - 1), 1 << max(0, i - F.k + 1)) if i >= F.k else 1 << i
        alg.append((u, v, red))
    return alg


def _solve_gf(B, M, rhs_cols):
    """Solve M X = I over B (square), returning M^-1 as a list of rows."""
    n = len(M)
    A = [list(row) + [1 if i == j else 0 for j in range(n)] for i, row in enumerate(M)]
    for c in range(n):
        p = next(r for r in range(c, n) if A[r][c])
        A[c], A[p] = A[p], A[c]
        inv = B.inv(A[c][c])
        A[c] = [B.mul(inv, x) for x in A[c]]
        for r in range(n):
            if r != c and A[r][c]:
                f = A[r][c]
                A[r] = [x ^ B.mul(f, y) for x, y in zip(A[r], A[c])]
    return [row[n:] for row in A]


def lift_alg(E: TowerField, base_alg):
    """Bilinear algorithm for E = B[y]/F by evaluation at 2n-1 points of P^1(B) (needs 2n-1 <= |B|+1).

    Rank = (2n - 1) * len(base_alg).  The linear maps (evaluation, interpolation, reduction mod F) are
    GF(2)-linear, i.e. CNOT-only in a circuit.
    """
    B, n, kb = E.base, E.n, E.base.bits
    npts = 2 * n - 1
    if npts > B.size + 1:
        raise ValueError(f'need {npts} points, P^1(GF({B.size})) has {B.size + 1}')
    finite = list(range(npts - 1))                    # base-field elements 0, 1, 2, ... as points
    # evaluation forms: bit j of A(alpha) as a mask over E-bits
    def eval_cols(alpha):
        cols = []                                     # cols[i*kb + jj] = B-element image of that E-bit
        for i in range(n):
            ai = B.pow(alpha, i) if (alpha or i) else (1 if i == 0 else 0)
            for jj in range(kb):
                cols.append(B.mul(1 << jj, ai) if ai else 0)
        return cols

    def form(u_b, cols):                              # E-mask whose parity equals parity(u_b & A(alpha))
        m = 0
        for idx, c in enumerate(cols):
            if _parity(u_b & c):
                m |= 1 << idx
        return m
    inf_cols = [((1 << jj) if i == n - 1 else 0) for i in range(n) for jj in range(kb)]
    # interpolation: c_l for l < 2n-2 from V_p - V_inf * alpha_p^(2n-2); c_{2n-2} = V_inf
    top = 2 * n - 2
    V = [[B.pow(a, l) if (a or l) else (1 if l == 0 else 0) for l in range(top)] for a in finite]
    Vinv = _solve_gf(B, V, None)                      # c = Vinv * (values)
    # reduction: y^l mod F as B-coefficient vectors
    red = []
    for l in range(top + 1):
        red.append(_pmod(B, [0] * l + [1], E.F))
    # G[i][p] (finite p) and G[i][inf]
    G = [[0] * (npts) for _ in range(n)]
    for i in range(n):
        for p, a in enumerate(finite):
            g = 0
            for l in range(top):
                g ^= B.mul(red[l][i], Vinv[l][p])
            G[i][p] = g
        g = red[top][i]
        for l in range(top):
            s = 0
            for p, a in enumerate(finite):
                s ^= B.mul(Vinv[l][p], B.pow(a, top) if a else 0)
            g ^= B.mul(red[l][i], s)
        G[i][npts - 1] = g
    alg = []
    for p in range(npts):
        cols = inf_cols if p == npts - 1 else eval_cols(finite[p])
        for u, v, w in base_alg:
            wE = 0
            for i in range(n):
                wE |= B.mul(G[i][p], w) << (i * kb)
            alg.append((form(u, cols), form(v, cols), wE))
    return alg


def check_alg(field, alg, trials: int = 300, seed: int = 7) -> bool:
    rng = random.Random(seed)
    for _ in range(trials):
        a, b = rng.randrange(field.size), rng.randrange(field.size)
        if apply_bilinear(alg, a, b) != field.mul(a, b):
            return False
    return True


def tower_rank_table():
    """Explicit, checked constructions. Returns {name: (bits, rank, verified)}.  [C]"""
    out = {}
    g4, g8, g16 = SmallField(2), SmallField(3), SmallField(4)
    a4, a8, a16 = small_field_alg(g4), small_field_alg(g8), small_field_alg(g16)
    out['GF(4)'] = (2, len(a4), check_alg(g4, a4))
    out['GF(8)'] = (3, len(a8), check_alg(g8, a8))
    out['GF(16)'] = (4, len(a16), check_alg(g16, a16))
    g64 = TowerField(g4, 3)
    a64 = lift_alg(g64, a4)
    out['GF(64)=GF(4)^3'] = (6, len(a64), check_alg(g64, a64))
    for name, E, alg_b in (('GF(2^12)=GF(8)^4', TowerField(g8, 4), a8),
                           ('GF(2^12)=GF(16)^3', TowerField(g16, 3), a16),
                           ('GF(2^12)=GF(64)^2', TowerField(g64, 2), a64),
                           ('GF(2^24)=GF(16)^6', TowerField(g16, 6), a16)):
        alg = lift_alg(E, alg_b)
        out[name] = (E.bits, len(alg), check_alg(E, alg, trials=200))
    return out


# Best published bounds (Ballet et al., arXiv:1906.07456, Table 2, symmetric rank over GF(2))   [P]
MU2_BEST_KNOWN = {2: 3, 3: 6, 4: 9, 5: 13, 6: 15, 7: 22, 8: 24, 9: 30, 10: 33, 11: 39, 12: 42, 13: 48,
                  14: 51, 15: 54, 16: 60, 17: 67, 18: 69}
MU2_EXACT = {2: 3, 3: 6, 4: 9, 6: 15}   # proved values (same source, Table 1 and Remark 9.3)       [P]


def griesmer_lower_bound(n: int) -> int:
    """mu_2(n) >= length of a binary [N, n, n] code >= Griesmer bound sum ceil(n / 2^i).  [C]"""
    return sum(-(-n // (1 << i)) for i in range(n))


# ------------------------------------------------------------------------------- Euclid point models

def euclid_schedule(t: int = 35):
    """Generic Lambda-only Sugiyama schedule: per step i, output points of the remainder (top part that
    future quotients read) and of the cofactor u_i.  Every quotient has degree 1, so a step is one shear
    r_i = r_{i-2} - q_i r_{i-1} (and the same for u), applied by evaluation: 1 pointwise product per
    output coefficient."""
    rows = []
    for i in range(1, t + 1):
        rows.append(dict(step=i, rem=2 * (t - i) + 1, cof=i + 1))
    return rows


def euclid_point_model(t: int = 35, per_point: int = 42, pair: int = 70, quotient_T: int = 336):
    """Forward Toffolis of the Lambda-only solve at ``per_point`` per output point.

    ``pair``: Toffolis of the shared-scalar product c*(a, b) (D16 formula: 70 < 84).  If remainder and
    cofactor are evaluated at a common point set, q_i(p) multiplies r_{i-1}(p) and u_{i-1}(p): one pair
    per common point.  ``quotient_T``: per step, Itoh-Tsujii inverse (5 products) + 3 products for q.
    """
    rows = euclid_schedule(t)
    points = sum(r['rem'] + r['cof'] for r in rows)
    pairs = sum(min(r['rem'], r['cof']) for r in rows)
    apply_T = per_point * points
    apply_T_paired = apply_T - pairs * (2 * per_point - pair)
    return dict(points=points, pairs=pairs, apply_T=apply_T, apply_T_paired=apply_T_paired,
                quotients_T=t * quotient_T, forward_T=apply_T + t * quotient_T,
                forward_T_paired=apply_T_paired + t * quotient_T)


def eo_euclid_points(t: int = 35):
    """Gu et al.'s Psi = B^2 + z A^2 from the extended Euclid on the half-degree pair (E, O) of Lambda.
    Degrees <= t//2 = 17; both cofactors A, B are needed; no pruning (run to the constant gcd)."""
    h = t // 2
    rows = [dict(rem=h + 1 - i, cofA=i, cofB=i) for i in range(1, h + 1)]
    points = sum(r['rem'] + r['cofA'] + r['cofB'] for r in rows)
    triples = sum(min(r['rem'], r['cofA'], r['cofB']) for r in rows)
    return dict(steps=h, points=points, triples=triples)


def blocked_euclid_model(b: int, t: int = 35, per_point: int = 42, quotient_T: int = 336):
    """b Euclid steps per block; the block's 2x2 matrix M is applied out of place in evaluation form
    (4 products per point) and the old values are erased for free (they are quadratic in M and the new
    values: HMR + CZ fix-ups).  Inner work (finding M from the top 2b coefficients, both cofactor
    families) is b^2 + 3b points per block.  Width: M's four entries hold ~4b words while the block frees
    only ~2b, so the block needs ~2b extra 12-bit words.  [C, with modelling assumptions in the doc]"""
    K = t / b
    apply_rem = 4 * sum(2 * (t - k * b) + 1 for k in range(1, math.ceil(K) + 1) if t - k * b >= 0)
    apply_cof = 4 * sum(k * b for k in range(1, math.ceil(K) + 1))
    inner = math.ceil(K) * (b * b + 3 * b)
    points = apply_rem + apply_cof + inner
    T_fwd = per_point * points + t * quotient_T
    extra_q = 0 if b == 1 else 12 * 2 * b
    return dict(b=b, points=points, forward_T=T_fwd, extra_qubits=extra_q)


def hgcd_points(n: int, c_combine: float = 7.0, base: int = 2) -> float:
    """Half-GCD style recurrence C(n) = 2 C(n/2) + c * n points (evaluation products), C(base) = base^2."""
    if n <= base:
        return float(n * n)
    return 2 * hgcd_points(n / 2, c_combine, base) + c_combine * n


# -------------------------------------------------------------------------------------- idea table

def ideas():
    """Rows (name, Q, T, note) and their cost ratio. T in executed Toffolis per shot."""
    F, L, Rv = PUBLIC_PHASES['forward'], PUBLIC_PHASES['loop'], PUBLIC_PHASES['reverse']
    prod_T = 265_000          # Toffolis in GF product blocks (all but the 41k loop chains), static census [M]
    em = euclid_point_model()
    pair_save = 2 * (em['apply_T'] - em['apply_T_paired'])          # forward + reverse
    eo = eo_euclid_points()
    triple_save = 2 * eo['triples'] * (3 * 42 - (70 + 42 - 14))     # assume a 112-14=98 T triple [G]
    rows = []

    def add(name, Q, T, kind, note):
        rows.append(dict(idea=name, Q=Q, T=round(T), cost=cost(Q, T), ratio=ratio(Q, T), kind=kind,
                         note=note))
    add('public J5 dqi (reference)', 900, T0, 'M', 'measured')
    add('A1 share q(p) between remainder and cofactor (if a 70-T pair formula existed)', 900, T0 - pair_save,
        'G', f'{em["pairs"]} pairs/direction x 14 T, both directions; no c*(a,b) formula below 84 is known')
    add('A2 rank search: GF(2^12) product 42 -> 40', 900, T0 - prod_T * 2 / 42, 'G', 'all product blocks scale')
    add('A2 rank search: 42 -> 39', 900, T0 - prod_T * 3 / 42, 'G', '')
    add('A2 rank search: 42 -> 36', 900, T0 - prod_T * 6 / 42, 'G', 'needs a 6-term drop no one has found')
    add('A3 E/O Euclid triple sharing', 900, T0 - triple_save, 'G', f'{eo["triples"]} triples/direction')
    add('W1 width 900 -> 890 at equal T', 890, T0, 'C', 'Syed D70 lineage runs at 890 [M]')
    add('W2 width 900 -> 880 at equal T', 880, T0, 'C', 'needs 20 of 60 ancillas removed')
    add('W3 width 880, T +2%', 880, T0 * 1.02, 'G', 'typical price of a narrower inverse/zero test')
    add('R1 reverse parity (reverse = forward)', 900, F + L + F, 'C',
        'likely illusory: forward is cheap because it defers phase debt to the reverse [M]')
    tA = T0 - pair_save - prod_T * 3 / 42
    add('C1 = A1 + A2(39)', 900, tA, 'G', '')
    add('C2 = A1 + A2(39) + W2(880)', 880, tA, 'G', 'closest combination')
    add('C3 = A1 + A2(36) + W2(880)', 880, T0 - pair_save - prod_T * 6 / 42, 'G', 'optimistic')
    for b in (5, 8, 12, 15):
        bm = blocked_euclid_model(b)
        T = T0 - 2 * (euclid_point_model()['forward_T'] - bm['forward_T'])
        add(f'B{b} blocked Euclid, b={b} steps per 2x2 block', 900 + bm['extra_qubits'], T, 'C',
            'width kills it')
    add('Gu et al. BM decoder (arXiv:2610.22367)', 1837, 440_000, 'P', 'Q from the paper')
    add('Khattar et al. reference (arXiv:2510.10967)', 1885, 5_717_729, 'P', '')
    add('Syed D70 lane B v2 (public)', 890, 356_677, 'M', 'README receipt')
    add('O1 out-of-place solve, free reverse', 840 + 840 + 60, F + L, 'G',
        'every intermediate kept live; the reverse is measurement-only')
    return rows


def print_table():
    for r in ideas():
        print(f"{r['idea']:62s} Q={r['Q']:5d} T={r['T']:9d} cost={r['cost']:.4e} ratio={r['ratio']:.3f} [{r['kind']}]")


if __name__ == '__main__':
    print_table()
    for k, v in tower_rank_table().items():
        print(k, v)
    print(euclid_point_model())
    print(eo_euclid_points())
    for b in (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 18):
        print(blocked_euclid_model(b))
    print('hgcd(70)', hgcd_points(70), 'griesmer(12)', griesmer_lower_bound(12))
