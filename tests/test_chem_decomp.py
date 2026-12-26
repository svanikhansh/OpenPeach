# Copyright 2026 OpenSalt contributors. Licensed under the Apache License, Version 2.0.
# The construction follows Syed Asad Ali's dfthcsos high-subspace emitter (Apache-2.0).
"""Tests for src/opensalt/chem_compiler/decomp.py (loader emitter for explicit product decompositions).

Synthetic tables always run; the real-slot test uses the repo family's submission.npz (skipped if absent).
"""
import os
import random
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('VQCC_COMP', str(ROOT / 'data' / 'competition'))
sys.path.insert(0, str(ROOT / 'src'))

from opensalt.chem_compiler import check, decomp, spec, tensor  # noqa: E402

_CANDS = [os.environ.get('CHEM_FAMILY', ''),
          str(ROOT / 'kaggle_upload' / 'opensalt-inputs' / 'v13_chem' / 'dfthcsos')]
NPZ = next((Path(p) / 'submission.npz' for p in _CANDS if p and (Path(p) / 'submission.npz').is_file()), None)


def _both(text, prev, cur):
    return check.check_loader(text, prev, cur), check.check_loader_kickmix(text, prev, cur, shots=8, seed=2)


def _planted(nv, J, nprod, seed, brot=7, lb=4):
    """Random prev and a target g = separable parts + products fanned out to random output sets."""
    rng = np.random.default_rng(seed)
    rr = random.Random(seed)
    L = 1 << lb
    nh = -(-nv // L)
    nout = J * brot
    a = np.arange(nv)
    hh, ll = a >> lb, a & (L - 1)
    g = np.zeros((nv, nout), dtype=np.int64)
    for j in range(nout):                       # separable part: u(h) ^ v(l), full rank across outputs
        g[:, j] = rng.integers(0, 2, nh)[hh] ^ rng.integers(0, 2, L)[ll]
    prods = []
    for _ in range(nprod):
        a1, a2, b1, b2 = rr.getrandbits(nh), rr.getrandbits(nh), rr.getrandbits(L), rr.getrandbits(L)
        w = sorted(rr.sample(range(nout), rr.randint(1, 4)))
        x = np.array([a1 >> int(h) & 1 for h in hh]) ^ ((b2 >> ll) & 1)
        y = np.array([a2 >> int(h) & 1 for h in hh]) ^ ((b1 >> ll) & 1)
        g[:, w] ^= (x & y)[:, None]
        prods.append(dict(a1=format(a1, 'x'), b1=b1, a2=format(a2, 'x'), b2=b2, w=w))
    place = 1 << np.arange(brot)
    gw = np.stack([g[:, j * brot:(j + 1) * brot] @ place for j in range(J)], axis=1)
    prev = rng.integers(0, 1 << brot, (nv, J))
    return prev, prev ^ gw, dict(R=nprod, products=prods)


@pytest.mark.parametrize('fanout', ['ancilla', 'sandwich'])
def test_multi_output_products_exact(fanout):
    prev, cur, d = _planted(300, 2, 12, seed=4)
    helpers = tensor._plan(prev, cur, 4, 7, False)[1][9]
    assert not helpers                         # every output is live, so w indexes the outputs directly
    text, info = decomp.emit_decomposition(prev, cur, d, fanout=fanout)
    ex, kmr = _both(text, prev, cur)
    assert ex['ok'], ex['errors']
    assert kmr['ok'], kmr['errors']
    multi = sum(len(p['w']) > 1 for p in d['products'])
    assert multi >= 3
    assert info['fanout_' + fanout] == multi
    assert ex['toffoli_mean'] == info['high_ands'] + info['low_ands'] + info['R'] - info['free_products'] \
        - info['zero_products']
    assert ex['qubits'] <= 128


def test_tensor_check_matches_emitter():
    """check_decomposition on the tensor view agrees with the emitter (dropping a product breaks both)."""
    prev, cur, d = _planted(200, 1, 5, seed=9)
    _, (nv, J, nsel, nout, G, P, T, S, tr, helpers, info) = tensor._plan(prev, cur, 4, 7, False)
    live = [j for j in range(nout) if j not in helpers]
    tens = dict(nv=nv, lb=4, nh=S.nh, L=S.L, live=live, T=[S.rows(T[j]) for j in live])
    assert decomp.check_decomposition(tens, d)['ok']
    bad = dict(R=4, products=d['products'][1:])
    rc = decomp.check_decomposition(tens, bad)
    assert not rc['ok'] and set(rc['bad']) == set(d['products'][0]['w'])
    with pytest.raises(decomp.NotSeparable):
        decomp.emit_decomposition(prev, cur, bad)


def test_validation_errors():
    prev, cur, d = _planted(200, 1, 2, seed=1)
    with pytest.raises(ValueError):
        decomp.emit_decomposition(prev, cur, dict(products=[dict(a1='1', b1=1, a2='0', b2=0, w=[])]))
    with pytest.raises(ValueError):
        decomp.emit_decomposition(prev, cur, dict(products=[dict(a1='1', b1=1 << 16, a2='0', b2=0, w=[0])]))
    with pytest.raises(ValueError):
        decomp.emit_decomposition(prev, cur, dict(R=3, products=d['products']))


def test_tensorpy_roundtrip_random():
    rng = np.random.default_rng(3)
    prev = rng.integers(0, 128, (1219, 5))
    cur = rng.integers(0, 128, (1219, 5))
    d = decomp.decomposition_from_tensorpy(prev, cur)
    text = decomp.compile_decomposition(prev, cur, d)
    ref = check.check_loader(tensor.compile_tensor(prev, cur, search=False), prev, cur)
    ex = check.check_loader(text, prev, cur)
    assert ex['ok'], ex['errors']
    assert ex['toffoli_mean'] == ref['toffoli_mean']
    assert ex['qubits'] <= 128


@pytest.mark.skipif(NPZ is None, reason='no chemistry family present')
def test_tensorpy_roundtrip_real_slot():
    with np.load(NPZ, allow_pickle=False) as z:
        words = np.asarray(z['angle_words'])
    prev, cur = spec.loader_targets(words, 3)
    d = decomp.decomposition_from_tensorpy(prev, cur)
    text, info = decomp.emit_decomposition(prev, cur, d)
    ex, kmr = _both(text, prev, cur)
    assert ex['ok'] and kmr['ok'], (ex['errors'], kmr['errors'])
    ref = check.check_loader(tensor.compile_tensor(prev, cur, search=False), prev, cur)
    assert ex['toffoli_mean'] == ref['toffoli_mean'] == 69 + info['low_ands'] + info['R']
