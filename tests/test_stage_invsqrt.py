"""Unit checks for src/openpeach/stage_invsqrt.py.

Run (macOS venv with the kickmix wheel, or the Kaggle kickmix subprocess):
    VQCC_COMP=<competition root> python -m pytest -q tests/test_stage_invsqrt.py

Synthetic circuits check that every rewrite preserves the circuit's action (kickmix simulation, several
measurement seeds); the Atlas 36-qubit circuit 19ac00a3 (when present) checks the cost model against the
official verifier receipt and that refitted angles survive a kickmix round trip.
"""
import math
import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
os.environ.setdefault('VQCC_COMP', str(ROOT / 'data' / 'competition'))

from openpeach import stage_invsqrt as S  # noqa: E402

km = S._km()
ATLAS_19AC = ROOT / 'data' / 'ext' / 'atlas' / 'kmx' / 'invsqrt' / '19ac00a3612d.kmx'
HEADER = [f'APPEND_TO_REGISTER q{i} r0' for i in range(22)] + ['REGISTER r0 "x"']


def prog_of(lines):
    return S.Prog.from_text('\n'.join(HEADER + lines))


def km_run(prog, xs, seed):
    """kickmix simulation: (phase units, x restored, scratch clean, toffoli count)."""
    c = km.Circuit(prog.text())
    B = len(xs)
    sim = km.Simulator(batch_size=B, debug_print=False, counting_operations=True, seed=seed)
    x_reg = km.array([km.q(i) for i in range(22)])
    sim.clear_for_shot()
    bits = (xs[None, :].astype(np.uint64) >> np.arange(22, dtype=np.uint64)[:, None]) & 1 == 1
    sim.write_across_shots(x_reg, bits)
    sim.do(c)
    back = sim.read_across_shots(x_reg)
    restored = np.array_equal((back.astype(np.uint64) << np.arange(22, dtype=np.uint64)[:, None]).sum(0),
                              xs.astype(np.uint64))
    scratch = km.array([km.q(i) for i in range(22, c.num_qubits)])
    clean = not sim.read_across_shots(scratch).any() if c.num_qubits > 22 else True
    ph = np.array([S.half_turns_to_units_exact(sim.read_shot_phase(i)) for i in range(B)], dtype=np.uint64)
    return ph, restored, clean, int(sim.operation_statistics().num_toffoli_like), c.num_qubits


def xs_sample(n=512, seed=0):
    rng = np.random.default_rng(seed)
    return np.sort(rng.choice(np.arange(1, S.MAX_X + 1), size=n, replace=False)).astype(np.int64)


def assert_same_action(p0, p1, seeds=(1, 2, 3)):
    xs = xs_sample()
    ph0, r0, c0, _, _ = km_run(p0, xs, 0)
    assert r0 and c0
    for s in seeds:
        ph1, r1, c1, _, _ = km_run(p1, xs, s)
        assert r1 and c1
        assert np.array_equal(ph0, ph1)


# --------------------------------------------------------------------------------------------- helpers

def test_angle_text_round_trip():
    rng = np.random.default_rng(0)
    for u in [1, 2, 3, (1 << 63) - 1, 1 << 63, (1 << 64) - 1] + [int(v) for v in rng.integers(0, 1 << 63, 50)]:
        assert S.half_turns_units(S.units_to_half_turn_text(u)) == u


def test_packed_sim_matches_kickmix_phase():
    p = prog_of(['CCX q0 q1 q22', 'CZ q22 q2', 'Z_POW q22 1.9999999997615840760', 'Z_POW q3 0.25',
                 'HMR q22 b0', 'CZ q0 q1 if b0', 'CSWAP q4 q5 q6', 'CX q5 q23', 'CCZ q23 q7 q8',
                 'CX q5 q23', 'CSWAP q4 q5 q6', 'NEG', 'Z_POW q9 1.5', 'BIT_INVERT b0', 'BIT_INVERT b0 if b0'])
    xs = xs_sample(256)
    tr = S.simulate(p, xs=xs, seed=5)
    ph, restored, clean, _, _ = km_run(p, xs, 9)
    assert restored and clean and tr.ok_restore
    assert np.array_equal(tr.phase, ph)


# --------------------------------------------------------------------------------------------- peephole

def test_peephole_mbu_and_constant_control_preserve_action():
    p0 = prog_of([
        'CCX q0 q1 q22', 'CZ q22 q2', 'CCX q0 q1 q22',              # uncompute by Toffoli -> MBU
        'X q24', 'CCX q24 q3 q23', 'CZ q23 q4', 'CCX q24 q3 q23', 'X q24',   # constant-1 control -> CX
        'CCX q5 q6 q23', 'CCX q5 q6 q24', 'CCX q24 q7 q25', 'CZ q25 q8',     # q24 == q5&q6 already on q23
        'CCX q24 q7 q25', 'CCX q5 q6 q24', 'CCX q5 q6 q23',
    ])
    xs = xs_sample(4096, seed=3)
    tr = S.simulate(p0, xs=xs)
    rw = S.peephole_rewrites(p0, tr)
    kinds = {why for _, _, _, why in rw}
    assert 'mbu-uncompute' in kinds and ('product=c1' in kinds or 'product=c0' in kinds)
    p1 = S.apply_rewrites(p0, rw)
    assert_same_action(p0, p1)
    _, _, _, t0, _ = km_run(p0, xs_sample(), 0)
    _, _, _, t1, _ = km_run(p1, xs_sample(), 0)
    assert t1 < t0
    assert not any(o.name == 'R' for o in p1.ops)


def test_peephole_conditioned_op_keeps_condition():
    p0 = prog_of(['HMR q26 b5', 'CCX q0 q1 q22', 'CZ q22 q2', 'CCX q0 q1 q22 if b5',
                  'BIT_INVERT b5', 'CCX q0 q1 q22 if b5'])
    xs = xs_sample(4096, seed=4)
    tr = S.simulate(p0, xs=xs)
    rw = S.peephole_rewrites(p0, tr)
    assert [why for _, _, _, why in rw] == ['mbu-uncompute', 'mbu-uncompute']
    p1 = S.apply_rewrites(p0, rw)
    assert sum(o.name == 'PUSH_CONDITION' for o in p1.ops) == 2
    assert_same_action(p0, p1)


# --------------------------------------------------------------------------------------------- merge

def test_qubit_merge_preserves_action_and_lowers_q():
    p0 = prog_of(['CCX q0 q1 q22', 'CZ q22 q2', 'HMR q22 b0', 'CZ q0 q1 if b0',
                  'CCX q3 q4 q23', 'CZ q23 q5', 'HMR q23 b1', 'CZ q3 q4 if b1',
                  'CCX q6 q7 q24', 'CCX q24 q8 q25', 'CZ q25 q9', 'CCX q24 q8 q25', 'CCX q6 q7 q24'])
    xs = xs_sample(4096, seed=5)
    tr = S.simulate(p0, xs=xs)
    mapping, nq = S.merge_plan(p0, tr)
    assert nq == 24 and p0.num_qubits() == 26
    p1 = S.apply_mapping(p0, mapping)
    assert p1.num_qubits() == 24
    assert_same_action(p0, p1)


def test_merge_never_overlaps_live_ranges():
    # q22 and q23 are live together: no merge
    p0 = prog_of(['CCX q0 q1 q22', 'CCX q2 q3 q23', 'CZ q22 q23', 'CCX q2 q3 q23', 'CCX q0 q1 q22'])
    tr = S.simulate(p0, xs=xs_sample(4096, seed=6))
    _, nq = S.merge_plan(p0, tr)
    assert nq == 24


# --------------------------------------------------------------------------------------------- rotations

def test_rotation_lp_improves_margin_exactly():
    rng = np.random.default_rng(1)
    n, R = 20000, 6
    M = S.RotModel.__new__(S.RotModel)
    M.R = R
    M.B = rng.integers(0, 2, size=(n, R)).astype(np.uint8)
    M.angle = np.zeros(R, dtype=np.int64)
    M.tol = rng.integers(10 ** 9, 2 * 10 ** 9, size=n).astype(np.int64)
    true = rng.integers(-10 ** 8, 10 ** 8, size=R)
    M.err0 = (M.B.astype(np.int64) @ true + rng.integers(-10 ** 8, 10 ** 8, size=n)).astype(np.int64)
    m0 = M.margin(np.zeros(R, dtype=np.int64))
    delta, m = M.solve(init_rows=500)
    assert m == M.margin(delta)
    assert m >= m0
    assert m > 0.75 * (int(M.tol.min()) - 10 ** 8)  # close to the noise floor


def test_cost_formula():
    # rotation T count and eps rule from the verifier docstring
    c, eps = S.model_cost(36, 1000.0, 4.0, 10, 2 ** 40)
    e = math.pi * 2 ** 40 / 2 ** 64 / 10
    assert eps == pytest.approx(e)
    assert c == pytest.approx(36 * (1000 + (4 + 10 * (0.56 * math.log2(1 / e) + 5.3)) / 4))
    assert S.model_cost(36, 1000.0, 0.0, 10, 0)[0] == math.inf


@pytest.mark.skipif(not ATLAS_19AC.exists(), reason='Atlas 19ac00a3 not present')
def test_model_matches_official_receipt_19ac():
    """Official 200M-shot receipt (Atlas frontier/receipt_33_62344.json): eps 3.0347127157720326e-13,
    worst ratio 0.9988234118645649, 36 qubits, 1433.2505 Toffolis, 33 rotations, score 60127.786."""
    P = S.Prog.load(ATLAS_19AC)
    info, tr = S.evaluate(P)
    assert info['ok'] and info['qubits'] == 36 and info['rotations'] == 33
    assert info['eps'] == pytest.approx(3.0347127157720326e-13, rel=1e-12)
    assert info['worst_ratio'] == pytest.approx(0.9988234118645649, abs=1e-9)
    assert abs(info['toffoli'] - 1433.2505) < 0.05
    assert abs(info['cost'] - 60127.786) < 2.0
    # refitted angles: kickmix parses the emitted text exactly (phase on the binding inputs)
    target, tol = S.ref_all()
    M = S.RotModel(P, tr, target, tol)
    delta, m = M.solve()
    assert m >= info['margin_units']
    P2 = S.set_rotation_angles(P, M, delta)
    err = M.error(delta)
    worst = np.argsort(tol.astype(np.int64) - np.abs(err))[:64]
    xs = np.sort(worst + 1).astype(np.int64)
    c = km.Circuit(P2.text())
    sim = km.Simulator(batch_size=len(xs), debug_print=False, counting_operations=True, seed=3)
    sim.clear_for_shot()
    sim.write_across_shots(km.array([km.q(i) for i in range(22)]),
                           (xs[None, :].astype(np.uint64) >> np.arange(22, dtype=np.uint64)[:, None]) & 1 == 1)
    sim.do(c)
    ph = np.array([S.half_turns_to_units_exact(sim.read_shot_phase(i)) for i in range(len(xs))], dtype=np.uint64)
    e2 = (ph - target[xs - 1]).view(np.int64)
    assert np.array_equal(e2, err[xs - 1])
