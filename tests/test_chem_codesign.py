# Copyright 2026 Syed Asad Ali and the OpenSalt contributors. Licensed under Apache-2.0.
"""Fast tests for opensalt.chem_codesign (torch metrics vs the official numpy gate, floor, prices, loader sim)."""
import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
torch = pytest.importorskip('torch')
torch.set_num_threads(5)

COMP = Path(os.environ.get('VQCC_COMP', ROOT / 'data' / 'competition'))
FAM = next((p for p in [ROOT / 'kaggle_upload' / 'opensalt-inputs' / 'v13_chem' / 'dfthcsos']
            if (p / 'submission.npz').exists()), None)
pytestmark = pytest.mark.skipif(FAM is None or not (COMP / 'verifiers' / 'dfthcsos').exists(),
                                reason='needs the V13 chemistry family and the official verifier')


@pytest.fixture(scope='module')
def ctx():
    from opensalt.chem_codesign import fit as F
    z = F.load_table(FAM / 'submission.npz')
    return F, z, F.ChemFit(z['tree_edges'])


def test_torch_metrics_match_official(ctx):
    F, z, cf = ctx
    om = F.official_metrics(z['angle_words'], z['W'], z['H2_I'], z['tree_edges'])
    assert om['passes']
    m = cf.metrics_np(z['angle_words'], z['W'], z['H2_I'])
    for k in ('lambda_eff', 'error_1', 'error_2', 'E_gap', 'Lambda'):
        assert abs(m[k] - om[k]) < 1e-10 * max(1.0, abs(om[k])), k
    sb = F.slack_breakdown(cf, z['angle_words'], z['W'], z['H2_I'])
    assert abs(sb['lambda_from_slack'] - om['lambda_eff']) < 1e-9


def test_float32_screen_close(ctx):
    F, z, _ = ctx
    cf32 = F.ChemFit(z['tree_edges'], dtype=torch.float32)
    m = cf32.metrics_np(z['angle_words'], z['W'].astype(np.float32), z['H2_I'].astype(np.float32))
    assert abs(m['lambda_eff'] - 46.86209) < 1e-2
    assert abs(m['error_2'] - 0.02) < 2e-3


def test_floor_and_prices(ctx):
    F, z, cf = ctx
    w, fl = cf.pure_error2_floor(z['angle_words'], w0=z['W'], sweeps=20)
    assert w.shape == z['W'].shape and 380 < fl < 400          # 383.4 mHa^2 at convergence
    mu = cf.multipliers(z['angle_words'], z['W'], z['H2_I'])
    assert mu['rel_residual'] < 1e-2 and mu['mu_2'] > 0 and mu['mu_gap'] > 0


def test_refit_runs_and_stays_feasible(ctx):
    F, z, cf = ctx
    w, h, info = cf.refit(z['angle_words'], z['W'], z['H2_I'], iters=5, outer=1)
    om = F.official_metrics(z['angle_words'], w, h, z['tree_edges'])
    assert np.isfinite(om['lambda_eff']) and om['lambda_eff'] < 46.87


def test_loader_sim_and_edits():
    pytest.importorskip('kickmix')
    from opensalt.chem_codesign import search as S
    fam = S.Family(FAM)
    assert sum(fam.static_tof) == 3217
    k = 14
    ops = fam.parsed[k][1]
    assert np.array_equal(S.simulate(ops, fam.regs, fam.batch(fam.words, k - 1)), fam.batch(fam.words, k))
    i = S.word_target_ccx(fam, k)[0]
    words = fam.chain(k, S.edit_delete(ops, i))
    changed = np.nonzero((words != fam.words).any(0))[0]
    assert len(changed) and changed.min() >= 5 * k
    # dropping a phase fixup must be caught
    j = next(n for n, o in enumerate(ops) if o[0] == 'CZ' and o[2] is not None)
    with pytest.raises(S.SimError):
        S.simulate(ops[:j] + ops[j + 1:], fam.regs, fam.batch(fam.words, k - 1))


@pytest.mark.skipif(not torch.cuda.is_available(), reason='no CUDA')
def test_cuda_matches_cpu(ctx):
    F, z, cf = ctx
    g = F.ChemFit(z['tree_edges'], device='cuda')
    a = g.metrics_np(z['angle_words'], z['W'], z['H2_I'])
    b = cf.metrics_np(z['angle_words'], z['W'], z['H2_I'])
    assert abs(a['lambda_eff'] - b['lambda_eff']) < 1e-9
