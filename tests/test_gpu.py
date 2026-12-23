"""GPU helpers and kernels: CPU paths against numpy / the official metric; CUDA paths against the CPU (skipped without CUDA)."""
import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'openpeach'))
torch = pytest.importorskip('torch')
import gpu  # noqa: E402
import gpu_kernels as GK  # noqa: E402

COMP = Path(os.environ.get('VQCC_COMP', ROOT / 'data' / 'competition'))
VERIFIERS = COMP / 'verifiers'
STARTER = COMP / 'sample_submission' / 'dfthcsos' / 'submission.npz'
cuda = pytest.mark.skipif(not gpu.available(), reason='CUDA not available')


# ---- gpu.py ---------------------------------------------------------------------------------------------------

def test_forced_cpu_fallback(monkeypatch):
    monkeypatch.setenv('VQCC_NO_GPU', '1')
    assert not gpu.available()
    assert str(gpu.get_device(0)) == 'cpu'
    assert gpu.info()['forced_cpu'] is True


def test_oom_retry_halves_batch():
    seen = []

    def fn(batch):
        seen.append(batch)
        if batch > 8:
            raise RuntimeError('CUDA out of memory. Tried to allocate 2.00 GiB')
        return batch * 2

    assert gpu.oom_retry(fn, 64) == (16, 8)
    assert seen == [64, 32, 16, 8]
    with pytest.raises(ValueError):
        gpu.oom_retry(lambda b: (_ for _ in ()).throw(ValueError('other')), 64)


def test_checkpoint_roundtrip(tmp_path):
    ck = gpu.Checkpointer('job', every_min=0, root=tmp_path)
    assert ck.load() is None
    ck.maybe_save({'x': np.arange(5), 'meta': {'seed': 7, 'stage': 'bits6'}})
    st = ck.load()
    assert st['x'].tolist() == [0, 1, 2, 3, 4] and st['meta'] == {'seed': 7, 'stage': 'bits6'}


def test_seed_all_reproducible():
    log = []
    gpu.seed_all(123, log)
    a = torch.rand(3)
    gpu.seed_all(123, log)
    assert torch.equal(a, torch.rand(3)) and log == [123, 123]


# ---- chemistry kernels ----------------------------------------------------------------------------------------

def _tiny_problem(N=5, R=2, B=4, C=3, seed=0):
    rng = np.random.default_rng(seed)
    edges = np.array([(i // 2, i + 1) for i in range(N - 1)])       # a tree rooted at 0, parents first
    theta = rng.uniform(0, 2, (R * B, N - 1))
    w = rng.normal(size=(R, B, C))
    Tm = rng.normal(size=(N * N, 3))
    T = Tm @ Tm.T
    P = dict(T=torch.as_tensor(T), normT2=float((T * T).sum()), N=N)
    return edges, theta, w, P


def _err2_numpy(U, w, T):
    U = U / np.linalg.norm(U, axis=-1, keepdims=True)
    X = np.einsum('rbp,rbq,rbc->rcpq', U, U, w)
    G = X.reshape(-1, U.shape[-1] ** 2).T
    return np.linalg.norm(G @ G.T - T)


def test_givens_decode_matches_verifier():
    if not VERIFIERS.is_dir():
        pytest.skip('no competition data')
    DM, _ = GK._verifier_modules(VERIFIERS)
    edges, theta, _, _ = _tiny_problem()
    ref = DM.reconstruct_u_vectors(theta, edges)
    got = GK.givens_decode(torch.as_tensor(theta), edges).numpy()
    assert np.allclose(got, ref, atol=1e-12)


def test_err2_and_cd_sweep_cpu():
    edges, theta, w, P = _tiny_problem()
    brot = 4
    words = np.mod(np.rint(theta * 8), 16).astype(np.int64)
    R, B, C = w.shape
    U = GK.givens_decode(torch.as_tensor(words / 8.0), edges).reshape(R, B, -1)
    e0 = float(GK.err2_sq(U, torch.as_tensor(w), P)) ** 0.5
    assert abs(e0 - _err2_numpy(U.numpy(), w, P['T'].numpy())) < 1e-9
    w2, e1, acc = GK.two_body_cd_sweep(words, w, edges, P, brot)
    U2 = GK.givens_decode(torch.as_tensor(w2 / 8.0), edges).reshape(R, B, -1).numpy()
    assert abs(e1 - _err2_numpy(U2, w, P['T'].numpy())) < 1e-9     # bookkeeping is exact
    assert e1 <= e0 + 1e-12 and acc >= 1


def test_qat_fit_reduces_error():
    edges, theta, w, P = _tiny_problem(seed=1)
    out = GK.qat_fit(theta, w, edges, P, schedule=(None, 6), steps=60, lr=1e-2)
    assert out['history'][0][1] < _err2_numpy(GK.givens_decode(torch.as_tensor(theta), edges).reshape(*w.shape[:2], -1).numpy(),
                                              w, P['T'].numpy())
    assert out['words'].min() >= 0 and out['words'].max() < 64


@pytest.mark.skipif(not STARTER.exists(), reason='no competition data')
def test_err2_matches_official_metric_on_starter_fit():
    d = np.load(STARTER)
    shifts = GK.chem_shifts(VERIFIERS)
    P = GK.chem_problem(VERIFIERS, shifts=shifts)
    R, B, C = d['W'].shape
    N = P['N']
    words, edges = d['angle_words'], d['tree_edges']
    w = d['W']
    W = d['H2_I'] - w.sum(1)
    U = GK.givens_decode(torch.as_tensor(words[N:] / 2048.0), edges).reshape(R, B, N)
    e = float(GK.err2_sq(U, torch.as_tensor(w), P)) ** 0.5
    m = GK.chem_official_metrics(words, w, W, edges, 12, VERIFIERS, shifts=shifts)
    assert abs(e - m['error_2']) < 1e-9
    assert abs(m['error_2'] - 0.01864) < 1e-4 and abs(m['lambda_eff'] - 49.301369) < 1e-5


# ---- dqi kernels ------------------------------------------------------------------------------------------------

def test_gf_tables_match_kickmix():
    km = pytest.importorskip('kickmix')
    f = km.GF2Field(12)
    log, exp, order = GK.gf_tables(12, f.modulus)
    rng = np.random.default_rng(0)
    for a, b in rng.integers(1, 4096, (200, 2)):
        assert exp[(log[a] + log[b]) % order] == f.mul(int(a), int(b))


def test_bm_batch_recovers_locator_small_field():
    deg, mod, m, n = 5, 0x25, 31, 8
    synd, errs = GK.sample_syndromes(300, [1, 1, 1, 1, 1], m=m, n=n, degree=deg, modulus=mod, seed=3)
    out = GK.bm_batch(synd, degree=deg, modulus=mod)
    log, exp, order = GK.gf_tables(deg, mod)

    def mul(a, b):
        return 0 if a == 0 or b == 0 else int(exp[(log[a] + log[b]) % order])
    for s, (pos, _) in enumerate(errs):
        lam = [1]
        for p in pos:
            X = int(exp[p % order])
            lam = [a ^ (mul(X, lam[i - 1]) if i else 0) for i, a in enumerate(lam + [0])]
        got = out['locator'][s]
        assert list(got[:len(lam)]) == lam and not got[len(lam):].any()
        assert out['L'][s] == len(pos)
    st = out['stats']
    assert st['discrepancy_nonzero'].shape == (n,) and st['coefficient_nonzero'].shape[0] == n


# ---- loader kernels ---------------------------------------------------------------------------------------------

def _rank_np(M):
    M = M.copy() % 2
    r = 0
    for c in range(M.shape[1]):
        piv = [i for i in range(r, M.shape[0]) if M[i, c]]
        if not piv:
            continue
        M[[r, piv[0]]] = M[[piv[0], r]]
        for i in range(M.shape[0]):
            if i != r and M[i, c]:
                M[i] ^= M[r]
        r += 1
    return r


def test_gf2_rank_and_span_cpu():
    rng = np.random.default_rng(0)
    M = rng.integers(0, 2, (20, 9, 30)).astype(np.uint8)
    M[:5, 4] = M[:5, 0] ^ M[:5, 1]            # force some dependencies
    assert GK.gf2_rank_batch(torch.as_tensor(M)).tolist() == [_rank_np(m) for m in M]
    basis = M[:, :4]
    tgt = np.stack([basis[:, 0] ^ basis[:, 2], M[:, 8]], 1)
    hits = GK.gf2_in_span_batch(torch.as_tensor(basis), torch.as_tensor(tgt)).numpy()
    assert hits[:, 0].all()
    for i in range(20):
        assert hits[i, 1] == (_rank_np(np.vstack([basis[i], M[i, 8]])) == _rank_np(basis[i]))


# ---- CUDA against CPU (skipped without CUDA) ----------------------------------------------------------------------

@cuda
def test_cuda_matches_cpu_chem():
    gpu.strict_precision()
    edges, theta, w, P = _tiny_problem(seed=2)
    dev = gpu.get_device(0)
    Pg = dict(P, T=P['T'].to(dev))
    words = np.mod(np.rint(theta * 8), 16).astype(np.int64)
    a = GK.two_body_cd_sweep(words, w, edges, P, 4)
    b = GK.two_body_cd_sweep(words, w, edges, Pg, 4)
    assert np.array_equal(a[0], b[0]) and abs(a[1] - b[1]) < 1e-9
    Pf = dict(P, T=P['T'].to(dev, torch.float32))
    U = GK.givens_decode(torch.as_tensor(words / 8.0), edges).reshape(*w.shape[:2], -1)
    e64 = float(GK.err2_sq(U, torch.as_tensor(w), P))
    e32 = float(GK.err2_sq(U.to(dev, torch.float32), torch.as_tensor(w, dtype=torch.float32, device=dev), Pf))
    assert abs(e32 - e64) <= 1e-4 * max(1.0, abs(e64))


@cuda
def test_cuda_matches_cpu_dqi_and_gf2():
    synd, _ = GK.sample_syndromes(200, [1, 1, 1, 1], m=31, n=6, degree=5, modulus=0x25, seed=5)
    a = GK.bm_batch(synd, degree=5, modulus=0x25)
    b = GK.bm_batch(synd, degree=5, modulus=0x25, device=gpu.get_device(0))
    assert np.array_equal(a['locator'], b['locator'])
    M = torch.as_tensor(np.random.default_rng(1).integers(0, 2, (16, 10, 40)).astype(np.uint8))
    assert torch.equal(GK.gf2_rank_batch(M), GK.gf2_rank_batch(M.to(gpu.get_device(0))).cpu())


def test_dqi_weight_probs_match_verifier():
    if not VERIFIERS.is_dir():
        pytest.skip('no competition data')
    pytest.importorskip('kickmix')
    sys.path.insert(0, str(VERIFIERS))
    from dqi import verify_submission_dqi as DV
    ref = DV.optimal_dqi_weights(4095, 35, 12, DV.default_num_accepted_values(12)) ** 2
    assert np.allclose(GK.dqi_weight_probs(), ref, atol=1e-14)
