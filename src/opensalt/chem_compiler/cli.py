# Copyright 2026 OpenSalt contributors. Licensed under the Apache License, Version 2.0.
# Syed Asad Ali is the original builder of the chemistry loader compiler lineage; this is an
# independent implementation benchmarked against the public loaders.
"""CLI: ``python -m opensalt.chem_compiler compile <family_dir> <out_dir> [--budget S] [--workers N] [--J J]``.

For every loader k: compile ours for (batch k-1, batch k), improve the input loader by the exact span
peephole, check each candidate exactly, keep the cheapest (ties keep the input). Writes angle_k_*.kmb plus the
unchanged submission.npz and runs the official verifier with the default salt and salt 'x1'. With ``--J``
different from the family's J the angles are regrouped (loader k loads angles J*k..J*k+J-1) and only our
loaders exist for the new grouping.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import spec
from .check import check_loader
from .synth import compile_loader, improve_loader
from .tensor import compile_tensor

INCUMBENT = 243_995_920.2960325


def _one(args):
    k, words, J, brot, in_text, budget, seed = args
    prev, cur = spec.loader_targets(words, k, J=J, brot=brot)
    rec = dict(k=k)
    cands = []
    t0 = time.monotonic()
    if in_text is not None:
        r = check_loader(in_text, prev, cur)
        rec['input'] = dict(ok=r['ok'], toffoli=r['toffoli_mean'], errors=r['errors'][:2])
        if r['ok']:
            cands.append((r['toffoli_mean'], 0, 'input', in_text))
            imp = improve_loader(in_text, prev, cur)
            if imp is not in_text:
                ri = check_loader(imp, prev, cur)
                rec['improved'] = dict(ok=ri['ok'], toffoli=ri['toffoli_mean'])
                if ri['ok']:
                    cands.append((ri['toffoli_mean'], 1, 'improved', imp))
    try:
        tt = compile_tensor(prev, cur, J=J, brot=brot)
        rt = check_loader(tt, prev, cur)
        rec['tensor'] = dict(ok=rt['ok'], toffoli=rt['toffoli_mean'], qubits=rt['qubits'])
        if rt['ok']:
            cands.append((rt['toffoli_mean'], 2, 'tensor', tt))
    except Exception as e:  # noqa: BLE001  (e.g. the caches do not fit the ancilla budget at large J)
        rec['tensor'] = dict(ok=False, error=str(e)[:300])
    try:
        ours = compile_loader(prev, cur, budget_s=budget, seed=seed + k, J=J, brot=brot)
        ro = check_loader(ours, prev, cur)
        rec['ours'] = dict(ok=ro['ok'], toffoli=ro['toffoli_mean'], qubits=ro['qubits'],
                           seconds=round(time.monotonic() - t0, 2))
        if ro['ok']:
            cands.append((ro['toffoli_mean'], 3, 'ours', ours))
    except Exception as e:  # noqa: BLE001
        rec['ours'] = dict(ok=False, error=str(e)[:300])
    if not cands:
        rec['chosen'] = None
        return rec, None
    cands.sort(key=lambda c: (c[0], c[1]))
    rec['chosen'] = cands[0][2]
    rec['toffoli'] = cands[0][0]
    return rec, cands[0][3]


def official_verify(d, salt=''):
    spec.setup_paths()
    from dfthcsos import verify as V
    t0 = time.monotonic()
    try:
        r = V.verify(Path(d), salt=salt)
    except Exception as e:  # noqa: BLE001
        return dict(status='FAIL', error=str(e)[:400], seconds=round(time.monotonic() - t0, 1))
    return dict(status=r['status'], score=float(r['score']), toffoli=float(r['toffoli_count']),
                qubits=int(r['num_qubits']), angles_toffoli=float(r['resources']['angles_toffoli']),
                lambda_eff=float(r['lambda_eff']), seconds=round(time.monotonic() - t0, 1))


def compile_family(family_dir, out_dir, budget=20.0, workers=4, J=None, seed=0, verify=True):
    fam = spec.load_family(family_dir)
    J = fam.J if J is None else int(J)
    K = -(-fam.angle_words.shape[1] // J)
    same = J == fam.J
    jobs = [(k, fam.angle_words, J, fam.brot, fam.texts[k] if same else None, budget, seed) for k in range(K)]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob('angle_k_*'):
        f.unlink()
    t0 = time.monotonic()
    with ProcessPoolExecutor(max_workers=max(1, min(int(workers), 6))) as ex:
        results = list(ex.map(_one, jobs))
    report = dict(family=str(family_dir), out=str(out), J=J, K=K, loaders=[])
    ok = True
    for rec, text in results:
        report['loaders'].append(rec)
        if text is None:
            ok = False
            continue
        spec.write_kmb(text, out / f'angle_k_{rec["k"]}.kmb')
    shutil.copy2(Path(family_dir) / 'submission.npz', out / 'submission.npz')
    report['compile_seconds'] = round(time.monotonic() - t0, 1)
    report['angles_toffoli_expected'] = 2 * sum(r.get('toffoli', 0) for r, _ in results)
    if verify and ok:
        report['verify'] = official_verify(out)
        report['verify_x1'] = official_verify(out, salt='x1')
        v = report['verify']
        if v.get('status') == 'PASS':
            report['beats_incumbent'] = v['score'] < INCUMBENT
            report['incumbent'] = INCUMBENT
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m opensalt.chem_compiler')
    sub = ap.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('compile')
    c.add_argument('family_dir')
    c.add_argument('out_dir')
    c.add_argument('--budget', type=float, default=20.0, help='seconds per loader for the split search')
    c.add_argument('--workers', type=int, default=4)
    c.add_argument('--J', type=int, default=None, help='words per loader (default: the family\'s J)')
    c.add_argument('--seed', type=int, default=0)
    c.add_argument('--no-verify', action='store_true')
    a = ap.parse_args(argv)
    if a.cmd == 'compile':
        rep = compile_family(a.family_dir, a.out_dir, budget=a.budget, workers=a.workers, J=a.J, seed=a.seed,
                             verify=not a.no_verify)
        print(json.dumps(rep, indent=1, default=float))
        return 0 if all(r.get('chosen') for r in rep['loaders']) else 1
    return 2


if __name__ == '__main__':
    sys.exit(main())
