"""Dry run of the notebook's driver cells (stages 2-5) with a stubbed `lib`: catches NameError/KeyError between cells
and checks the guard wiring end to end (a cheaper stage candidate is kept, the archive holds the kept files).
No kickmix or verifier work is done here, so it runs in a second.
"""
import json
import shutil
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CELLS = ROOT / 'notebooks' / 'cells'


def run_cell(g, name):
    exec(compile((CELLS / name).read_text(), name, 'exec'), g)


def test_driver_cells_dry_run(tmp_path, monkeypatch):
    monkeypatch.setenv('VQCC_WORK', str(tmp_path / 'work'))
    monkeypatch.setenv('VQCC_INPUT', str(tmp_path / 'input'))
    g = {}
    run_cell(g, '01_config.py')
    shutil.copyfile(ROOT / 'src' / 'openpeach' / 'vqcc_lib.py', g['PIPE'] / 'vqcc_lib.py')
    g.update(PY=sys.executable, COMP=ROOT / 'data' / 'competition', ATLAS=tmp_path / 'atlas', TONY=tmp_path / 'tony',
             SYED=None)
    run_cell(g, '10_runner.py')

    def touch(p, text='x'):
        p = Path(p)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return str(p)

    build = g['BUILD']
    chem0 = build / 'chem_in'
    for k in range(2):
        touch(chem0 / f'angle_k_{k}.kmb')
    np.savez(chem0 / 'submission.npz', W=np.zeros((1, 1, 1)))
    costs = {'inv_a': 60128.0, 'inv_opt': 60000.0, 'dqi_tony': 3.05e11, 'dqi_opt': 3.06e11}
    calls = []

    def fake_lib(command, quiet=False, **a):
        calls.append(command)
        if command == 'invsqrt_optimize':
            touch(a['out'], 'opt')
            return dict(changed=True, before={'cost': 60128.0}, after={'cost': 60000.0}, passes=[dict(name='rot')])
        if command == 'invsqrt_carry':
            return dict(changed=False, before={'cost': 60000.0}, after={'cost': 60000.0}, passes=[dict(name='region')])
        if command in ('screen_invsqrt', 'verify_invsqrt'):
            key = 'inv_opt' if 'optimized' in a['path'] else 'inv_a'
            return dict(status='PASS', score=costs[key], num_qubits=36, toffoli_count=1433.0)
        if command == 'dqi_optimize':
            touch(a['out'], 'dqiopt')
            return dict(changed=True, log=[], after={})
        if command == 'verify_dqi':
            key = 'dqi_opt' if 'optimized' in a['path'] else 'dqi_tony'
            return dict(status='PASS', score=costs[key], num_qubits=900, toffoli_count=316059.0)
        if command == 'chem_optimize':
            shutil.copytree(a['dir'], a['out'])
            np.savez(Path(a['out']) / 'submission.npz', W=np.ones((1, 1, 1)))   # the stub scores by content
            touch(Path(a['out']) / 'stage_report.json')       # a stray file the final cell must not package
            return dict(changed=True, before={'T': 12872}, after={'T': 12862}, log=[])
        if command == 'chem_refine':
            return dict(changed=False, log=[])
        if command == 'verify_chem':
            cost = 244.1e6 if np.load(Path(a['dir']) / 'submission.npz')['W'].sum() else 244.3e6
            return dict(status='PASS', score=cost, lambda_eff=46.86, num_qubits=405, toffoli_count=12862.0)
        if command == 'preflight':
            root = Path(a['root'])
            return dict(members=['invsqrt.kmb', 'dqi.kmb'] + sorted(f'dfthcsos/{p.name}' for p in
                                                                    (root / 'dfthcsos').iterdir()))
        raise AssertionError(command)

    g['lib'] = fake_lib
    g['inv_cands'] = [dict(name='inv_a', path=touch(build / 'invsqrt' / 'a.kmb'), status='PASS', screen_cost=60128.0,
                           source='atlas')]
    g['INV_DIR'] = build / 'invsqrt'
    run_cell(g, '32_invsqrt_optimize.py')
    run_cell(g, '34_invsqrt_full.py')
    assert g['CHOSEN']['invsqrt']['path'].endswith('openpeach_optimized.kmb')

    g['CHOSEN']['dqi'] = dict(name='tony', path=touch(build / 'dqi' / 'tony.kmb'), source='tony')
    g['RESULTS']['dqi'] = dict(status='PASS', score=costs['dqi_tony'],
                              file_sha256={'dqi.kmb': g['sha'](g['CHOSEN']['dqi']['path'])})   # as cell 41 does
    run_cell(g, '42_dqi_optimize.py')
    assert g['CHOSEN']['dqi']['name'] == 'tony'          # dearer candidate rejected by the guard

    g['chem_jobs'] = [dict(name='fam', dir=str(chem0), source='atlas', status='PASS')]
    run_cell(g, '52_chem_refit.py')
    run_cell(g, '53_chem_final.py')
    assert g['RESULTS']['dfthcsos']['score'] == 244.1e6

    g['STAGES'] = dict(g['STAGES'], gpu_dqi_failsim=dict(on=False, minutes=5))   # keep the dry run fast
    run_cell(g, '54_gpu_search.py')     # the stub chemistry file has no words: the stage must fail softly
    assert 'error' in g['GPU_REPORT']['gpu_chem_fit']

    run_cell(g, '61_package.py')
    run_cell(g, '62_summary.py')
    summary = json.loads((g['REPORTS'] / 'summary.json').read_text())
    kept = {r['stage']: r['kept'] for r in summary['stages']}
    assert kept == {'invsqrt_optimize': True, 'invsqrt_carry': False, 'dqi_optimize': False, 'chem_optimize': True,
                    'chem_weight_refit': False, 'gpu_chem_fit': False, 'gpu_dqi_failsim': False}
    assert (g['WORK'] / 'submission.zip').exists()
