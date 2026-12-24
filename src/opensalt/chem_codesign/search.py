# Copyright 2026 Syed Asad Ali and the OpenSalt contributors. Licensed under Apache-2.0.
# Credits: Syed Asad Ali is the original builder of the dfthcsos chemistry lineage (loaders, tables, fitters);
# the V13 loaders edited here descend from his, Vladislav Lavrentev's V22 and later public work.
"""Word co-design search for dfthcsos: edit V13 loaders, price the word change, refit, verify.

Pipeline per candidate (cheapest first):
  1. edit one loader text (delete a word-target product, or an ancilla product with its MBU block);
  2. exact symbolic simulation of the whole chain (bitmask over addresses, forward and reverse, workspace clean,
     selection unchanged, every HMR phase fixup equal to the measured value) -> new words or rejection;
  3. fixed-table screen: official metrics in torch at the incumbent (w, H2_I) and the first-order refit price
     dL = d lambda + mu1 d e1 + mu2 d e2 - mu_gap d gap (KKT prices of the incumbent);
     predicted relative cost change = dL / lambda - 2 * dToffoli / T;
  4. pure error_2 floor (warm-started) for the survivors, against the 400 mHa^2 cap;
  5. refit + official numpy gate + official verify (default salt and 'x1') for the best few.
Every candidate goes to a JSON log.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from . import fit as F

NV = 1219
J = 5
BROT = 7
HEURISTIC_T = 6422
Q = 405
INCUMBENT_COST = 243995920.2960325


# ---------------------------------------------------------------------------------------------------------- parsing
def parse(text):
    """-> (header lines, ops). An op is (name, qubits tuple, cond or None, original line)."""
    head, ops = [], []
    for line in text.splitlines():
        t = line.split()
        if not t:
            continue
        if t[0] in ('APPEND_TO_REGISTER', 'REGISTER'):
            head.append(line)
            continue
        cond = None
        if 'if' in t:
            i = t.index('if')
            cond = t[i + 1]
            t = t[:i]
        qs = tuple(int(x[1:]) for x in t[1:] if x.startswith('q'))
        bit = next((x for x in t[1:] if x.startswith('b')), None)
        ops.append((t[0], qs, cond if cond else bit, line))
    return head, ops


def registers(head):
    regs, pend = {}, []
    for l in head:
        t = l.split()
        if t[0] == 'APPEND_TO_REGISTER':
            pend.append(int(t[1][1:]))
        else:
            regs[l.split('"')[1]] = pend
            pend = []
    return regs


def render(head, ops):
    return '\n'.join(head + [o[3] for o in ops]) + '\n'


def _masks(vals, nbits):
    """bit planes of int array vals as python-int masks over shots."""
    out = []
    for b in range(nbits):
        bits = ((vals >> b) & 1).astype(np.uint8)
        out.append(int.from_bytes(np.packbits(bits, bitorder='little').tobytes(), 'little'))
    return out


def _unmask(m, n):
    by = m.to_bytes((n + 7) // 8, 'little')
    return np.unpackbits(np.frombuffer(by, np.uint8), bitorder='little')[:n].astype(np.int64)


class SimError(Exception):
    pass


def simulate(ops, regs, start, nv=NV, num_qubits=None):
    """Classical simulation of one loader on nv shots (address a = shot), word registers start at `start` (nv, J).

    Returns the final words (nv, J). Raises SimError on: data-dependent conditioned gate, selection changed,
    dirty workspace, wrong phase fixup (HMR value != XOR of its fixups), unsupported op.
    """
    sel = regs['selection']
    words = [regs[f'word_{j}'] for j in range(len([r for r in regs if r.startswith('word_')]))]
    full = (1 << nv) - 1
    v = {}
    addr = np.arange(nv, dtype=np.int64)
    for i, m in enumerate(_masks(addr, len(sel))):
        v[sel[i]] = m
    sel0 = {q: v[q] for q in sel}
    for j, reg in enumerate(words):
        for b, m in enumerate(_masks(np.asarray(start[:, j], np.int64), len(reg))):
            v[reg[b]] = m
    pending = {}          # bit -> [measured value mask, accumulated fixup mask]

    def close(bit):
        if bit in pending:
            val, acc = pending.pop(bit)
            if val != acc:
                raise SimError('phase fixup mismatch')
    g = v.get
    for name, qs, cond, line in ops:
        if name == 'HMR':
            close(cond)
            pending[cond] = [g(qs[0], 0), 0]
            v[qs[0]] = 0
            continue
        if cond is not None and name != 'HMR':
            if name == 'CZ':
                pending[cond][1] ^= g(qs[0], 0) & g(qs[1], 0)
            elif name == 'Z':
                pending[cond][1] ^= g(qs[0], 0)
            else:
                raise SimError(f'conditioned {name} unsupported')
            continue
        if name == 'CX':
            v[qs[1]] = g(qs[1], 0) ^ g(qs[0], 0)
        elif name == 'CCX':
            v[qs[2]] = g(qs[2], 0) ^ (g(qs[0], 0) & g(qs[1], 0))
        elif name == 'X':
            v[qs[0]] = g(qs[0], 0) ^ full
        elif name == 'SWAP':
            v[qs[0]], v[qs[1]] = g(qs[1], 0), g(qs[0], 0)
        elif name in ('CZ', 'Z', 'CCZ'):
            raise SimError(f'unconditioned {name} (phase) unsupported in screen')
        else:
            raise SimError(f'op {name} unsupported')
    for b in list(pending):
        close(b)
    for q in sel:
        if v[q] != sel0[q]:
            raise SimError('selection changed')
    public = set(sel) | {q for reg in words for q in reg}
    for q, m in v.items():
        if q not in public and m:
            raise SimError('dirty workspace')
    out = np.zeros((nv, len(words)), np.int64)
    for j, reg in enumerate(words):
        for b, q in enumerate(reg):
            out[:, j] |= _unmask(v.get(q, 0), nv) << b
    return out


# ---------------------------------------------------------------------------------------------------------- family
class Family:
    def __init__(self, family_dir, verifiers_dir=None):
        import kickmix as km
        self.dir = Path(family_dir)
        self.texts = []
        for k in range(15):
            p = self.dir / f'angle_k_{k}.kmb'
            c = km.Circuit.from_file(str(p), format='kmb') if p.exists() else km.Circuit(
                (self.dir / f'angle_k_{k}.kmx').read_text())
            self.texts.append(str(c))
        self.table = F.load_table(self.dir / 'submission.npz')
        self.words = self.table['angle_words'].astype(np.int64)
        self.edges = self.table['tree_edges']
        self.parsed = [parse(t) for t in self.texts]
        self.regs = registers(self.parsed[0][0])
        self.static_tof = [sum(1 for o in ops if o[0] == 'CCX' and o[2] is None) for _, ops in self.parsed]

    def batch(self, words, k):
        return words[:, J * k:J * k + J] if k >= 0 else np.zeros((words.shape[0], J), np.int64)

    def chain(self, k, ops_k, nv=NV):
        """Words after replacing loader k's ops by ops_k (later loaders unchanged). Raises SimError if invalid."""
        words = self.words[:nv].copy()
        prev = self.batch(words, k - 1)
        for kk in range(k, 15):
            ops = ops_k if kk == k else self.parsed[kk][1]
            cur = simulate(ops, self.regs, prev, nv)
            back = simulate(ops, self.regs, cur, nv)
            if not np.array_equal(back, prev):
                raise SimError(f'loader {kk} not involutive on the new words')
            words[:, J * kk:J * kk + J] = cur
            if kk > k and np.array_equal(cur, self.words[:nv, J * kk:J * kk + J]):
                # later batches unchanged from here on only if inputs equal the original: then the rest is equal
                words[:, J * (kk + 1):] = self.words[:nv, J * (kk + 1):]
                break
            prev = cur
        if np.any(words >= 1 << BROT):
            raise SimError('word out of range')
        return words


# ---------------------------------------------------------------------------------------------------------- edits
def word_target_ccx(fam, k):
    words_q = {q for j in range(J) for q in fam.regs[f'word_{j}']}
    return [i for i, o in enumerate(fam.parsed[k][1]) if o[0] == 'CCX' and o[2] is None and o[1][2] in words_q]


def ancilla_ccx(fam, k):
    public = set(fam.regs['selection']) | {q for j in range(J) for q in fam.regs[f'word_{j}']}
    return [i for i, o in enumerate(fam.parsed[k][1]) if o[0] == 'CCX' and o[2] is None and o[1][2] not in public]


def edit_delete(ops, i):
    return ops[:i] + ops[i + 1:]


def edit_delete_mbu(ops, i):
    """Delete ancilla CCX i, every CX fanout of that ancilla before its next HMR, and that HMR with its fixups."""
    q = ops[i][1][2]
    drop = {i}
    j = i + 1
    while j < len(ops):
        name, qs, cond, _ = ops[j]
        if name == 'HMR' and qs[0] == q:
            drop.add(j)
            b = cond
            j += 1
            while j < len(ops) and ops[j][2] == b and ops[j][0] != 'HMR':
                drop.add(j)
                j += 1
            break
        if name == 'CX' and qs[0] == q and cond is None:
            drop.add(j)
        if q in qs and name in ('CCX',) and qs[2] == q:
            return None   # recomputed in place: not a simple block
        j += 1
    return [o for n, o in enumerate(ops) if n not in drop]


# ---------------------------------------------------------------------------------------------------------- pricing
class Pricer:
    def __init__(self, fam, device='cpu', floor_w0=None, log=print):
        self.fam = fam
        self.fit = F.ChemFit(fam.edges, device=device)
        t = fam.table
        self.w, self.h = t['W'], t['H2_I']
        self.m0 = self.fit.metrics_np(fam.words, self.w, self.h)
        self.mu = self.fit.multipliers(fam.words, self.w, self.h)
        self.T = HEURISTIC_T + 2 * sum(fam.static_tof)
        self.floor_w0 = floor_w0
        self.floor0 = None
        self.log = log

    def screen(self, words, d_tof):
        m = self.fit.metrics_np(words, self.w, self.h)
        dL = self.fit.lagrangian_delta(m, self.m0, self.mu)
        pred = dL / self.m0['lambda_eff'] + 2 * d_tof / self.T
        return dict(dL=dL, pred_rel=pred, e1=m['error_1'], e2=m['error_2'], dlam=m['lambda_eff'] - self.m0['lambda_eff'],
                    dgap=m['E_gap'] - self.m0['E_gap'])

    def floor(self, words):
        if self.floor0 is None:
            self.floor_w0, self.floor0 = self.fit.pure_error2_floor(self.fam.words, w0=self.floor_w0 if self.floor_w0 is not None else self.w, sweeps=200)
        _, fl = self.fit.pure_error2_floor(words, w0=self.floor_w0, sweeps=60)
        return fl


def official_cost(lambda_eff, T):
    return lambda_eff * T * Q


def write_family(fam, k_texts, words, w, h, out_dir):
    """Write angle_k_*.kmx (edited loaders as text, others copied as kmb) + submission.npz with the new table."""
    import shutil
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob('angle_k_*'):
        f.unlink()
    import kickmix as km
    for k in range(15):
        text = k_texts.get(k, fam.texts[k])
        km.Circuit(text).to_file(str(out / f'angle_k_{k}.kmb'), format='kmb')
    z = dict(fam.table)
    z['angle_words'] = np.asarray(words, z['angle_words'].dtype)
    z['W'] = np.asarray(w, z['W'].dtype)
    z['H2_I'] = np.asarray(h, z['H2_I'].dtype)
    np.savez(out / 'submission.npz', **z)
    return out


def official_verify(out_dir, salts=('', 'x1')):
    _, _, V = F.verifier_modules()
    res = {}
    for s in salts:
        try:
            r = V.verify(str(out_dir), salt=s)
            res[s or 'default'] = dict(status=r['status'], score=r['score'], toffoli=r['toffoli_count'],
                                       lambda_eff=r['lambda_eff'], qubits=r['num_qubits'])
        except Exception as e:   # noqa: BLE001 - report every rejection
            res[s or 'default'] = dict(status='FAIL', error=f'{type(e).__name__}: {e}')
    return res


# ---------------------------------------------------------------------------------------------------------- search
def candidates(fam, cls, k):
    """Yield (desc, new_ops, d_tof) for one edit class on loader k.

    word_ccx     delete one word-target product (-1 Toffoli)
    ancilla_mbu  delete one ancilla product with its fanouts and its HMR block (-1 Toffoli)
    cx_toggle    free: add CX ancilla -> word bit 0/1 right after the ancilla product (0 Toffoli)
    """
    ops = fam.parsed[k][1]
    if cls == 'word_ccx':
        for i in word_target_ccx(fam, k):
            yield dict(op=i, line=ops[i][3]), edit_delete(ops, i), -1
    elif cls == 'ancilla_mbu':
        for i in ancilla_ccx(fam, k):
            yield dict(op=i, line=ops[i][3]), edit_delete_mbu(ops, i), -1
    elif cls == 'cx_toggle':
        for i in ancilla_ccx(fam, k):
            a = ops[i][1][2]
            for j in range(J):
                for b in (0, 1):
                    q = fam.regs[f'word_{j}'][b]
                    yield (dict(op=i, line=f'CX q{a} q{q}', slot=j, bit=b),
                           ops[:i + 1] + [('CX', (a, q), None, f'CX q{a} q{q}')] + ops[i + 1:], 0)
    else:
        raise ValueError(cls)


def _excess(r):
    """Fixed-table distance past the caps, in mHa^2 (ranking key; the linear price is only trusted near 0)."""
    return 1e6 * (max(0.0, r['e2'] ** 2 - 4e-4) + max(0.0, r['e1'] ** 2 - 4e-4))


def search(family_dir, out_dir, minutes=30.0, device='cpu', classes=('word_ccx', 'ancilla_mbu', 'cx_toggle'),
           loaders=None, floor_top=40, refit_top=3, log_path=None, floor_w0=None, log=print):
    """Screen every candidate of the given classes; floor the best; refit/verify only floor-feasible ones."""
    t0 = time.time()
    deadline = t0 + 60 * minutes
    fam = Family(family_dir)
    pr = Pricer(fam, device=device, floor_w0=floor_w0, log=log)
    log(f"incumbent lambda {pr.m0['lambda_eff']:.9f} T {pr.T} mu {pr.mu}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    log_path = Path(log_path or out / 'codesign_log.json')
    rows, keep = [], {}
    loaders = list(range(15)) if loaders is None else list(loaders)

    def dump(winners=()):
        json.dump(dict(incumbent=dict(lambda_eff=pr.m0['lambda_eff'], T=pr.T, floor_mHa2=pr.floor0, mu=pr.mu),
                       rows=rows, winners=list(winners)), open(log_path, 'w'), indent=1, default=float)
    for cls in classes:
        for k in loaders:
            for desc, new_ops, d_tof in candidates(fam, cls, k):
                if time.time() > deadline:
                    break
                row = dict(cls=cls, k=k, d_tof=d_tof, **desc)
                rows.append(row)
                if new_ops is None:
                    row['status'] = 'not a simple block'
                    continue
                try:
                    words = fam.chain(k, new_ops)
                except SimError as e:
                    row['status'] = f'invalid: {e}'
                    continue
                row['changed_entries'] = int((words != fam.words).sum())
                row['onebody_rows_changed'] = int((words[:76] != fam.words[:76]).any(1).sum())
                row.update(pr.screen(words, d_tof))
                row['excess_mHa2'] = _excess(row)
                row['status'] = 'screened'
                keep[len(rows) - 1] = new_ops if row['excess_mHa2'] < 50 or len(keep) < 4 * floor_top else None
        log(f'{cls}: {sum(1 for r in rows if r["cls"] == cls)} candidates, '
            f'{sum(1 for r in rows if r["cls"] == cls and r["status"] == "screened")} valid, {time.time() - t0:.0f}s')
    order = sorted((n for n, r in enumerate(rows) if r['status'] == 'screened'),
                   key=lambda n: (rows[n]['excess_mHa2'] + 1e-3 * rows[n]['d_tof']))
    for n in order[:floor_top]:
        if time.time() > deadline:
            break
        r = rows[n]
        new_ops = keep.get(n) or next(o for d, o, _ in candidates(fam, r['cls'], r['k'])
                                      if d['op'] == r['op'] and d['line'] == r['line'])
        words = fam.chain(r['k'], new_ops)
        r['floor_mHa2'] = pr.floor(words)
        r['floor_delta_mHa2'] = r['floor_mHa2'] - pr.floor0
        keep[n] = new_ops
    dump()
    winners = []
    feas = [n for n in order[:floor_top] if rows[n].get('floor_mHa2', 1e9) < 400 - 1e-3 and rows[n]['d_tof'] < 0]
    for n in feas[:refit_top]:
        if time.time() > deadline:
            break
        r = rows[n]
        words = fam.chain(r['k'], keep[n])
        w, h, info = pr.fit.refit(words, pr.w, pr.h, iters=120, outer=5, log=log,
                                  time_limit=max(60, deadline - time.time() - 60))
        om = F.official_metrics(words, w, h, fam.edges)
        T = pr.T + 2 * r['d_tof']
        r['refit'] = dict(official=om, cost=official_cost(om['lambda_eff'], T) if om['passes'] else None)
        log(f"refit {r['cls']} k{r['k']} op{r['op']}: {om} cost {r['refit']['cost']}")
        if om['passes'] and official_cost(om['lambda_eff'], T) < INCUMBENT_COST:
            text = render(fam.parsed[r['k']][0], keep[n])
            d = write_family(fam, {r['k']: text}, words, w, h, out / 'best' / 'dfthcsos')
            r['verify'] = official_verify(d)
            log(f'verify {r["verify"]}')
            if all(v['status'] == 'PASS' and v['score'] < INCUMBENT_COST for v in r['verify'].values()):
                winners.append(r)
    dump(winners)
    return dict(rows=rows, winners=winners, log=str(log_path), seconds=time.time() - t0)
