"""Unit checks for src/opensalt/stage_chem.py (chemistry stage).

Run: <venv>/bin/python -m pytest tests/test_stage_chem.py -q   (about 1 minute; uses the local kickmix wheel)
Input: the Atlas frontier chemistry set (33.62344 notebook); skipped when the dataset is absent.
"""
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
COMP = ROOT / 'data' / 'competition'
FRONTIER = ROOT / 'data' / 'ext' / 'atlas' / 'frontier' / 'qcc_33_62344_submission' / 'dfthcsos'
os.environ.setdefault('VQCC_COMP', str(COMP))
sys.path.insert(0, str(ROOT / 'src' / 'opensalt'))

pytestmark = pytest.mark.skipif(not FRONTIER.is_dir(), reason='Atlas frontier chemistry set not present')

import stage_chem as S  # noqa: E402


@pytest.fixture(scope='module')
def fam():
    return S.load_family(FRONTIER)


def _family_copy(tmp_path, texts=None):
    d = tmp_path / 'fam'
    shutil.copytree(FRONTIER, d)
    for k, txt in (texts or {}).items():
        S.write_text_kmb(txt, d / f'angle_k_{k}.kmb')
    return d


def _inject(text, extra):
    """Insert gate lines right after the register declarations."""
    lines = text.splitlines()
    cut = max(i for i, l in enumerate(lines) if l.startswith(('APPEND_TO_REGISTER', 'REGISTER'))) + 1
    return '\n'.join(lines[:cut] + extra + lines[cut:]) + '\n'


def test_symbolic_sim_matches_official_words(fam):
    # every loader, simulated on all 2*NV verified shots, ends at the officially recovered words, clean
    assert fam['nv'] == 1219 and fam['J'] == 5 and fam['brot'] == 7 and fam['K'] == 15
    for k in range(fam['K']):
        prev, cur = S.batches(fam, k)
        r = S.check_loader(fam['texts'][k], prev, cur, fam['nv'])
        assert r['ok'], (k, r['stats'])
        assert r['stats']['CCX'] == fam['static'][k]
    assert sum(fam['static']) * 2 == fam['toffoli_mean'] == 6450


def test_cost_model_matches_official_score(fam):
    from dfthcsos.verify import load_inputs, evaluate_words
    inp = load_inputs(FRONTIER / 'submission.npz')
    edges = np.load(FRONTIER / 'submission.npz')['tree_edges']
    m = evaluate_words(inp, fam['words'], edges, fam['brot'])
    tab = S.cmd_chem_shape_table(dict(dir=str(FRONTIER), _fam=fam))
    assert tab['base_T'] == 12872 and tab['base_Q'] == 405
    cost = m['lambda_eff'] * tab['base_T'] * tab['base_Q']
    assert abs(cost - 244296642.56831345) < 1e-3  # official verifier, default salt


def test_peephole_finds_nothing_on_frontier(fam):
    for k in (0, 7, 14):
        prev, cur = S.batches(fam, k)
        assert S.peephole_loader(fam['texts'][k], prev, cur, fam['nv'])['saved'] == 0


def test_peephole_removes_injected_redundancy_and_keeps_words(fam, tmp_path):
    from dfthcsos.scoreinfra.circuits import load_circuits, recover_words_from_circuits
    # q8 & q10 is 0 on every address < 1219 (256 + 1024 > 1218): deletable.
    # CCX q0 q1 q200 twice: the second is an uncompute -> HMR + CZ fix-up (phase checked by the verifier).
    k = 0
    prev, cur = S.batches(fam, k)
    bad = _inject(fam['texts'][k], ['CCX q8 q10 q11', 'CCX q0 q1 q200', 'CX q200 q46', 'CX q200 q46', 'CCX q0 q1 q200'])
    assert S.check_loader(bad, prev, cur, fam['nv'])['ok']
    r = S.peephole_loader(bad, prev, cur, fam['nv'])
    assert r['saved'] == 2 and r['stats']['zero'] == 1 and r['stats']['mbu'] == 1
    assert S.check_loader(r['text'], prev, cur, fam['nv'])['ok']
    d = _family_copy(tmp_path, {k: r['text']})
    words, _, tof = recover_words_from_circuits(load_circuits(d), num_vectors=fam['nv'], num_angles=fam['N'] - 1,
                                                shots_per_address=64, seed=12345)
    assert np.array_equal(words, fam['words'])          # identical words on all 1,219 addresses
    assert tof == fam['toffoli_mean'] + 2                # only the injected compute CCX remains (x2 passes)


def test_optimizer_guard(tmp_path, fam):
    from dfthcsos.verify import verify
    # 1) the frontier: no change, out is a byte copy, input untouched
    out = tmp_path / 'out1'
    r = S.cmd_chem_optimize(dict(dir=str(FRONTIER), out=str(out), budget_s=120, probe_brot=False))
    assert r['changed'] is False and r['before']['status'] == 'PASS'
    for f in FRONTIER.iterdir():
        assert (out / f.name).read_bytes() == f.read_bytes()
    # 2) a family with injected redundant Toffolis: the optimiser removes them and its output passes
    bad = _inject(fam['texts'][3], ['CCX q8 q10 q12', 'CCX q9 q10 q13'])
    src = _family_copy(tmp_path, {3: bad})
    out2 = tmp_path / 'out2'
    r2 = S.cmd_chem_optimize(dict(dir=str(src), out=str(out2), budget_s=120, probe_brot=False, shape_table=False))
    assert r2['changed'] is True and r2['after']['cost'] < r2['before']['cost']
    assert r2['after']['T'] == 12872
    v = verify(out2, salt='another-salt')
    assert v['status'] == 'PASS' and v['toffoli_count'] == 12872


def test_expected_toffolis_counts_conditioned_gates_at_their_probability():
    text = '\n'.join(['CCX q0 q1 q2', 'CCZ q0 q1 q2 if b0', 'PUSH_CONDITION if b1', 'CCX q0 q1 q3',
                      'CSWAP q0 q1 q2 if b2', 'POP_CONDITION', 'CX q0 q1', 'HMR q2 b3'])
    assert S.expected_toffolis(text) == 1 + 0.5 + 0.5 + 0.25
