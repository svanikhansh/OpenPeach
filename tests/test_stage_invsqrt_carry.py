"""Unit checks for src/openpeach/stage_invsqrt_carry.py (phase-resynthesis passes).

Run: VQCC_COMP=<competition root> python -m pytest -q tests/test_stage_invsqrt_carry.py

Toy circuits are checked with kickmix on sampled x and several measurement seeds: x restored, scratch clean,
identical phase, fewer executed Toffolis / T gates, and no R.
"""
import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
os.environ.setdefault('VQCC_COMP', str(ROOT / 'data' / 'competition'))

from openpeach import stage_invsqrt as S  # noqa: E402
from openpeach import stage_invsqrt_carry as C  # noqa: E402

km = S._km()
ATLAS_19AC = ROOT / 'data' / 'ext' / 'atlas' / 'kmx' / 'invsqrt' / '19ac00a3612d.kmx'
HEADER = [f'APPEND_TO_REGISTER q{i} r0' for i in range(22)] + ['REGISTER r0 "x"']


def prog_of(lines):
    return S.Prog.from_text('\n'.join(HEADER + lines))


def km_run(prog, xs, seed):
    """kickmix: (phase units, x restored, scratch clean, executed Toffoli-likes, T-like count)."""
    c = km.Circuit(prog.text())
    sim = km.Simulator(batch_size=len(xs), debug_print=False, counting_operations=True, seed=seed)
    x_reg = km.array([km.q(i) for i in range(22)])
    sim.clear_for_shot()
    sim.write_across_shots(x_reg, (xs[None, :].astype(np.uint64) >> np.arange(22, dtype=np.uint64)[:, None]) & 1 == 1)
    sim.do(c)
    back = sim.read_across_shots(x_reg)
    restored = np.array_equal((back.astype(np.uint64) << np.arange(22, dtype=np.uint64)[:, None]).sum(0),
                              xs.astype(np.uint64))
    scratch = km.array([km.q(i) for i in range(22, c.num_qubits)])
    clean = not sim.read_across_shots(scratch).any()
    ph = np.array([S.half_turns_to_units_exact(sim.read_shot_phase(i)) for i in range(len(xs))], dtype=np.uint64)
    st = sim.operation_statistics()
    return ph, restored, clean, int(st.num_toffoli_like)


def assert_same_action(p0, p1, seeds=(1, 2, 3)):
    xs = C.xs_sample(512, 9)
    ph0, r0, c0, _ = km_run(p0, xs, 0)
    assert r0 and c0
    for s in seeds:
        ph1, r1, c1, _ = km_run(p1, xs, s)
        assert r1 and c1
        assert np.array_equal(ph0, ph1)
    assert not any(o.name == 'R' for o in p1.ops)


def resynth(p0, kind, delay=0):
    xs = C.xs_sample(4096, 3)
    per = C.toffoli_weights(p0, xs=xs)
    pieces = C.find_regions(p0, per, xs) if kind == 'region' else C.find_tgroups(p0, per, xs)
    fitted = C.fit_pieces(p0, pieces, xs, delay=delay)
    chosen = C.select_disjoint(fitted)
    return C.apply_pieces(p0, chosen), pieces, chosen


# a fix-up that recomputes v = x0 x1 + x2 with Toffolis although v is a quadratic form of live wires
FIXUP_QUADRATIC = [
    'CCX q0 q1 q22', 'CX q2 q22', 'HMR q22 b0',
    'PUSH_CONDITION if b0', 'CCX q0 q1 q23', 'CX q2 q23', 'Z q23', 'CX q2 q23', 'CCX q0 q1 q23', 'POP_CONDITION',
]

# a fix-up for v = x0 x1 x2 (cubic: no Clifford form in place), but x0 x1 x2 sits on q25 later
FIXUP_DELAYED = [
    'CCX q0 q1 q22', 'CCX q22 q2 q23', 'CCX q0 q1 q22', 'HMR q23 b0',
    'CCZ q0 q1 q2 if b0',
    'CX q3 q4', 'CX q4 q5',
    'CCX q0 q1 q24', 'CCX q24 q2 q25', 'CZ q25 q6', 'CCX q24 q2 q25', 'CCX q0 q1 q24',
    'CX q4 q5', 'CX q3 q4',
]


def test_gf2_solver():
    rng = np.random.default_rng(0)
    cols = rng.integers(0, 2, size=(40, 300)).astype(bool)
    c = rng.integers(0, 2, size=40).astype(bool)
    y = (cols & c[:, None]).sum(0) % 2 == 1
    sol = C.gf2_solve(cols, y)
    assert sol is not None
    assert np.array_equal((cols & sol.astype(bool)[:, None]).sum(0) % 2 == 1, y)
    assert C.gf2_solve(cols[:5], y) is None or np.array_equal(
        (cols[:5] & C.gf2_solve(cols[:5], y).astype(bool)[:, None]).sum(0) % 2 == 1, y)
    res = C.gf2_solve_many(cols, np.array([y, ~y, y]))
    assert res[0] is not None and res[2] is not None


def test_sim_matches_reference_simulator():
    p = prog_of(FIXUP_DELAYED + ['Z_POW q3 0.25', 'NEG', 'CSWAP q4 q5 q6', 'CCZ q0 q1 q2'])
    xs = C.xs_sample(640, 1)
    s = C.Sim(p, xs, 5).run()
    tr = S.simulate(p, xs=xs, seed=5, analyse=False)
    assert np.array_equal(s.phase, tr.phase)
    assert s.toff / s.n == pytest.approx(tr.toff_mean)


def test_region_fixup_replaced_in_place():
    p0 = prog_of(FIXUP_QUADRATIC)
    p1, pieces, chosen = resynth(p0, 'region')
    assert chosen, 'the Toffoli fix-up has a Clifford form and must be found'
    assert_same_action(p0, p1)
    xs = C.xs_sample(512, 2)
    assert km_run(p1, xs, 0)[3] < km_run(p0, xs, 0)[3]


def test_region_fixup_delayed_payment():
    p0 = prog_of(FIXUP_DELAYED)
    xs = C.xs_sample(4096, 3)
    per = C.toffoli_weights(p0, xs=xs)
    fix = [p for p in C.find_regions(p0, per, xs) if p.span == (4, 5)]
    assert fix and fix[0].guards == [0]
    assert not C.fit_pieces(p0, fix, xs, delay=0), 'cubic fix-up has no in-place Clifford form'
    got = C.fit_pieces(p0, fix, xs, delay=40)
    assert got and got[0].fit[0] > 5, 'payment moves to where x0 x1 sits on q24'
    p1 = C.apply_pieces(p0, got)
    assert_same_action(p0, p1)
    xs = C.xs_sample(512, 2)
    assert km_run(p1, xs, 0)[3] < km_run(p0, xs, 0)[3]
    # the whole pass: dead compute/measure/fix-up block and early payments, all exact
    p2, _, chosen = resynth(p0, 'region', delay=40)
    assert chosen
    assert_same_action(p0, p2)
    assert km_run(p2, xs, 0)[3] < km_run(p1, xs, 0)[3]


def test_tgroup_fixup_to_clifford():
    # (-1)^(m x0 x1 x2) paid with 7 T gates on parities; later x0x1x2 is on q25 -> one conditioned Z
    T = [
        'CCX q0 q1 q22', 'CCX q22 q2 q23', 'CCX q0 q1 q22', 'HMR q23 b0',
        'Z_POW q0 0.25 if b0', 'Z_POW q1 0.25 if b0', 'Z_POW q2 0.25 if b0',
        'CX q0 q1', 'Z_POW q1 1.75 if b0', 'CX q2 q1', 'Z_POW q1 0.25 if b0', 'CX q0 q1', 'Z_POW q1 1.75 if b0',
        'CX q2 q1', 'CX q0 q2', 'Z_POW q2 1.75 if b0', 'CX q0 q2',
        'CCX q0 q1 q24', 'CCX q24 q2 q25', 'CZ q25 q6', 'CCX q24 q2 q25', 'CCX q0 q1 q24',
    ]
    p0 = prog_of(T)
    xs = C.xs_sample(512, 2)
    # the T fix-up is correct to begin with
    ph, r, c, _ = km_run(p0, xs, 4)
    assert r and c
    p1, pieces, chosen = resynth(p0, 'tgroup')
    assert pieces and chosen
    assert not any(C._tlike(o) for o in p1.ops)
    assert_same_action(p0, p1)


def test_non_clifford_piece_is_kept():
    # a CCZ on three independent x bits has no Clifford form anywhere
    p0 = prog_of(['CCZ q0 q1 q2', 'CCX q0 q1 q22', 'CCX q0 q1 q22'])
    p1, pieces, chosen = resynth(p0, 'region', delay=10)
    assert not any(p.span == (0, 1) for p in chosen)


def test_bit_safety_blocks_live_bits():
    # the region writes b1, which is read afterwards: it must not be a candidate
    p0 = prog_of(['CCX q0 q1 q22', 'HMR q22 b1', 'CZ q0 q1 if b1', 'CCX q0 q1 q22', 'HMR q22 b2',
                  'Z q3 if b1', 'CZ q0 q1 if b2'])
    xs = C.xs_sample(1024, 3)
    per = C.toffoli_weights(p0, xs=xs)
    for p in C.find_regions(p0, per, xs):
        a, b = p.span
        assert not (a <= 1 < b and b <= 5)


@pytest.mark.skipif(not ATLAS_19AC.exists(), reason='Atlas 19ac00a3 not present')
def test_19ac_tgroup_has_no_clifford_form():
    """The b2124 T fix-up of 19ac00a3 (7 T at P=1/2): its phase is not a quadratic form at any op."""
    P = S.Prog.load(ATLAS_19AC)
    xs = C.xs_sample(1536, 5)
    groups = C.find_tgroups(P, None, xs)
    assert sum(g.n_t for g in groups) == 7
    assert not C.fit_pieces(P, groups, xs)
