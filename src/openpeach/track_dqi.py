"""OpenPeach Track A (dqi): analytic Toffoli/qubit model for a new key-equation solve, plus the kill gate.

This module does NOT emit a circuit. The Track A kill gate (docs/track_dqi.md) failed: no design we can
substantiate reaches <= 0.90x of the public dqi cost (3.0504e11), so no full-size circuit is built and the
notebook should keep its current dqi winner.

What it contains (pure Python, no kickmix needed):

* ``GF``                   GF(2^b) arithmetic with log/antilog tables (any b; toy sizes for the tests).
* ``syndromes``            S_k = sum_j e_j alpha^(k*j), k = 1..n, the verifier's layout (S_i = sum e_j alpha^((i+1)j)).
* ``euclid_trace``         Sugiyama/Euclid key-equation solve that records every GF operation in SSA form
                           (divisions and multiply-accumulates into remainder or auxiliary coefficients).
* ``prune``                backward liveness: keeps only the operations that feed the requested outputs
                           (Lambda only, or Lambda and Omega) and the leading-coefficient divisions that drive
                           the schedule. ``replay`` re-executes only the kept ops and must give the same Lambda,
                           which proves the pruning sound (tests/test_track_dqi.py).
* ``forney``               error values e_j = Omega(X_j^-1) / Lambda'(X_j^-1) (toy decode check).
* ``op_counts``            operation counts of the synchronised worst case (nu = t errors, generic schedule).
* ``cost_model`` / ``kill_gate``  Toffoli and qubit model per phase and the 0.90x verdict.

Entry point for the notebook (analysis only):  ``cmd_track_dqi_model({})`` -> dict with the model table and
``{'proceed': False, ...}``. A False verdict means: keep the current dqi winner.

Credits: the measured public numbers come from Tony Li's Apache-2.0 dqi generator (32.85306 package), which
builds on Youich Wada's two-window and coset work; the decoder structure follows Khattar et al.
(arXiv:2510.10967) as implemented in the competition's reference circuit. No public circuit or table is used.
Licence: Apache-2.0.
"""
from __future__ import annotations

import json
import random

# ----------------------------------------------------------------------------------------------- field

_PRIM = {3: 0b1011, 4: 0b10011, 5: 0b100101, 6: 0b1000011, 7: 0b10001001, 8: 0x11D, 12: 0x1053}


class GF:
    """GF(2^b) with a primitive modulus (any primitive element gives the same op counts)."""

    def __init__(self, b: int, poly: int | None = None):
        self.b, self.q = b, 1 << b
        self.order = self.q - 1
        poly = poly or _PRIM.get(b) or self._find_primitive(b)
        exp, x = [0] * (2 * self.order), 1
        for i in range(self.order):
            exp[i] = x
            x <<= 1
            if x & self.q:
                x ^= poly
        if len(set(exp[:self.order])) != self.order:
            raise ValueError(f'modulus {poly:#x} is not primitive for b={b}')
        for i in range(self.order, 2 * self.order):
            exp[i] = exp[i - self.order]
        self.exp = exp
        self.log = [0] * self.q
        for i in range(self.order):
            self.log[exp[i]] = i

    @staticmethod
    def _find_primitive(b):
        for poly in range((1 << b) | 1, 1 << (b + 1), 2):
            try:
                GF(b, poly)
                return poly
            except ValueError:
                pass
        raise ValueError(b)

    def mul(self, x, y):
        return 0 if x == 0 or y == 0 else self.exp[self.log[x] + self.log[y]]

    def inv(self, x):
        if x == 0:
            raise ZeroDivisionError
        return self.exp[(self.order - self.log[x]) % self.order]

    def div(self, x, y):
        return self.mul(x, self.inv(y))

    def pow_alpha(self, k):
        return self.exp[k % self.order]

    def peval(self, p, x):
        """Evaluate polynomial p (list, low degree first) at x."""
        acc = 0
        for c in reversed(p):
            acc = self.mul(acc, x) ^ c
        return acc


def syndromes(gf: GF, errors: dict, n: int):
    """S_1..S_n with S_k = sum_j e_j alpha^(k j) (the verifier's S_i, i = 0..n-1, is our S_{i+1})."""
    out = []
    for k in range(1, n + 1):
        s = 0
        for j, e in errors.items():
            s ^= gf.mul(e, gf.pow_alpha(k * j))
        out.append(s)
    return out


def random_errors(gf: GF, m: int, nu: int, rng: random.Random):
    return {j: rng.randrange(1, gf.q) for j in rng.sample(range(m), nu)}


# ------------------------------------------------------------------------------- traced key equation

class Trace:
    """SSA record of a Euclid run. vals[v] is the value of variable v; ops are executed in order."""

    def __init__(self):
        self.vals: list[int] = []
        self.ops: list[tuple] = []  # ('div', out, num, den) | ('mac', out, old|None, q, src, kind)

    def new(self, value):
        self.vals.append(value)
        return len(self.vals) - 1


def _deg(p):
    for i in range(len(p) - 1, -1, -1):
        if p[i] is not None:
            return i
    return -1


def euclid_trace(gf: GF, S: list, t: int):
    """Sugiyama's Euclid on (x^2t, S(x)), one leading-term elimination at a time.

    Variables are SSA ids into ``tr.vals`` (None = known zero). Returns (trace, info) where info holds the
    final Lambda/Omega variable lists (normalised by the caller), the elimination count and the inputs.
    A coefficient that becomes exactly zero is dropped (None) so the schedule follows the true degrees, as
    a synchronised circuit's degree registers would.
    """
    tr = Trace()
    two_t = 2 * t
    inputs = [tr.new(s) for s in S]
    one = tr.new(1)
    xpow = tr.new(1)
    a = [None] * two_t + [xpow]          # x^2t
    b = [v if tr.vals[v] else None for v in inputs]   # S(x) = sum S_{k+1} x^k
    ua, ub = [None], [one]
    elims = rounds = 0
    while _deg(b) >= t:
        rounds += 1
        while _deg(a) >= _deg(b) >= 0:
            da, db = _deg(a), _deg(b)
            s = da - db
            q = tr.new(gf.div(tr.vals[a[da]], tr.vals[b[db]]))
            tr.ops.append(('div', q, a[da], b[db]))
            a[da] = None                  # eliminated exactly (no multiply needed)
            for k in range(db):           # remainder update a_{k+s} += q b_k
                if b[k] is None:
                    continue
                old = a[k + s]
                val = (tr.vals[old] if old is not None else 0) ^ gf.mul(tr.vals[q], tr.vals[b[k]])
                v = tr.new(val)
                tr.ops.append(('mac', v, old, q, b[k], 'rem'))
                a[k + s] = v if val else None
            need = len(ub) + s
            if len(ua) < need:
                ua += [None] * (need - len(ua))
            for k in range(len(ub)):      # auxiliary update ua_{k+s} += q ub_k
                if ub[k] is None:
                    continue
                old = ua[k + s]
                val = (tr.vals[old] if old is not None else 0) ^ gf.mul(tr.vals[q], tr.vals[ub[k]])
                v = tr.new(val)
                tr.ops.append(('mac', v, old, q, ub[k], 'aux'))
                ua[k + s] = v
            elims += 1
        a, b, ua, ub = b, a, ub, ua
    return tr, dict(lam=ub, omega=b, eliminations=elims, rounds=rounds, inputs=inputs + [one, xpow])


def normalised(gf: GF, tr: Trace, lam_vars, omega_vars):
    lam = [tr.vals[v] if v is not None else 0 for v in lam_vars]
    om = [tr.vals[v] if v is not None else 0 for v in omega_vars]
    c = lam[0]
    if c == 0:
        raise ValueError('Lambda(0) == 0')
    ci = gf.inv(c)
    lam = [gf.mul(x, ci) for x in lam]
    om = [gf.mul(x, ci) for x in om]
    while lam and lam[-1] == 0:
        lam.pop()
    while om and om[-1] == 0:
        om.pop()
    return lam, om


def forney(gf: GF, lam, om, m: int):
    """Chien search + Forney: {j: e_j} for positions 0..m-1 with Lambda(alpha^-j) == 0."""
    dlam = [lam[i] if i % 2 == 1 else 0 for i in range(1, len(lam))]   # formal derivative in char 2
    out = {}
    for j in range(m):
        x = gf.pow_alpha(-j)
        if gf.peval(lam, x) == 0:
            out[j] = gf.div(gf.peval(om, x), gf.peval(dlam, x))
    return out


def prune(tr: Trace, outputs, keep_divs=True):
    """Indices of ops needed for ``outputs`` (variables). Divisions are roots when ``keep_divs`` (they
    drive the degree schedule a synchronised circuit must follow, including degenerate cases)."""
    need = set(v for v in outputs if v is not None)
    keep = []
    for idx in range(len(tr.ops) - 1, -1, -1):
        op = tr.ops[idx]
        if op[0] == 'div':
            if keep_divs or op[1] in need:
                keep.append(idx)
                need.update((op[2], op[3]))
        elif op[1] in need:
            keep.append(idx)
            need.update(x for x in (op[2], op[3], op[4]) if x is not None)
    keep.reverse()
    return keep


def replay(gf: GF, tr: Trace, keep, inputs_vals):
    """Re-execute only the kept ops from the inputs; returns the value array (None where not computed)."""
    vals = [None] * len(tr.vals)
    for v, x in inputs_vals.items():
        vals[v] = x
    for idx in keep:
        op = tr.ops[idx]
        if op[0] == 'div':
            vals[op[1]] = 0 if vals[op[2]] == 0 else gf.div(vals[op[2]], vals[op[3]])
        else:
            _, out, old, q, src, _ = op
            vals[out] = (vals[old] if old is not None else 0) ^ gf.mul(vals[q], vals[src])
    return vals


def op_counts(gf: GF, t: int, m: int | None = None, seed: int = 1, with_omega: bool = False):
    """Ops of one generic worst-case (nu = t) solve: full, and pruned to Lambda (or Lambda+Omega)."""
    rng = random.Random(seed)
    m = m or gf.order
    while True:
        err = random_errors(gf, m, t, rng)
        S = syndromes(gf, err, 2 * t)
        tr, info = euclid_trace(gf, S, t)
        if info['eliminations'] == 2 * t:      # generic schedule: every quotient has degree 1
            break
    keep = prune(tr, info['lam'] + (info['omega'] if with_omega else []))
    kinds = {'div': 0, 'rem': 0, 'aux': 0}
    for op in tr.ops:
        kinds['div' if op[0] == 'div' else op[5]] += 1
    pk = {'div': 0, 'rem': 0, 'aux': 0}
    for idx in keep:
        op = tr.ops[idx]
        pk['div' if op[0] == 'div' else op[5]] += 1
    return dict(t=t, eliminations=info['eliminations'], rounds=info['rounds'], full=kinds, pruned=pk)


def bm_counts(t: int):
    """Berlekamp-Massey multiply count (out of place: keeps all 2t syndromes, Lambda and B)."""
    L = [min((r + 1) // 2, t) for r in range(1, 2 * t + 1)]
    return dict(discrepancy=sum(L), update=sum(L), divisions=2 * t,
                extra_registers=2 * (t + 1))   # Lambda and B on top of the 2t syndromes


def forney_by_remainder_counts(t: int):
    """P = Omega * Psi mod Lambda with Psi = (Lambda')^-1 mod Lambda (generic degrees, schoolbook)."""
    # Extended Euclid on (Lambda, Lambda') down to a constant, tracking only the cofactor of Lambda':
    # ~t eliminations x (remainder ~t + cofactor ~t/2) multiplies, plus t divisions.
    psi = sum((t - i) + i // 2 for i in range(t)) * 2
    product = t * t                      # Omega (deg < t) * Psi (deg < t)
    reduce_ = (t - 1) * t                # reduction of a deg 2t-2 poly mod monic deg-t Lambda
    omega = t * (t + 1) // 2             # Omega = S * Lambda mod x^t, if not kept by the solve
    return dict(psi=psi, product=product, reduce=reduce_, omega=omega, divisions=t,
                total=psi + product + reduce_ + omega)


# --------------------------------------------------------------------------------------- cost model

PUBLIC = dict(                     # Tony Li's build, executed Toffolis per shot (docs/stage_dqi.md, 64 shots)
    forward=90_687 + 3_250 + (76_947 - 44_275),   # key equation incl. end of the solve in the loop stage
    loop=44_275,                                   # 4,025 positions x 11
    reverse=23_826 + 14_300 + 106_756,
    Q=900, R=1.191, cost=3.0504e11)
PUBLIC['T'] = PUBLIC['forward'] + PUBLIC['loop'] + PUBLIC['reverse']
GATE = 0.90


def dqi_cost(T, Q, R=1.191):
    return R * Q * Q * T


def cost_model(t: int = 35, gf_bits: int = 12):
    """Toffolis per phase for the candidate designs; ratio vs the public cost 3.0504e11."""
    gf = GF(gf_bits)
    lam_only = op_counts(gf, t)
    lam_om = op_counts(gf, t, with_omega=True)
    frb = forney_by_remainder_counts(t)
    bm = bm_counts(t)
    E = lam_only['eliminations']
    loop = PUBLIC['loop']                       # 11 Toffolis x 4,025 positions: our model keeps the floor
    rows = []

    def add(name, forward, reverse, Q, note):
        T = forward + loop + reverse
        cost = dqi_cost(T, Q)
        rows.append(dict(design=name, forward=round(forward), loop=loop, reverse=round(reverse), T=round(T),
                         Q=Q, cost=cost, ratio=cost / PUBLIC['cost'], note=note))

    # (0) the public build, measured
    rows.append(dict(design='P0 public (Tony Li, measured)', forward=PUBLIC['forward'], loop=loop,
                     reverse=PUBLIC['reverse'], T=PUBLIC['T'], Q=900, cost=PUBLIC['cost'], ratio=1.0,
                     note='reverse 14% above forward'))
    # (1) public forward with a reverse pass that costs exactly the forward (upper bound of lever 'b')
    add('P1 public forward + reverse parity', PUBLIC['forward'], PUBLIC['forward'], 900,
        'best case of the reverse redesign; needs the public loop structure')
    # (2) P1 plus a width cut to 880 (stage_dqi.md found 900 at every stage; this is hypothetical)
    add('P2 = P1 at Q=880 (hypothetical width)', PUBLIC['forward'], PUBLIC['forward'], 880,
        'stage_dqi: peak 900 in every stage, renaming frees 0')

    def euclid_forward(c_mul, kara, c_ctrl, with_values, counts):
        pk = counts['pruned']
        mults = (pk['rem'] + pk['aux']) * kara
        div_eq = 11 * pk['div']               # Itoh-Tsujii inverse (5 mults) computed + uncomputed, + 1 mult
        f = c_mul * (mults + div_eq) + c_ctrl * E
        if with_values:
            f += c_mul * (frb['psi'] + frb['product'] + frb['reduce'] + 11 * frb['divisions'])
        return f

    for c_mul, label in ((33, 'arithmetic at public rate, 33 T/mult'), (45, 'composite GF((2^6)^2), 45 T/mult')):
        for kara, klabel in ((1.0, ''), (0.75, ' + Karatsuba on deg-1 quotients')):
            f = euclid_forward(c_mul, kara, 21, True, lam_om)
            add(f'E{c_mul}{"k" if kara < 1 else ""} own in-place Euclid (Lambda+Omega) + Forney-by-remainder',
                f, f, 900, label + klabel + '; reverse = forward (assumed)')
    # Lambda-only solve with error values "free" (i.e. granting us the public's unknown error-value trick)
    f = euclid_forward(33, 0.75, 21, False, lam_only)
    add('L33k own Euclid, Lambda only, error values free (lower bound)', f, f, 900,
        '33 T/mult, Karatsuba, values at 0 cost; reverse = forward')
    # BM (out of place): fewer multiplies but +2(t+1) registers and the 2t syndromes must stay live
    bm_mults = bm['discrepancy'] + bm['update'] + 11 * bm['divisions']
    f = 33 * bm_mults + 21 * 2 * t
    add('B33 Berlekamp-Massey (out of place), values free', f, f, 840 + 12 * bm['extra_registers'] + 30,
        'Q = 840 + 12*2(t+1) + 30 work')
    return dict(rows=rows, counts=dict(lambda_only=lam_only, lambda_omega=lam_om, forney=frb, bm=bm),
                gate=GATE, public=PUBLIC)


def kill_gate(model=None):
    model = model or cost_model()
    # Only complete designs count: E rows (in-place Euclid + Forney by remainder) and B (Berlekamp-Massey).
    # P rows are the public circuit (not ours); the L row grants free error values, so it is a lower bound.
    own = [r for r in model['rows'] if r['design'][0] in 'EB']
    best = min(own, key=lambda r: r['ratio'])
    lower = [r for r in model['rows'] if r['design'][0] == 'L'][0]
    # forward budget at Q=900 with reverse parity: 2F + loop <= GATE * T_public(cost-equivalent)
    f_budget = (GATE * PUBLIC['cost'] / dqi_cost(1, 900) - PUBLIC['loop']) / 2
    return dict(proceed=best['ratio'] <= GATE, best_design=best['design'], best_ratio=best['ratio'],
                threshold_cost=GATE * PUBLIC['cost'], best_cost=best['cost'],
                forward_budget_T=round(f_budget),
                lambda_only_lower_bound_forward=lower['forward'],
                error_value_budget_T=round(f_budget - lower['forward']))


def table(model):
    head = f"{'design':66s} {'forward':>8s} {'loop':>7s} {'reverse':>8s} {'T':>8s} {'Q':>5s} {'cost':>10s} {'ratio':>6s}"
    lines = [head]
    for r in model['rows']:
        lines.append(f"{r['design']:66s} {r['forward']:8d} {r['loop']:7d} {r['reverse']:8d} {r['T']:8d} "
                     f"{r['Q']:5d} {r['cost']:10.4g} {r['ratio']:6.3f}")
    return '\n'.join(lines)


def cmd_track_dqi_model(a=None):
    model = cost_model(**(a or {}))
    verdict = kill_gate(model)
    return dict(verdict, rows=model['rows'], counts=model['counts'])


if __name__ == '__main__':
    mdl = cost_model()
    print(table(mdl))
    print(json.dumps(mdl['counts'], indent=1))
    print(kill_gate(mdl))
