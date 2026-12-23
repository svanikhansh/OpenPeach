"""Cell 51 (chemistry candidate pool): family filter, failure capture, and the Kaggle regression.

On Kaggle the 'cheapest' Atlas family was a single research loader (angle_k_14 only, 258 static Toffolis). With
CHEM_TOF_SLACK = 0 it was the only Atlas family scored; it failed with 'no angle_k_0.kmb' (not printed), and the
notebook fell back to Tony's 253.35M chemistry instead of the 244.30M frontier.
"""
import csv
import json
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
CELL = (ROOT / 'notebooks' / 'cells' / '51_chem_candidates.py').read_text()
CONFIG = (ROOT / 'notebooks' / 'cells' / '01_config.py').read_text()
REAL_ATLAS = ROOT / 'data' / 'ext' / 'atlas'
FIELDS = ['family_id', 'npz_sha12', 'n_loaders', 'loader_sha12s', 'toffoli_static_sum', 'complete_in_atlas']


def config_value(name):
    line = next(l for l in CONFIG.splitlines() if l.startswith(name + ' '))
    return eval(line.split('=', 1)[1].split('#')[0])


def namespace(atlas, build, lib):
    import csv as _csv, hashlib, math
    from concurrent.futures import ThreadPoolExecutor
    saved = {}
    g = dict(csv=_csv, hashlib=hashlib, math=math, Path=Path, ThreadPoolExecutor=ThreadPoolExecutor,
             ATLAS=atlas, TONY_OUT=build / 'tony', ensure_tony=lambda: build / 'tony', FAST=False, need=lambda root, what: root, BUILD=build, SALT='', lib=lib, saved=saved,
             CHEM_TOF_SLACK=config_value('CHEM_TOF_SLACK'), CHEM_MAX_FAMILIES=config_value('CHEM_MAX_FAMILIES'),
             CHEM_PARALLEL=2, extra_chem_dirs=lambda: [], elapsed=lambda: '0 min',
             save_json=lambda n, d: saved.__setitem__(n, json.loads(json.dumps(d, default=str))),
             show=lambda rows, cols: None)
    g['atlas_file'] = lambda rel: (atlas / rel) if (atlas / rel).exists() else None
    return g


def fake_atlas(tmp_path):
    a = tmp_path / 'atlas'
    (a / 'factorizations').mkdir(parents=True)
    (a / 'kmx' / 'chemistry' / 'loaders').mkdir(parents=True)
    for s in ('aaaaaaaaaaaa', 'bbbbbbbbbbbb'):
        np.savez(a / 'factorizations' / f'{s}.npz', angle_words=np.arange(6).reshape(2, 3) + (s == 'bbbbbbbbbbbb'),
                 tree_edges=np.zeros((2, 2)))
    for i in range(4):
        (a / 'kmx' / 'chemistry' / 'loaders' / f'l{i:011d}.kmx').write_text('x')
    rows = [  # a single stray loader that is "cheapest", and a real 3-loader family
        dict(family_id='syed__stray', npz_sha12='aaaaaaaaaaaa', n_loaders='1', loader_sha12s='2:l00000000002',
             toffoli_static_sum='258', complete_in_atlas='True'),
        dict(family_id='real__bbbbbbbbbbbb', npz_sha12='bbbbbbbbbbbb', n_loaders='3',
             loader_sha12s='0:l00000000000;1:l00000000001;2:l00000000003', toffoli_static_sum='3225',
             complete_in_atlas='True')]
    with open(a / 'families.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
    return a


def test_single_loader_rows_are_not_families(tmp_path):
    g = namespace(fake_atlas(tmp_path), tmp_path / 'b', lib=None)
    exec(CELL.split('def run_chem')[0], g)
    assert [r['family_id'] for r in g['fams']] == ['real__bbbbbbbbbbbb']
    assert [j['name'] for j in g['chem_jobs']] == ['tony_32.85_generator', 'bbbbbbbbbbbb+bbbbbbbbbbbb']


def test_failures_are_recorded_printed_and_never_fatal(tmp_path, capsys):
    def lib(cmd, quiet=False, **a):
        if cmd == 'chem_family':
            raise RuntimeError('chem_family failed (exit 1): assemble error')
        if 'tony' in a['dir']:
            return dict(status='PASS', score=253.35e6, lambda_eff=46.92, toffoli_count=13430, num_qubits=405)
        return dict(status='FAIL', error='no angle_k_0.kmb')
    g = namespace(fake_atlas(tmp_path), tmp_path / 'b', lib)
    exec(CELL, g)
    out = capsys.readouterr().out
    assert g['chem_jobs'][0]['status'] == 'PASS'
    fails = g['saved']['dfthcsos_failures.json']
    assert len(fails) == 1 and 'assemble error' in fails[0]['error']
    assert 'FAIL bbbbbbbbbbbb+bbbbbbbbbbbb: RuntimeError' in out


def test_no_passing_candidate_still_raises(tmp_path):
    g = namespace(fake_atlas(tmp_path), tmp_path / 'b', lambda cmd, quiet=False, **a: dict(status='FAIL'))
    with pytest.raises(RuntimeError, match='No chemistry candidate passed'):
        exec(CELL, g)


@pytest.mark.skipif(not (REAL_ATLAS / 'families.csv').exists(), reason='Atlas dataset not downloaded')
def test_real_atlas_pool_contains_the_frontier_pair(tmp_path):
    """Selection only (no verifier). Locally all 14 pairs verified PASS; the best is 738527f3287c+738527f3287c at
    244,296,642.568, equal to the Atlas frontier receipt."""
    g = namespace(REAL_ATLAS, tmp_path / 'b', lib=None)
    exec(CELL.split('def run_chem')[0], g)
    assert all(int(r['n_loaders']) == 15 for r in g['fams'])
    names = [j['name'] for j in g['chem_jobs']]
    assert '738527f3287c+738527f3287c' in names and len(names) >= 10
