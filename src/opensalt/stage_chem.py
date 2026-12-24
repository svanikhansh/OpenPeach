"""Chemistry (dfthcsos) stage: guarded, word-preserving loader optimisation + honest knob probes.

Run inside the notebook's kickmix subprocess. Entry point: ``cmd_chem_optimize(a) -> dict``.

Cost (verifier docstring): ``lambda_eff * T_total * Q_total`` with
``T_total = ANGLES (mean executed Toffolis per shot, forward + reverse) + state prep + Givens`` and
``Q_total = 83 + J*brot + max(287, angle temp)`` for the (9, 127, 45) public tables. At brot = 7, J = 5
the heuristic part is fixed (T 6,422, Q 405): the only lever that leaves the table untouched is the
ANGLES Toffoli count, i.e. the loaders.

What the stage does (every change is kept only if the official verifier passes and the cost strictly drops):

* ``peephole`` (exact, words unchanged).  Each loader is simulated symbolically over the 2 * NV shots
  the verifier actually runs: NV forward shots (word registers hold batch k-1, must end at batch k) and
  NV reverse shots (registers hold batch k, must end at batch k-1).  Every qubit value is a 2*NV-bit
  mask (Python int).  For each CCX the product ``p = v(a) & v(b)`` is tested against the GF(2) span of
  the current values of all other qubits plus the constant 1; if ``p`` is in the span the CCX is
  replaced by CX/X gates (0 Toffolis; deleted if p == 0).  A CCX whose target already holds ``p``
  (an uncompute) becomes ``HMR t; CZ a b if b`` (measurement-based uncompute, exact phase fix-up).
  All values are preserved on every verified shot, so words, workspace and phases are unchanged.
  The public loaders read the word registers (batch k-1) as controls, so the symbolic state is seeded
  with the recovered words, not with free variables.
* ``pool_swap`` (exact, words unchanged).  For each k, loaders from other families (e.g. the QCC
  Circuit Atlas ``kmx/chemistry/loaders`` pool, or any directory of angle_k files) with fewer static
  Toffolis are tested by the same symbolic simulation against this family's (batch k-1, batch k);
  the cheapest one that loads identical words with a clean workspace is swapped in.  This is how a
  cheaper public loader for the same words (e.g. the 5 Toffolis/pass of the 33.68 build) is picked up.
* ``probe_brot`` (report only): the words re-quantised to brot-1 (and the cost model if they passed).
* ``shape_table`` (report only): T/Q of the heuristic part for J in 3..6 and brot 6..7, with the
  loader Toffoli budget at which each shape would break even.

Credits: the loaders this is applied to are by ThemBones / Almond Labs / the Atlas frontier lineage
(via Tony Li's Apache-2.0 package and the QCC Circuit Atlas); the fixed-word W/H2_I refit that runs
after this stage is orecord's (``cmd_chem_refine`` in vqcc_lib).  Licence: Apache-2.0.
"""
from __future__ import annotations

import csv
import gzip
import io
import math
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np

TOFF = ('CCX', 'CCZ', 'CSWAP')
NOVALUE_OPS = {'CZ', 'Z', 'CCZ', 'NEG', 'INFO_TAG', 'DEBUG_PRINT', 'BIT_INVERT', 'BIT_STORE0', 'BIT_STORE1',
               'PUSH_CONDITION', 'POP_CONDITION', 'Z_POW'}


# ------------------------------------------------------------------------------------------- environment

def _setup_paths():
    comp = os.environ.get('VQCC_COMP')
    if comp:
        comp = Path(comp)
        extra = [str(comp / 'verifiers')]
        if sys.platform.startswith('linux'):
            extra.insert(0, str(comp / 'kickmix'))
        for p in reversed(extra):
            if p not in sys.path:
                sys.path.insert(0, p)


_setup_paths()


def _km():
    import kickmix as km
    return km


def _clean(obj):
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return _clean(obj.tolist())
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)


# ------------------------------------------------------------------------------------------- family I/O

def read_text(path) -> str:
    """kickmix text of a .kmx / .kmb (optionally .gz) circuit file."""
    km = _km()
    path = str(path)
    if path.endswith('.gz'):
        raw = gzip.open(path, 'rb').read()
        inner = path[:-3]
        if inner.endswith('.kmx'):
            return str(km.Circuit(raw.decode('utf-8')))
        tmp = Path(os.environ.get('TMPDIR', '/tmp')) / f'stage_chem_{os.getpid()}.kmb'
        tmp.write_bytes(raw)
        try:
            return str(km.Circuit.from_file(str(tmp), format='kmb'))
        finally:
            tmp.unlink(missing_ok=True)
    fmt = 'kmx' if path.endswith('.kmx') else 'kmb'
    return str(km.Circuit.from_file(path, format=fmt))


def family_files(d) -> list[Path]:
    d = Path(d)
    out = []
    while True:
        k = len(out)
        for ext in ('kmb', 'kmx'):
            if (d / f'angle_k_{k}.{ext}').is_file():
                out.append(d / f'angle_k_{k}.{ext}')
                break
        else:
            break
    if not out:
        raise FileNotFoundError(f'no angle_k_0.kmb/.kmx in {d}')
    return out


def load_family(d) -> dict:
    """Texts, recovered words (official simulator, 1 shot/address) and the table shape of a family."""
    from dfthcsos.scoreinfra.circuits import load_circuits, recover_words_from_circuits, register_layout
    d = Path(d)
    files = family_files(d)
    circuits = load_circuits([str(f) for f in files])
    with np.load(d / 'submission.npz', allow_pickle=False) as z:
        W = np.asarray(z['W'])
        U = np.asarray(z['U'])
    R, B, C = W.shape
    N = U.shape[-1]
    nv = N + R * B
    words, layout, toffoli = recover_words_from_circuits(
        circuits, num_vectors=nv, num_angles=N - 1, shots_per_address=1, seed=0)
    J, brot, K = layout.batch_size, layout.brot, len(circuits)
    padded = np.zeros((nv, J * K), dtype=np.int64)
    padded[:, :N - 1] = words
    stats = [int(c.operation_statistics().num_toffoli_like) for c in circuits]
    return dict(dir=d, files=files, texts=[str(c) for c in circuits], words=words, padded=padded,
                nv=nv, N=N, R=R, B=B, C=C, J=J, brot=brot, K=K, toffoli_mean=float(toffoli),
                static=stats, layout=register_layout(circuits))


def batches(fam, k):
    J = fam['J']
    cur = fam['padded'][:, k * J:(k + 1) * J]
    prev = fam['padded'][:, (k - 1) * J:k * J] if k else np.zeros_like(cur)
    return prev, cur


# ------------------------------------------------------------------------------------------- symbolic sim

def _registers(lines):
    regs, pend = {}, []
    for l in lines:
        t = l.split()
        if not t:
            continue
        if t[0] == 'APPEND_TO_REGISTER':
            pend.append(int(t[1][1:]))
        elif t[0] == 'REGISTER':
            regs[l.split('"')[1]] = pend
            pend = []
    return regs


def _bit_masks(values, nbits):
    """For each bit b < nbits, an int with bit s set when values[s] has bit b."""
    values = np.asarray(values, dtype=np.int64)
    out = []
    for b in range(nbits):
        bits = ((values >> b) & 1).astype(np.uint8)
        out.append(int.from_bytes(np.packbits(bits, bitorder='little').tobytes(), 'little'))
    return out


class LoaderSim:
    """Classical value of every qubit on the 2*NV shots the verifier runs for one loader.

    Shot s < NV: forward pass of address s (word registers start at batch k-1).
    Shot NV + s: reverse pass of address s (word registers start at batch k).
    HMR / R clear a qubit; gates under ``if`` must be value-free (CZ / Z), otherwise the qubit
    becomes unknown (None) and nothing that touches it is rewritten.
    """

    def __init__(self, text, prev, cur, nv):
        self.lines = text.splitlines()
        self.nv = nv
        self.ns = 2 * nv
        self.all = (1 << self.ns) - 1
        regs = _registers(self.lines)
        self.regs = regs
        sel = regs['selection']
        wnames = sorted((n for n in regs if n.startswith('word_')), key=lambda n: int(n[5:]))
        self.words = [regs[n] for n in wnames]
        brot = len(self.words[0])
        addr = np.arange(nv, dtype=np.int64)
        both = np.concatenate([addr, addr])
        self.v = {}
        for i, m in enumerate(_bit_masks(both, len(sel))):
            self.v[sel[i]] = m
        self.expect = {}
        for j, reg in enumerate(self.words):
            start = np.concatenate([prev[:, j], cur[:, j]])
            end = np.concatenate([cur[:, j], prev[:, j]])
            for b, (ms, me) in enumerate(zip(_bit_masks(start, brot), _bit_masks(end, brot))):
                self.v[reg[b]] = ms
                self.expect[reg[b]] = me
        self.public = set(sel) | {q for r in self.words for q in r}

    def get(self, q):
        return self.v.get(q, 0)

    def span_combo(self, p, exclude):
        """Qubits (and 'ONE') whose XOR equals p on every shot, or None. Gaussian elimination."""
        basis = {}  # pivot -> (vector, frozenset combo)
        items = [('ONE', self.all)] + [(q, m) for q, m in self.v.items() if m is not None and q != exclude and m]
        for name, vec in items:
            combo = {name}
            while vec:
                hb = vec.bit_length() - 1
                if hb not in basis:
                    basis[hb] = (vec, combo)
                    break
                bv, bc = basis[hb]
                vec ^= bv
                combo = combo ^ bc
        combo = set()
        x = p
        while x:
            hb = x.bit_length() - 1
            if hb not in basis:
                return None
            bv, bc = basis[hb]
            x ^= bv
            combo ^= bc
        return combo

    def run(self, rewrite=False, deadline=None):
        """Simulate; optionally build a rewritten text. Returns dict(ok, stats, text, saved)."""
        out, stats, saved = [], {'CCX': 0, 'span': 0, 'zero': 0, 'mbu': 0, 'unknown': 0}, 0
        v = self.v
        for line in self.lines:
            t = line.split()
            if not t:
                continue
            op = t[0]
            if op in ('APPEND_TO_REGISTER', 'REGISTER'):
                out.append(line)
                continue
            cond = 'if' in t
            qs = [int(x[1:]) for x in t[1:] if x.startswith('q')]
            if op in NOVALUE_OPS:
                out.append(line)
                continue
            if cond:
                for q in qs:
                    v[q] = None
                out.append(line)
                continue
            if op == 'X':
                m = v.get(qs[0], 0)
                v[qs[0]] = None if m is None else m ^ self.all
            elif op == 'CX':
                a, b = v.get(qs[0], 0), v.get(qs[1], 0)
                v[qs[1]] = None if a is None or b is None else a ^ b
            elif op == 'SWAP':
                v[qs[0]], v[qs[1]] = v.get(qs[1], 0), v.get(qs[0], 0)
            elif op in ('HMR', 'R'):
                v[qs[0]] = 0
            elif op == 'CCX':
                stats['CCX'] += 1
                a, b, c = v.get(qs[0], 0), v.get(qs[1], 0), v.get(qs[2], 0)
                if a is None or b is None or c is None:
                    v[qs[2]] = None
                    stats['unknown'] += 1
                    out.append(line)
                    continue
                p = a & b
                if rewrite and (deadline is None or time.monotonic() < deadline):
                    if c == p and c != 0 and len(t) == 4 and qs[2] not in self.public:
                        # uncompute: measurement-based, exact phase fix-up (-1)^(m * a * b)
                        out += [f'HMR q{qs[2]} b0', f'CZ q{qs[0]} q{qs[1]} if b0']
                        v[qs[2]] = 0
                        stats['mbu'] += 1
                        saved += 1
                        continue
                    combo = self.span_combo(p, qs[2])
                    if combo is not None:
                        stats['zero' if not combo else 'span'] += 1
                        saved += 1
                        for name in sorted(combo, key=str):
                            out.append(f'X q{qs[2]}' if name == 'ONE' else f'CX q{name} q{qs[2]}')
                        v[qs[2]] = c ^ p
                        continue
                v[qs[2]] = c ^ p
            elif op == 'CSWAP':
                a, b, c = v.get(qs[0], 0), v.get(qs[1], 0), v.get(qs[2], 0)
                if a is None or b is None or c is None:
                    v[qs[1]] = v[qs[2]] = None
                else:
                    d = a & (b ^ c)
                    v[qs[1]], v[qs[2]] = b ^ d, c ^ d
            else:
                for q in qs:
                    v[q] = None
            out.append(line)
        bad_words = sum(1 for q, m in self.expect.items() if v.get(q, 0) != m)
        dirty = sum(1 for q, m in v.items() if q not in self.public and m != 0)
        stats.update(bad_words=bad_words, dirty=dirty)
        return dict(ok=bad_words == 0 and dirty == 0, stats=stats, saved=saved,
                    text='\n'.join(out) + '\n' if rewrite else None)


def check_loader(text, prev, cur, nv) -> dict:
    return LoaderSim(text, prev, cur, nv).run(rewrite=False)


def exact_loader_ok(text, prev, cur) -> bool:
    """OpenSalt chem_compiler's exact check (words, clean workspace, phase fix-ups on every shot and measurement
    outcome, measurement-conditioned blocks) when the package is present, else the symbolic value check."""
    try:
        from chem_compiler.check import check_loader as exact          # notebook: {PIPE}/chem_compiler
    except ImportError:
        try:
            from opensalt.chem_compiler.check import check_loader as exact   # repo checkout
        except ImportError:
            return check_loader(text, prev, cur, len(prev))['ok']
    return bool(exact(text, prev, cur)['ok'])


def peephole_loader(text, prev, cur, nv, deadline=None) -> dict:
    """Word-preserving Toffoli peephole of one loader (see module docstring)."""
    r = LoaderSim(text, prev, cur, nv).run(rewrite=True, deadline=deadline)
    if r['saved']:
        chk = check_loader(r['text'], prev, cur, nv)
        if not chk['ok']:
            return dict(r, saved=0, text=None, error='rewritten loader failed the symbolic check')
    return r


# ------------------------------------------------------------------------------------------- verifier

def official_verify(d, salt=''):
    from dfthcsos import verify as CV
    t0 = time.monotonic()
    try:
        r = CV.verify(Path(d), salt=salt)
    except Exception as e:  # noqa: BLE001
        return dict(status='FAIL', error=str(e)[:500], wall_seconds=time.monotonic() - t0)
    r = _clean(r)
    r['wall_seconds'] = time.monotonic() - t0
    return r


def _summary(r):
    if r.get('status') != 'PASS':
        return dict(status=r.get('status'), error=r.get('error'))
    m = r.get('metrics', {})
    return dict(status='PASS', cost=r['score'], lambda_eff=r['lambda_eff'], T=r['toffoli_count'],
                Q=r['num_qubits'], angles_T=r['resources']['angles_toffoli'],
                error_1=m.get('error_1'), error_2=m.get('error_2'), E_gap=m.get('E_gap'))


def write_text_kmb(text, path):
    km = _km()
    km.Circuit(text).to_file(str(path), format='kmb')


# ------------------------------------------------------------------------------------------- pool swap

def expected_toffolis(text) -> float:
    """Expected executed Toffoli-like gates per pass, the quantity the verifier charges (its ANGLES Toffolis are
    2 x this per loader): an unconditioned CCX/CCZ/CSWAP counts 1, one under k measurement conditions (a
    PUSH_CONDITION block and/or an inline `if`) counts 2^-k, since every HMR outcome is a fair coin. A loader
    rewritten with measurement-conditioned phase checks can therefore cost less than its static count says."""
    depth, total = 0, 0.0
    for line in text.splitlines():
        op = line.split(' ', 1)[0]
        if op == 'PUSH_CONDITION':
            depth += 1
        elif op == 'POP_CONDITION':
            depth -= 1
        elif op in ('CCX', 'CCZ', 'CSWAP'):
            total += 0.5 ** (depth + (' if ' in line))
    return total


def _pool_index(pools, budget_deadline):
    """[(toffolis, angle_k or None, path)] for every loader file in the pools: the expected executed count of a
    parsed file (``expected_toffolis``), or the static count from an Atlas-style ``circuits.csv``
    (sha12 -> toffoli_static, angle_k) next to or above a pool
    directory when present, so 1 GB of KMX need not be parsed."""
    km = _km()
    out = []
    for pool in pools or []:
        pool = Path(pool)
        if not pool.exists():
            continue
        meta = {}
        for cand in (pool / 'circuits.csv', pool.parent / 'circuits.csv', pool.parent.parent / 'circuits.csv',
                     pool.parent.parent.parent / 'circuits.csv'):
            if cand.is_file():
                with open(cand) as f:
                    for row in csv.DictReader(f):
                        if row.get('toffoli_static') and row.get('sha12'):
                            k = row.get('angle_k')
                            meta[row['sha12']] = (int(row['toffoli_static']), int(k) if k not in (None, '') else None)
                break
        files = sorted(p for p in pool.rglob('*') if p.is_file() and p.name.split('.')[-1] in ('kmx', 'kmb', 'gz')
                       and ('.kmx' in p.name or '.kmb' in p.name))
        for p in files:
            stem = p.name.split('.')[0]
            if stem in meta:
                out.append((meta[stem][0], meta[stem][1], p))
                continue
            if time.monotonic() > budget_deadline:
                break
            k = None
            if stem.startswith('angle_k_'):
                try:
                    k = int(stem[8:])
                except ValueError:
                    k = None
            try:
                st = expected_toffolis(read_text(p))   # executed cost, not the static count (see above)
            except Exception:  # noqa: BLE001
                continue
            out.append((st, k, p))
    return out


def pool_swap(fam, texts, statics, pools, deadline, same_k_only=True, log=None):
    """Swap in cheaper pool loaders that load identical words. Returns (texts, statics, swaps)."""
    index = _pool_index(pools, deadline)
    swaps = []
    reg_header = lambda txt: [l for l in txt.splitlines() if l.startswith(('APPEND_TO_REGISTER', 'REGISTER'))]
    statics = [expected_toffolis(t) for t in texts]   # compare executed costs (equal to static without conditions)
    for k in range(fam['K']):
        if time.monotonic() > deadline:
            break
        prev, cur = batches(fam, k)
        cands = sorted((st, str(p)) for st, kk, p in index
                       if st < statics[k] and (not same_k_only or kk is None or kk == k))
        tried = 0
        for st, p in cands:
            if time.monotonic() > deadline:
                break
            try:
                txt = read_text(p)
            except Exception:  # noqa: BLE001
                continue
            tried += 1
            # public registers must coincide (same qubit ids) with the family's
            hdr = reg_header(txt)
            if _registers(hdr).get('selection') != _registers(reg_header(texts[k])).get('selection'):
                continue
            if any(_registers(hdr).get(f'word_{j}') != _registers(reg_header(texts[k])).get(f'word_{j}')
                   for j in range(fam['J'])):
                continue
            if exact_loader_ok(txt, prev, cur):
                swaps.append(dict(k=k, file=p, static_before=statics[k], static_after=st))
                texts[k], statics[k] = txt, st
                break
        if log is not None:
            log.append(dict(knob='pool_swap', k=k, candidates=len(cands), tried=tried))
    return texts, statics, swaps


# ------------------------------------------------------------------------------------------- probes

def cmd_chem_probe_brot(a):
    """Report-only: metrics of the words re-quantised to brot-1 (round half up), at the family's W/H2_I."""
    from dfthcsos.verify import load_inputs, evaluate_words, passes_accuracy
    fam = a.get('_fam') or load_family(a['dir'])
    d = Path(a['dir'])
    inp = load_inputs(d / 'submission.npz')
    with np.load(d / 'submission.npz', allow_pickle=False) as z:
        edges = np.asarray(z['tree_edges'])
    b = fam['brot']
    out = {}
    for name, w in (('round', ((fam['words'] + 1) // 2) % (1 << (b - 1))), ('floor', (fam['words'] // 2) % (1 << (b - 1)))):
        m = evaluate_words(inp, w, edges, b - 1)
        out[name] = dict(error_1=float(m['error_1']), error_2=float(m['error_2']),
                         lambda_eff=float(m['lambda_eff']), passes=bool(passes_accuracy(m)))
    return dict(brot_from=b, brot_to=b - 1, result=out)


def cmd_chem_shape_table(a):
    """Report-only: heuristic T/Q for J and brot, and the loader Toffoli budget (per pass) to break even."""
    from dfthcsos.verify import heuristic_costs
    fam = a.get('_fam') or load_family(a['dir'])
    base_T = fam['toffoli_mean'] + heuristic_costs(fam['N'], fam['R'], fam['B'], fam['C'], fam['brot'])['toffoli']
    h0 = heuristic_costs(fam['N'], fam['R'], fam['B'], fam['C'], fam['brot'])
    base_Q = h0['persistent_qubits'] + fam['J'] * fam['brot'] + h0['temporary_qubits']
    rows = []
    for brot in (fam['brot'] - 1, fam['brot']):
        h = heuristic_costs(fam['N'], fam['R'], fam['B'], fam['C'], brot)
        for J in (3, 4, 5, 6):
            Q = h['persistent_qubits'] + J * brot + h['temporary_qubits']
            T_even = base_T * base_Q / Q  # same lambda_eff
            rows.append(dict(brot=brot, J=J, loaders=-(-(fam['N'] - 1) // J), Q=Q, heuristic_T=h['toffoli'],
                             loader_budget_per_pass=(T_even - h['toffoli']) / 2))
    return dict(base_T=base_T, base_Q=base_Q, base_angles_per_pass=fam['toffoli_mean'] / 2, rows=rows)


# ------------------------------------------------------------------------------------------- driver

def cmd_chem_peephole(a):
    """Peephole only, per-loader report (no files written)."""
    fam = load_family(a['dir'])
    rep = []
    for k in range(fam['K']):
        prev, cur = batches(fam, k)
        r = peephole_loader(fam['texts'][k], prev, cur, fam['nv'])
        rep.append(dict(k=k, static=fam['static'][k], saved=r['saved'], **r['stats']))
    return dict(loaders=rep, total_saved_per_pass=sum(x['saved'] for x in rep))


def cmd_chem_optimize(a):
    """Guarded chemistry optimiser.

    a = {'dir': input family dir (15 angle_k_*.kmb/.kmx + submission.npz; never modified),
         'out': output dir (always written: the improved candidate, or a copy of the input),
         'budget_s': seconds (default 600), 'salt': verifier salt (default ''),
         'peephole': True, 'pools': [dirs of loader files] (default []), 'pool_same_k': True,
         'probe_brot': True, 'shape_table': True}
    Returns {'changed', 'before', 'after', 'log', ...} (JSON-safe).
    """
    t0 = time.monotonic()
    budget = float(a.get('budget_s', 600))
    deadline = t0 + budget
    src, out = Path(a['dir']).resolve(), Path(a['out']).resolve()
    if src == out:
        raise ValueError('out must differ from dir (the input is never modified)')
    salt = a.get('salt', '')
    log = []
    before = official_verify(src, salt)
    log.append(dict(knob='baseline', **_summary(before), seconds=round(time.monotonic() - t0, 1)))
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    for f in family_files(src):
        if f.suffix == '.kmx':
            write_text_kmb(read_text(f), out / (f.stem + '.kmb'))
        else:
            shutil.copyfile(f, out / f.name)
    shutil.copyfile(src / 'submission.npz', out / 'submission.npz')
    res = dict(changed=False, before=_summary(before), after=_summary(before), log=log)
    if before.get('status') != 'PASS':
        res['reason'] = 'input fails the official verifier; left unchanged'
        return _clean(res)

    fam = load_family(src)
    texts, statics = list(fam['texts']), list(fam['static'])
    touched = set()

    if a.get('peephole', True):
        saved = 0
        for k in range(fam['K']):
            if time.monotonic() > deadline:
                break
            prev, cur = batches(fam, k)
            r = peephole_loader(texts[k], prev, cur, fam['nv'], deadline=deadline)
            if r['saved'] and r['text']:
                texts[k] = r['text']
                statics[k] -= r['saved']
                touched.add(k)
                saved += r['saved']
            log.append(dict(knob='peephole', k=k, saved=r['saved'], **{kk: r['stats'][kk] for kk in ('CCX', 'span', 'zero', 'mbu', 'unknown')}))
        log.append(dict(knob='peephole_total', saved_per_pass=saved))

    if a.get('pools'):
        texts, statics, swaps = pool_swap(fam, texts, statics, a['pools'], deadline,
                                          same_k_only=a.get('pool_same_k', True), log=log)
        for s in swaps:
            touched.add(s['k'])
        log.append(dict(knob='pool_swap_total', swaps=swaps))

    if a.get('probe_brot', True) and time.monotonic() < deadline:
        try:
            log.append(dict(knob='probe_brot', **cmd_chem_probe_brot(dict(dir=str(src), _fam=fam))))
        except Exception as e:  # noqa: BLE001
            log.append(dict(knob='probe_brot', error=str(e)[:300]))
    if a.get('shape_table', True):
        try:
            log.append(dict(knob='shape_table', **cmd_chem_shape_table(dict(dir=str(src), _fam=fam))))
        except Exception as e:  # noqa: BLE001
            log.append(dict(knob='shape_table', error=str(e)[:300]))

    if not touched:
        res['reason'] = 'no word-preserving loader saving found'
        res['seconds'] = time.monotonic() - t0
        return _clean(res)

    for k in sorted(touched):
        write_text_kmb(texts[k], out / f'angle_k_{k}.kmb')
    after = official_verify(out, salt)
    log.append(dict(knob='final_verify', **_summary(after)))
    if after.get('status') == 'PASS' and after['score'] < before['score']:
        res.update(changed=True, after=_summary(after), touched=sorted(touched))
    else:
        # fall back: restore the input's loaders in out
        for f in family_files(src):
            if f.suffix == '.kmx':
                write_text_kmb(read_text(f), out / (f.stem + '.kmb'))
            else:
                shutil.copyfile(f, out / f.name)
        res['reason'] = 'candidate failed the official verifier or did not lower the cost; reverted'
        res['rejected'] = _summary(after)
    res['seconds'] = time.monotonic() - t0
    return _clean(res)


if __name__ == '__main__':  # python stage_chem.py COMMAND '{"json": "args"}'
    import json
    cmd, arg = sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    print(json.dumps(_clean(globals()['cmd_' + cmd](arg))))
