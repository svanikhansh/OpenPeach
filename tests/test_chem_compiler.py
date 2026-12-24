# Copyright 2026 OpenSalt contributors. Licensed under the Apache License, Version 2.0.
# Syed Asad Ali is the original builder of the chemistry loader compiler lineage; this is an
# independent implementation benchmarked against the public loaders.
"""Tests for src/opensalt/chem_compiler (exact loader checker + synthesizer). Runs in well under 60 s.

Family input: $CHEM_FAMILY, else the repo V13 copy (kaggle_upload), else the Atlas frontier set; family tests are
skipped when none is present. Synthesis tests use random targets and always run.
"""
import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('VQCC_COMP', str(ROOT / 'data' / 'competition'))
sys.path.insert(0, str(ROOT / 'src'))

from opensalt.chem_compiler import check, spec, synth, tensor  # noqa: E402

_CANDS = [os.environ.get('CHEM_FAMILY', ''),
          str(ROOT / 'kaggle_upload' / 'opensalt-inputs' / 'v13_chem' / 'dfthcsos'),
          str(ROOT / 'data' / 'ext' / 'atlas' / 'frontier' / 'qcc_33_62344_submission' / 'dfthcsos')]
FAMILY = next((Path(p) for p in _CANDS if p and (Path(p) / 'angle_k_0.kmb').is_file()), None)
needs_family = pytest.mark.skipif(FAMILY is None, reason='no chemistry family present')


@pytest.fixture(scope='module')
def fam():
    return spec.load_family(FAMILY)


def _both(text, prev, cur):
    return check.check_loader(text, prev, cur), check.check_loader_kickmix(text, prev, cur, shots=16, seed=3)


def _body_insert(text, extra_lines, at_end=True):
    lines = text.splitlines()
    if at_end:
        lines += extra_lines
    else:
        n = max(i for i, l in enumerate(lines) if l.startswith('REGISTER')) + 1
        lines[n:n] = extra_lines
    return '\n'.join(lines) + '\n'


@needs_family
def test_public_loaders_pass(fam):
    for k in (0, 3, fam.K - 1):
        prev, cur = spec.loader_targets(fam.angle_words, k, fam.J, fam.brot)
        ex, kmr = _both(fam.texts[k], prev, cur)
        assert ex['ok'], ex['errors']
        assert kmr['ok'], kmr['errors']
        assert ex['toffoli_static'] == fam.static[k]
        assert abs(ex['toffoli_mean'] - kmr['toffoli_mean']) < 1e-9
        assert ex['qubits'] <= 128


@needs_family
def test_broken_loaders_rejected(fam):
    k = 3
    prev, cur = spec.loader_targets(fam.angle_words, k, fam.J, fam.brot)
    text = fam.texts[k]
    word_q = check.parse_registers(text.splitlines())['word_1'][2]
    sel_q = check.parse_registers(text.splitlines())['selection'][0]
    # 1. wrong word bit (an address-dependent flip, so forward and reverse both break)
    bad = _body_insert(text, [f'CX q{sel_q} q{word_q}'])
    ex, kmr = _both(bad, prev, cur)
    assert not ex['ok'] and not ex['words_ok'] and not kmr['ok']
    # 2. dirty ancilla
    bad = _body_insert(text, [f'CX q{sel_q} q127'])
    ex, kmr = _both(bad, prev, cur)
    assert not ex['ok'] and not ex['clean'] and not kmr['ok']
    # 3. missing phase fix-up: drop the first conditioned CZ
    lines = text.splitlines()
    i = next(i for i, l in enumerate(lines) if l.startswith('CZ') and ' if ' in l)
    bad = '\n'.join(lines[:i] + lines[i + 1:]) + '\n'
    ex, kmr = _both(bad, prev, cur)
    assert not ex['ok'] and not ex['phase_ok'] and ex['words_ok'] and ex['clean']
    assert not kmr['ok'] and any('phase' in e for e in kmr['errors'])
    # 4. R reset of garbage is rejected
    bad = _body_insert(text, [f'CX q{sel_q} q127', 'R q127'])
    ex, _ = _both(bad, prev, cur)
    assert not ex['ok']


@needs_family
def test_broken_family_rejected_by_official_verifier(fam, tmp_path):
    spec.setup_paths()
    from dfthcsos.scoreinfra.circuits import InvalidCircuits, load_circuits, recover_words_from_circuits
    import kickmix as km
    k = 2
    lines = fam.texts[k].splitlines()
    i = next(i for i, l in enumerate(lines) if l.startswith('CZ') and ' if ' in l)
    bad = '\n'.join(lines[:i] + lines[i + 1:]) + '\n'
    prev, cur = spec.loader_targets(fam.angle_words, k, fam.J, fam.brot)
    assert not check.check_loader(bad, prev, cur)['ok']
    circuits = list(load_circuits([str(f) for f in fam.files]))
    circuits[k] = km.Circuit(bad)
    with pytest.raises(InvalidCircuits):
        recover_words_from_circuits(circuits, num_vectors=fam.NV, num_angles=fam.N - 1, shots_per_address=4,
                                    seed=1)


@needs_family
def test_dont_cares(fam):
    dc = spec.dont_cares(fam.angle_words, fam.tree_edges, fam.brot)
    assert dc.shape == fam.angle_words.shape
    assert dc.sum() > 0
    exact = spec.dont_cares(fam.angle_words, fam.tree_edges, fam.brot, tol=0.0)
    assert np.all(dc[exact])


@pytest.mark.parametrize('nv,J,seed', [(1219, 2, 0), (200, 3, 1)])
def test_synth_random_targets(nv, J, seed):
    rng = np.random.default_rng(seed)
    prev = rng.integers(0, 128, (nv, J))
    cur = rng.integers(0, 128, (nv, J))
    text = synth.compile_loader(prev, cur, budget_s=1, seed=seed, J=J)
    ex, kmr = _both(text, prev, cur)
    assert ex['ok'], ex['errors']
    assert kmr['ok'], kmr['errors']
    assert ex['qubits'] <= 128
    regs = check.parse_registers(text.splitlines())
    sel_bits = (nv - 1).bit_length()
    assert regs['selection'] == list(range(sel_bits))
    assert regs['word_0'] == list(range(sel_bits, sel_bits + 7))


def test_synth_zero_target_is_free():
    prev = np.zeros((1219, 5), dtype=np.int64)
    text = synth.compile_loader(prev, prev, budget_s=0.5)
    r = check.check_loader(text, prev, prev)
    assert r['ok'] and r['toffoli_static'] <= 57 + 16  # only the stored monomials/minterms


@needs_family
def test_synth_public_target(fam):
    k = 1
    prev, cur = spec.loader_targets(fam.angle_words, k, fam.J, fam.brot)
    text = synth.compile_loader(prev, cur, budget_s=2)
    ex, kmr = _both(text, prev, cur)
    assert ex['ok'] and kmr['ok']


# ------------------------------------------------------------------ cross-tensor synthesis (tensor.py)

def test_nullspace_reduced():
    # g0 = g1 = g2 ^ g3 (g3 = g2 ^ g0): null space {b0 b1, b0 b2 b3}; pivots appear in one vector only
    v = [0b0110, 0b0110, 0b1011, 0b1101]
    null = tensor._nullspace(v)
    assert len(null) == 2
    for c in null:
        acc = 0
        for b in range(4):
            if c >> b & 1:
                acc ^= v[b]
        assert acc == 0
    pivots = [c.bit_length() - 1 for c in null]
    assert all(not (c >> p & 1) for p in pivots for c in null if c.bit_length() - 1 != p)


def test_tensor_random_target_exact():
    rng = np.random.default_rng(7)
    prev = rng.integers(0, 128, (1219, 5))
    cur = rng.integers(0, 128, (1219, 5))
    text = tensor.compile_tensor(prev, cur)
    ex, kmr = _both(text, prev, cur)
    assert ex['ok'], ex['errors']
    assert kmr['ok'], kmr['errors']
    assert ex['qubits'] <= 128
    assert ex['toffoli_mean'] <= tensor.plan_cost(prev, cur)


def test_tensor_uses_planted_invariant_helpers():
    # bit 6 of every word follows bit 5 (the public words' bit5 ^ bit6 invariant): five free helpers
    rng = np.random.default_rng(11)
    h = rng.integers(0, 2, (1219, 5))
    prev = rng.integers(0, 64, (1219, 5))
    cur = rng.integers(0, 64, (1219, 5))
    prev = prev | (((prev >> 5) & 1) ^ h) << 6
    cur = cur | (((cur >> 5) & 1) ^ h) << 6
    info = tensor._plan(prev, cur, 4, 7, True)[1][-1]
    assert info['helpers'] == 5
    text = tensor.compile_tensor(prev, cur)
    ex, kmr = _both(text, prev, cur)
    assert ex['ok'] and kmr['ok'], (ex['errors'], kmr['errors'])
    generic = tensor.plan_cost(rng.integers(0, 128, (1219, 5)), rng.integers(0, 128, (1219, 5)))
    assert ex['toffoli_mean'] < generic          # helpers: no products for 5 bits and fewer LOW ANDs


@needs_family
def test_tensor_public_targets(fam):
    for k in (0, 3):
        prev, cur = spec.loader_targets(fam.angle_words, k, fam.J, fam.brot)
        text = tensor.compile_tensor(prev, cur)
        ex, kmr = _both(text, prev, cur)
        assert ex['ok'] and kmr['ok'], (k, ex['errors'], kmr['errors'])
        assert ex['toffoli_mean'] <= 330


@needs_family
def test_push_condition_blocks(fam):
    """A fix-up written as a PUSH_CONDITION block is the same check as the inline `if` form; nesting is refused."""
    k = 3
    prev, cur = spec.loader_targets(fam.angle_words, k, fam.J, fam.brot)
    text = fam.texts[k]
    lines = text.splitlines()
    i = next(n for n, l in enumerate(lines) if ' if ' in l and l.startswith('CZ '))
    gate, bit = lines[i].split(' if ')
    blocked = lines[:i] + [f'PUSH_CONDITION if {bit}', gate, 'POP_CONDITION'] + lines[i + 1:]
    assert check.check_loader('\n'.join(blocked) + '\n', prev, cur)['ok']
    nested = lines[:i] + [f'PUSH_CONDITION if {bit}', f'PUSH_CONDITION if {bit}', gate, 'POP_CONDITION',
                          'POP_CONDITION'] + lines[i + 1:]
    assert not check.check_loader('\n'.join(nested) + '\n', prev, cur)['ok']
    missing = lines[:i] + [f'PUSH_CONDITION if {bit}', 'POP_CONDITION'] + lines[i + 1:]
    r = check.check_loader('\n'.join(missing) + '\n', prev, cur)
    assert not r['ok'] and not r['phase_ok']
