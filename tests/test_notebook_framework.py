"""Unit checks for the notebook's guard and Stage 1 helpers (cells 01_config.py and 10_runner.py).

Runs the real cell code in a namespace with local paths; needs the local venv (kickmix wheel) because the runner cell
ends with one `stats` call through vqcc_lib. Run: <venv>/bin/python -m pytest tests/test_notebook_framework.py -q
"""
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CELLS = ROOT / 'notebooks' / 'cells'
COMP = ROOT / 'data' / 'competition'


@pytest.fixture()
def ns(tmp_path, monkeypatch):
    monkeypatch.setenv('VQCC_WORK', str(tmp_path / 'work'))
    monkeypatch.setenv('VQCC_INPUT', str(tmp_path / 'input'))
    g = {}
    exec(compile((CELLS / '01_config.py').read_text(), '01_config.py', 'exec'), g)
    shutil.copyfile(ROOT / 'src' / 'openpeach' / 'vqcc_lib.py', g['PIPE'] / 'vqcc_lib.py')
    g.update(PY=sys.executable, COMP=COMP, ATLAS=None, TONY=None, SYED=None)
    exec(compile((CELLS / '10_runner.py').read_text(), '10_runner.py', 'exec'), g)
    g['STAGES'] = {'s': dict(on=True, minutes=1), 'off': dict(on=False, minutes=1)}
    return g


def run(ns, name, cost, verify_result, propose=lambda b: {'target': 'new', 'info': 'x'}):
    cur = dict(name='base', target='old', cost=cost)
    return ns['guarded'](name, 'invsqrt', cur, propose, lambda t: verify_result)


def test_keeps_strictly_cheaper_pass(ns):
    out = run(ns, 's', 100.0, dict(status='PASS', score=99.0))
    assert out['target'] == 'new' and out['cost'] == 99.0 and ns['STAGE_LOG'][-1]['kept']


@pytest.mark.parametrize('result', [dict(status='PASS', score=100.0), dict(status='PASS', score=101.0),
                                    dict(status='FAIL', error='phase'), dict(status='PASS', score=float('nan'))])
def test_rejects_equal_dearer_failing(ns, result):
    out = run(ns, 's', 100.0, result)
    assert out['target'] == 'old' and out['cost'] == 100.0 and not ns['STAGE_LOG'][-1]['kept']


def test_stage_errors_and_empty_proposals_keep_winner(ns):
    def boom(budget):
        raise RuntimeError('kaput')
    assert run(ns, 's', 100.0, None, propose=boom)['target'] == 'old'
    assert 'error' in ns['STAGE_LOG'][-1]['note']
    assert run(ns, 's', 100.0, None, propose=lambda b: None)['target'] == 'old'
    assert ns['STAGE_LOG'][-1]['note'] == 'no candidate'


def test_off_and_out_of_time_are_skipped(ns):
    called = []
    run(ns, 'off', 100.0, None, propose=lambda b: called.append(1))
    ns['T0'] = time.monotonic() - 60 * ns['KAGGLE_LIMIT_MIN']          # pretend the session is nearly over
    run(ns, 's', 100.0, None, propose=lambda b: called.append(1))
    assert not called and all(not r['kept'] for r in ns['STAGE_LOG'])
    assert 'skipped' in ns['STAGE_LOG'][-1]['note']


def test_extra_files_respect_prebuilt_flag(ns, tmp_path):
    root = tmp_path / 'extra'
    (root / 'dfthcsos').mkdir(parents=True)
    for n in ('invsqrt.kmb', 'invsqrt_v2.kmx', 'dqi.kmb', 'dfthcsos/angle_k_0.kmx', 'dfthcsos/submission.npz'):
        (root / n).write_text('x')
    ns['EXTRA_CANDIDATE_ROOTS'] = [root]
    assert [k for _, _, k in ns['extra_files']('invsqrt')] == ['kmx']
    assert ns['extra_files']('dqi') == []
    assert [k for _, _, k in ns['extra_chem_dirs']()] == ['kmx']
    ns['ALLOW_PREBUILT_BINARIES'] = True
    assert sorted(k for _, _, k in ns['extra_files']('invsqrt')) == ['kmb', 'kmx']
    assert [k for _, _, k in ns['extra_files']('dqi')] == ['kmb']


def test_extra_roots_look_inside_zips(ns, tmp_path):
    import zipfile
    root = tmp_path / 'nb_output'
    root.mkdir()
    with zipfile.ZipFile(root / 'submission.zip', 'w') as z:
        z.writestr('invsqrt.kmb', 'x')
        z.writestr('dqi.kmb', 'x')
        z.writestr('dfthcsos/angle_k_0.kmb', 'x')
        z.writestr('dfthcsos/submission.npz', 'x')
    ns['EXTRA_CANDIDATE_ROOTS'] = [root]
    assert ns['extra_files']('invsqrt') == []                 # .kmb only with the flag
    ns['ALLOW_PREBUILT_BINARIES'] = True
    assert [k for _, _, k in ns['extra_files']('invsqrt')] == ['kmb']
    assert [k for _, _, k in ns['extra_files']('dqi')] == ['kmb']
    assert [k for _, _, k in ns['extra_chem_dirs']()] == ['kmb']


def test_check_chem_choice(ns):
    jobs = [dict(status='PASS', cost=244.3e6), dict(status='PASS', cost=253.3e6), dict(status='FAIL', cost=None)]
    assert ns['check_chem_choice'](244.3e6, jobs) == 244.3e6
    assert ns['check_chem_choice'](240.0e6, jobs) == 244.3e6          # a stage lowered it further: fine
    with pytest.raises(AssertionError):
        ns['check_chem_choice'](253.3e6, jobs)                          # the Kaggle bug: fell back to a dearer set
    assert ns['check_chem_choice'](1.0, [dict(status='FAIL', cost=None)]) is None


def test_score_warning_is_loud_below_floor(ns, capsys):
    capsys.readouterr()
    assert ns['score_warning'](33.62274) is None and capsys.readouterr().out == ''
    msg = ns['score_warning'](33.21727)
    assert msg and '33.21727' in msg and 'WARNING' in capsys.readouterr().out


def test_show_prints_to_log(ns, capsys):
    capsys.readouterr()
    ns['show']([dict(name='a', status='FAIL', error='no angle_k_0.kmb')], ['name', 'status', 'error'])
    out = capsys.readouterr().out
    assert 'no angle_k_0.kmb' in out and 'status' in out
