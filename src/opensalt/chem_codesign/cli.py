# Copyright 2026 Syed Asad Ali and the OpenSalt contributors. Licensed under Apache-2.0.
# Credits: Syed Asad Ali is the original builder of the dfthcsos chemistry lineage and of the adapted fitters.
"""python -m opensalt.chem_codesign search <family_dir> <out_dir> --minutes M [--device cuda] [--loaders 0,1]
python -m opensalt.chem_codesign metrics <family_dir>      (torch vs official numpy, KKT prices, error_2 floor)"""
from __future__ import annotations

import argparse
import json


def main(argv=None):
    ap = argparse.ArgumentParser(prog='opensalt.chem_codesign')
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('search')
    s.add_argument('family_dir')
    s.add_argument('out_dir')
    s.add_argument('--minutes', type=float, default=30)
    s.add_argument('--device', default='cpu')
    s.add_argument('--threads', type=int, default=5)
    s.add_argument('--classes', default='word_ccx,ancilla_mbu,cx_toggle')
    s.add_argument('--loaders', default=None)
    s.add_argument('--floor-top', type=int, default=40)
    s.add_argument('--refit-top', type=int, default=3)
    m = sub.add_parser('metrics')
    m.add_argument('family_dir')
    m.add_argument('--device', default='cpu')
    m.add_argument('--threads', type=int, default=5)
    a = ap.parse_args(argv)
    import torch
    torch.set_num_threads(a.threads)
    from . import fit as F, search as S
    if a.cmd == 'metrics':
        z = F.load_table(f'{a.family_dir}/submission.npz')
        cf = F.ChemFit(z['tree_edges'], device=a.device)
        out = dict(official=F.official_metrics(z['angle_words'], z['W'], z['H2_I'], z['tree_edges']),
                   torch=cf.metrics_np(z['angle_words'], z['W'], z['H2_I']),
                   mu=cf.multipliers(z['angle_words'], z['W'], z['H2_I']),
                   floor_mHa2=cf.pure_error2_floor(z['angle_words'], w0=z['W'], sweeps=200)[1])
        print(json.dumps(out, indent=1))
        return out
    loaders = None if a.loaders is None else [int(x) for x in a.loaders.split(',')]
    res = S.search(a.family_dir, a.out_dir, minutes=a.minutes, device=a.device, classes=tuple(a.classes.split(',')),
                   loaders=loaders, floor_top=a.floor_top, refit_top=a.refit_top)
    summary = dict(log=res['log'], seconds=res['seconds'], candidates=len(res['rows']),
                   winners=[dict(k=r['k'], op=r['op'], cls=r['cls'], verify=r.get('verify')) for r in res['winners']])
    print(json.dumps(summary, indent=1, default=float))
    return summary


if __name__ == '__main__':
    main()
