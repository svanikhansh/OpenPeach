"""OpenPeach dqi stage: guarded, verifier-checked rewrites of a DQI decoder in KMX text form.

Run inside the notebook's kickmix subprocess (CPython 3.13 + the competition kickmix.so). The notebook calls

    cmd_dqi_optimize({'tony_dir': ..., 'out': '.../dqi_candidate.kmb', 'budget_s': 1800,
                      'width': True, 'reverse': True, 'gf_mul': True})
    cmd_dqi_compact_qubits({'src': 'any_dqi.kmb|.kmx', 'out': '.../dqi_compact.kmb'})

and must still run the official verifier on any candidate written here: these passes only promise a
cheaper *static* circuit with the same semantics; the notebook keeps it only if the verifier passes with
0 failures and the verified cost strictly drops.

Passes (see docs/stage_dqi.md for the measurements behind each one):

* width (a)   Sound qubit renaming. Every non-register qubit's timeline is split into segments at
              unconditional R/HMR (after which the qubit is provably |0>); the segments are re-packed onto
              the fewest physical qubits by interval colouring. Register qubits stay whole. No R is added
              and no segment relies on a qubit being |0> other than right after R/HMR or at the start.
* reverse (b) Exact measurement-based uncompute. A symbolic (XOR-hash) model of the whole circuit finds
              every CCX whose target holds exactly the AND of its controls (under the same classical
              condition), i.e. a pure uncompute. Each one becomes HMR + classically conditioned CZ (0 Toffoli).
* gf_mul (c)  Census of Toffoli blocks between measurements (analysis only; no formula search here).

Credits: the DQI decoder source is Tony Li's Apache-2.0 generator for the 32.85306 package (decoder stages
recovered as native KMX; D16 substitutions; lambda selector), building on Youich Wada's two-window and coset
work. This module re-uses Tony's build.py/arithmetic.py/selector.py unchanged, by import.
Licence: Apache-2.0.
"""
from __future__ import annotations

import bisect
import hashlib
import heapq
import importlib.util
import json
import os
import platform
import random
import re
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve()
COMP = Path(os.environ.get('VQCC_COMP') or (_HERE.parents[2] / 'data' / 'competition'))
if str(COMP / 'verifiers') not in sys.path:
    sys.path.insert(0, str(COMP / 'verifiers'))
if platform.system() == 'Linux' and (COMP / 'kickmix').is_dir() and str(COMP / 'kickmix') not in sys.path:
    sys.path.insert(0, str(COMP / 'kickmix'))

_QTOK = re.compile(rb'\bq(\d+)\b')
_ZEROING = (b'R', b'HMR')
_TOFFOLI_OPS = (b'CCX', b'CCZ', b'CSWAP')
_SKIP = (b'INFO_TAG', b'DEBUG_PRINT', b'REGISTER')


def _log(msg):
    print(f'[stage_dqi] {msg}', file=sys.stderr, flush=True)


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for blk in iter(lambda: f.read(1 << 20), b''):
            h.update(blk)
    return h.hexdigest()


def _split(line):
    """(op, args, cond_bit_token_or_None) for one KMX line."""
    p = line.split()
    if not p:
        return b'', [], None
    if len(p) >= 3 and p[-2] == b'if':
        return p[0], p[1:-2], p[-1]
    if p[0] in (b'PUSH_CONDITION',) and len(p) == 3:
        return p[0], [], p[2]
    return p[0], p[1:], None


# ----------------------------------------------------------------------------------- sources

def to_kmx(src, work_dir):
    """Return a .kmx path for `src` (.kmx returned as is; .kmb converted with kickmix)."""
    src = Path(src)
    if src.suffix == '.kmx':
        return src
    import kickmix as km
    dst = Path(work_dir) / (src.stem + '.kmx')
    km.Circuit.from_file(str(src), format='kmb').to_file(str(dst), format='kmx')
    return dst


def assemble_tony(tony_dir, out_kmx):
    """Write Tony Li's release dqi (D16 variant) as KMX; returns stage bounds [(name, first, end_line)].

    Uses Tony's own build.py functions; only the kickmix SHA check of build.main() is skipped, because the
    assembled text is what we edit. Assembling Tony's build with the competition kickmix reproduces his
    release SHA-256 4b572141...e77d52 (checked on the macOS wheel too)."""
    tony_dir = Path(tony_dir).resolve()
    sys.dont_write_bytecode = True
    old = list(sys.path)
    sys.path.insert(0, str(tony_dir))
    try:
        for name in ('arithmetic', 'selector'):
            sys.modules.pop(name, None)
        spec = importlib.util.spec_from_file_location('_tony_build', tony_dir / 'build.py')
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
    finally:
        sys.path[:] = old

    class _Counting:
        def __init__(self, f):
            self.f, self.n = f, 0

        def write(self, b):
            self.f.write(b)
            self.n += b.count(b'\n')

        def writelines(self, lines):
            for x in lines:
                self.write(x)

    bounds = []
    with open(out_kmx, 'wb') as f:
        st = _Counting(f)
        for stage in json.loads((tony_dir / 'stages.json').read_text()):
            parts = stage['d16'] if 'field' in stage else [stage]
            for part in parts:
                a = st.n
                if 'product' in part:
                    build.emit_product(st, tony_dir / part['product'])
                    name = part['product']
                elif 'kmx' in part:
                    build.append_native(st, part['kmx'])
                    name = part['kmx']
                else:
                    name = part['generate']
                    if name == 'lambda_selector':
                        build.emit_selector(st)
                    elif name == 'lambda_phase':
                        build.emit_lambda_phase(st)
                    elif name == 'restore_gauges':
                        build.gauges(build.Classical(st), restore=True)
                    else:
                        raise ValueError(f'unknown stage {part}')
                bounds.append((name, a, st.n))
    return bounds


# ----------------------------------------------------------------------------------- (a) width

def scan_segments(kmx):
    """One pass over a KMX file. Returns dict with

    pinned      sorted register qubits (kept whole: their value is input/output)
    segments    list of (start_line, end_line, qubit, k) for every other qubit: segment k of `qubit` is live
                from its first touch after a proven |0> point up to and including the unconditional R/HMR
                that zeroes it (end_line = n_lines if never zeroed again).
    n_lines, num_qubits (max index + 1), toffoli_static (CCX + CCZ + CSWAP), r_ops, hmr_ops."""
    pinned = set()
    open_start = {}
    seg_count = {}
    segments = []
    depth = 0
    maxq = -1
    tof = r_ops = hmr_ops = r_cond = 0
    i = -1
    with open(kmx, 'rb') as f:
        for i, line in enumerate(f):
            op = line[:line.find(b' ')] if b' ' in line else line.strip()
            if op == b'APPEND_TO_REGISTER':
                p = line.split()
                if p[1][:1] == b'q':
                    q = int(p[1][1:])
                    pinned.add(q)
                    maxq = max(maxq, q)
                continue
            if op in _SKIP:
                continue
            if op == b'PUSH_CONDITION':
                depth += 1
                continue
            if op == b'POP_CONDITION':
                depth -= 1
                continue
            if b'q' not in line:
                continue
            qs = [int(x) for x in _QTOK.findall(line)]
            if op in _TOFFOLI_OPS:
                tof += 1
            for q in qs:
                if q > maxq:
                    maxq = q
                if q not in pinned and q not in open_start:
                    open_start[q] = i
            if op in _ZEROING:
                cond = depth > 0 or b' if ' in line
                if op == b'R':
                    r_ops += 1
                    r_cond += cond
                else:
                    hmr_ops += 1
                q = qs[0]
                if not cond and q not in pinned:
                    k = seg_count.get(q, 0)
                    segments.append((open_start.pop(q), i, q, k))
                    seg_count[q] = k + 1
    n = i + 1
    for q, s in open_start.items():
        segments.append((s, n, q, seg_count.get(q, 0)))
    segments.sort()
    return dict(pinned=sorted(pinned), segments=segments, n_lines=n, num_qubits=maxq + 1,
                toffoli_static=tof, r_ops=r_ops, r_ops_conditional=r_cond, hmr_ops=hmr_ops)


def colour_segments(scan):
    """Interval colouring (optimal for interval graphs). Returns (mapping {(qubit, k): new}, new_num_qubits,
    peak_live). Register qubits get 0..P-1 in their original order; segments get P.. lowest free index."""
    pinned = scan['pinned']
    base = {q: j for j, q in enumerate(pinned)}
    free = []
    nxt = len(pinned)
    busy = []  # (end_line, index)
    mapping = {}
    peak = 0
    for s, e, q, k in scan['segments']:
        while busy and busy[0][0] < s:  # zeroing op at line end < s: physical is |0> again
            _, idx = heapq.heappop(busy)
            heapq.heappush(free, idx)
        idx = heapq.heappop(free) if free else nxt
        if idx == nxt:
            nxt += 1
        mapping[(q, k)] = idx
        heapq.heappush(busy, (e, idx))
        peak = max(peak, len(busy))
    return mapping, base, max(nxt, len(pinned)), len(pinned) + peak


def live_profile(scan, buckets=None):
    """Peak number of simultaneously live qubits (registers + live segments); optional per-range peaks."""
    ev = []
    for s, e, _, _ in scan['segments']:
        ev.append((s, 1))
        ev.append((e + 1, -1))
    ev.sort(key=lambda x: (x[0], x[1]))  # releases before acquisitions at the same line
    P = len(scan['pinned'])
    marks = sorted(buckets or [], key=lambda b: b[1])
    starts = [b[1] for b in marks]
    cur = peak = 0
    rng_peak = {}
    for pos, d in ev:
        cur += d
        peak = max(peak, cur)
        if marks and d > 0:
            j = bisect.bisect_right(starts, pos) - 1
            if j >= 0:
                name = marks[j][0]
                rng_peak[name] = max(rng_peak.get(name, 0), cur + P)
    out = dict(peak_live=peak + P, registers=P)
    if marks:
        out['per_stage_peak'] = rng_peak
    return out


def rewrite_qubits(src, dst, mapping, base):
    """Stream `src` to `dst`, renaming each qubit token by its current segment."""
    cur = {}
    depth = 0

    def ren(q, i):
        if q in base:
            return base[q]
        return mapping[(q, cur.get(q, 0))]

    with open(src, 'rb') as f, open(dst, 'wb') as g:
        for i, line in enumerate(f):
            if b'q' not in line or line.startswith(b'INFO_TAG') or line.startswith(b'DEBUG_PRINT'):
                if line.startswith(b'PUSH_CONDITION'):
                    depth += 1
                elif line.startswith(b'POP_CONDITION'):
                    depth -= 1
                g.write(line)
                continue
            new = _QTOK.sub(lambda m: b'q%d' % ren(int(m.group(1)), i), line)
            g.write(new)
            op = line.split(None, 1)[0]
            if op in _ZEROING and depth == 0 and b' if ' not in line:
                q = int(_QTOK.search(line).group(1))
                if q not in base:
                    cur[q] = cur.get(q, 0) + 1


def compact_qubits_kmx(src, dst, force=False):
    """Width pass on a KMX file. Writes dst only if it saves qubits (or force). Returns a report dict."""
    t0 = time.monotonic()
    sc = scan_segments(src)
    mapping, base, new_n, peak = colour_segments(sc)
    rep = dict(qubits_before=sc['num_qubits'], qubits_after=new_n, peak_live=peak,
               registers=len(sc['pinned']), segments=len(sc['segments']),
               toffoli_static=sc['toffoli_static'], r_ops=sc['r_ops'],
               r_ops_conditional=sc['r_ops_conditional'], hmr_ops=sc['hmr_ops'])
    rep['changed'] = new_n < sc['num_qubits']
    if rep['changed'] or force:
        rewrite_qubits(src, dst, mapping, base)
    rep['seconds'] = round(time.monotonic() - t0, 1)
    return rep


# ----------------------------------------------------------------------------------- (b) exact MBU

def find_exact_uncomputes(kmx, seed=12345, max_report=None):
    """Symbolic XOR-hash model of a KMX circuit. Returns (lines, info): `lines` are the CCX that act on a
    target holding exactly AND(controls, active classical conditions), i.e. after the gate the target is
    |0> on every branch. Values are 96-bit hashes of GF(2) polynomials: XOR is exact; each distinct product
    of factor values gets a fresh random symbol (x*x = x, x*0 = 0, x*1 = x). Anything not modelled exactly
    (conditional R/HMR/BIT_STORE) gets a fresh opaque symbol, so the model can miss uncomputes but never
    invents one (up to a 2^-96 hash collision)."""
    rnd = random.Random(seed)
    R = lambda: rnd.getrandbits(96)  # noqa: E731
    ONE = R()
    qv = {}
    bv = {}
    prod = {}

    def P(factors):
        f = set()
        for x in factors:
            if x == 0:
                return 0
            if x != ONE:
                f.add(x)
        if not f:
            return ONE
        if len(f) == 1:
            return next(iter(f))
        key = tuple(sorted(f))
        h = prod.get(key)
        if h is None:
            h = prod[key] = R()
        return h

    stack = []
    found = []
    n_ccx = n_fresh = 0
    with open(kmx, 'rb') as fh:
        for i, line in enumerate(fh):
            op, args, c = _split(line)
            if op == b'APPEND_TO_REGISTER':
                if args[0][:1] == b'q':
                    qv[int(args[0][1:])] = R()
                else:
                    bv[int(args[0][1:])] = R()
                continue
            if op in _SKIP or not op:
                continue
            if op == b'PUSH_CONDITION':
                stack.append(bv.get(int(c[1:]), 0))
                continue
            if op == b'POP_CONDITION':
                stack.pop()
                continue
            conds = stack + [bv.get(int(c[1:]), 0)] if c is not None else stack
            if op == b'CX':
                a, t = int(args[0][1:]), int(args[1][1:])
                qv[t] = qv.get(t, 0) ^ (P([qv.get(a, 0)] + conds) if conds else qv.get(a, 0))
            elif op == b'CCX':
                a, b, t = (int(x[1:]) for x in args)
                h = P([qv.get(a, 0), qv.get(b, 0)] + conds)
                tv = qv.get(t, 0)
                n_ccx += 1
                n_fresh += tv == 0
                if h != 0 and tv == h:
                    found.append(i)
                qv[t] = tv ^ h
            elif op == b'X':
                t = int(args[0][1:])
                qv[t] = qv.get(t, 0) ^ (P(conds) if conds else ONE)
            elif op == b'SWAP':
                a, b = int(args[0][1:]), int(args[1][1:])
                va, vb = qv.get(a, 0), qv.get(b, 0)
                if conds:
                    d = P([va ^ vb] + conds)
                    qv[a], qv[b] = va ^ d, vb ^ d
                else:
                    qv[a], qv[b] = vb, va
            elif op == b'CSWAP':
                c0, a, b = (int(x[1:]) for x in args)
                va, vb = qv.get(a, 0), qv.get(b, 0)
                d = P([va ^ vb, qv.get(c0, 0)] + conds)
                qv[a], qv[b] = va ^ d, vb ^ d
            elif op == b'HMR':
                t, b = int(args[0][1:]), int(args[1][1:])
                bv[b] = R()
                qv[t] = R() if conds else 0
            elif op == b'R':
                t = int(args[0][1:])
                qv[t] = R() if conds else 0
            elif op == b'BIT_INVERT':
                b = int(args[0][1:])
                bv[b] = bv.get(b, 0) ^ (P(conds) if conds else ONE)
            elif op == b'BIT_STORE0':
                b = int(args[0][1:])
                bv[b] = R() if conds else 0
            elif op == b'BIT_STORE1':
                b = int(args[0][1:])
                bv[b] = R() if conds else ONE
            elif op in (b'Z', b'CZ', b'CCZ', b'NEG'):
                pass
            else:
                raise ValueError(f'unsupported op {op!r} at line {i}')
    return found, dict(ccx=n_ccx, ccx_fresh_target=n_ccx and n_fresh, exact_uncomputes=len(found),
                       products=len(prod))


def apply_mbu(src, dst, lines):
    """Replace each listed CCX by HMR on its target + CZ on its controls conditioned on the outcome.
    Uses one fresh scratch bit (index = max bit index + 1). Inline `if b` conditions become a
    PUSH/POP block so the CZ only reads an outcome measured in the same branch."""
    todo = set(lines)
    maxb = -1
    btok = re.compile(rb'\bb(\d+)\b')
    with open(src, 'rb') as f:
        for line in f:
            if b'b' in line and not line.startswith(b'INFO_TAG'):
                for m in btok.findall(line):
                    v = int(m)
                    if v > maxb:
                        maxb = v
    sb = b'b%d' % (maxb + 1)
    with open(src, 'rb') as f, open(dst, 'wb') as g:
        for i, line in enumerate(f):
            if i in todo:
                op, args, c = _split(line)
                assert op == b'CCX', line
                a, b, t = args
                body = b'HMR %s %s\nCZ %s %s if %s\n' % (t, sb, a, b, sb)
                if c is not None:
                    body = b'PUSH_CONDITION if %s\n' % c + body + b'POP_CONDITION\n'
                g.write(body)
            else:
                g.write(line)
    return dict(replaced=len(todo), scratch_bit=sb.decode())


# ----------------------------------------------------------------------------------- (c) GF-mul census

def toffoli_blocks(kmx, min_size=20):
    """Group CCX into blocks separated by HMR/R/CCZ. Returns a histogram {(size): [count, toffolis,
    conditional_count]} for blocks of at least `min_size` Toffolis."""
    hist = {}
    n = 0
    cond = False
    depth = 0

    def close():
        nonlocal n, cond
        if n >= min_size:
            h = hist.setdefault(n, [0, 0, 0])
            h[0] += 1
            h[1] += n
            h[2] += cond
        n, cond = 0, False

    with open(kmx, 'rb') as f:
        for line in f:
            if line.startswith(b'CCX'):
                n += 1
                cond = cond or depth > 0 or b' if ' in line
            elif line.startswith(b'HMR') or line.startswith(b'R ') or line.startswith(b'CCZ'):
                close()
            elif line.startswith(b'PUSH'):
                depth += 1
            elif line.startswith(b'POP'):
                depth -= 1
    close()
    return {str(k): v for k, v in sorted(hist.items(), key=lambda kv: -kv[1][1])}


# ----------------------------------------------------------------------------------- Dec 22 analyses
# Stage 1 (inverse search), Stage 2 (position loop) and Stage 3 (failure budget) of docs/stage_dqi.md.
# Analysis only: none of these rewrites the circuit.

def _gf2_rank(vectors):
    """Rank over GF(2) of int bit-vectors."""
    piv = {}
    for v in vectors:
        while v:
            h = v.bit_length() - 1
            if h in piv:
                v ^= piv[h]
            else:
                piv[h] = v
                break
    return len(piv)


def block_operand_spans(kmx, min_ccx=5, start=0, end=None):
    """Per Toffoli block (maximal CCX/CX/X/SWAP run with no measurement, reset, condition or CCZ), the GF(2) rank
    of the left-control forms (rL), the right-control forms (rR), and of their union (rU), as linear forms in the
    qubit values at the block start. A field inversion by exponentiation (Itoh-Tsujii, x^(2^i) * x^(2^j)) or by
    a tower norm shows up as a block of many Toffolis whose union rank is at most one word (12, or 6 bits).
    Returns a list of dicts (start, end, n, rL, rR, rU)."""
    form = {}
    nv = [0]
    out = []
    cur = None

    def get(q):
        v = form.get(q)
        if v is None:
            v = form[q] = 1 << nv[0]
            nv[0] += 1
        return v

    def close(i):
        nonlocal cur
        if cur and cur['n'] >= min_ccx:
            out.append(dict(start=cur['start'], end=i, n=cur['n'], rL=_gf2_rank(cur['L']), rR=_gf2_rank(cur['R']),
                            rU=_gf2_rank(cur['L'] + cur['R'])))
        cur = None
        form.clear()
        nv[0] = 0

    i = -1
    with open(kmx, 'rb') as f:
        for i, line in enumerate(f):
            if i < start:
                continue
            if end is not None and i >= end:
                break
            op, args, c = _split(line)
            if not op or op in _SKIP or op in (b'Z', b'CZ', b'APPEND_TO_REGISTER') or op.startswith(b'BIT_'):
                continue
            if c is not None or op not in (b'CX', b'X', b'SWAP', b'CCX'):
                close(i)
                continue
            if op == b'CX':
                a, t = int(args[0][1:]), int(args[1][1:])
                form[t] = get(t) ^ get(a)
            elif op == b'X':
                get(int(args[0][1:]))
            elif op == b'SWAP':
                a, b = int(args[0][1:]), int(args[1][1:])
                fa, fb = get(a), get(b)
                form[a], form[b] = fb, fa
            else:
                a, b, t = (int(x[1:]) for x in args)
                if cur is None:
                    cur = dict(n=0, L=[], R=[], start=i)
                cur['n'] += 1
                cur['L'].append(get(a))
                cur['R'].append(get(b))
                form[t] = 1 << nv[0]   # target becomes a fresh (nonlinear) value
                nv[0] += 1
    close(i + 1)
    return out


def single_word_blocks(spans, word=12, min_ccx=10):
    """Blocks with at least `min_ccx` Toffolis whose operands live in one `word`-bit space (rU <= word), split
    into self-products (left and right spans overlap: x^a * x^b, the exponentiation signature) and products
    of two disjoint halves (rL + rR == rU)."""
    sel = [s for s in spans if s['n'] >= min_ccx and s['rU'] <= word]
    return dict(blocks=len(sel), toffolis=sum(s['n'] for s in sel),
                self_products=[s for s in sel if s['rL'] + s['rR'] > s['rU']],
                disjoint_products=[s for s in sel if s['rL'] + s['rR'] == s['rU']])


def ccx_between_ccz(kmx, start=0, end=None):
    """Histogram {CCX count between consecutive CCZ: occurrences}, plus the CCX before the first and after the
    last CCZ in [start, end). In Tony's position loop every position is one CCZ (the phase) preceded by its
    zero-test chain."""
    hist = {}
    n = before = 0
    seen = False
    with open(kmx, 'rb') as f:
        for i, line in enumerate(f):
            if i < start:
                continue
            if end is not None and i >= end:
                break
            if line.startswith(b'CCX'):
                n += 1
            elif line.startswith(b'CCZ'):
                if seen:
                    hist[n] = hist.get(n, 0) + 1
                else:
                    before, seen = n, True
                n = 0
    return dict(hist=hist, ccx_before_first_ccz=before, ccx_after_last_ccz=n if seen else 0,
                ccz=sum(hist.values()) + seen)


def gate_activity(kmx, shots=1024, seed=4242, m=None, n=None, degree=None, weights=None, snaps=()):
    """Bit-packed value simulation of a dqi KMX on `shots` inputs drawn like the verifier's (error weight k with
    probability w_k^2, uniform positions and values, uniform MBUC words). `weights` (an int array) overrides k
    per shot, e.g. a stratified sweep over k. Returns dict(rec=[(line, executed, active)] for every CCX/CCZ/CSWAP,
    masks={line: active shot bitmask} for gates active on fewer than shots/32 shots, weights, snaps={line: values}).
    executed = shots where the gate's classical condition holds (what the verifier counts); active = shots where
    the gate changes its target (CCX/CSWAP) or applies its phase (CCZ). A gate never active is a no-op on that
    sample; it can be cut only with a proof that it stays inactive (see docs/stage_dqi.md, Stage 3)."""
    import numpy as np
    import kickmix as km
    from dqi import verify_submission_dqi as DV
    kw = {k: v for k, v in dict(m=m, n=n, degree=degree).items() if v is not None}
    spec = DV.ProblemSpecDQI.benchmark_instance(num_shots=shots, **kw)
    tab = DV.FieldTables(km.GF2Field(spec.degree))
    rng = np.random.default_rng(seed)
    if weights is None:
        wp = DV.optimal_dqi_weights(spec.m, spec.max_errors, spec.degree, spec.r) ** 2
        weights = rng.choice(len(wp), size=shots, p=wp / wp.sum())
    weights = np.asarray(weights)
    mbuc = rng.integers(0, (1 << spec.degree) - 1, size=(shots, spec.m), endpoint=True, dtype=np.int64)
    synd = np.zeros((shots, spec.n), dtype=np.int64)
    rows = np.arange(1, spec.n + 1, dtype=np.int64)[:, None]
    for s in range(shots):
        k = int(weights[s])
        if k:
            pos = rng.choice(spec.m, size=k, replace=False)
            vals = rng.integers(1, (1 << spec.degree) - 1, size=k, endpoint=True, dtype=np.int64)
            exps = (tab.log[vals][None, :] + rows * pos[None, :]) % tab.order
            synd[s] = np.bitwise_xor.reduce(tab.antilog[exps], axis=1)
    sbits, ebits = DV.to_bits(synd, spec.degree), DV.to_bits(mbuc, spec.degree)

    def pack(row):
        return int.from_bytes(np.packbits(row[::-1].astype(np.uint8)).tobytes(), 'big')

    full = (1 << shots) - 1
    rnd = random.Random(seed + 1)
    qv, bv, regs, rname = {}, {}, {}, {}
    rec, masks, snap_out = [], {}, {}
    snaps = set(snaps)
    stack, cur, popc = [], full, int.bit_count
    loaded = False
    with open(kmx, 'rb') as f:
        for i, line in enumerate(f):
            if i in snaps:
                snap_out[i] = dict(qv)
            p = line.split()
            if not p:
                continue
            op = p[0]
            if op == b'APPEND_TO_REGISTER':
                regs.setdefault(p[2], []).append(p[1])
                continue
            if op == b'REGISTER':
                rname[p[1]] = p[2].strip(b'"').decode()
                continue
            if op in (b'INFO_TAG', b'DEBUG_PRINT'):
                continue
            if not loaded:
                for r, toks in regs.items():
                    nm = rname[r]
                    k = int(nm[1:])
                    for j, tok in enumerate(toks):
                        if nm[0] == 'S':
                            qv[int(tok[1:])] = pack(sbits[k * spec.degree + j])
                        else:
                            bv[int(tok[1:])] = pack(ebits[k * spec.degree + j])
                loaded = True
            if op == b'PUSH_CONDITION':
                stack.append(cur)
                cur &= bv.get(int(p[2][1:]), 0)
                continue
            if op == b'POP_CONDITION':
                cur = stack.pop()
                continue
            msk = cur
            if len(p) >= 3 and p[-2] == b'if':
                msk &= bv.get(int(p[-1][1:]), 0)
                p = p[:-2]
            if op.startswith(b'BIT_'):
                b = int(p[1][1:])
                if op == b'BIT_INVERT':
                    bv[b] = bv.get(b, 0) ^ msk
                elif op == b'BIT_STORE0':
                    bv[b] = bv.get(b, 0) & ~msk
                elif op == b'BIT_STORE1':
                    bv[b] = bv.get(b, 0) | msk
                continue
            q = [int(x[1:]) for x in p[1:] if x[:1] == b'q']
            act = None
            if op == b'CX':
                qv[q[1]] = qv.get(q[1], 0) ^ (qv.get(q[0], 0) & msk)
            elif op == b'CCX':
                act = qv.get(q[0], 0) & qv.get(q[1], 0) & msk
                qv[q[2]] = qv.get(q[2], 0) ^ act
            elif op == b'CCZ':
                act = qv.get(q[0], 0) & qv.get(q[1], 0) & qv.get(q[2], 0) & msk
            elif op == b'X':
                qv[q[0]] = qv.get(q[0], 0) ^ msk
            elif op == b'HMR':
                b = int(p[2][1:])
                bv[b] = (bv.get(b, 0) & ~msk) | (rnd.getrandbits(shots) & msk)
                qv[q[0]] = qv.get(q[0], 0) & ~msk
            elif op == b'R':
                qv[q[0]] = qv.get(q[0], 0) & ~msk
            elif op == b'SWAP':
                va, vb = qv.get(q[0], 0), qv.get(q[1], 0)
                d = (va ^ vb) & msk
                qv[q[0]], qv[q[1]] = va ^ d, vb ^ d
            elif op == b'CSWAP':
                va, vb = qv.get(q[1], 0), qv.get(q[2], 0)
                act = qv.get(q[0], 0) & msk
                d = (va ^ vb) & act
                qv[q[1]], qv[q[2]] = va ^ d, vb ^ d
            elif op in (b'Z', b'CZ', b'NEG'):
                pass
            else:
                raise ValueError(f'unsupported op {op!r} at line {i}')
            if act is not None:
                pa = popc(act)
                rec.append((i, popc(msk), pa))
                if 0 < pa and pa * 32 < shots:
                    masks[i] = act
    return dict(rec=rec, masks=masks, weights=weights, shots=shots, snaps=snap_out)


def activity_summary(act):
    """Mean executed / active Toffoli-like gates per shot, and the never-active gates (count, executed/shot)."""
    s = act['shots']
    dead = [r for r in act['rec'] if r[2] == 0 and r[1] > 0]
    return dict(shots=s, gates=len(act['rec']), executed_per_shot=sum(r[1] for r in act['rec']) / s,
                active_per_shot=sum(r[2] for r in act['rec']) / s, never_active=len(dead),
                never_active_executed_per_shot=sum(r[1] for r in dead) / s)


# ----------------------------------------------------------------------------------- simulation check

def smoke_check(path, shots=256, seed=1, m=None, n=None, degree=None):
    """Simulate `path` on `shots` verifier-distributed inputs (no Clopper-Pearson gate). Returns failures and
    mean executed Toffolis. Cheap screen before the official verifier (full size: ~30 s per 64 shots)."""
    import numpy as np
    import kickmix as km
    from dqi import verify_submission_dqi as DV
    path = str(path)
    c = km.Circuit.from_file(path, format='kmx' if path.endswith('.kmx') else 'kmb')
    kw = {k: v for k, v in dict(m=m, n=n, degree=degree).items() if v is not None}
    spec = DV.ProblemSpecDQI.benchmark_instance(num_shots=shots, **kw)
    s_q, e_b, anc = DV.validate_registers(c, spec)
    rng = np.random.default_rng(seed)
    synd, mbuc, ph = DV.sample_shots(spec, DV.FieldTables(km.GF2Field(spec.degree)), rng, shots)
    sim = km.Simulator(batch_size=shots, seed=seed + 1, counting_operations=True)
    sim.use_same_registers_as(c)
    inp = DV.to_bits(synd, spec.degree)
    sim.write_across_shots(km.array(s_q), inp)
    sim.write_across_shots(km.array(e_b), DV.to_bits(mbuc, spec.degree))
    sim.do(c)
    val = (sim.read_across_shots(km.array(s_q)) ^ inp).any(0)
    if len(anc):
        val |= sim.read_across_shots(anc).any(0)
    phase = (sim.read_phase_flipped_across_shots() ^ ph) & ~val
    return dict(shots=shots, value_errors=int(val.sum()), phase_errors=int(phase.sum()),
                mean_toffolis=sim.operation_statistics().num_toffoli_like / shots, qubits=c.num_qubits)


def _finish(kmx, out):
    import kickmix as km
    c = km.Circuit.from_file(str(kmx), format='kmx')
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    c.to_file(str(out), format='kmb')
    return dict(out=str(out), sha256=_sha(out), qubits=c.num_qubits,
                toffoli_static=int(c.operation_statistics().num_toffoli_like))


# ----------------------------------------------------------------------------------- commands

def _work_dir(a, out):
    w = Path(a.get('work_dir') or (Path(out).parent / '_dqi_work'))
    w.mkdir(parents=True, exist_ok=True)
    return w


def cmd_dqi_compact_qubits(a):
    """Width pass on any dqi .kmb/.kmx: {'src', 'out', ['work_dir']} -> report (+ out .kmb when changed)."""
    out = Path(a['out'])
    work = _work_dir(a, out)
    src = to_kmx(a['src'], work)
    rep = compact_qubits_kmx(src, work / 'compact.kmx')
    if rep['changed']:
        rep.update(_finish(work / 'compact.kmx', out))
    return rep


def cmd_dqi_optimize(a):
    """Build Tony Li's dqi from source, apply the enabled passes, write `out` (.kmb) if anything helped.

    a = {'tony_dir', 'out', 'budget_s' (default 1800), 'width', 'reverse', 'gf_mul' (bools, default True),
         'work_dir' (optional scratch; default <out dir>/_dqi_work), 'keep_work' (default False)}.
    Returns {'changed', 'log': [...per pass...], 'toffoli_static_before/after', 'qubits_before/after', ...}.
    The notebook must verify `out` with the official verifier before using it."""
    t0 = time.monotonic()
    budget = float(a.get('budget_s', 1800))
    out = Path(a['out'])
    work = _work_dir(a, out)
    log = []
    cur = work / 'tony.kmx'
    bounds = assemble_tony(a['tony_dir'], cur)
    sc = scan_segments(cur)
    res = dict(changed=False, qubits_before=sc['num_qubits'], toffoli_static_before=sc['toffoli_static'],
               r_ops=sc['r_ops'], r_ops_conditional=sc['r_ops_conditional'], hmr_ops=sc['hmr_ops'])
    log.append(dict(pass_='assemble', lines=sc['n_lines'], stages=len(bounds),
                    seconds=round(time.monotonic() - t0, 1)))
    changed = False

    if a.get('width', True) and time.monotonic() - t0 < budget:
        t1 = time.monotonic()
        mapping, base, new_n, peak = colour_segments(sc)
        prof = live_profile(sc, buckets=[(nm, s) for nm, s, _ in bounds])
        entry = dict(pass_='width', qubits_before=sc['num_qubits'], qubits_after=new_n, peak_live=peak,
                     per_stage_peak=prof.get('per_stage_peak'))
        if new_n < sc['num_qubits']:
            nxt = work / 'width.kmx'
            rewrite_qubits(cur, nxt, mapping, base)
            cur, changed = nxt, True
            entry['applied'] = True
        else:
            entry['applied'] = False
            entry['note'] = 'peak live (R/HMR-provable) equals current width: no renaming gain'
        entry['seconds'] = round(time.monotonic() - t1, 1)
        log.append(entry)

    if a.get('reverse', True) and time.monotonic() - t0 < budget:
        t1 = time.monotonic()
        lines, info = find_exact_uncomputes(cur)
        entry = dict(pass_='reverse_mbu', **info)
        if lines:
            nxt = work / 'mbu.kmx'
            entry.update(apply_mbu(cur, nxt, lines))
            cur, changed = nxt, True
            entry['applied'] = True
        else:
            entry['applied'] = False
            entry['note'] = 'no CCX acts on a target equal to the AND of its controls: nothing to erase by HMR'
        entry['seconds'] = round(time.monotonic() - t1, 1)
        log.append(entry)

    if a.get('gf_mul', True) and time.monotonic() - t0 < budget:
        t1 = time.monotonic()
        hist = toffoli_blocks(cur)
        top = dict(list(hist.items())[:15])
        log.append(dict(pass_='gf_mul_census', applied=False, blocks_ge20=sum(v[0] for v in hist.values()),
                        toffolis_in_blocks_ge20=sum(v[1] for v in hist.values()), top_sizes=top,
                        note='analysis only; see docs/stage_dqi.md (c)',
                        seconds=round(time.monotonic() - t1, 1)))

    res['log'] = log
    if changed:
        res.update(_finish(cur, out))
        res['changed'] = True
        res['qubits_after'] = res['qubits']
        res['toffoli_static_after'] = res['toffoli_static']
    if not a.get('keep_work'):
        for p in work.glob('*.kmx'):
            p.unlink()
    res['seconds'] = round(time.monotonic() - t0, 1)
    return res


if __name__ == '__main__':
    cmd = sys.argv[1]
    arg = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    print(json.dumps(globals()[cmd](arg), default=str))
