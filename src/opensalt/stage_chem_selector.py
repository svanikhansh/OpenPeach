# Licensed under the Apache License, Version 2.0.
# Original circuit builder: Syed Asad Ali. Loader lineage: Vladislav Lavrentev V22, Moran Zavdi V20, Atakan Aldemir
# V29 / V5. Grouped-parity and four-selector ANGLE compiler, fitted GF(2) tables and pins: Kirill Tymchishin
# (kirilltym), "Quantum Circuits | Exact Gauge + 5-Word QROM" (public Kaggle notebook, Dec 26 2026), code cells 6-18
# ported here unchanged in behaviour so the notebook can rebuild his 15 loaders from their KMX text.
"""Four-selector rebuild of the 15 chemistry ANGLE loaders (Atakan Aldemir V5 set -> Kirill Tymchishin V27 set).

Pass 1 (all 15 loaders, ``optimize_angle``): grouped parities. Wires are labelled by the requested parities that
use them; equal labels merge in one CNOT, and the transposed operation groups the output writes. 156,284 fewer
instructions, same CCX count.

Pass 2 (batches 2, 3, 4, 6, 8, 9, 12, ``reduce_stored``): in these batches XOR-ing the two most significant bits of
each incoming word exposes the address products a0a1, a0a2, a1a2, a0a3, a1a3 (identical in both directions), so the
main selector's 44 non-trivial rows split into four groups of eleven, each served by one indicator. That frees one
work wire and removes one CCX and its measurement repair per batch: 3,217 -> 3,210 CCX per traversal, 12,856 ->
12,842 Toffolis for the forward + reverse pass. lambda_eff is unchanged, so the chemistry cost falls by 14/12,856
(243,995,920.30 -> 243,730,212.23 with the V5 factor file).

Every step is pinned: input KMB, the SDK's KMX text export, the compiled KMX and the repacked KMB. Each compiled
graph is read back symbolically (CCX controls, outputs, one measurement per erased product with its phase guard).
``cmd_chem_selector`` refuses a loader set other than the pinned V5 one.
"""
"""Exact grouped-parity compiler for the 15 five-word ANGLE loaders.

The optimizer reads KMX text only. Keys are registers or opaque product symbols.
A separate symbolic check does not use the basis matrices or pivot choices.
"""

import re
from collections import Counter
from dataclasses import dataclass, field


def syntax(src):
    for n, line in enumerate(src.splitlines()):
        gate, *args = line.split()
        if gate in ("REGISTER", "APPEND_TO_REGISTER"):
            yield n, gate, line, None
            continue
        controls = gate in ("CZ", "Z")
        bit = None
        if controls:
            assert args[-2] == "if"
            bit = args.pop()
            args.pop()
        if gate == "HMR":
            bit = args.pop()
        assert bit is None or re.fullmatch("b[0-9]+", bit)
        q = tuple(int(s[1:]) for s in args)
        assert all(re.fullmatch("q[0-9]+", s) for s in args)
        assert len(q) == len(set(q)) == dict(X=1, CX=2, CCX=3, SWAP=2, HMR=1, Z=1, CZ=2)[gate]
        assert all(0 <= i < 128 for i in q)
        yield n, gate, q, bit


def label(q):
    return "a%d" % q if q < 11 else ("w%d" % (q - 11) if q < 46 else "r%d" % q)


def product(i):
    return "p%d" % i


CONST = frozenset({"one"})


@dataclass
class Trace:
    header: list = field(default_factory=list)
    ccx: list = field(default_factory=list)
    measurements: list = field(default_factory=list)
    phases: list = field(default_factory=list)
    outputs: list = field(default_factory=list)


def formal_dependencies(src, free_scratch=False):
    """One fresh symbol per CCX in program order and one record per HMR.
    Identical factor pairs inductively define identical nonlinear products.
    Measurements end the lifetime of a quantum wire and start a fresh guard.
    """
    forms = [frozenset({label(q)}) if q < 46 or free_scratch else frozenset() for q in range(128)]
    tr = Trace()
    classical = {}
    for n, g, q, bit in syntax(src):
        if g in ("REGISTER", "APPEND_TO_REGISTER"):
            tr.header.append(q)
        elif g == "CCX":
            a, b, t = q
            new = product(len(tr.ccx))
            tr.ccx.append((forms[a], forms[b]))
            forms[t] = forms[t] ^ {new}
        elif g == "CX":
            a, t = q
            forms[t] = forms[t] ^ forms[a]
        elif g == "X":
            forms[q[0]] = forms[q[0]] ^ CONST
        elif g == "SWAP":
            a, t = q
            forms[a], forms[t] = forms[t], forms[a]
        elif g == "HMR":
            classical[bit] = len(tr.measurements)
            tr.measurements.append(forms[q[0]])
            tr.phases.append([])
            forms[q[0]] = frozenset()
        else:
            assert g in ("Z", "CZ")
            tr.phases[classical[bit]].append(tuple(forms[i] for i in q))
    tr.outputs = forms
    return tr


# A parity set is stored in a bit mask. Mask addition is symmetric difference.
# Word parity q(17+7j) XOR q(16+7j) can be read without touching the 30
# output coordinates once the five CXs in the prologue have been applied.
REGULAR = (2, 3, 4, 6, 8, 9, 10, 12, 13, 14)
TAG = tuple(range(17, 46, 7))
OUT = tuple(i for i in range(11, 46) if i not in TAG)
DATA = tuple(range(11)) + TAG + tuple(range(46, 128))


def positions(mask):
    while mask:
        b = mask & -mask
        yield b.bit_length() - 1
        mask ^= b


def singleton(mask):
    assert mask and not mask & (mask - 1)
    return mask.bit_length() - 1


def linear_combination(rows, m):
    value = 0
    for i in positions(m):
        value ^= rows[i]
    return value


def independent(rows):
    pivot = {}
    for v in rows:
        while v:
            q = v.bit_length() - 1
            if q not in pivot:
                pivot[q] = v
                break
            v ^= pivot[q]
        else:
            return False
    return True


def controls_for(row):
    """Recognize the five held word parities and project onto DATA coordinates."""
    active = set(row)
    out = 0
    for i in range(11):
        if label(i) in active:
            active.remove(label(i))
            out |= 1 << i
    for j, q in enumerate(TAG):
        pair = {label(q), label(q - 1)}
        if pair <= active:
            active -= pair
            out |= 1 << (11 + j)
    bias = bool(active & CONST)
    active -= CONST
    for x in active:
        assert x.startswith("p") and 0 <= int(x[1:]) < 82
        out |= 1 << (16 + int(x[1:]))
    return out, bias


def synthesis(matrix, width=4):
    """Reduce the matrix and its transpose in panels. Every edit is a row XOR."""

    def half(rows):
        recorded = []

        def add(c, t):
            assert c != t
            recorded.append((c, t))
            rows[t] ^= rows[c]

        for i in range(0, len(rows), width):
            stop = min(i + width, len(rows))
            panel = ((1 << (stop - i)) - 1) << i
            seen = {}
            # Reuse a row with the same pattern for all following rows.
            for j in range(i, len(rows)):
                r = rows[j] & panel
                if not r:
                    continue
                if r in seen:
                    add(seen[r], j)
                else:
                    seen[r] = j
            for j in range(i, stop):
                if not (rows[j] >> j) & 1:
                    k = next(t for t in range(j + 1, len(rows)) if rows[t] >> j & 1)
                    add(k, j)
                for k in range(j + 1, len(rows)):
                    if (rows[k] >> j) & 1:
                        add(j, k)
        return recorded

    n = len(matrix)
    a = list(matrix)
    left = half(a)
    b = [sum((1 << i) for i, row in enumerate(a) if (row >> j) & 1) for j in range(n)]
    right = half(b)
    assert b == [1 << i for i in range(n)]
    return [(t, c) for c, t in right] + left[::-1]


def exposed(rows):
    """Return elementary column additions exposing these independent requests.

    Classify every source by which requested parities use it. Collapse duplicates,
    retain a pivot per distinct pattern, then reduce the small residual system.
    """
    assert independent(rows)
    columns = {}
    for j, r in enumerate(rows):
        for q in positions(r):
            columns[q] = columns.get(q, 0) | (1 << j)
    seen = {}
    ops = []
    for q, s in columns.items():
        if s in seen:
            ops.append((q, seen[s]))
        else:
            seen[s] = q
    # Keep all existing singletons. Try to obtain each missing one from a pair.
    for j in range(len(rows)):
        bit = 1 << j
        if bit in seen:
            continue
        v = next((p for p in seen if p & (p - 1) and p ^ bit in seen), None)
        if v is not None:
            q = seen.pop(v)
            ops.append((q, seen[v ^ bit]))
            seen[bit] = q
    if all(1 << j in seen for j in range(len(rows))):
        # Kill a compound pattern in two column operations if two others XOR to it.
        for v in sorted(list(seen), key=int.bit_count, reverse=True):
            if not v & (v - 1):
                continue
            q = seen.pop(v)
            x = next((z for z in seen if v ^ z in seen), None)
            if x is None:
                for j in positions(v):
                    ops.append((q, seen[1 << j]))
            else:
                ops.extend([(q, seen[x]), (q, seen[v ^ x])])
    else:
        # Sparse requests may not contain singleton-generating pairs.
        tab = {q: p for p, q in seen.items()}
        prior = set()
        for j in range(len(rows)):
            q = min(
                (w for w in tab if w not in prior and tab[w] >> j & 1),
                key=lambda w: tab[w].bit_count(),
            )
            prior.add(q)
            for k in tab:
                if q != k and tab[k] >> j & 1:
                    ops.append((k, q))
                    tab[k] ^= tab[q]
    return ops


def constrained(rows, mutable):
    inner = [r & mutable for r in rows]
    if not independent(inner):
        return exposed(rows)
    outer = {}
    table = {}
    for i, row in enumerate(rows):
        for q in positions(row):
            part = table if mutable >> q & 1 else outer
            part[q] = part.get(q, 0) | (1 << i)
    support = {v: q for q, v in table.items()}
    actions = []
    tail = []
    for q, v in outer.items():
        if v in support:
            actions.append((q, support[v]))
            continue
        t = next((x for x in support if x ^ v in support), None)
        if t is not None:
            actions.extend([(q, support[t]), (q, support[t ^ v])])
        else:
            tail.append((q, v))
    for c, t in exposed(inner):
        actions.append((c, t))
        table[c] ^= table[t]
    if tail:
        final = {v: q for q, v in table.items() if v}
        for q, v in tail:
            for i in positions(v):
                actions.append((q, final[1 << i]))
    return actions


class Coordinates:
    """Rows give the physical-wire support of each requested logical variable."""

    def __init__(self, wires, emit, dual=False, limit=None):
        self.limit = limit
        self.wires = wires
        self.emit = emit
        self.dual = dual
        self.rows = [1 << i for i in range(len(wires))]
        self.undo = None

    def remember(self):
        self.undo = [1 << i for i in range(len(self.wires))]

    def change(self, q, p):
        # A column addition on the pending forms is a physical CNOT. For
        # output displacements the same update uses the transposed gate.
        assert q != p
        c, t = (p, q) if self.dual else (q, p)
        self.emit.append(("CX", self.wires[c], self.wires[t]))
        bit, mask = 1 << q, 1 << p
        for rows in (self.rows, self.undo):
            if rows is None:
                continue
            for i, v in enumerate(rows):
                if v & mask:
                    rows[i] = v ^ bit

    def expose(self, original):
        before = [linear_combination(self.rows, r) for r in original]
        distinct = list(dict.fromkeys(before))
        if self.limit is not None and self.undo is not None:
            # Keep part of the source basis read-only to reduce cleanup.
            mutable = ((1 << self.limit) - 1) << (len(self.wires) - self.limit)
            steps = constrained(distinct, mutable)
        else:
            steps = exposed(distinct)
        for c, t in steps:
            self.change(c, t)
        return [self.wires[singleton(linear_combination(self.rows, r))] for r in original]

    def restore(self):
        assert self.undo is not None
        m = self.undo
        ops = min((synthesis(m, d) for d in (3, 4, 5, 6)), key=len)
        for c, t in ops:
            self.change(c, t)
        assert self.undo == [1 << i for i in range(len(m))]
        self.undo = None


def plan(tr):
    """Split the opaque-product graph into stored products and read-only updates."""
    pending = []
    for i, (x, y) in enumerate(tr.ccx):
        a, b = controls_for(x), controls_for(y)
        assert (a[0] | b[0]) >> (16 + min(82, i)) == 0
        if i < 82:
            target = 1 << (16 + i)
        else:
            target = sum(1 << j for j, q in enumerate(OUT) if product(i) in tr.outputs[q])
            assert target
        pending.append((i, a, b, target))
    base = []
    for j, q in enumerate(OUT):
        mask = tr.outputs[q] ^ {label(q)}
        mask = {v for v in mask if not (v.startswith("p") and int(v[1:]) >= 82)}
        src, bias = controls_for(mask)
        base.append((j, src, bias))
    return pending[:82], pending[82:], base


def batches(seq, maxlen, kind):
    start = 0
    while start < len(seq):
        incoming = []
        outgoing = []
        stop = start
        for j in range(start, min(len(seq), start + maxlen)):
            entry = seq[j]
            if kind == "linear":
                ins = [entry[1]]
                outs = []
            else:
                i, a, b, target = entry
                ins = [a[0], b[0]]
                outs = [target] if kind == "terminal" else []
                if kind == "seed" and (a[0] | b[0]) >> (16 + start):
                    break
            incoming += ins
            outgoing += outs
            if not independent(dict.fromkeys(incoming)) or not independent(
                dict.fromkeys(outgoing)
            ):
                break
            stop = j + 1
        assert stop > start, (kind, seq[start])
        yield seq[start:stop]
        start = stop


def render(ops):
    out = []
    for op, *q in ops:
        args = " ".join("q" + str(w) for w in q)
        tail = " b0" if op == "HMR" else (" if b0" if op == "CZ" else "")
        out.append(f"{op} {args}{tail}")
    return out


def recompile(tr, w, limit):
    """Compute the 82 stored products, apply read-only updates, then erase in reverse."""
    first, rest, base = plan(tr)
    emitted = []
    tags = [("CX", q - 1, q) for q in TAG]
    emitted.extend(tags)
    src = Coordinates(DATA, emitted, limit=limit)
    dest = Coordinates(OUT, emitted, True)
    stats = {}

    def marker(name):
        stats[name] = len(emitted) - sum(stats.values())

    marker("parity")

    def nonlinear(batch, seed):
        piv = src.expose([ab[0] for i, a, b, t in batch for ab in (a, b)])
        out = (
            [46 + i for i, a, b, t in batch] if seed else dest.expose([t for i, a, b, t in batch])
        )
        for j, (i, a, b, t) in enumerate(batch):
            u, v = piv[2 * j : 2 * j + 2]
            flips = [("X", q) for q, p in ((u, a), (v, b)) if p[1]]
            emitted.extend(flips)
            emitted.append(("CCX", u, v, out[j]))
            emitted.extend(flips[::-1])

    for batch in batches(first, w, "seed"):
        nonlinear(batch, True)
    seed = emitted[len(tags) :]
    marker("build")
    src.remember()
    dest.remember()
    for batch in batches(base, 2 * w, "linear"):
        piv = src.expose([s for j, s, b in batch])
        for p, (j, s, bias) in zip(piv, batch):
            emitted.append(("CX", p, OUT[j]))
            if bias:
                emitted.append(("X", OUT[j]))
    marker("direct")
    for batch in batches(rest, w, "terminal"):
        nonlinear(batch, False)
    marker("terminal")
    src.restore()
    dest.restore()
    marker("restore")
    for gate in reversed(seed):
        if gate[0] == "CCX":
            _, a, b, q = gate
            emitted.extend([("HMR", q), ("CZ", a, b)])
        else:
            emitted.append(gate)
    emitted.extend(tags[::-1])
    marker("repair")
    text = "\n".join(tr.header + render(emitted)) + "\n"
    return text, stats


STREAMED = (0, 1, 5, 7, 11)


def unit(n):
    return [1 << i for i in range(n)]


def panels(gates, w):
    mask = (1 << 128) - 1
    start = 0
    while start < len(gates):
        controls = []
        targets = []
        for i in range(start, min(start + w, len(gates))):
            a, b, d = gates[i]
            new = [a & mask, b & mask]
            if any((x & d).bit_count() & 1 for x in controls):
                break
            if any((x & y).bit_count() & 1 for x in new for y in targets):
                break
            if not independent(dict.fromkeys(controls + new)):
                break
            if not independent(dict.fromkeys(targets + [d])):
                break
            controls.extend(new)
            targets.append(d)
        assert targets
        yield gates[start : start + len(targets)]
        start += len(targets)


def basis_restore(matrix):
    # The large sections have spare untouched axes. Exclude them from synthesis.
    active = 0
    for i, row in enumerate(matrix):
        other = row ^ (1 << i)
        if other:
            active |= row | (1 << i)
    wires = list(positions(active))
    if not wires:
        return []

    def submatrix(order):
        ids = {w: i for i, w in enumerate(order)}
        return [sum(1 << ids[q] for q in positions(matrix[w])) for w in order]

    def options(order):
        sub = submatrix(order)
        for w in (3, 4, 5, 6):
            yield [(order[a], order[b]) for a, b in synthesis(sub, w)]

    orders = (wires, wires[::-1])
    return min((g for order in orders for g in options(order)), key=len)


# The remaining five loaders interleave products, measurements and new
# products. An affine map A represents logical wires as functions of physical
# wires. B stores columns of the inverse linear part. Isolate a displacement
# before modifying a target. Expose its logical controls on individual wires.
class Bridge:
    def __init__(self, compact):
        self.compact = compact
        self.A = unit(128)
        self.B = unit(128)
        self.keep = 0
        self.mask = (1 << 128) - 1
        self.c = 1 << 128
        self.out = []

    def add(self, op, *w):
        self.out.append(op + " " + " ".join("q" + str(q) for q in w))

    def absorb(self, op, *args):
        t = args[-1]
        c = args[0]
        if op == "X":
            self.A[t] ^= self.c
        elif op == "CX":
            self.A[t] ^= self.A[c]
            self.B[c] ^= self.B[t]
        elif op == "SWAP":
            self.A[c], self.A[t] = self.A[t], self.A[c]
            self.B[c], self.B[t] = self.B[t], self.B[c]
        else:
            assert op == "CCX"
            self.product(*args)

    def gather(self, q, p):
        change = self.A[q] ^ (1 << p)
        assert not (change >> p) & 1
        if not change:
            return
        for c in positions(change):
            if c == 128:
                self.add("X", p)
            else:
                self.add("CX", c, p)
        bit = 1 << p
        for i, x in enumerate(self.A):
            if x & bit:
                self.A[i] ^= change
        for i, x in enumerate(self.B):
            if (x & change).bit_count() & 1:
                self.B[i] ^= bit

    def choose(self, options, q):
        assert options
        cand = options & ~self.keep or options
        if self.compact:
            # Choose the parity pivot that changes the total support size least.
            def delta(p):
                bit = 1 << p
                step = self.A[q] ^ bit
                return sum((v ^ step).bit_count() - v.bit_count() for v in self.A if v & bit)

            return min(positions(cand), key=delta)
        if cand >> q & 1:
            return q
        return (cand & -cand).bit_length() - 1

    def isolate(self, q):
        col = self.B[q]
        p = self.choose(col, q)
        bit = 1 << p
        add = col ^ bit
        if add:
            for t in positions(add):
                self.add("CX", p, t)
            for i, x in enumerate(self.A):
                if (x & add).bit_count() & 1:
                    self.A[i] ^= bit
            for i, x in enumerate(self.B):
                if x & bit:
                    self.B[i] ^= add
        assert self.B[q] == bit
        return p

    def expose(self, q, avoid=0):
        p = self.choose(self.A[q] & self.mask & ~avoid, q)
        self.gather(q, p)
        return p

    def product(self, a, b, t):
        p = self.isolate(t)
        u = self.expose(a)
        v = self.expose(b, 1 << u)
        assert self.B[t] == 1 << p and self.A[a] == 1 << u and self.A[b] == 1 << v
        self.add("CCX", u, v, p)

    def repair(self, ops):
        use = sorted({q for op, args, b in ops if op != "HMR" for q in args})
        self.keep = 0
        for q in use:
            x = self.A[q] & self.mask
            if not x & (x - 1):
                self.keep |= x
        for op, args, b in ops:
            if op == "HMR":
                q = args[0]
                p = self.isolate(q)
                self.gather(q, p)
                assert self.B[q] == 1 << p and self.A[q] == 1 << p
                self.out.append(f"HMR q{p} {b}")
                continue
            assert op in ("Z", "CZ")
            if not all(self.A[q] and self.A[q] & (self.A[q] - 1) == 0 for q in args):
                for q in args:
                    if self.A[q] & (self.A[q] - 1):
                        p = self.expose(q, self.keep)
                        self.keep |= 1 << p
            names = " ".join("q" + str(singleton(self.A[q])) for q in args)
            self.out.append(f"{op} {names} if {b}")

    def finish(self):
        for a, b in basis_restore([x & self.mask for x in self.A]):
            self.add("CX", a, b)
        for i, x in enumerate(self.A):
            if x & self.c:
                self.add("X", i)

    def panel(self, seq, width):
        gates = []
        for line in seq:
            if line[0] == "CCX":
                _, u, v, t = line
                gates.append((self.A[u], self.A[v], self.B[t]))
            else:
                self.absorb(*line)
        # The source frame now holds a pending suffix map. Work in input
        # coordinates and carry its new physical representation into the suffix.
        R = unit(128)
        C = unit(128)

        def change(c, t):
            self.add("CX", c, t)
            x, y = 1 << c, 1 << t
            for i, v in enumerate(R):
                if v & y:
                    R[i] = v ^ x
            for i, v in enumerate(C):
                if v & x:
                    C[i] = v ^ y

        def direct(v):
            return linear_combination(R, v & self.mask)

        def dual(v):
            return linear_combination(C, v)

        for group in panels(gates, width):
            for c, t in exposed(list(dict.fromkeys(dual(d) for a, b, d in group))):
                change(t, c)
            for c, t in exposed(
                list(dict.fromkeys(direct(v) for a, b, d in group for v in (a, b)))
            ):
                change(c, t)
            for a, b, d in group:
                u, v, q = singleton(direct(a)), singleton(direct(b)), singleton(dual(d))
                if a & self.c:
                    self.add("X", u)
                if b & self.c:
                    self.add("X", v)
                self.add("CCX", u, v, q)
                if b & self.c:
                    self.add("X", v)
                if a & self.c:
                    self.add("X", u)
        self.A = [direct(v) | (v & self.c) for v in self.A]
        self.B = [dual(v) for v in self.B]

    def star(self, ops):
        # On these spans every quadratic term of a measurement has a common endpoint.
        (_, w, b), *sub = ops
        q = w[0]
        center = min(set.intersection(*(set(t) for g, t, guard in sub if g == "CZ")))
        self.keep = 0
        if not self.A[center] & (self.A[center] - 1):
            self.keep = self.A[center]
        p = self.isolate(q)
        self.gather(q, p)
        self.out.append(f"HMR q{p} {b}")
        v = self.expose(center)
        self.keep = 1 << v
        linear = parity = 0
        for op, qubits, guard in sub:
            assert b == guard
            if op == "CZ":
                u = next(t for t in qubits if t != center)
                parity ^= self.A[u]
            else:
                assert op == "Z"
                linear ^= self.A[qubits[0]]
        # Collapse repeated factors and distribute the common endpoint only once.
        bit = 1 << v
        if parity & bit:
            linear ^= bit
        if parity & self.c:
            linear ^= bit
        if linear & self.c:
            self.out.extend(["X q0", f"Z q0 if {b}", "X q0", f"Z q0 if {b}"])
        self.out.extend(f"Z q{i} if {b}" for i in positions(linear & self.mask))
        self.out.extend(f"CZ q{v} q{i} if {b}" for i in positions(parity & self.mask & ~bit))


def grouped(text):
    groups = []
    lines = text.splitlines()
    for i, g, q, b in syntax(text):
        if g in ("REGISTER", "APPEND_TO_REGISTER"):
            continue
        if g == "HMR":
            groups.append([[], []])
        if not groups:
            groups.append([[], []])
        if g in ("HMR", "Z", "CZ"):
            groups[-1][0].append((g, q, b))
        else:
            groups[-1][1].append((g, *q))
    return groups


def combine(source, width, stars):
    gs = grouped(source)
    stop = max(
        j for j, (hmr, seq) in enumerate(gs) if len(seq) > 800 or any(x[0] == "CCX" for x in seq)
    )
    lns = source.splitlines()[:52]
    bridge = Bridge(compact=not stars)
    counts = Counter()
    for j, (hmr, seq) in enumerate(gs):
        if j > stop:
            if j == stop + 1:
                v = len(bridge.out)
                bridge.finish()
                counts["finish"] = len(bridge.out) - v
            for op, qs, b in hmr:
                line = op + " " + " ".join("q" + str(q) for q in qs)
                bridge.out.append(line + (" " if op == "HMR" else " if ") + b)
            bridge.out.extend(render(seq))
        elif j == 0:
            bridge.panel(seq, width)
            counts["front"] = len(bridge.out)
        else:
            j0 = len(bridge.out)
            if stars:
                bridge.star(hmr)
            else:
                bridge.repair(hmr)
            counts["measurement"] += len(bridge.out) - j0
            j0 = len(bridge.out)
            if j == stop or len(seq) > 1000:
                bridge.panel(seq, width)
                counts["terminal"] += len(bridge.out) - j0
            else:
                for line in seq:
                    bridge.absorb(*line)
                counts["middle"] += len(bridge.out) - j0
    counts["rest"] = len(bridge.out) - sum(counts.values())
    return "\n".join(lns + bridge.out) + "\n", counts


def phase_signature(star):
    """Expand degree-two phase polynomials in opaque CCX and input labels."""
    labels = sorted(set().union(*(v for pair in star for v in pair)) - CONST)
    positions_ = {s: i for i, s in enumerate(labels)}

    def encode(v):
        return sum(1 << positions_[s] for s in v - CONST)

    linear = constant = 0
    rows = [0] * len(labels)
    for term in star:
        a = term[0]
        b = term[1] if len(term) == 2 else CONST
        x, y = encode(a), encode(b)
        if a & CONST:
            linear ^= y
            if b & CONST:
                constant ^= 1
        if b & CONST:
            linear ^= x
        linear ^= x & y
        for i in positions(x):
            rows[i] ^= y >> (i + 1)
        for i in positions(y):
            rows[i] ^= x >> (i + 1)
    return (
        constant,
        frozenset(labels[i] for i in positions(linear)),
        frozenset(
            (labels[i], labels[i + j + 1]) for i, row in enumerate(rows) for j in positions(row)
        ),
    )


def commute_prune(text):
    """Cancel flips across intervening flips if no operand dependency blocks them."""
    output = []
    last = {}
    reads = {}
    writes = {}
    for i, line in enumerate(text.splitlines()):
        op, *q = line.split()
        if op not in ("X", "CX", "CCX", "SWAP"):
            last.clear()
        elif op == "SWAP":
            for v in q:
                reads[v] = writes[v] = i
        else:
            t = q[-1]
            prev = last.get(line, -1)
            if op != "CCX":
                if (
                    prev >= 0
                    and reads.get(t, -1) < prev
                    and all(writes.get(c, -1) < prev for c in q[:-1])
                ):
                    output[prev] = None
                    output.append(None)
                    del last[line]
                    continue
                last[line] = i
            writes[t] = i
            for c in q[:-1]:
                reads[c] = i
        output.append(line)
    return "\n".join(line for line in output if line is not None) + "\n"


def prove_equivalent(before, after, free_scratch):
    """Independent check of every product, HMR event, phase and final wire."""
    a = formal_dependencies(before, free_scratch)
    b = formal_dependencies(after, free_scratch)
    assert a.header == b.header and a.ccx == b.ccx
    assert a.measurements == b.measurements and a.outputs == b.outputs
    assert len(a.phases) == len(b.phases)
    rewritten = 0
    for u, v in zip(a.phases, b.phases):
        if u != v:
            assert phase_signature(u) == phase_signature(v)
            rewritten += 1
    return dict(
        products=len(a.ccx),
        measurements=len(a.measurements),
        compared_phase_polynomials=rewritten,
        independent_inputs=128 if free_scratch else 46,
    )


def optimize_angle(source, k):
    """Return a checked KMX text and per-stage operation counts."""
    assert k in REGULAR + STREAMED
    if k in REGULAR:
        tr = formal_dependencies(source)
        options = [
            (recompile(tr, w, limit), w, limit) for w, limit in ((3, 36), (4, 56), (4, 64))
        ]
    else:
        options = [(combine(source, w, k in (5, 11)), w, None) for w in (3, 4)]
    (raw, stages), width, limit = min(options, key=lambda item: sum(item[0][1].values()))
    result = commute_prune(raw)
    certificate = prove_equivalent(source, result, k in STREAMED)

    def counts(txt):
        return dict(
            Counter(
                s.split()[0]
                for s in txt.splitlines()
                if not s.startswith(("REGISTER", "APPEND_TO_REGISTER"))
            )
        )

    before = counts(source)
    after = counts(result)
    assert after["CCX"] == before["CCX"] == certificate["products"]
    assert after["HMR"] == before["HMR"] == certificate["measurements"]
    assert sum(after.values()) < sum(before.values())
    assert sum(stages.values()) == sum(counts(raw).values())
    stats = dict(
        batch=k,
        kind="stored" if k in REGULAR else "streamed",
        source=sum(before.values()),
        compiled=sum(after.values()),
        before=before,
        after=after,
        stages=dict(stages),
        pruned=sum(stages.values()) - sum(after.values()),
        panel=width,
        mutable=limit,
        proof=certificate,
    )
    return result, stats


"""Compile seven ANGLE graphs from source KMX and fitted GF(2) coefficients.
Requires the frozen angle_compiler module, which uses only the standard library.
"""

from collections import Counter


def _interpolated_graph(source, k, p):
    """Construct the new ordered graph in the original register layout."""
    tr = formal_dependencies(source)
    assert k in (2, 3, 4, 6, 8, 9, 12)
    count = len(tr.ccx)
    assert len(tr.measurements) == 82
    # Batch 9 drops its last terminal write. The others drop the 82nd stored product.
    start, stored = (53, 82) if k == 9 else (50, 81)
    stop = 198 if k == 9 else count - 2
    high = ["one"] + [label(q) for q in range(4, 11)] + [product(i) for i in range(6, start)]
    middle = [product(i) for i in range(start, 74)]
    oldheld = [product(i) for i in range(stored - 4, 82)]
    held = oldheld[:4]
    main = tr.ccx[81][1]
    assert all(tr.ccx[i][1] == main for i in range(stored - 4, 82))
    assert count == (199 if k == 9 else 200 if k == 3 else 205)
    if k == 9:
        assert tr.ccx[-1][0] == main
    else:
        assert not any((a | b) & set(oldheld) for a, b in tr.ccx[stop:])

    def parity(symbols, bits):
        assert len(bits) == len(symbols) and set(bits) <= {0, 1}
        return frozenset(s for s, b in zip(symbols, bits) if b)

    # Restore each mixed product in the original coordinate order after
    # cancelling the high-only residues from the change of basis.
    basis = []
    for i, s in enumerate(middle):
        a0, a1 = tr.ccx[start + i]
        secondary = a0 - set(high)
        assert secondary and a1 - set(high) == main
        tr.ccx[start + i] = (
            parity(high, p["first"][i]) ^ secondary,
            parity(high, p["second"][i]) ^ main,
        )
        basis.append(parity(high, p["translate"][i]) ^ {s})
    replacement = {}
    for i, s in enumerate(middle):
        v = frozenset()
        assert len(p["restore"][i]) == len(middle)
        for r in positions(sum(int(bit) << j for j, bit in enumerate(p["restore"][i]))):
            v ^= basis[r]
        replacement[s] = v

    def restore(form):
        result = form - set(middle)
        for s in form & set(middle):
            result ^= replacement[s]
        return result

    # The secondary selectors are disjoint from main. Their products survive.
    for i in range(74, stored - 4):
        tr.ccx[i] = tuple(restore(f) for f in tr.ccx[i])
    for j in range(4):
        tr.ccx[stored - 4 + j] = (parity(high + middle, p["selector"][j]), main)

    def edit(f, key, j):
        return restore(f - set(oldheld)) ^ parity(held, [r[j] for r in p[key]])

    for i in range(82, stop):
        a, b = tr.ccx[i]
        tr.ccx[i] = (edit(a, "lhs", i - 82), edit(b, "rhs", i - 82))
    if k != 9:
        for i in range(stop, count):
            tr.ccx[i] = tuple(restore(f) for f in tr.ccx[i])

    for i in range(35):
        word = tr.outputs[11 + i]
        if k == 9:
            v = edit(word - {"p198"}, "direct", i)
            tr.outputs[11 + i] = v ^ (main if p["offset"][i] else frozenset())
        else:
            v = edit(word, "direct", i)

            # Product 81 is removed. All old terminal indices move down by one.
            def shift(s):
                return product(int(s[1:]) - 1) if s.startswith("p") and int(s[1:]) >= 82 else s

            tr.outputs[11 + i] = frozenset(map(shift, v))
    tr.ccx.pop(198 if k == 9 else 81)
    return tr, stored


def _stored_plan(tr, stored):
    """Split the opaque-product graph into stored products and read-only updates."""
    pending = []
    for i, (x, y) in enumerate(tr.ccx):
        a, b = controls_for(x), controls_for(y)
        assert (a[0] | b[0]) >> (16 + min(stored, i)) == 0
        if i < stored:
            target = 1 << (16 + i)
        else:
            target = sum(1 << j for j, q in enumerate(OUT) if product(i) in tr.outputs[q])
            assert target
        pending.append((i, a, b, target))
    base = []
    for j, q in enumerate(OUT):
        mask = tr.outputs[q] ^ {label(q)}
        mask = {v for v in mask if not (v.startswith("p") and int(v[1:]) >= stored)}
        src, bias = controls_for(mask)
        base.append((j, src, bias))
    return pending[:stored], pending[stored:], base


def _compile_stored(tr, stored, w, limit):
    """Compute the selected products, apply read-only updates, then erase in reverse."""
    first, rest, base = _stored_plan(tr, stored)
    emitted = []
    tags = [("CX", q - 1, q) for q in TAG]
    emitted.extend(tags)
    src = Coordinates(DATA, emitted, limit=limit)
    dest = Coordinates(OUT, emitted, True)
    stats = {}

    def marker(name):
        stats[name] = len(emitted) - sum(stats.values())

    marker("parity")

    def nonlinear(batch, seed):
        piv = src.expose([ab[0] for i, a, b, t in batch for ab in (a, b)])
        out = (
            [46 + i for i, a, b, t in batch] if seed else dest.expose([t for i, a, b, t in batch])
        )
        for j, (i, a, b, t) in enumerate(batch):
            u, v = piv[2 * j : 2 * j + 2]
            flips = [("X", q) for q, p in ((u, a), (v, b)) if p[1]]
            emitted.extend(flips)
            emitted.append(("CCX", u, v, out[j]))
            emitted.extend(flips[::-1])

    for batch in batches(first, w, "seed"):
        nonlinear(batch, True)
    seed = emitted[len(tags) :]
    marker("build")
    src.remember()
    dest.remember()
    for batch in batches(base, 2 * w, "linear"):
        piv = src.expose([s for j, s, b in batch])
        for p, (j, s, bias) in zip(piv, batch):
            emitted.append(("CX", p, OUT[j]))
            if bias:
                emitted.append(("X", OUT[j]))
    marker("direct")
    for batch in batches(rest, w, "terminal"):
        nonlinear(batch, False)
    marker("terminal")
    src.restore()
    dest.restore()
    marker("restore")
    for gate in reversed(seed):
        if gate[0] == "CCX":
            _, a, b, q = gate
            emitted.extend([("HMR", q), ("CZ", a, b)])
        else:
            emitted.append(gate)
    emitted.extend(tags[::-1])
    marker("repair")
    text = "\n".join(tr.header + render(emitted)) + "\n"
    return text, stats


def reduce_stored(source, k, certificate):
    """Return the KMX text, operation counts and a readback check of the new graph."""
    tr, stored = _interpolated_graph(source, k, certificate)
    options = [
        (_compile_stored(tr, stored, w, limit), w, limit)
        for w, limit in ((3, 36), (4, 56), (4, 64))
    ]
    (raw, stages), width, limit = min(options, key=lambda item: sum(item[0][1].values()))
    text = commute_prune(raw)
    actual = formal_dependencies(text)
    assert tr.header == actual.header and tr.ccx == actual.ccx
    assert tr.outputs == actual.outputs
    assert actual.measurements == [frozenset({product(i)}) for i in reversed(range(stored))]
    assert actual.phases == [[tr.ccx[i]] for i in reversed(range(stored))]

    def counts(txt):
        return dict(
            Counter(
                s.split()[0]
                for s in txt.splitlines()
                if not s.startswith(("REGISTER", "APPEND_TO_REGISTER"))
            )
        )

    before = counts(source)
    after = counts(text)
    assert after["CCX"] == before["CCX"] - 1 and after["HMR"] == stored
    return text, dict(
        batch=k,
        kind="interpolated",
        before=before,
        after=after,
        source=sum(before.values()),
        compiled=sum(after.values()),
        panel=width,
        mutable=limit,
        stages=stages,
        pruned=sum(stages.values()) - sum(after.values()),
        proof=dict(
            products=len(tr.ccx), measurements=stored, phase_guards=stored, matched_graph=True
        ),
    )


FITTED_BITS = {'2': {'restore': ['101000001100000000000000', '001100000000000000000000', '111111001100000000000000',
                   '000001010100000000000000', '011110111110000000000000', '100110011000000000000000',
                   '010110011000000000000000', '010011010100000000000000', '010001011000000000000000',
                   '100100010010000000000000', '010001010000000000000000', '000000000000111010010000',
                   '000000000000110011110000', '000000000000010111000000', '000000000001000110010000',
                   '000000000000000101100000', '000000000001111111110000', '000000000001101000000000',
                   '000000000000010110010000', '000000000001101010110000', '000000000001110000001000',
                   '000000000000000000000100', '000000000001011111110010', '000000000000000110010001'],
       'first': ['1101101101110110100100100001100010111010011010010001',
                 '1100011001011011110101101000101100011001110010110110',
                 '0010101110001011010001101010000100011001011111100000',
                 '1101001010000100100011110000000010011110111001110001',
                 '0101101001010000111100100111000100101110110011011000',
                 '0010000000111000010100010110111010111100101001001011',
                 '1010001101010100100101001111111000100100111110001000',
                 '1101101011000100100101110010011101011101011011110010',
                 '0100010000100111100101001000010100011110101101000100',
                 '1100000101111011011101110110010010110010011011010110',
                 '1111010000100000001111110101101110011001011101010010',
                 '0100010101111010000011011100100010111001110101011011',
                 '0000001111010110101011000011010000100111010010110101',
                 '1111100001111000100110001110000001101111001011110000',
                 '0001101110010011010111111101111100101110011101011100',
                 '0100101011110110000111111111000000101001001111110000',
                 '1001100111001110000011001100011001111110110001001110',
                 '1100010011001101100011000100010001110101010100001001',
                 '1101000100101111001110001101100111011100100101100110',
                 '1010010100111101100110110001001110010011011100010101',
                 '0011001100110010011100111001100101001010101011100111',
                 '1110111111011101000110010000100001011000101001101010',
                 '1111100010000101011110011101011010100111111110111010',
                 '1000011001110001010001100000011110111101110011101000'],
       'second': ['0011010101000001011000011010111100000110110011000011',
                  '0011110111011010111111010001110001110111000010011100',
                  '0010001010000010010101110000101001111110110111001000',
                  '0000011010000010011001110011011001010100001100000111',
                  '0100101011110011111001001111011111000001001111000100',
                  '0001111101010110101000100101110000000000000011010011',
                  '0010100111110011100111010110000010101000000010111111',
                  '0011010110000101101110011100100000001001000110000100',
                  '0110111111101110111110011100110110110010000110000111',
                  '0000100010000010011000100101011100111011110100110000',
                  '0010110011010101101010001101101111100000010011110000',
                  '0111001001101111100000011000111001101000010100010001',
                  '1111110000101110100010100101101010000011011100010100',
                  '0100101111111001001001001100010111100011010010101101',
                  '1000100010100011000110011001101000001000100000010110',
                  '1010001111110000001001010100011100010010111110000101',
                  '0011101010001000111100001111001010110011110111011110',
                  '0101000001010011010011001111110100000101011011101100',
                  '1011111110100100101010111111111100000011111011011110',
                  '0100000111001010111111101011000101110000011111010001',
                  '0110101110001100111000101001101010001011000001001001',
                  '0111010010011101100000111101010101100100111111000000',
                  '1111111110110000010110110100111011000011001011011110',
                  '0101000110010010100011011000100011100000110000101010'],
       'translate': ['0111101010000101010011111011101000000010111110100100',
                     '0000111001010000100101100011010001011000010010101110',
                     '0010111011111001100111010011011111100111110100101111',
                     '0011100000110101010001110010010110111111101011111100',
                     '0001010110011101001101000101011000000101000110000000',
                     '0010111110001110110001010101100110011010101011111001',
                     '0010110000010110110101100111001010011110100001100000',
                     '0100110110001001110001111001111100111101000110001110',
                     '0010111111001110111001110000100101010011011001010101',
                     '0011101011001101001110010110010000010000100101001011',
                     '0000001010110100001011010010110110000000110001101110',
                     '0001111100010111110100110010100110001110001000100001',
                     '0010111010100110010101110000110111101110011010100101',
                     '1001000101011001110110010111010110010011101011010101',
                     '0111101110101000101101101001111101011111011100111100',
                     '0011000000101010110011001001001101100010001100101010',
                     '0101010101100110011100011100100101100000110001000001',
                     '0101011011110111011110100010110001100001101100100000',
                     '1011101100110010110001001100110011100111011100111110',
                     '1011101000011110010000101001101001001110011111011011',
                     '0011100100110110101100010010101101101011100101010001',
                     '0001111000011100000101010000011001101101101000010011',
                     '1010011011110111010110100010011011000111100011010000',
                     '0111000100001111110010100001010011011100100110010011'],
       'selector': ['0010111101000100000001010011010110011110010100010010110111110010000011101000',
                    '0111001000101010010010100010010100010010000001000111000110010100010110100011',
                    '0110101110011011011100000011111001110011110110000111000011011001110101000100',
                    '0100110011001101110111111100000100101110111111110100000010011110110011000000'],
       'lhs': ['1011111111010111000010111010011001101001010101110001000010110101111000101001001101100110000011100000110011110100000010000',
               '1010111101010010010000110001111011110100100001100000000001000111001001111001101111011010000101101011100101001010011000010',
               '0000011100011000010011000010000011111000010000100010110101010001000100000011011001110110100000001001010110111100101000011',
               '0010100101001000111111111011101011111101111001100010100100011101001110000111001001010111011101000010000100000111001111100'],
       'rhs': ['1010110100101011010011101010010010110011011001001100001110010100001011011000000100100101110111001110001011011110100010010',
               '1101100100100001010110001010001101011111011001010100100011001000110111110110010001110011000110101111110011100111101110000',
               '0110110101000110011000100111111110011101100010000100011101110011000101001001010111100010110111000111001101101110111100100',
               '1101100101010111101101110000110101111110010111101010001000100001011101100001111001000110001010001011000010110011111000011'],
       'direct': ['00001110101011011110001010000101000', '00101000001011000110001001000101000',
                  '00101110100000010110000101110010100', '01011110001100011110001110000100000']},
 '3': {'restore': ['010000010100000000000000', '000110110011000000000000', '110011001111000000000000',
                   '010110111100000000000000', '100000000000000000000000', '111110011000000000000000',
                   '111110011011000000000000', '001000001100000000000000', '000100010100000000000000',
                   '110000000011000000000000', '001011011100000000000000', '111011000001000000000000',
                   '000000000000101100111100', '000000000000011000010100', '000000000000000000001100',
                   '000000000000100001111000', '000000000000010101001000', '000000000000101010101100',
                   '000000000000010100101000', '000000000000111011011000', '000000000000010000100100',
                   '000000000000101001011000', '000000000000001101000110', '000000000000110100100101'],
       'first': ['0000010011100010000001010111000010001001011110111100',
                 '0011110011111011110000010011101011011000001011010100',
                 '0010101000011100001000101111100010000111111110111010',
                 '0011011010111100010011110100101101010011011100101010',
                 '0100100100011001000011011011110101000000010100010011',
                 '0010101110000000111110111010011101110110101110010010',
                 '0100010101101001100100111001101111100100000100000010',
                 '0101000101001001111001000101010100110111010111011001',
                 '0111000001011101110001010011010100010101100011010100',
                 '0100100000111001010010101010111101010010101110000000',
                 '0111001000100001000101011101100110000101000000001110',
                 '0111111100110010100000011011010000101010000001011111',
                 '0100101001001001001101101010110000100000011001101101',
                 '0000001101100110000110111100011100100000001111000010',
                 '0001010101011011110010000111111010101010111101000011',
                 '0101110111101100010100100111100011011000011110000010',
                 '0110110010011110101110101101100110011010101011101000',
                 '0100100100000111001101110100010111111100010010111100',
                 '0110110000100001011111000110010100011011100010101011',
                 '0111101110111111010000001000100001010001110111000110',
                 '0000101111000001110100000110100001010000011110110101',
                 '0100010111011001111100100011101000010110110010010110',
                 '0110110001011001111000010000011111110001100110110010',
                 '0101111111110111000010100101110001011110000000101010'],
       'second': ['1100110101111101000100111100010001110101100011010011',
                  '1000000100011110011010101101111010011000111001100101',
                  '0101010010100011011111000000101000000100110010101101',
                  '0101011010001110110011001010000100010001100101011110',
                  '1101111011011101011110111101100010001100011101000011',
                  '0000100010111010100001011001011001111001100011011110',
                  '0100011110000011101011010001000110010111011001111000',
                  '1010110001101010000011110011100001000000101110101001',
                  '0111010111010101111100101011111001110001000111010111',
                  '1100001110100100111101011110001110110000010000111101',
                  '1100010011001110111101011111101010101000011001000000',
                  '1011110111001010011110111001100010010101100111101110',
                  '0111001110010100101100011101101011011101100000010001',
                  '1111010111111111100110000100100101101110011000010100',
                  '1001100000101011101011010001110011011101010101000011',
                  '1110011111010100100010011101001010011001111101001001',
                  '0010010000001000010101101101111100000011101000111010',
                  '1011010000110101100001001101001101110100001101010000',
                  '0110111001011111110100111010100000000000000000101111',
                  '1001011100101011101110010101010100100011011001001110',
                  '0000101101001100010100000001001000111001111100101111',
                  '0101010010110100101001111100001100000001110011101111',
                  '1010100000100000010000000110010101000000000000111110',
                  '0011101110000001111100111111110110011001101000101010'],
       'translate': ['0101111001010011101101010010101111010011111110101110',
                     '0011001111100100000011010111000000010011010101011011',
                     '0011000101010101001011001000010000111000110010100000',
                     '0000100000001101011010011111101110000111111111001001',
                     '0100010000111111110100011101101100001000100100010100',
                     '0001101000101001111010111111011111001011111001001101',
                     '0111011001001101111000001111110100101001101101000111',
                     '0011000011011001111111011101110000101001010000001010',
                     '0100000000110011000001111010001001111011000001111011',
                     '0100001000101001000000010010001011101100100001010001',
                     '0011101100101011011010000011001100010101110001010010',
                     '0011011011011010110001111111000001010011111001100101',
                     '0101000011101101111011100100000001001011010111111101',
                     '0100011010101110000010011010110110110110111100001100',
                     '0100100111110000110000011001100101011001101001000101',
                     '0101010000001001001101101011000000101011111010110110',
                     '0110011111101001101111101110000011100100000111001101',
                     '0100100000000000000101111110000101101101000010001000',
                     '0010100110100100101111010000000100010100000001010001',
                     '0000000100001110111110000110011010101011010101110000',
                     '0000000110100101100001000011000110110001100011000011',
                     '0011011000000101101010111010101111100111011111101011',
                     '0011100011000110011100111011001101100100110100010011',
                     '0100101111101011111000111010010010100101101101010110'],
       'selector': ['0010001000001111100101111011111010011011001000010001111110000101010100001110',
                    '0010101100111110001010111111111010101001010011100010011101001010110010000010',
                    '0000001011010111111110101111011111100111001011101101010001101000111111011001',
                    '0100001111010011011101101100010111011110111100111111001000010100000101001011'],
       'lhs': ['11011000011011111010011101100111011010010101001011100011011100100110100100111101110110000000010000011111111000101100',
               '11110111101010111011110110100110100111111011111001111111100101111110110101100010000101011111110010111101101110110011',
               '11111100110010011000111001000010011100000100011000100000111001010011100111100011001110110100010000101000110000010011',
               '00101001111000101111010010100011100101100110100000010110101111110101100011001001010101110001000001001010011101111110'],
       'rhs': ['11110111101110110110101111101000010000001111011000001011010000010110000111000011111001000101011011010110010110111000',
               '10000100011100001011011010110110000101100000110010100101001100010111100000101001111101010111101101000111001100011111',
               '10001010110101011101100111000001111010110100110101111011110101011000010110100011001110100001001110011000111000010110',
               '01011110000001110011111011101001101000110000001001011010111010111010001010010110011000000111001001010111001001100110'],
       'direct': ['01011110100011000101101111000100011', '01000110010111010110000000110101000',
                  '00110110001111001111100110000011000', '00101000000000011001101101000110011']},
 '4': {'restore': ['001001100011000000000000', '111110001110000000000000', '100111000101000000000000',
                   '101011110110000000000000', '001011011011000000000000', '110001100101000000000000',
                   '110111011110000000000000', '110001001000000000000000', '100101001000000000000000',
                   '111110010101000000000000', '111100111101000000000000', '111011011010000000000000',
                   '000000000000100010111110', '000000000000001100011000', '000000000000010100011000',
                   '000000000000111110010110', '000000000000000011101000', '000000000000100000110000',
                   '000000000000010000101000', '000000000000010001100110', '000000000000000101000000',
                   '000000000000111010011110', '000000000000100011001010', '000000000000101010101111'],
       'first': ['0000111000001001001110011101001110001110111100110000',
                 '0011000011111110101010011101111000111010010100100101',
                 '0100101000010101010011000010111001001001000010001100',
                 '0001010000011000000100111001111100000111110101010100',
                 '1001110110010011101111111110001010111111010110110100',
                 '0011000001000000000001011000011010101111001011110000',
                 '1111110100001000010101111011100001111101010001011010',
                 '1110111100111000101111100001010100100000011001001000',
                 '0010010111001111100101010100100000000100111101101101',
                 '0001111101000011100110101011000111000010010010100000',
                 '1111000111000110100100011011111000100001011110111111',
                 '1001111010000011010001100101011111011010010110011011',
                 '1011010100001110001110001111100101010001011010000011',
                 '0100001000111000010110001011010011110100110100010000',
                 '0100011000011010110011000101011001101000101100101001',
                 '0001111111001011010100001110000011101110011110010100',
                 '1111111000110110110010001111101101001011000010000100',
                 '1110110110011010001001000110011000111101111011011011',
                 '1001010000001101111101101110100000101111101110000011',
                 '1100000111100101111101100100010100110011110100011100',
                 '0011110101100100101000001101000001010011011001111000',
                 '0010011001011100011110001111101000100010101010101000',
                 '1101110011000011001101011001111101010010111111010101',
                 '0100100101111101100101100101011000011101000101101111'],
       'second': ['0111001101101000011101001100011011111001100001101011',
                  '0100001000110011111011101000001000100010010000010010',
                  '0001000100000001001010011111000100001011001110100110',
                  '0100001100101001110011001110011100011000010010001000',
                  '0100000011001001011111100110111001010101010010101110',
                  '0011100000110010110100001010111010101010010110100110',
                  '0111101100111101011111111001001100110110110100111000',
                  '0011010000001011011010101011101011111100011111001001',
                  '0100000011111100100010000010011101001000100101010101',
                  '0110010000000000100010011000001111101110110010010101',
                  '0001101101000101100011110000011111100110000010110101',
                  '0001110110011000110001101011001011010100010100110011',
                  '0010000011111001000111110011010000101111000010000001',
                  '0011011001000100111111000101111110010110000110100001',
                  '1100010011001111111100101001100000001001000111000111',
                  '1100101101011101100010110101010110101100001010011011',
                  '1010011000010101000111100100000000110001000011000100',
                  '0100010101011001010101001010000111001100011111110011',
                  '1010010111111100010000110000010001111110001100011011',
                  '1101101010111100110010101111011100010001101110110010',
                  '1100001101000011101100100110101110101101000010001111',
                  '1011111101111001010110000010111111011000101001010001',
                  '0110111011010010111100101010110110000011101000001100',
                  '1101000010001101111111010100010000010001100001111010'],
       'translate': ['0110111110100101001101001100010011101010101110101101',
                     '0100010100101010010000011111110000011000111111110011',
                     '0001000001011001111010001110100001010010000000111100',
                     '0100000001001001000001110000110110010000101110000011',
                     '0100101111001000101111001011010100111111110011111110',
                     '0101111010101110111100110100100011010110010000111011',
                     '0000000111101011110101001100001000111111010111010011',
                     '0101110100100101100001000011010001001110000001100100',
                     '0101001011001001111011011101010000101100011100101000',
                     '0001100100101101011100001000000001101001111010011111',
                     '0101111010000010100000001001011101001100100110010101',
                     '0011010010010011111100000100011111100000111100011111',
                     '1011011101101101011110001100000111011011010110110010',
                     '0001110000011111110111000110001001100010111001001111',
                     '0100101010111110010001010000100111101011001101110101',
                     '1110011100111101001111010110110100000110011110010000',
                     '1011101110011011100101110111111011001111011000001011',
                     '1100001000010101000010101101101011100111001111011111',
                     '0111100111001011100011001000000011011011000101000101',
                     '1101001000011100110011001010011111111110010111100011',
                     '1010011010011000110010000011011001000010010000100101',
                     '1100000010111010100100101111001110100001001100010101',
                     '1100110001010011011000100100101100001000000110011011',
                     '1000001010001000011010101110110100000110001001111111'],
       'selector': ['0110010101110000111001001010111100010100010111101010110010001010010101111101',
                    '1110011100001010010011011101110111100100010100100001110010110111010101011010',
                    '0100000110101001101111111101000010101101011101011000101111010111010000110000',
                    '1111111011100000011010110011111010110111111011111000010010011000011010000110'],
       'lhs': ['0100101111100100110011000000100011000010000110001000001100111100001001100001010110011010110011011011110001101000011011110',
               '0010001101011110010111111000111110110101010000111100010100000000100101010110011011001000010001010011000110111110000010010',
               '1000111010010010101101011001001001100100111001111010000001110101101001111110111011001100001010111011001000010111000101001',
               '0000001110010110111110100111010000110110111011100101011101111110011110110110111000000000111100001111000111010011011111110'],
       'rhs': ['0001101100010111000011100111000111101000111010001010011111100001110111111011001001011111100001100011101111110110000000111',
               '0111001110001101111010011001011100011110000001011000011000000001111111010010001000010001010000010001000010010011010000111',
               '1101101101110010100100110100001010011101001010000100110010110001100000110101100011011101001001001011111110011111011010001',
               '1110100000111100000100011000000000001100010011001011001010001001000101110011010100000101111110111011100111010101111111000'],
       'direct': ['01000000100100010111100110000110011', '00000000001011011101101011000011111',
                  '00010000101100011001101001000110000', '00101000110011001011100000000110011']},
 '6': {'restore': ['100110010010000000000000', '100111110100000000000000', '101011111000000000000000',
                   '110000100010000000000000', '100110011110000000000000', '110001000010000000000000',
                   '101010100100000000000000', '101011010110000000000000', '111011100110000000000000',
                   '000101111110000000000000', '000001000000000000000000', '000000000001010110010100',
                   '000000000001101100111100', '000000000000001100111100', '000000000000000110000000',
                   '000000000000111001110000', '000000000001010010111100', '000000000000101011000000',
                   '000000000001111111110000', '000000000001110101011000', '000000000000010000111100',
                   '000000000001001100000100', '000000000000010100101010', '000000000001110011000001'],
       'first': ['1101111101001000111110111110110011110110101100111111',
                 '0100101111111110111101110000011100011100001000001010',
                 '0110000110101111101100110111000110111000110001000000',
                 '1010001001010111101110001100110011111000001011101111',
                 '1110100011111010110011010010111011110011110011111000',
                 '1100011001110110101101101000011011011011110001111000',
                 '1011100010111000011011101000111101111101111000010010',
                 '1111110001111011001000000101110011001000000101001001',
                 '1111110010111010011010100010010110111011111100000011',
                 '1010001110010101100001010010011011000101001111110010',
                 '1001001101100110111101111001100001011100101100100111',
                 '1000110100111001100100010101111001111100011000010001',
                 '0001000011111001001101110000001000001111101111111100',
                 '0000100110010101101001100100011011111001110100011000',
                 '0000110010100110100001001001110001011010100010000100',
                 '1110001100001011100100111100010011110100110111101101',
                 '1101110001101101010011100111101110001110000010000000',
                 '1000011111001011001010001011111011101011011011111010',
                 '1101000010001011111011101010101110011000011111110111',
                 '1011001011001111110101111011110111010010101100111100',
                 '0011011100001100000001100011101110010111110001010001',
                 '1100000110111100100101011010100111010000111111110001',
                 '0110001111101111100101111110101101111111110110100001',
                 '1001110011010100111111100001001011010111111101111000'],
       'second': ['0101011111010101010111000000111110010000100101110100',
                  '1110101010111010101101011111011111111100010001111001',
                  '0010011010100101010010101111000110011101000010011001',
                  '1000111111001001000110010111001110010000011100100001',
                  '1000000110100100010010000001111000011011100111111100',
                  '0010000000100000010000011001110110110111110101001111',
                  '1101000010110000110001001101110011011011101000100110',
                  '1111010101100100111101000111111000010111101110010001',
                  '1000101101010101001111110001111101000100101000100011',
                  '0111100000110110000011011011101111010101001101010111',
                  '1011010101111011110110110010110011001110111101011010',
                  '1000010100000110001001011110011000111011110100010100',
                  '1111111011000101101011110001011010010000001011101101',
                  '0100001011101111000111110000011110100100011111100101',
                  '1000111010011101011100000001110111011010011001011010',
                  '1100111101001001011101001100010011001000000111011110',
                  '0110000101101000100001010101100111000111101111011001',
                  '1111100111001111110000111111011001000100000111000010',
                  '1100111111111100111011000010100001110101001100110111',
                  '1100110000111111100110100101001001001110110000110110',
                  '0101101010110011111000001101001001110001111010001010',
                  '1111010100010111000110011111010111010000010001010110',
                  '0111001001101000100110110101010110110001011001011110',
                  '0100111111101110000110111111011000000010011010111000'],
       'translate': ['0000010010111111010000101100100000010100010101011110',
                     '1011111111100110001011001010001110000100100100101001',
                     '0110110011000001100111011001011111111100011101000110',
                     '0001100101001110010000011110011010010000000110000000',
                     '0111001000100001110000110110111100110011011101101111',
                     '0101101100000001000000111111010010001101010110110000',
                     '1011100011011001111110011001101110010001000010001111',
                     '0110110000101010011100010010111100000111101110110011',
                     '1001110101100111111011010100111011011001001010000000',
                     '1001111000010111100101101110110000100101010110110010',
                     '0111110111001101110100111111011100010000100001001111',
                     '0010011100110111001000000001000110111000110001011000',
                     '1011110100000011110100010000110001001110001011000111',
                     '1011100001000001110101111001000010000011010000000101',
                     '0001010011111001111101001000010101011111100111010110',
                     '0111001100000011101111111111111010110011100000101010',
                     '1001101110001000101101100110010001001011101101101010',
                     '0001111100001001010100110111011010011000001111010001',
                     '1101110100111110111011000010101010001010001111001110',
                     '1110110011001011110000010101010100101110001101001011',
                     '1010001001010010111000100101111011101110010011110110',
                     '1011011011011011001101010100000101011001101110111001',
                     '1000000111100001000011010010011010101101100000111100',
                     '1001000110011100011000001110110110000110110111010101'],
       'selector': ['0101101100000010110010111100000000000000110101101110110100101011011011011001',
                    '0001111001100001010111100001010110101000100101010111111001100010101111100001',
                    '1010100100110110010011111000011111001111100110101100101110101010111010011101',
                    '1101101111111111111010001101100101000011100010000010011001011100110111001100'],
       'lhs': ['1000011100010000011010101001100000010100110110110111011001000000100000101110001011011001101010110000001010011101010011010',
               '0110110001000100010101111001100011110110101011110010101000001001001001111111010001101100011101101010101100000111001011110',
               '0000001111010100010000101110011100101001110111101110001010011010111000101100101100000101011000001010101001010011000111100',
               '0101000111000111110010100100011110110001001111101100000000011101110110001110011010100100001001000000001101000010110111010'],
       'rhs': ['0101010101010010010101111101110011111011110101010011110010100100000101001001001010001110001001101010111011000010010111111',
               '1111011110011011010101011011111100010011001101010101111111001100100110000010001001001101101011111110101010001100100011010',
               '0011010110011100001000111111111011111101110010110101101000110110011000001001001101111001101111111000001001110101000001110',
               '0011000101010010001101001001100100110101101111100101110000010111110101110101010001011101100001000011001010010000111100010'],
       'direct': ['00000110111000011011101111110100011', '01010000000100000000000111000100011',
                  '00111110111000010011100010000010000', '00101110000111010100001101000010100']},
 '8': {'restore': ['101010110111000000000000', '110110111000000000000000', '011100010100000000000000',
                   '111100001111000000000000', '010110010011000000000000', '010000100111000000000000',
                   '101100101011000000000000', '011100000011000000000000', '110001110111000000000000',
                   '010011000000000000000000', '101110111111000000000000', '001101100001000000000000',
                   '000000000000000011001100', '000000000000100000000000', '000000000000001000010010',
                   '000000000000000011010010', '000000000000001111010010', '000000000000001010100000',
                   '000000000000001110101010', '000000000000010000001010', '000000000000011101100000',
                   '000000000000111000101100', '000000000000111101111010', '000000000000111011001101'],
       'first': ['1011100110000110010011000111100100111011100100100011',
                 '0111100001000001001111100101000010110110111101011000',
                 '0100110100101000111001011000010001110100110001110011',
                 '1101010010101100000110010111010001011011100010001001',
                 '1000111111111101110000010010001101010010001000110101',
                 '1000001011011100000011101000101010111110101011001110',
                 '1010101000000001011100110000011010110000000101111010',
                 '0101111001011010100101001001011000100100111110000010',
                 '0100010101010101010111110001001001101111111010111011',
                 '0011111000101011011011010010101011110100101011111000',
                 '1000111111000010110101011110110100101010001010110100',
                 '1101110101001100110001100101100111011001101101110010',
                 '0101000000111100011101100100111110010100000001100110',
                 '0011101111100101101111111111000110100000010001110111',
                 '0010010010000100000110011000011000010010101111010011',
                 '0101001110111011000110110100101001000111110110111100',
                 '0110011100111101001111110101001011100111111000100011',
                 '1101011000111111000110011111001010101100100101000001',
                 '0111011000111000101011000001100111001010000010011000',
                 '0001001101000101110011111101111110011111011111100000',
                 '0001100010101100100011000100010101000100010111001110',
                 '1111011001010110011011101010100010011011110101011110',
                 '1001001110111000001001110001101011001000111111111011',
                 '1001011010011101011010111100101101000011001111110010'],
       'second': ['0101010010101110101110101100110000001100101111111101',
                  '0110011001110111011010100010000001010100011001011001',
                  '0110010001010101001001110001101110101110100011000010',
                  '0101001011100100111100110001010001000110101010110101',
                  '0111000001111111011110100111001011101011110001100100',
                  '0100101100110110111011111110001110000001000111001010',
                  '0101001101101100101101000011110110010111100111100000',
                  '0011110010010101000100110101111111101111110010010011',
                  '0000100100100110110110100001100100110100001000100111',
                  '0110111100100011111101001101001010010001001010101011',
                  '0100001000111001101010101101001101001110110001100100',
                  '0111110010100110100011110111111000000100011100111011',
                  '1100010110111100101100101101100010111011100100101000',
                  '0000101011010101011100101100011011010000101001100000',
                  '0000001100100101000000100100111000101110000110001111',
                  '0100011010001111100101100100001101000110011010100111',
                  '0101111111101100110011100001001100100011100000000110',
                  '1010010000110110000101101011000110000111100101001110',
                  '0110000110100110000001100101001010111111000011001100',
                  '1111110100011001100101011101101010000110100100011011',
                  '1001000000110011100100111100110001111010110101111111',
                  '1101000110110010110110101111011111111011001001110110',
                  '0010100111010011100011101001010010000001110111011011',
                  '0010100010100010010011101111101101001111111010110111'],
       'translate': ['0111010010010110100101101100011011111010101010001000',
                     '0011110000001100101010111011101100101000111101101000',
                     '0100000110011011101011001000001100110111100110000111',
                     '0110110010110000010010110000000101000110011011101000',
                     '0000100100001010001111010110101010100111111010100010',
                     '0001011100010001000001001010000101001100100100010110',
                     '0110011000110100010101101000010010101101111110100111',
                     '0001011011110010100010010110111100100010001010011001',
                     '0010110110011001100111101010101111000100100101011101',
                     '0010011001100100100001111001001010110111110110011001',
                     '0001100111111111010011011011110000100101111011110100',
                     '0011100100100011011111011100100011110101000101011100',
                     '0010011101111011011010000110011011000010100110000110',
                     '0000010010100101010111000010100111111000000000001000',
                     '0011101010010111101110100110100001010100110011001110',
                     '0001011011100011010000001000100101110010100100100101',
                     '0110010000000001011110011100010000101100111000011011',
                     '0100111001001001010011110000001001101000011011100000',
                     '0011001111100011011011111001000010110000110100011001',
                     '0100011110111101101010100010000110101001000110001110',
                     '0111011001100100111001111110011010110100001001010011',
                     '0010100101010000011001111011111101011101001001100101',
                     '1111111011000011011011101111100010010010111010011101',
                     '0001101101100101011101000011110110111010011110011100'],
       'selector': ['0101001001111011100011110001000111110001010100101010110111001011111010010011',
                    '0110000100101000101101011011000111110100100111011101101101100110001011011110',
                    '1110110000101110010010001011101111101010101001000101101010010000101101001010',
                    '0111110100100100001011010001000100101000110100000000000110110111011000011001'],
       'lhs': ['1010001110011000110110100010110110110100111001110110001100000111110100100111110000110101101101101100110011111010000000111',
               '1111011100111000111011010110111101001001111111101001111001001000001001011110011101111101010000101010001001111010001111100',
               '1011100111111010011110011011101110100000010101010110110011110001000111011001011101111010110001001100110011001100001110111',
               '1001111001000000001100001000111000111110100110010110001100110111010000101000010000001001110111010011101110010110110110101'],
       'rhs': ['1111100100000101101010001001000101010010011000100100101000000100000110000110010010110000111101101001011100010000010111111',
               '0111000101010001000011111100001110010001111011111011010100010100110001101101101001000001111101011011011110100100111011000',
               '0010111000111100011011010100010001010110101001110001000010100001010100110101110011101000011101111101010011011001001100101',
               '0101001000010000111010010100000100010100010000101100110111100010100011100101101010000010011001111001000010110010101001000'],
       'direct': ['01000110110011000111101001000101111', '00110110110011011010000001110010000',
                  '01010000111100010111101011110010000', '00010000011100000011100100000010111']},
 '9': {'restore': ['110011000000000000000', '000001100000000000000', '000010100000000000000',
                   '011010100000000000000', '100001100000000000000', '101100000000000000000',
                   '011001000000000000000', '101001110000000000000', '000000001000000000000',
                   '000000000100000000000', '000000000010011000000', '000000000010000000000',
                   '000000000101000000000', '000000000011100000000', '000000001010001000000',
                   '000000001100011100000', '000000000110000010000', '000000000100000001000',
                   '000000000001100000100', '000000000011000000010', '000000000100011000001'],
       'first': ['0101000000101101101010111101100110011001100100100001010',
                 '1100101000001011110101000000001111111000100000000010000',
                 '1001100111101111100010100100010111001101011010111001100',
                 '1000110100000110011111000000100000110010001111010011100',
                 '0101111101111101011010001011111010101100010101111101001',
                 '0111000011000001101011000011010101011001101010110110110',
                 '1010110001110010110010111010100110101000110000101100100',
                 '0011000110111101000100101111111100000100011101101000000',
                 '0001110001111010101111010001111110001001101000000011000',
                 '1001010011101011010000100101111000110010010110111001110',
                 '0110100000101110000010111100000100000110010011011011101',
                 '1010110110100010010101010110101011011100010100011010001',
                 '1100110000111110111011010010000001000010000010010111010',
                 '1101011101011000011001010011000110101110011100001110010',
                 '0111011110001001110001110100100010011111010100001011000',
                 '0001000000000000010011100011111100101110000111010011000',
                 '0011001110101110110001000100101000111110100111110101001',
                 '0001111101101100010111011100001110111001111011000100001',
                 '0101010011000010011111101111110100110000100000000001111',
                 '1001001110001011010001000111110110111111100110001110110',
                 '0001000010100101100101010000011110100011100110100000000'],
       'second': ['1010101111000010001101001000101110101001110100001110011',
                  '0110011101101011000001011111100000111010111101111101110',
                  '1110100001001001101001000010101000010000001001011111101',
                  '1111100000000011011100101011001001000100111011001111000',
                  '0111001000111110010011010100010100100100110100011000010',
                  '1000111100111001111011111100011000111110000111000011011',
                  '1001100100110011011001100101101111000000011110010011101',
                  '1010101000101101011001110011111001001000111100010000110',
                  '1000101100010101111000110000100001100101011101110100000',
                  '0010110011010111100000000000110010111111000111000110101',
                  '1111111101000101110011111001001001000100000000010101111',
                  '0101101011010111100010100001011110011000110100000011011',
                  '0111011110100100010110010001001001101101010111110100101',
                  '1011100001111111101101011110100111001101010011010111010',
                  '1100111011010010111100011100011111111011011000010100000',
                  '0101100001100010101001110011001001101101100011000010110',
                  '0100100010011111011011111010001101100011001001101111110',
                  '0101100100101101110110001111101000000101011111110000100',
                  '0011101001001001001010100000000101011011000001100010000',
                  '0110101101111111111111100001001001001110010101100100011',
                  '1011001000111111000101100111010100101011011101111011010'],
       'translate': ['0010101010010010111001101011000100111001010011010010110',
                     '0110101111101001010010101101010001000001001110111001000',
                     '1001001011001001001101001100011000100011010100101001110',
                     '1000101101101101000011110011011100000001011110111101100',
                     '0001101011110001111001010100011111001000100011001100001',
                     '0111111010100001101110111111011101111001110100111010011',
                     '1101101100101111000011111010001101001101111110001110111',
                     '0110110011111111110011100100110000110100010011101000010',
                     '0101000111110110111101011101001100001101000110101011110',
                     '0100000000100010010001111011110011110100100111100110000',
                     '0101110001100010000111011000011010010110010101000111010',
                     '0111010101001101111010010010000111011101101111111110011',
                     '0011010001000011101111110101000000010010111011001100111',
                     '1001010110111110111011010110100010111111010101110000011',
                     '0011000010100000111110011011000000001011011010111110101',
                     '0100001011001001011010100010110110000001001100110111001',
                     '0011000001000000010110111110001110110110011011000100100',
                     '0010101010011111000111001001011101010101110010101000110',
                     '0101001111111011001001001111001111011100000100001001110',
                     '0011011111110101000001011001011001101101010100101001011',
                     '0000110000100000000011010000111110000011111010100011010'],
       'selector': ['1110000010111100010010100111001000011100100110011010101011010011011100011010',
                    '0011110001100111101101101111000100101110110010010111101010010011100010011000',
                    '1110010100010100011100000110100011001001001000011101111011001111100111011000',
                    '0011100011100000010001010101111010100011000101100011001011100100100110110011'],
       'lhs': ['10000010011110100111101111110011100010010100010100011100001001001111000000110011011111110111010010010110000000010100',
               '11011001001010101111101011001111000010110010010100111111010100100010011110001101010000100110111110111111001110110100',
               '01000001001100100001110111010000010001110010010001111110110100110010100101011011000010100010110001111101101001001110',
               '11000011010000011111011011101011000101011010010110110010011101111000111011011110110010110100001010111010010101111010'],
       'rhs': ['01101011110011011110101000100101011000100001001010000100001000110111000011011111111110110001101001111011011110011111',
               '01111100100001111011101011111110100011101010100001011100000111101000011011001110111010011111110010001111011100010100',
               '10011011110101001110000000111000110010010000101001011000001110010100100100110101001111000000101011100001011001000000',
               '01101010101101100000111011110100000000011001010010010000000101111100111010001011100010101100100011010110011001101000'],
       'direct': ['01101000000100001111100110110111000', '00100000110111000010001010110111100',
                  '00110000111011010010000101110011100', '00100110110000010101100111000001100'],
       'offset': '01010000000100001101100010000100111'},
 '12': {'restore': ['010110100110000000000000', '111110101010000000000000', '110111001010000000000000',
                    '101010011010000000000000', '011010010110000000000000', '011001000110000000000000',
                    '000101111010000000000000', '110011111010000000000000', '000000110000000000000000',
                    '111101111100000000000000', '110110101110000000000000', '000000000000001001101010',
                    '000000000000011101101100', '000000000001100000110110', '000000000000111101011010',
                    '000000000000100101011100', '000000000001111110010000', '000000000000101001010000',
                    '000000000000100000110000', '000000000001000011111100', '000000000001110101011100',
                    '000000000001010011101100', '000000000001101111110100', '000000000000100011110001'],
        'first': ['0001100110110010111110111001011101001000010000100111',
                  '0111000010110000101111101010111000100001100001101100',
                  '0110011010100110100101010101001010000010011010011111',
                  '0111000100001001111000100110000010000010010110100000',
                  '0100110101011100111110011011011010101100011110011111',
                  '1110111110101101101110010011010010000010100010110011',
                  '0101011001010111100111000111100000010000110011010110',
                  '1100111010010110100100010011010010000001100100000011',
                  '1101101110100000111001111100011000000110101000101111',
                  '1101001011111011001110100010000111111111011110110010',
                  '1001100111010000010000010010001110001100111011100011',
                  '0001001010111001010000011000111000111001001110110010',
                  '0010011001100111110000100000010101001001001000111100',
                  '0001111110111111101101101001101011111010101001000000',
                  '0010001001000011010110001000101110000100011011001100',
                  '1100001111011100110111001010010001101100101111111111',
                  '1001110001011111010011001111001101100100010011110110',
                  '0011000100000101101101011110010011011110100011011101',
                  '0101011110110000001101000111111110011010100100111110',
                  '1101110001001100010011010000111011010000101110100001',
                  '0011100111111000011001000000001110000110010011001011',
                  '1111011110010001101100101110111100111101100100110110',
                  '0100110011100001001100001011000000000101000000000101',
                  '0111010110001010000101011010010101110101111110011000'],
        'second': ['0101010111011001101101110111110110111100111001110100',
                   '0000101111000000000000011110001011000101000011011111',
                   '1010111000001001010110111000011001011100100010100101',
                   '1110100011000111110000011110011101110001111001000100',
                   '1000110010100100010011010111101100001101010110111010',
                   '1101101001111011011010101011000010100101001001011111',
                   '0110111100110110111100011011010111101111110111111000',
                   '0101100001000010111010111000001111111000101111000001',
                   '0011000111001001111110110110000110001101111100101010',
                   '1101010001100100011110110011101100111100010101011100',
                   '1000101000110111110100000011111100110110010111010001',
                   '0101000100011110111000111010101101011110111100100100',
                   '0010010011101000101001100110001011010111101001110111',
                   '0100110001110111010001110101010011011100100111111111',
                   '1111101001000010100100000011010101111100001001100111',
                   '0000111101110111011110010011011100000000000110011010',
                   '1000101110100111000001111101101001001100110111000111',
                   '1001011111110101001111011111000100101001011110011011',
                   '0000111010101111100100011010000011010100110111111001',
                   '1011000100110011001011101110001110000000001010100000',
                   '0000010000010101011100011110110010000111110111100000',
                   '0000001010011000011000011000110001100000111000100011',
                   '0010001001000110000011101100000101110101011111111010',
                   '0011000100110110101000000000110010110010010011110010'],
        'translate': ['0001101110101010101011110011111010111101011110000001',
                      '0111011011110101101111010011100101101000100011100000',
                      '0010011011111000010010011010111010011110000100111010',
                      '0111101111000000110101010000011110110100011110101110',
                      '0110101001011101011110001110011100010100101110100011',
                      '1100001110010101010010100010010101001110001001001001',
                      '0011111011010011001110011000010001001111010000110010',
                      '0010100000000000100111111101111111011011011000001100',
                      '0110010000000000110011011001110010100111010101010011',
                      '1101000101110000100011110111100010111001110010011100',
                      '1101100001010010101010101111000001100100100101111101',
                      '1001010000100110111101111100111011001001010100000111',
                      '1011101010111000001001111011101010001110001011000010',
                      '1001111100011011101000010001010101000100101001011001',
                      '1000110101000101000110001010111010011000110101101111',
                      '0110111100101110000010111001000110010101101111101001',
                      '1010100111000101110111100011110100110000000110000011',
                      '0101011011101011000001000111110100101011000001101110',
                      '0100110011001110010011000111001110101100010000110001',
                      '0101100000101111110100001000100010110010011100000111',
                      '0111011101110011011001110000011111111110010101111000',
                      '0100011110011110001111110101011101111101100100001011',
                      '1001100011101001011101001111111110110010111010011111',
                      '0010110100010111101011111011101001011011100001111101'],
        'selector': ['1101001000011110101100100010101100110010001010110010011001110101010111000010',
                     '1010001000000100000001010100101101110101100101101001001110100001001111101010',
                     '0100101101001001011101001010001001000100100110000101010000111101000001110010',
                     '0111111101111101000101000101101010110101111111011100101010001101100111010001'],
        'lhs': ['0011010001001001101101011011110111101011111111110011100010100000011001100010111000000010001001100011101101010011001010010',
                '0000011011101010100000110111010100111100010000010011100001000011111100101100111101010110100011000101111100000100001111011',
                '1110010010000011110000011010111110010010001101101101111011000110110111010101000110100010110001000110101001011101101011001',
                '0010011011011010111001100000111100010100110110000111110000101011011111000100100010101000111100011100010100101100011101010'],
        'rhs': ['0000001001101111011101001100011011011011111011010011010001100001111010010110010110000001100110000010000011111010001111001',
                '0111000111111010010000111100111001111000111110110101010010001111001010101010010010111011000000011011011100100011011110010',
                '0111001011011101011001000010101010101100000001110011011000101011101100001101001111100101110101101101001001111111101111010',
                '1000000110110110111101000110111001111010010111110110010101101000000010000011100000110010110000011010111100011100001011010'],
        'direct': ['01010000110111010010000100000110011', '00100000101100011110000000000011011',
                   '00100000111000010101101101000100011', '01110110111000011011100100000111011']}}

def unpack_tables(tables):
    def vector(row):
        assert set(row) <= {"0","1"}
        return list(map(int,row))
    return {k:{key:(vector(rows) if key=="offset" else [vector(row) for row in rows])
               for key,rows in data.items()} for k,data in tables.items()}


TABLES = unpack_tables(FITTED_BITS)


# ---- pins (Kirill Tymchishin V27): input V5 loaders, SDK KMX exports, compiled KMX, output KMB, widths
PINS = {'dfthcsos/angle_k_0.kmb': '5a6210db9527c43f84db9a6b97270b133f30080a14f3ea60f35cf9eafb4f8782', 'dfthcsos/angle_k_1.kmb': '80d6f1b9424c829ab5c03b3aa2ac9b579f2af8b6bdf7ae278cd0381eb125ebb8', 'dfthcsos/angle_k_10.kmb': 'be870496a70a80d4db767c119a73d528064d1ba81ad004811686177fe86afb6d', 'dfthcsos/angle_k_11.kmb': '66fe6735599b2a38b2c4aa75c9f0e29eaaf632a653146227725d859f82408d2d', 'dfthcsos/angle_k_12.kmb': 'a10d5726cd1838399d5e4cff11df56085b3dede5032b28878810c475eab9daac', 'dfthcsos/angle_k_13.kmb': '191737e1e6db685c3f2e7673e454740c91caeef9600b9a8d8fefae15fb2e420d', 'dfthcsos/angle_k_14.kmb': 'bfbe0239290ef457c634c8bbfbfe8d660797d9839bb60511b50163146401ddfb', 'dfthcsos/angle_k_2.kmb': '1ba887c0606acf2415f8f6cbde535bb39411de2b2587c8551b7cd24714a1618b', 'dfthcsos/angle_k_3.kmb': 'bf0ec36737bffce44cdf4db0001b4d01c525a99e0cb7dc5f195922d6e33db9ba', 'dfthcsos/angle_k_4.kmb': '77c33af463018eb9622bd21b53c1e0f4eaa589f079c74320dd44a454b02da651', 'dfthcsos/angle_k_5.kmb': '76f65d82d214a63beb102ee5885fe87c441f128209d3cf60da68a147af85ccf0', 'dfthcsos/angle_k_6.kmb': 'f8745e6cb7fbc02cdb728bbb33bac9c443b8279ded6494128953f9130d72d237', 'dfthcsos/angle_k_7.kmb': '47bdc9a0bdd72c624a8893e0efb9b3bb1b9b5114a61c7f7d152b9ce93796e921', 'dfthcsos/angle_k_8.kmb': '8c61b5f7b98a714f940715b76f1cf806f0a5590b805182147e6b63be6fb972b0', 'dfthcsos/angle_k_9.kmb': '3337cf741c56d4586d3860fa9290381bcbe297211388ea798f3444b52d2d8964'}
SDK15 = {'0': '5319b169c261e1cf96ea845fa72c3dbff0026b0a87048d36249b4a1b9627ade1', '1': '2e70f23b4172bb5da7883b6bc6721604f68b8ffedae2f84d9a04a09512a9bf2c', '10': 'd58a668d855ebaf70018245da19c0a36f20101a170e9503a3cd2c280af60d3d5', '11': 'e34ebed042e1001ce784dc8992cd487c53c0f5f7c0fc2f2a07a5acedf5475759', '12': '551365aa07ced2302dee5bf8aa4c494f282f6e4cc8e3034697b8fa297d46efe9', '13': '94e7cc47ec78013f0eeb7cf26d8b5a553e4dce389e4e0e3c8cc58557363ef388', '14': '45e4f59bbb4bc6bc665f2fa8e7fe18b12fe8d46f17c466146f8599bea43279d2', '2': 'db7de273b7ecf30f3becf9cea145131dbb126d2b91609a86f9fa6fa20589621c', '3': '0fc4b0a50d6c715ec83a95daf0513607451c0648bef667e2d730244528731a30', '4': '94d5feda45fa189dd6f1b0c7cc8346b2ca7c0c2f5e32c1ab4227592dbb24a37d', '5': 'cebbad7612b0bab01644405fa4448a0f026ffe3dc3ba4b7473f18f81148dfab3', '6': '66857d13af7dd27aa2d7b1e2480bab27238e896f6fd97599937b81379e5f4ca6', '7': '144df71479596a9d98c488feb84813d066dfd0d71ae7ab2cd120566a2911256b', '8': '10798a22df9aa1c4f1941aad5de8aeaa47478721aa13775aa8a30b5910886f65', '9': '884837116dfbfce19657fe00e89718ee0baef36dea5818d3280901e7878caecf'}
OPTIMIZED15 = {'0': '5ab732a0f675a858d3ec94cbe2d9ff19d4ceb6d13c47ab7e42f2075c3924d20c', '1': 'd3502037e63758154fdb93ae0961c40f3187d88dcb8abffba015b76b257e7763', '2': '0ae6437ca2a315517da354175be09a38ca8e0648b195b80fffb44f791764b5b1', '3': '32fa51ddfc996b86e3082bfd9a2cbe400bbdd729330a1fa78d430b9f2916f09a', '4': '26de3eb766fda863f2f405b438aa16e1fd7149ae6c86d450e38e89260800efda', '5': '670795c9271cecb49980556a0771bdeeeb875e2da83cadb45829952eba47c309', '6': '6a009a30238baddef54870dc8d981f554940caf5b8d427bb279aa78d5a77432a', '7': '546f643961065c44b0abb2da2d98eea7ec37bb05d827a6cae56e26f021aa265c', '8': '446006602468b22900350816cda09be00fda891921bd3ece216c11eaf204cb51', '9': '0cfb5c4c647eda660100356c83e7e77e822187d0bee2f96ac687aa5e92f245b0', '10': '48de9f62a4403797dbfd4c1a57c977e9347044e74ee6952e32d4074c2c21f17c', '11': '3a35445d525387070df971bc14fbd43e9fa82f91e754927be9cd9655e54a2376', '12': '855bb3796417039dfa66ed12a74d3b37648568cbc862ff0658f034c07bc4030b', '13': '50835f962b77f7c6e69fbf127b8e4d87adc00fff123e0af424c6c29b63b3dae2', '14': 'a7f28e5dc73c0e996df8bec4cf0187724747ac90d089681ee0eaa302563e2401'}
OUTPUTS = {'dfthcsos/angle_k_0.kmb': 'd15f5d0be52f128f940ec1477cebc3e9f70774e0adff0392b29d6abcaa96c6f1', 'dfthcsos/angle_k_1.kmb': 'cc96d6dc60e965dab11b482dab8a6d95250731c7ed05e055a9cf5af121cc36ab', 'dfthcsos/angle_k_10.kmb': 'd3134533aedc61a2cb265ba75ab238aed17274c4db8346eb3f81ff80a2427319', 'dfthcsos/angle_k_11.kmb': 'cf6b072fdcaa4f2060ca18082461cc6bbe2f6c3d93c6ab098c7a784a88d83682', 'dfthcsos/angle_k_12.kmb': 'e636005cd1b1e8bde1b482a7c5ef81a3abfe1e8986847efe5b11baeade93bd69', 'dfthcsos/angle_k_13.kmb': 'fcad759b75eb2c52397b8416015a8a5982783d6f0314e9c0eeda4f240ba916eb', 'dfthcsos/angle_k_14.kmb': '5d2651f3e403a62e2447fec9284155e063e0d96e56704a90649de1021b373dba', 'dfthcsos/angle_k_2.kmb': '26ec1188a84423ed7729158cb3989de73dc73e051a81ba9962a32dc3ae61fa6d', 'dfthcsos/angle_k_3.kmb': 'f57c0715f8e7c9cc96d58d76d24219ceb58d14b2995d7b580c48b26289eeb8a8', 'dfthcsos/angle_k_4.kmb': 'a25b751cdbbbe49e4cc4bf3209f6a64f13c43fcf485af608ad319ba5a4f0deaf', 'dfthcsos/angle_k_5.kmb': 'cdc41c39c6b7ae08d44df4832ba43155686fdee6883593e07895c3428089f79e', 'dfthcsos/angle_k_6.kmb': '38cdaa9a22cf07e5093e235364dd06a7bef34e7554cf17d3e0b8cee55cc77407', 'dfthcsos/angle_k_7.kmb': '737ee23dbeac0581319f2470ee6a20d61ba92df02da46f9a70706f189e1dd903', 'dfthcsos/angle_k_8.kmb': 'f283ebf12bbf226913551297d18e66a389ceb136fe25f35d33066e323bb3706d', 'dfthcsos/angle_k_9.kmb': 'd4b2a37a6e32909db94c1fbb5b9e50e5414676aa42d9945afcb2416a2b827ae5'}
EXPECTED_WIDTHS = [128, 128, 127, 127, 127, 128, 127, 128, 127, 128, 128, 128, 127, 128, 128]


# ------------------------------------------------------------------------------------------ OpenSalt entry point

def _sha(p):
    import hashlib
    from pathlib import Path
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def input_matches(d):
    """True when folder ``d`` holds exactly the 15 pinned V5 loaders (the compiler's only legal input)."""
    from pathlib import Path
    d = Path(d)
    return all((d / f'angle_k_{k}.kmb').is_file() and _sha(d / f'angle_k_{k}.kmb') == PINS[f'dfthcsos/angle_k_{k}.kmb']
               for k in range(15))


def cmd_chem_selector(a):
    """Rebuild the 15 loaders of chemistry folder ``dir`` into ``out`` (factor file and other files copied).

    Refuses unless all 15 input loaders are the pinned V5 set. Each step (SDK KMX export, compiled KMX, repacked
    KMB) is compared with Kirill Tymchishin's published SHA-256; a mismatch on the KMX export (another kickmix build)
    is reported, and the output still has to pass the official verifier in the guarded stage."""
    import shutil
    import time
    from pathlib import Path
    import kickmix as km
    src, out = Path(a['dir']), Path(a['out'])
    if not input_matches(src):
        raise ValueError('chem_selector needs the pinned Atakan Aldemir V5 loaders (angle_k_0 5a6210db...)')
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(src, out, ignore=shutil.ignore_patterns('angle_k_*'))
    work = out / '_kmx'
    work.mkdir()
    rows, t0 = [], time.monotonic()
    for k in range(15):
        name = f'angle_k_{k}.kmb'
        c = km.Circuit.from_file(str(src / name), format='kmb')
        kx = work / f'src_{k}.kmx'
        c.to_file(str(kx), format='kmx')
        text = kx.read_text()
        if str(k) in TABLES:
            cand, st = reduce_stored(text, k, TABLES[str(k)])
        else:
            cand, st = optimize_angle(text, k)
        ox = work / f'opt_{k}.kmx'
        ox.write_text(cand)
        km.Circuit.from_file(str(ox), format='kmx').to_file(str(out / name), format='kmb')
        rows.append(dict(batch=k, sdk=_sha(kx) == SDK15[str(k)], kmx=_sha(ox) == OPTIMIZED15[str(k)],
                         kmb=_sha(out / name) == OUTPUTS[f'dfthcsos/{name}'], ccx_before=st['before']['CCX'],
                         ccx=st['after']['CCX'], ops_before=st['source'], ops=st['compiled']))
    shutil.rmtree(work)
    return dict(out=str(out), match=all(r['kmb'] for r in rows), rows=rows,
                ccx_before=sum(r['ccx_before'] for r in rows), ccx=sum(r['ccx'] for r in rows),
                ops_before=sum(r['ops_before'] for r in rows), ops=sum(r['ops'] for r in rows),
                seconds=round(time.monotonic() - t0, 1))
