"""Checks for src/openpeach/track_dqi.py (Track A dqi cost model; pure Python, < 2 s).

The kill gate failed, so there is no circuit to simulate with kickmix. These tests check that the model's
traced key-equation solve really decodes (toy fields), that the pruned op set is sound (replaying only the
kept ops reproduces Lambda), and that the full-size counts and the verdict are what docs/track_dqi.md reports.

Run: python -m pytest tests/test_track_dqi.py -q
"""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from openpeach import track_dqi as T  # noqa: E402


@pytest.mark.parametrize('b,t', [(4, 3), (5, 4), (6, 6), (8, 10)])
def test_euclid_forney_decodes(b, t):
    gf = T.GF(b)
    rng = random.Random(b * 100 + t)
    for _ in range(40):
        nu = rng.randint(1, t)
        err = T.random_errors(gf, gf.order, nu, rng)
        S = T.syndromes(gf, err, 2 * t)
        tr, info = T.euclid_trace(gf, S, t)
        lam, om = T.normalised(gf, tr, info['lam'], info['omega'])
        assert len(lam) - 1 == nu
        assert T.forney(gf, lam, om, gf.order) == err


@pytest.mark.parametrize('b,t', [(5, 4), (6, 6), (8, 10)])
def test_pruned_replay_gives_same_lambda(b, t):
    gf = T.GF(b)
    rng = random.Random(7 + b)
    for _ in range(30):
        err = T.random_errors(gf, gf.order, rng.randint(1, t), rng)
        S = T.syndromes(gf, err, 2 * t)
        tr, info = T.euclid_trace(gf, S, t)
        keep = T.prune(tr, info['lam'])
        assert len(keep) <= len(tr.ops)
        vals = T.replay(gf, tr, keep, {v: tr.vals[v] for v in info['inputs']})
        for v in info['lam']:
            if v is not None:
                assert vals[v] == tr.vals[v]


def test_full_size_counts():
    c = T.op_counts(T.GF(12), 35)
    assert c['eliminations'] == 70 and c['rounds'] == 35
    assert c['full'] == {'div': 70, 'rem': 3640, 'aux': 1260}
    assert c['pruned'] == {'div': 70, 'rem': 2414, 'aux': 1260}


def test_kill_gate_fails():
    v = T.kill_gate()
    assert v['proceed'] is False
    assert v['best_ratio'] > 2.0
    assert v['error_value_budget_T'] < 2500     # what a Lambda-only Euclid would leave for error values
