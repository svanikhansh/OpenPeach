"""OpenPeach GPU kernels (PyTorch): search and fitting only. Every function runs on any torch device, CPU included.

Nothing here writes a circuit or a submission. Candidates found with these kernels must be re-checked in float64 on
the CPU (`chem_official_metrics` calls the official verifier's own numpy metric code) and then by the official
verifier before they can replace a winner.

Chemistry (dfthcsos), the Track 1 fit:
    chem_problem(verifiers_dir, device, dtype)    T = tei + (S(x)I + I(x)S)/2 as an (N^2, N^2) matrix, and the shifts
    givens_decode(theta_over_pi, edges)           the verifier's Givens-tree decoding, batched
    err2_sq(U, w, P)                              error_2^2 in factored form ||G^T G||^2 - 2<G, T G> + ||T||^2
    two_body_cd_sweep(words, w, edges, P, brot)   one sweep of integer coordinate descent over the two-body words,
                                                  with batched candidate screening and exact sequential acceptance
    qat_fit(theta, w, edges, P, schedule)         straight-through-rounding training, bit annealing e.g. (None, 12, 8, 7, 6)
    chem_official_metrics(...)                    float64 CPU metrics with the verifier's dfthc_math (the gate)
dqi failure budget:
    gf_tables(degree, modulus), bm_batch(...)     batched Berlekamp-Massey over shots with per-round statistics
Loader search:
    gf2_rank_batch(M), gf2_in_span_batch(B, t)    batched GF(2) rank and span tests on truth-table bit matrices

Rank-13 GF(4) search: no GPU path (there is no CPU version to port yet).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import torch

# ---------------------------------------------------------------------------------------------------------------
# Chemistry
# ---------------------------------------------------------------------------------------------------------------


def _verifier_modules(verifiers_dir):
    vd = str(Path(verifiers_dir))
    if vd not in sys.path:
        sys.path.insert(0, vd)
    from dfthcsos.scoreinfra import dfthc_math, reference   # numpy/scipy only: no kickmix needed
    return dfthc_math, reference


def chem_shifts(verifiers_dir):
    """(ref, S, beta_1, E_upper) exactly as the verifier derives them (fixed baseline shifts, S rounded to float32)."""
    DM, REF = _verifier_modules(verifiers_dir)
    ref = REF.load_reference(REF.check_fcidump())
    sh = REF.load_fixed_shifts()
    n = int(ref['orbitals'])
    S = np.asarray(DM.symmetric_from_lower(sh['Hsym_lower'], n), np.float64)
    beta_1 = float(sh['H1_I']) - 0.5 * float(np.trace(S))
    return ref, S, beta_1, float(REF.UPPER_ENERGY)


def chem_problem(verifiers_dir, device='cpu', dtype=torch.float64, shifts=None):
    """The error_2 target as an (N^2, N^2) matrix on `device`: dict(T, normT2, N, ref, S, beta_1, E_upper)."""
    ref, S, beta_1, e_up = shifts or chem_shifts(verifiers_dir)
    n = int(ref['orbitals'])
    T = np.asarray(ref['tei'], np.float64).reshape(n * n, n * n).copy()
    diag = np.arange(n) * n + np.arange(n)
    T[:, diag] += 0.5 * S.reshape(-1)[:, None]
    T[diag, :] += 0.5 * S.reshape(-1)[None, :]
    Tt = torch.as_tensor(T, dtype=dtype, device=device)
    return dict(T=Tt, normT2=float((T * T).sum()), N=n, ref=ref, S=S, beta_1=beta_1, E_upper=e_up)


def givens_decode(theta_over_pi, edges):
    """Batched `dfthc_math.reconstruct_u_vectors`: (V, N-1) angles (units of pi) -> (V, N) unit vectors."""
    th = torch.as_tensor(theta_over_pi)
    V, nA = th.shape
    vec = torch.zeros(V, nA + 1, dtype=th.dtype, device=th.device)
    vec[:, 0] = 1
    c, s = torch.cos(torch.pi * th), torch.sin(torch.pi * th)
    for t, (p, ch) in enumerate(np.asarray(edges).tolist()):
        vp, vc = vec[:, p].clone(), vec[:, ch].clone()
        vec[:, p] = c[:, t] * vp - s[:, t] * vc
        vec[:, ch] = s[:, t] * vp + c[:, t] * vc
    return vec


def x_columns(U, w):
    """G = columns vec(X^(rho c)), shape (N^2, R*C), X = sum_b w u u^T with normalised u."""
    U = U / torch.linalg.norm(U, dim=-1, keepdim=True)
    w = torch.as_tensor(w, dtype=U.dtype, device=U.device)
    R, B, N = U.shape
    X = torch.einsum('rbp,rbq,rbc->rcpq', U, U, w)
    return X.reshape(R * w.shape[2], N * N).T


def err2_sq(U, w, P):
    """error_2^2 of two-body vectors U (R, B, N) and weights w (R, B, C) against P = chem_problem(...)."""
    G = x_columns(U, w)
    A = G.T @ G
    return (A * A).sum() - 2 * (G * (P['T'] @ G)).sum() + P['normT2']


def _single_moves(nA, nbits):
    return [(t, s) for t in range(nA) for s in (-1, 1)]


def two_body_cd_sweep(words, w, edges, P, brot, order=None, top=2, batch_vectors=None, deadline=None):
    """One sweep of integer coordinate descent over two-body words (exact objective, on P['T'].device).

    words: (R*B, N-1) int array, w: (R, B, C) array. Each vector's 2(N-1) single-word moves are screened with a
    first-order + Gram second-order model; the best `top` are evaluated exactly and the first true improvement is
    accepted (sequential, so every acceptance sees the current state). Stops early at `deadline` (time.monotonic()).
    Returns (words, err2 in Ha, accepted).
    """
    dev, dt = P['T'].device, P['T'].dtype
    words = np.array(words, dtype=np.int64)
    R, B, C = np.shape(w)
    N = P['N']
    wt = torch.as_tensor(np.asarray(w), dtype=dt, device=dev)
    scale = float(1 << (brot - 1))
    U = givens_decode(torch.as_tensor(words / scale, dtype=dt, device=dev), edges).reshape(R, B, N)
    G = x_columns(U, wt).contiguous()
    A = G.T @ G
    TG = P['T'] @ G
    moves = np.array(_single_moves(N - 1, brot))
    mt = torch.as_tensor(moves[:, 0], device=dev)
    ms = torch.as_tensor(moves[:, 1], device=dev)
    order = np.arange(R * B) if order is None else np.asarray(order)
    acc = 0
    for rb in order.tolist():
        if deadline is not None and time.monotonic() > deadline:
            break
        r, b = divmod(rb, B)
        wb = wt[r, b]
        if float(wb.abs().max()) < 1e-12:
            continue
        cols = torch.arange(r * C, (r + 1) * C, device=dev)
        u = U[r, b]
        cur = torch.as_tensor(words[rb], device=dev)
        cand = cur.repeat(len(moves), 1)
        cand[torch.arange(len(moves), device=dev), mt] = torch.remainder(cand[torch.arange(len(moves), device=dev), mt] + ms, 1 << brot)
        Uc = givens_decode(cand.to(dt) / scale, edges)
        Mc = G @ A[:, cols] - TG[:, cols]
        K = (Mc @ wb).reshape(N, N)
        s1 = 4 * (torch.einsum('mp,pq,mq->m', Uc, K, Uc) - u @ K @ u)
        Xc = G[:, cols].T.reshape(C, N, N)
        XD = torch.einsum('mp,cpq,mq->mc', Uc, Xc, Uc) - torch.einsum('p,cpq,q->c', u, Xc, u)[None]
        nD2 = 2 - 2 * (Uc @ u) ** 2
        s2 = 2 * ((wb @ A[cols][:, cols] @ wb) * nD2 + (XD @ wb) ** 2)
        score = s1 + s2
        best = torch.argsort(score)[:top]
        if float(score[best[0]]) >= 0:
            continue
        oldc = A[:, cols]
        for m in best.tolist():
            if float(score[m]) >= 0:
                break
            un = Uc[m]
            dX = (torch.outer(un, un) - torch.outer(u, u)).reshape(-1)
            gnew = G[:, cols] + torch.outer(dX, wb)
            newc = G.T @ gnew
            newc[cols] = gnew.T @ gnew
            TGn = P['T'] @ gnew
            # exact change of error_2^2, summed as differences so float32 keeps its precision
            dA = 2 * ((newc - oldc) * (newc + oldc)).sum() - ((newc[cols] - oldc[cols]) * (newc[cols] + oldc[cols])).sum()
            dT = (gnew * TGn - G[:, cols] * TG[:, cols]).sum()
            if float(dA - 2 * dT) < 0:
                A2 = A.clone()
                A2[:, cols] = newc
                A2[cols, :] = newc.T
                A, G[:, cols], TG[:, cols], U[r, b] = A2, gnew, TGn, un
                words[rb] = cand[m].cpu().numpy()
                acc += 1
                break
    f = float((A * A).sum() - 2 * (G * TG).sum()) + P['normT2']
    return words, float(np.sqrt(max(f, 0.0))), acc


def ste_round(theta, brot):
    """Straight-through rounding of angles (units of pi) to the brot-bit grid; brot=None leaves them continuous."""
    if brot is None:
        return theta
    s = float(1 << (brot - 1))
    return theta + (torch.round(theta * s) / s - theta).detach()


def qat_fit(theta, w, edges, P, schedule=(None, 12, 8, 7, 6), steps=200, lr=3e-3, w_lr=None, log_every=0,
            checkpoint=None, on_stage=None):
    """Quantisation-aware training of the two-body table: minimise error_2^2 with STE-rounded angles.

    theta: (R*B, N-1) angles in units of pi, w: (R, B, C). `schedule` lists the bit widths, annealed in order
    (None = continuous). Returns dict(theta, w, words (at the last width), history). Float32 on GPU is fine for this
    search; the result must be re-checked with chem_official_metrics in float64.
    """
    dev, dt = P['T'].device, P['T'].dtype
    th = torch.nn.Parameter(torch.as_tensor(np.asarray(theta), dtype=dt, device=dev).clone())
    wt = torch.nn.Parameter(torch.as_tensor(np.asarray(w), dtype=dt, device=dev).clone())
    R, B, C = wt.shape
    hist = []
    for stage, brot in enumerate(schedule):
        opt = torch.optim.Adam([{'params': [th], 'lr': lr}, {'params': [wt], 'lr': w_lr or lr}])
        for it in range(steps):
            opt.zero_grad()
            U = givens_decode(ste_round(th, brot), edges).reshape(R, B, P['N'])
            loss = err2_sq(U, wt, P)
            loss.backward()
            opt.step()
            if log_every and it % log_every == 0:
                print(f'[qat] bits {brot} it {it} error_2 {1e3 * float(loss.detach().clamp_min(0)) ** 0.5:.3f} mHa',
                      file=sys.stderr, flush=True)
            if checkpoint is not None:
                checkpoint.maybe_save({'theta': th.detach().cpu().numpy(), 'w': wt.detach().cpu().numpy(),
                                       'meta': {'stage': stage, 'bits': brot, 'it': it}})
        hist.append((brot, float(loss.detach().clamp_min(0)) ** 0.5))
        if on_stage:
            on_stage(brot, th.detach(), wt.detach())
    last = schedule[-1]
    s = float(1 << ((last or 12) - 1))
    words = np.mod(np.rint(th.detach().cpu().numpy() * s).astype(np.int64), int(2 * s))
    return dict(theta=th.detach().cpu().numpy(), w=wt.detach().cpu().numpy(), words=words, history=hist)


def chem_official_metrics(angle_words, w, W, tree_edges, brot, verifiers_dir, shifts=None):
    """error_1, error_2, Lambda, E_SOS, E_gap, lambda_eff in float64 on the CPU, with the verifier's own code.

    w is the lowercase (R, B, C) weight array, W the (R, C) identity offsets (native coordinates).
    """
    DM, _ = _verifier_modules(verifiers_dir)
    ref, S, beta_1, e_up = shifts or chem_shifts(verifiers_dir)
    return DM.evaluate_dfthc_angle_words(np.asarray(angle_words), np.asarray(w, np.float64), np.asarray(W, np.float64),
                                         S, beta_1, ref, brot=int(brot), tree_edges=np.asarray(tree_edges),
                                         energy_upper=e_up)

# ---------------------------------------------------------------------------------------------------------------
# dqi: batched Berlekamp-Massey statistics (failure-budget stage)
# ---------------------------------------------------------------------------------------------------------------


def gf_tables(degree=12, modulus=0x1053):
    """log / antilog tables of GF(2^degree) with primitive element 2 (kickmix: GF(2^12) modulus 0x1053)."""
    order = (1 << degree) - 1
    exp = np.zeros(2 * order, np.int64)
    x = 1
    for i in range(order):
        exp[i] = x
        x <<= 1
        if x >> degree:
            x ^= modulus
    exp[order:] = exp[:order]
    log = np.full(1 << degree, -1, np.int64)
    log[exp[:order]] = np.arange(order)
    return log, exp, order


def _mul(a, b, log, exp, order):
    z = (a == 0) | (b == 0)
    r = exp[(log[a.clamp_min(1)] + log[b.clamp_min(1)]) % order]
    return torch.where(z, torch.zeros_like(r), r)


def bm_batch(syndromes, degree=12, modulus=0x1053, device='cpu'):
    """Batched Berlekamp-Massey (Massey 1969) over shots. syndromes: (shots, n) ints with S_i = sum e_j alpha^((i+1) j).

    Returns dict(locator (shots, n//2+1+?) coefficients, L (shots,), stats) where stats per round r holds the fraction
    of shots with a nonzero discrepancy, and per coefficient index the fraction of shots where it is nonzero at the
    end of round r: the per-round coefficient ranges the failure-budget stage needs.
    """
    log_np, exp_np, order = gf_tables(degree, modulus)
    log = torch.as_tensor(log_np, device=device)
    exp = torch.as_tensor(exp_np, device=device)
    S = torch.as_tensor(np.asarray(syndromes), dtype=torch.int64, device=device)
    shots, n = S.shape
    D = n + 1
    lam = torch.zeros(shots, D, dtype=torch.int64, device=device)
    lam[:, 0] = 1
    Bp = lam.clone()
    L = torch.zeros(shots, dtype=torch.int64, device=device)
    m = torch.ones(shots, dtype=torch.int64, device=device)
    b = torch.ones(shots, dtype=torch.int64, device=device)
    disc_nz, coef_nz = [], []
    for r in range(n):
        # discrepancy d = S_r + sum_{i=1..L} lam_i S_{r-i}
        d = S[:, r].clone()
        for i in range(1, r + 1):
            d ^= _mul(lam[:, i], S[:, r - i], log, exp, order)
        nz = d != 0
        disc_nz.append(float(nz.float().mean()))
        coef = _mul(d, exp[(order - log[b.clamp_min(1)]) % order], log, exp, order)     # d / b
        shifted = torch.zeros_like(Bp)
        idx = torch.arange(D, device=device)[None, :] - m[:, None]
        valid = idx >= 0
        shifted[valid] = Bp.gather(1, idx.clamp_min(0))[valid]
        new_lam = lam ^ _mul(coef[:, None].expand_as(shifted), shifted, log, exp, order)
        grow = nz & (2 * L <= r)
        keep = ~nz
        Bp = torch.where(grow[:, None], lam, Bp)
        b = torch.where(grow, d, b)
        L = torch.where(grow, r + 1 - L, L)
        m = torch.where(grow, torch.ones_like(m), m + 1)
        lam = torch.where(keep[:, None], lam, new_lam)
        coef_nz.append((lam != 0).float().mean(0).cpu().numpy())
    return dict(locator=lam.cpu().numpy(), L=L.cpu().numpy(),
                stats=dict(discrepancy_nonzero=np.array(disc_nz), coefficient_nonzero=np.array(coef_nz)))


def dqi_weight_probs(m=4095, max_errors=35, degree=12, r=None):
    """The dqi verifier's error-weight distribution w_k^2 (same formula as verify_submission_dqi.optimal_dqi_weights,
    arXiv:2408.08292 Lemma 9.2), restated here so the kernel needs no kickmix."""
    q = 1 << degree
    r = r or max(1, (q - int(np.sqrt(q))) // 2)
    k = np.arange(max_errors + 1, dtype=np.float64)
    off = np.sqrt(k[1:] * (m - k[1:] + 1))
    d = (q - 2 * r) / np.sqrt(r * (q - r))
    _, vecs = np.linalg.eigh(np.diag(k * d) + np.diag(off, 1) + np.diag(off, -1))
    w = np.abs(vecs[:, -1])
    w /= np.linalg.norm(w)
    return w ** 2


def sample_syndromes(num_shots, weights_probs, m=4095, n=70, degree=12, modulus=0x1053, seed=0):
    """Random error patterns like the dqi verifier's sampler (positions, nonzero values), and their syndromes."""
    rng = np.random.default_rng(seed)
    log, exp, order = gf_tables(degree, modulus)
    ks = rng.choice(len(weights_probs), size=num_shots, p=np.asarray(weights_probs) / np.sum(weights_probs))
    synd = np.zeros((num_shots, n), np.int64)
    rows = np.arange(1, n + 1)[:, None]
    errs = []
    for s, k in enumerate(ks):
        pos = rng.choice(m, size=k, replace=False)
        vals = rng.integers(1, order, size=k, endpoint=True)
        errs.append((pos, vals))
        if k:
            synd[s] = np.bitwise_xor.reduce(exp[(log[vals][None, :] + rows * pos[None, :]) % order], axis=1)
    return synd, errs

# ---------------------------------------------------------------------------------------------------------------
# Loader search: batched GF(2) linear algebra on truth tables
# ---------------------------------------------------------------------------------------------------------------


def gf2_rank_batch(M):
    """Ranks of a batch of GF(2) matrices: M bool/uint8 tensor (batch, rows, cols)."""
    M = torch.as_tensor(M).bool().clone()
    batch, rows, cols = M.shape
    used = torch.zeros(batch, rows, dtype=torch.bool, device=M.device)
    ar = torch.arange(rows, device=M.device)
    bi = torch.arange(batch, device=M.device)
    for c in range(cols):
        cand = M[:, :, c] & ~used                       # rows with bit c that are not pivots yet
        has = cand.any(1)
        if not bool(has.any()):
            continue
        piv = torch.argmax(cand.to(torch.uint8), dim=1)
        prow = M[bi, piv]                               # (batch, cols)
        elim = M[:, :, c] & (ar[None, :] != piv[:, None]) & has[:, None]
        M ^= elim[:, :, None] & prow[:, None, :]
        used[bi[has], piv[has]] = True
        if bool(used.all()):
            break
    return used.sum(1)


def gf2_in_span_batch(basis, targets):
    """For each batch item, which target rows lie in the GF(2) span of the basis rows.

    basis: (batch, k, bits), targets: (batch, t, bits) -> bool (batch, t). One rank computation per target, batched.
    """
    basis = torch.as_tensor(basis).to(torch.uint8)
    targets = torch.as_tensor(targets).to(torch.uint8)
    batch, k, bits = basis.shape
    t = targets.shape[1]
    r0 = gf2_rank_batch(basis)
    stacked = torch.cat([basis[:, None].expand(batch, t, k, bits), targets[:, :, None, :]], 2).reshape(batch * t, k + 1, bits)
    r1 = gf2_rank_batch(stacked).reshape(batch, t)
    return r1 == r0[:, None]
