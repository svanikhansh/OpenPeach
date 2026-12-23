"""Checks for src/opensalt/track_dqi_ideas.py (dqi decoder research models; pure Python + numpy, ~1 s).

Run: python -m pytest tests/test_track_dqi_ideas.py -q
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from opensalt import track_dqi_ideas as I  # noqa: E402


def test_score_reproduces_public_cost():
    assert I.cost(900, 315_701) == pytest.approx(3.0463e11, rel=5e-4)
    assert I.ratio(900, I.T_budget(0.85, 900)) == pytest.approx(0.85)
    assert round(I.T_budget(0.85, 900)) == 268_349


def test_weight_distribution_and_R():
    w = I.weight_distribution()
    assert w.sum() == pytest.approx(1.0)
    assert w[:18].sum() == pytest.approx(7.71e-7, rel=1e-2)
    assert (w * range(36)).sum() == pytest.approx(31.047, abs=1e-3)
    assert I.repetition_factor(0) == pytest.approx(1.19126, abs=1e-5)
    assert I.repetition_factor(1) == pytest.approx(1.19673, abs=1e-4)


def test_explicit_tower_multipliers_are_correct():
    tab = I.tower_rank_table()
    want = {'GF(4)': 3, 'GF(8)': 6, 'GF(16)': 9, 'GF(64)=GF(4)^3': 15, 'GF(2^12)=GF(8)^4': 42,
            'GF(2^12)=GF(16)^3': 45, 'GF(2^12)=GF(64)^2': 45, 'GF(2^24)=GF(16)^6': 99}
    for name, rank in want.items():
        bits, r, ok = tab[name]
        assert ok, name
        assert r == rank, name


def test_lower_and_best_known_bounds():
    assert I.griesmer_lower_bound(12) == 31
    assert I.MU2_BEST_KNOWN[12] == 42 and I.MU2_EXACT[6] == 15


def test_euclid_point_models():
    em = I.euclid_point_model()
    assert em['points'] == 1890 and em['pairs'] == 443
    assert em['apply_T'] == 42 * 1890
    eo = I.eo_euclid_points()
    assert eo['steps'] == 17 and eo['points'] == 459
    # half-GCD style recursion loses at t = 35 (n = 70) and only wins well above it
    assert I.hgcd_points(70) > em['points']
    assert I.hgcd_points(400) < I.euclid_point_model(200)['points']


def test_blocked_euclid_never_pays_under_q_squared():
    rows = [r for r in I.ideas() if r['idea'].startswith('B')]
    assert rows and all(r['ratio'] > 1.0 for r in rows)


def test_no_substantiated_idea_reaches_085():
    # only rows built on guessed ([G]) inputs get under 0.90
    for r in I.ideas():
        if r['ratio'] <= 0.90:
            assert r['kind'] == 'G', r['idea']
