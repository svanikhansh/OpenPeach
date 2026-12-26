"""Dry run of the notebook's driver cells (stages 2-5) with a stubbed `lib`: catches NameError/KeyError between cells
and checks the guard wiring end to end (a cheaper stage candidate is kept, the archive holds the kept files).
No kickmix or verifier work is done here, so it runs in a second.
"""
import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
CELLS = ROOT / 'notebooks' / 'cells'


def run_cell(g, name):
    exec(compile((CELLS / name).read_text(), name, 'exec'), g)


def test_driver_cells_dry_run(tmp_path, monkeypatch):
    monkeypatch.setenv('VQCC_WORK', str(tmp_path / 'work'))
    monkeypatch.setenv('VQCC_INPUT', str(tmp_path / 'input'))
    monkeypatch.setenv('VQCC_FAST', '0')   # this test drives the guarded stages
    g = {}
    run_cell(g, '01_config.py')
    shutil.copyfile(ROOT / 'src' / 'opensalt' / 'vqcc_lib.py', g['PIPE'] / 'vqcc_lib.py')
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
        if command == 'chem_h2i_refit':
            return dict(changed=False, lambda_before=46.86, log=[])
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
    assert g['CHOSEN']['invsqrt']['path'].endswith('opensalt_optimized.kmb')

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
    g['GPU_STAGES_ON_CPU'] = True      # exercise the stage on machines without CUDA
    run_cell(g, '54_gpu_search.py')     # the stub chemistry file has no words: the stage must fail softly
    assert 'error' in g['GPU_REPORT']['gpu_chem_fit']

    run_cell(g, '61_package.py')
    run_cell(g, '62_summary.py')
    summary = json.loads((g['REPORTS'] / 'summary.json').read_text())
    kept = {r['stage']: r['kept'] for r in summary['stages']}
    assert kept == {'chem_selector': False, 'invsqrt_parity': False, 'invsqrt_optimize': True, 'invsqrt_carry': False, 'dqi_optimize': False, 'chem_optimize': True,
                    'chem_weight_refit': False, 'chem_compile': False, 'chem_h2i_refit': False, 'gpu_chem_fit': False,
                    'gpu_dqi_failsim': False}
    assert (g['WORK'] / 'submission.zip').exists()


@pytest.mark.parametrize('mode', ['cheapest', 'prefer', 'observed', 'prefer_observed', 'reroll', 'reroll_confirmed',
                                  'reroll_beaten', 'relayout', 'relayout_mismatch'])
def test_fast_mode_trusts_published_runs_and_verifies_only_chemistry(tmp_path, monkeypatch, mode):
    """FAST: trusted invsqrt/dqi files are never re-run, the cheapest trusted dqi wins (also from an auto-found
    output beside the listed dataset), no Tony/Atlas work happens, and the chemistry is verified under both salts.
    With DQI_PREFER naming an unconfirmed (here costlier) trusted file, that file wins and no extra salt is run.
    A cheaper file whose public draw is known to have failed shots (LB_OBSERVED) is costed at that draw and loses to
    the confirmed file; named by DQI_PREFER it still wins, but its expected leaderboard cost carries the failures.
    A reroll variant whose own board draw is confirmed is not forced: it competes on cost with the other confirmed
    files, so a cheaper confirmed file (Atakan Aldemir V5 against our Version 11 variant) wins.
    With V5's dqi attached, Mingkang Yan's relayout is rebuilt; confirmed files rank by their board cost (LB_BOARD), so
    the relayout wins although its default-salt run is dearer. A rebuild that does not match his bytes is not used."""
    monkeypatch.setenv('VQCC_WORK', str(tmp_path / 'work'))
    monkeypatch.setenv('VQCC_INPUT', str(tmp_path / 'input'))
    monkeypatch.delenv('VQCC_FAST', raising=False)
    g = {}
    run_cell(g, '01_config.py')
    on = {k for k, v in g['STAGES'].items() if v['on']}
    assert g['FAST'] and on == set(g['FAST_STAGE_MINUTES'])
    assert all(g['STAGES'][k]['minutes'] <= 6 for k in on)
    for v in g['STAGES'].values():   # this test checks the trusted-file path; the stages are covered above
        v['on'] = False
    shutil.copyfile(ROOT / 'src' / 'opensalt' / 'vqcc_lib.py', g['PIPE'] / 'vqcc_lib.py')

    def touch(p, text):
        p = Path(p)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    ds = g['OPENSALT_INPUTS'] / 'v30'
    inv = touch(ds / 'invsqrt.kmb', 'inv')
    dqi_old = touch(ds / 'dqi.kmb', 'dqi-old')
    for k in range(2):
        touch(ds / 'dfthcsos' / f'angle_k_{k}.kmb', f'L{k}')
    np.savez(ds / 'dfthcsos' / 'submission.npz', W=np.zeros(1))
    dqi_new = touch(tmp_path / 'input' / 'notebooks' / 'atakan' / 'v13' / 'dqi.kmb', 'dqi-new')   # auto root
    g.update(PY=sys.executable, COMP=ROOT / 'data' / 'competition', ATLAS=tmp_path / 'atlas', TONY=tmp_path / 'tony',
             SYED=None)
    run_cell(g, '10_runner.py')
    s = g['sha']
    g['TRUSTED'] = {s(inv): dict(task='invsqrt', score=58597.44, num_qubits=36, toffoli_count=1388.7, note='inv'),
                    s(dqi_old): dict(task='dqi', score=3.0463e11, num_qubits=900, note='old'),
                    s(dqi_new): dict(task='dqi', score=3.0459e11, num_qubits=900, note='new')}
    g['LB_CONFIRMED'] = {'dqi': {s(dqi_old): 'old', s(dqi_new): 'new'}}
    g['DQI_PREFER'] = None
    g['DQI_REROLL'] = 0
    if mode == 'reroll':   # variant 3 of the (observed, 2-failure) cheaper file is built, fully verified and shipped
        g['LB_CONFIRMED'] = {'dqi': {s(dqi_old): 'old'}}
        g['LB_OBSERVED'] = {'dqi': {s(dqi_new): (2, 'new on the board')}}
        g['DQI_REROLL'], g['DQI_REROLL_BASE'] = 3, s(dqi_new)
    if mode in ('reroll_confirmed', 'reroll_beaten'):   # variant 3 of the observed file drew clean on the board
        variant = hashlib.sha256((dqi_new.read_text() + '|reroll3').encode()).hexdigest()
        g['LB_OBSERVED'] = {'dqi': {s(dqi_new): (2, 'new on the board')}}
        g['LB_CONFIRMED'] = {'dqi': {s(dqi_old): 'old', variant: 'variant 3'}}
        g['DQI_REROLL'], g['DQI_REROLL_BASE'] = 3, s(dqi_new)
        if mode == 'reroll_beaten':   # a cheaper confirmed file, as the V5 decoder is against our Version 11 variant
            g['TRUSTED'][s(dqi_old)]['score'] = 3.0455e11
    relaid = g['BUILD'] / 'dqi' / 'v5_beam.kmb'
    if mode.startswith('relayout'):   # dqi_new plays V5; its beam relayout drew a better board score
        g['V5_DQI_SHA'], g['DQI_RELAYOUT'] = s(dqi_new), 'beam'
        beam_sha = hashlib.sha256((dqi_new.read_text() + '|beam').encode()).hexdigest()
        g['TRUSTED'][beam_sha] = dict(task='dqi', score=3.0460e11, num_qubits=900, note='beam')
        g['LB_CONFIRMED'] = {'dqi': {s(dqi_old): 'old', s(dqi_new): 'V5', beam_sha: 'beam'}}
        g['LB_BOARD'] = {'dqi': {s(dqi_new): (33.95328, 58597.44, 2.4399e8), beam_sha: (33.95330, 58597.44, 2.4399e8)}}
    if mode == 'prefer':
        g['LB_CONFIRMED'] = {'dqi': {s(dqi_new): 'new'}}
        g['DQI_PREFER'] = s(dqi_old)
    if mode in ('observed', 'prefer_observed'):   # old is confirmed; new is cheaper but drew 2 failures on the board
        g['LB_CONFIRMED'] = {'dqi': {s(dqi_old): 'old'}}
        g['LB_OBSERVED'] = {'dqi': {s(dqi_new): (2, 'new on the board')}}
        g['DQI_PREFER'] = s(dqi_new) if mode == 'prefer_observed' else None
    calls = []

    def fake_lib(command, quiet=False, **a):
        calls.append((command, a.get('salt')))
        if command == 'verify_chem':
            return dict(status='PASS', score=2.4399e8, lambda_eff=46.86, num_qubits=405, toffoli_count=12856.0)
        if command == 'dqi_variant':
            out = Path(a['out']); out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(Path(a['src']).read_text() + f"|reroll{a['n']}")
            return dict(out=str(out), sha256=s(out), n=a['n'], qubit=899)
        if command == 'dqi_relayout':
            out = Path(a['out']); out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(Path(a['src']).read_text() + ('|beam' if mode == 'relayout' else '|other'))
            return dict(out=str(out), sha256=s(out), match=mode == 'relayout', instructions_removed=192591)
        if command == 'verify_dqi':
            return dict(status='PASS', score=3.04591e11, num_qubits=900, toffoli_count=315398.5, value_errors=0,
                        phase_errors=0, repetition_factor=1.1912604648115832)
        if command == 'preflight':
            root = Path(a['root'])
            return dict(members=['invsqrt.kmb', 'dqi.kmb'] + sorted(f'dfthcsos/{p.name}' for p in
                                                                    (root / 'dfthcsos').iterdir()))
        raise AssertionError(f'FAST mode ran {command}')

    g['lib'] = fake_lib
    for cell in ('21_tony.py', '31_invsqrt_candidates.py', '32_invsqrt_optimize.py', '34_invsqrt_full.py',
                 '41_dqi_candidates.py', '42_dqi_optimize.py', '51_chem_candidates.py', '52_chem_refit.py',
                 '53_chem_final.py', '54_gpu_search.py', '61_package.py', '62_summary.py'):
        run_cell(g, cell)
    assert g['RESULTS']['invsqrt']['score'] == 58597.44 and g['RESULTS']['invsqrt']['trusted'] == 'inv'
    want = {'cheapest': (3.0459e11, dqi_new), 'prefer': (3.0463e11, dqi_old), 'observed': (3.0463e11, dqi_old),
            'prefer_observed': (3.0459e11, dqi_new), 'reroll': (3.04591e11, g['BUILD'] / 'dqi' / 'reroll_3.kmb'),
            'reroll_confirmed': (3.04591e11, g['BUILD'] / 'dqi' / 'reroll_3.kmb'), 'reroll_beaten': (3.0455e11, dqi_old),
            'relayout': (3.0460e11, relaid), 'relayout_mismatch': (3.0459e11, dqi_new)}[mode]
    assert g['RESULTS']['dqi']['score'] == want[0] and g['CHOSEN']['dqi']['path'] == str(want[1])
    if mode.startswith('reroll'):   # the variant ran the full official check
        assert ('dqi_variant', None) in calls and ('verify_dqi', g['SALT']) in calls
        assert g['RESULTS']['dqi']['expected_lb_cost'] == want[0]   # unknown draw: no failures assumed; known: its cost
        assert (g['DQI_PREFER'] is None) == (mode != 'reroll')      # only a new draw is forced
        calls[:] = [c for c in calls if c[0] not in ('dqi_variant', 'verify_dqi')]
    if mode.startswith('relayout'):   # built from V5, never re-verified (trusted, or refused on a byte mismatch)
        assert ('dqi_relayout', None) in calls and not any(c[0] == 'verify_dqi' for c in calls)
        calls[:] = [c for c in calls if c[0] != 'dqi_relayout']
        if mode == 'relayout':
            ref = g['REFERENCE_COSTS']
            board = {k: ref['dqi'] * (ref['invsqrt'] / inv_c) * (ref['dfthcsos'] / chem) / lb ** 3
                     for k, (lb, inv_c, chem) in g['LB_BOARD']['dqi'].items()}
            assert g['RESULTS']['dqi']['expected_lb_cost'] == pytest.approx(board[beam_sha])
            assert board[beam_sha] < board[s(dqi_new)]
    if mode == 'prefer_observed':   # the projection uses the 2-failure board draw, not the 0-failure default run
        assert g['RESULTS']['dqi']['expected_lb_cost'] == pytest.approx(3.0459e11 * g['DQI_R'][2] / g['DQI_R'][0])
    assert calls == [('verify_chem', ''), ('preflight', None), ('verify_chem', g['SECOND_SALT'])]
    assert not (g['BUILD'] / 'tony').exists() and (g['WORK'] / 'submission.zip').exists()


@pytest.mark.parametrize('top_public', [False, True])
def test_fast_mode_runs_the_file_optimizers_on_short_budgets(tmp_path, monkeypatch, top_public):
    """FAST with its default stages on: the chemistry and invsqrt optimizers run on the trusted winners under the
    guard; 'no candidate' keeps the winner, and the run still packages the trusted files. An untrusted attached dqi
    gets one full check: a dearer one is turned away; a byte copy of the top public dqi (CRC table) keeps its public
    board draw, so its cheaper default-salt cost wins without extra salts."""
    monkeypatch.setenv('VQCC_WORK', str(tmp_path / 'work'))
    monkeypatch.setenv('VQCC_INPUT', str(tmp_path / 'input'))
    monkeypatch.delenv('VQCC_FAST', raising=False)
    g = {}
    run_cell(g, '01_config.py')
    shutil.copyfile(ROOT / 'src' / 'opensalt' / 'vqcc_lib.py', g['PIPE'] / 'vqcc_lib.py')
    ds = g['OPENSALT_INPUTS'] / 'v30'
    ds.mkdir(parents=True)
    (ds / 'invsqrt.kmb').write_text('inv')
    (ds / 'dqi.kmb').write_text('dqi')
    (ds / 'dfthcsos').mkdir()
    for k in range(2):
        (ds / 'dfthcsos' / f'angle_k_{k}.kmb').write_text(f'L{k}')
    np.savez(ds / 'dfthcsos' / 'submission.npz', W=np.zeros(1))
    newer = tmp_path / 'input' / 'notebooks' / 'someone' / 'v2' / 'dqi.kmb'   # an untrusted newer archive
    newer.parent.mkdir(parents=True)
    newer.write_text('dqi-newer')
    g.update(PY=sys.executable, COMP=ROOT / 'data' / 'competition', ATLAS=tmp_path / 'atlas', TONY=tmp_path / 'tony',
             SYED=None)
    run_cell(g, '10_runner.py')
    if top_public:
        import zlib
        g['TOP_PUBLIC'] = dict(g['TOP_PUBLIC'], members={'dqi.kmb': (zlib.crc32(newer.read_bytes()), newer.stat().st_size)})
    s = g['sha']
    g['TRUSTED'] = {s(ds / 'invsqrt.kmb'): dict(task='invsqrt', score=58597.44, num_qubits=36, toffoli_count=1388.7,
                                                note='inv'),
                    s(ds / 'dqi.kmb'): dict(task='dqi', score=3.0459e11, num_qubits=900, note='dqi')}
    g['LB_CONFIRMED'] = {'dqi': {s(ds / 'dqi.kmb'): 'dqi'}}
    calls = []

    def fake_lib(command, quiet=False, **a):
        calls.append(command)
        if command == 'verify_chem':
            return dict(status='PASS', score=2.4399e8, lambda_eff=46.86, num_qubits=405, toffoli_count=12856.0)
        if command == 'preflight':
            root = Path(a['root'])
            return dict(members=['invsqrt.kmb', 'dqi.kmb'] + sorted(f'dfthcsos/{p.name}' for p in
                                                                    (root / 'dfthcsos').iterdir()))
        if command == 'verify_dqi':   # dearer than the confirmed file even with 0 failures: extra salts skipped
            return dict(status='PASS', score=3.04e11 if top_public else 3.1e11, num_qubits=900, toffoli_count=3.2e5, value_errors=0,
                        phase_errors=0, repetition_factor=1.1913)
        if command in ('chem_optimize', 'chem_refine', 'chem_h2i_refit', 'invsqrt_optimize', 'invsqrt_carry'):
            return dict(changed=False, log=[], before={}, after={})
        raise AssertionError(f'unexpected {command}')

    g['lib'] = fake_lib
    for cell in ('21_tony.py', '31_invsqrt_candidates.py', '32_invsqrt_optimize.py', '34_invsqrt_full.py',
                 '41_dqi_candidates.py', '42_dqi_optimize.py', '51_chem_candidates.py', '52_chem_refit.py',
                 '53_chem_final.py', '54_gpu_search.py', '61_package.py', '62_summary.py'):
        run_cell(g, cell)
    for c in ('chem_optimize', 'chem_refine', 'invsqrt_optimize', 'invsqrt_carry'):
        assert c in calls
    log = {r['stage']: r for r in g['STAGE_LOG']}
    for name in g['FAST_STAGE_MINUTES']:
        assert log[name]['note'] != 'off in CONFIG' and not log[name]['kept'], log[name]
    assert log['dqi_optimize']['note'] == 'off in CONFIG'
    assert g['RESULTS']['invsqrt']['score'] == 58597.44 and (g['WORK'] / 'submission.zip').exists()
    assert calls.count('verify_dqi') == 1
    if top_public:
        assert g['RESULTS']['dqi']['score'] == 3.04e11 and g['CHOSEN']['dqi']['path'] == str(newer)
    else:
        assert g['RESULTS']['dqi']['score'] == 3.0459e11   # checked, the guard kept the confirmed file
