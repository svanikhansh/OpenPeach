# Copyright 2026 Syed Asad Ali and the OpenSalt contributors. Licensed under Apache-2.0.
# Credits: Syed Asad Ali is the original builder of the dfthcsos chemistry lineage and of the fitters this module
# adapts (``table_chain/research/codex_chem_pkg40_20261118/safe_arm/numerics.py``: the alternating per-group eigen
# fit behind ``pure_error2_floor``; ``offsets.py``: the slack identity used in ``slack_breakdown``).
"""Torch metrics and fitters for the dfthcsos table at fixed angle words (CPU or CUDA).

Everything here is for search. The gate is always the verifier's own numpy code (``official_metrics``:
``dfthc_math.evaluate_dfthc_angle_words`` + ``verify.passes_accuracy``), then the official verify of the files.

    ChemFit(verifiers_dir, device, dtype)
        .decode(words)                       Givens-tree decoding of (NV, N-1) words -> unit vectors (NV, N)
        .metrics(words|u, w, H2_I)           error_1, error_2, Lambda, E_gap, lambda_eff, slack (torch)
        .pure_error2_floor(words, C, w0)     best error_2^2 at fixed words and rank C (Lambda ignored)
        .multipliers(words, w, H2_I)         KKT multipliers of the active caps (first-order prices)
        .lagrangian_delta(words_new, ...)    first-order lambda_eff change of a word change, at the incumbent table
        .refit(words, w0, H2_I0, ...)        min lambda_eff s.t. error_1, error_2 <= cap, E_gap >= floor
    official_metrics(words, w, H2_I, edges)  the gate (numpy, float64)

Units: Hartree. ``error_2`` floors are reported in mHa^2 (cap 400).
Identity used for pricing (Syed Asad Ali, offsets.py): K = E_upper - ecore + eta*beta_1 (table independent),
E_gap = K + 2 nu + W.W/2 and lambda_eff^2 = E_gap * (-K + 2 slack), slack = (positive eigenvalues of h1_prime)
+ (lambda_h2 - W.W/4). With E_gap at its floor, lambda_eff only moves with slack.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import torch
from scipy.optimize import linear_sum_assignment, minimize

ERROR_CAP = 0.020
E_GAP_FLOOR = 3.914898
BROT = 7


def default_verifiers_dir() -> str:
    comp = os.environ.get('VQCC_COMP')
    if comp:
        return str(Path(comp) / 'verifiers')
    return str(Path(__file__).resolve().parents[3] / 'data' / 'competition' / 'verifiers')


def verifier_modules(verifiers_dir=None):
    """(dfthc_math, reference, verify) from the official verifier; sys.path gets the verifiers dir only."""
    vd = str(verifiers_dir or default_verifiers_dir())
    if vd not in sys.path:
        sys.path.insert(0, vd)
    from dfthcsos.scoreinfra import dfthc_math, reference
    import dfthcsos.verify as verify
    return dfthc_math, reference, verify


_SHIFTS = {}


def shifts(verifiers_dir=None):
    """(ref, S, beta_1, E_upper) exactly as the verifier derives them (fixed baseline shifts, float32 S)."""
    vd = str(verifiers_dir or default_verifiers_dir())
    if vd not in _SHIFTS:
        DM, REF, _ = verifier_modules(vd)
        ref = REF.load_reference(REF.check_fcidump())
        sh = REF.load_fixed_shifts()
        n = int(ref['orbitals'])
        S = np.asarray(DM.symmetric_from_lower(sh['Hsym_lower'], n), np.float64)
        beta_1 = float(sh['H1_I']) - 0.5 * float(np.trace(S))
        _SHIFTS[vd] = (ref, S, beta_1, float(REF.UPPER_ENERGY))
    return _SHIFTS[vd]


def official_metrics(words, w, H2_I, edges, verifiers_dir=None, brot=BROT):
    """The gate: verifier numpy metrics of (words, w, H2_I) and passes_accuracy. Returns a plain dict."""
    DM, _, V = verifier_modules(verifiers_dir)
    ref, S, beta_1, e_up = shifts(verifiers_dir)
    w = np.asarray(w, np.float64)
    W = np.asarray(H2_I, np.float64) - w.sum(axis=1)
    m = DM.evaluate_dfthc_angle_words(np.asarray(words, np.int64), w, W, S, beta_1, ref, brot=int(brot),
                                      tree_edges=np.asarray(edges, np.int64), energy_upper=e_up)
    out = {k: (bool(v) if isinstance(v, (bool, np.bool_)) else float(v)) for k, v in m.items()}
    out['passes'] = bool(V.passes_accuracy(m))
    return out


def load_table(npz_path):
    with np.load(npz_path, allow_pickle=False) as z:
        return {k: np.array(z[k]) for k in z.files}


class ChemFit:
    """Official dfthcsos metrics in torch, for one Givens tree. float64 for gating-grade numbers, float32 to screen."""

    def __init__(self, edges, verifiers_dir=None, device='cpu', dtype=torch.float64, R=9, B=127):
        self.vd = str(verifiers_dir or default_verifiers_dir())
        self.ref, S, self.beta_1, self.e_up = shifts(self.vd)
        self.device, self.dtype = torch.device(device), dtype
        self.edges = np.asarray(edges, np.int64)
        self.N = N = int(self.ref['orbitals'])
        self.R, self.B = R, B
        self.eta = int(self.ref['electrons'])
        self.ecore = float(self.ref['ecore'])
        self.K = self.e_up - self.ecore + self.eta * self.beta_1
        tei = np.asarray(self.ref['tei'], np.float64)
        oei = np.asarray(self.ref['oei'], np.float64)
        h1thc = oei - 0.5 * np.einsum('prrq->pq', tei)
        self.iu, self.ju = np.triu_indices(N)
        sc = np.where(self.iu == self.ju, 1.0, np.sqrt(2.0))
        dg = (self.iu == self.ju).astype(np.float64)
        s = S[self.iu, self.ju]
        Tp = tei[self.iu[:, None], self.ju[:, None], self.iu, self.ju]
        Tp = (Tp + 0.5 * (s[:, None] * dg + dg[:, None] * s)) * sc[:, None] * sc
        t = lambda a: torch.as_tensor(a, dtype=dtype, device=self.device)
        self.Tp = t(Tp)                      # packed error_2 target (M, M), M = N(N+1)/2
        self.sc = t(sc)
        self.h1thc = t(h1thc)
        self.base = t(h1thc - 0.5 * self.eta * S + self.beta_1 * np.eye(N))
        self._iu = torch.as_tensor(self.iu, device=self.device)
        self._ju = torch.as_tensor(self.ju, device=self.device)

    # ------------------------------------------------------------------ vectors
    def decode(self, words, brot=BROT):
        """Verifier's reconstruct_u_vectors on words / 2^(brot-1), rows normalized."""
        th = torch.as_tensor(np.asarray(words, np.float64) / (1 << (brot - 1)), dtype=self.dtype,
                             device=self.device)
        V, nA = th.shape
        cols = [torch.zeros(V, dtype=self.dtype, device=self.device) for _ in range(nA + 1)]
        cols[0] = torch.ones(V, dtype=self.dtype, device=self.device)
        c, s = torch.cos(torch.pi * th), torch.sin(torch.pi * th)
        for k, (p, ch) in enumerate(self.edges.tolist()):
            vp, vc = cols[p], cols[ch]
            cols[p] = c[:, k] * vp - s[:, k] * vc
            cols[ch] = s[:, k] * vp + c[:, k] * vc
        u = torch.stack(cols, 1)
        return u / torch.linalg.norm(u, dim=1, keepdim=True)

    def packed(self, u2):
        """Packed outer products p_b = u_b u_b^T in the scaled upper triangle: (..., M)."""
        return u2[..., self._iu] * u2[..., self._ju] * self.sc

    def _vectors(self, words_or_u):
        x = words_or_u
        if isinstance(x, torch.Tensor) and x.is_floating_point():
            return x
        return self.decode(x)

    # ------------------------------------------------------------------ metrics
    def metrics(self, words_or_u, w, H2_I, perm=None):
        """Official metrics in torch (differentiable in w, H2_I). Returns a dict of 0-d tensors + 'perm'."""
        N, R, B = self.N, self.R, self.B
        u = self._vectors(words_or_u)
        ob, U = u[:N], u[N:].reshape(R, B, N)
        w = torch.as_tensor(w, dtype=self.dtype, device=self.device)
        H2 = torch.as_tensor(H2_I, dtype=self.dtype, device=self.device)
        P = self.packed(U)                                   # (R, B, M)
        Xp = torch.einsum('rbm,rbc->rcm', P, w).reshape(-1, P.shape[-1])   # (R*C, M)
        Wrc = H2 - w.sum(1)
        # h1_prime = base - sum W X  (unpack the packed X sum)
        xs = (Wrc.reshape(-1, 1) * Xp).sum(0) / self.sc
        WX = torch.zeros(N, N, dtype=self.dtype, device=self.device)
        WX = WX.index_put((self._iu, self._ju), xs)
        WX = WX + WX.T - torch.diag(torch.diagonal(WX))
        h1p = self.base - WX
        ev, V = torch.linalg.eigh(h1p)
        if perm is None:
            ov = np.abs(ob.detach().cpu().numpy() @ V.detach().cpu().numpy())
            qi, ii = linear_sum_assignment(-ov)
            perm = np.empty(N, np.int64)
            perm[qi] = ii
        lam = ev[torch.as_tensor(perm, device=self.device)]
        h1q = torch.einsum('j,jp,jq->pq', lam, ob, ob)
        e1 = torch.linalg.norm(h1q - h1p)
        G = Xp.T @ Xp - self.Tp
        e2sq = (G * G).sum()
        e2 = torch.sqrt(e2sq)
        lh1 = ev.abs().sum()
        lh2 = 0.25 * ((w.abs().sum(1) + H2.abs()) ** 2).sum()
        Lam = lh1 + lh2
        esos = self.ecore - self.eta * self.beta_1 - (lh1 - ev.sum()) - 0.5 * (Wrc ** 2).sum()
        gap = self.e_up - esos
        leff = torch.sqrt(gap * (2 * Lam - gap))
        pos = torch.clamp(ev, min=0).sum()
        slack = pos + lh2 - 0.25 * (Wrc ** 2).sum()
        return dict(lambda_eff=leff, error_1=e1, error_2=e2, error_2_sq=e2sq, Lambda=Lam, E_gap=gap,
                    slack=slack, pos=pos, perm=perm)

    def metrics_np(self, words_or_u, w, H2_I):
        with torch.no_grad():
            m = self.metrics(words_or_u, w, H2_I)
        return {k: float(v) for k, v in m.items() if k != 'perm'}

    # ------------------------------------------------------------------ error_2 floor
    def pure_error2_floor(self, words_or_u, C=None, w0=None, sweeps=400, tol=1e-6, check_every=10, seed=0):
        """Alternating exact rank-C fits per group in whitened coordinates (Syed Asad Ali, safe_arm/numerics.py).

        Returns (w (R, B, C) numpy, floor in mHa^2). Warm start w0 (e.g. the incumbent floor weights) makes
        comparisons between nearby word tables consistent and fast.
        """
        R, B, N = self.R, self.B, self.N
        u = self._vectors(words_or_u)
        with torch.no_grad():
            P = self.packed(u[N:].reshape(R, B, N))            # (R, B, M)
            chol = torch.linalg.cholesky(P @ P.transpose(1, 2))
            b = torch.linalg.solve_triangular(chol, P, upper=False)   # (R, B, M), whitened rows
            if w0 is None:
                g = torch.Generator(device='cpu').manual_seed(seed)
                w0 = torch.randn(R, B, C, generator=g, dtype=torch.float64).to(self.device, self.dtype) * 1e-3
            w0 = torch.as_tensor(w0, dtype=self.dtype, device=self.device)
            C = w0.shape[2]
            c = chol.transpose(1, 2) @ w0                     # (R, B, C)
            flat = b.reshape(R * B, -1)
            gram = (flat @ flat.T).reshape(R, B, R, B).permute(0, 2, 1, 3).contiguous()
            selft = b @ self.Tp @ b.transpose(1, 2)            # (R, B, B)
            # residual(c) = ||sum_r (c_r^T b_r)^T (c_r^T b_r) - T||^2 via block grams (no M x M work per check)
            tnorm2 = float((self.Tp * self.Tp).sum())

            def residual():
                cc = c.reshape(R * B, C)
                gc = torch.einsum('rsij,sjc->risc', gram, c)          # (R, B, R, C): gram[r,s] c_s
                A = torch.einsum('ric,risd->rcsd', c, gc).reshape(R * C, R * C)  # f f^T blocks
                tt = torch.einsum('rij,ric,rjc->', selft, c, c)
                return float(((A * A).sum() - 2 * tt + tnorm2) * 1e6)
            prev = residual()
            for it in range(1, sweeps + 1):
                for r in range(R):
                    oth = [s for s in range(R) if s != r]
                    proj = torch.einsum('sij,sjc->isc', gram[r, oth], c[oth]).reshape(B, -1)
                    rhs = selft[r] - proj @ proj.T
                    val, vec = torch.linalg.eigh(0.5 * (rhs + rhs.T))
                    c[r] = vec[:, -C:] * torch.sqrt(torch.clamp(val[-C:], min=0))
                if it % check_every == 0:
                    cur = residual()
                    if abs(prev - cur) < tol:
                        prev = cur
                        break
                    prev = cur
            wt = torch.linalg.solve_triangular(chol.transpose(1, 2), c, upper=True)
            f = torch.einsum('rbm,rbc->rcm', P, wt).reshape(R * C, -1)
            G = f.T @ f - self.Tp
            floor = float((G * G).sum()) * 1e6
        return wt.cpu().numpy(), floor

    # ------------------------------------------------------------------ prices
    def _grads(self, words_or_u, w, H2_I, perm=None):
        w = torch.tensor(np.asarray(w), dtype=self.dtype, device=self.device, requires_grad=True)
        h = torch.tensor(np.asarray(H2_I), dtype=self.dtype, device=self.device, requires_grad=True)
        m = self.metrics(words_or_u, w, h, perm=perm)
        out = {}
        for k in ('lambda_eff', 'error_1', 'error_2', 'E_gap'):
            gw, gh = torch.autograd.grad(m[k], (w, h), retain_graph=True, allow_unused=True)
            gw = torch.zeros_like(w) if gw is None else gw
            gh = torch.zeros_like(h) if gh is None else gh
            out[k] = (gw.detach().cpu().numpy(), gh.detach().cpu().numpy())
        return out, m

    def multipliers(self, words_or_u, w, H2_I):
        """KKT prices (mu_1, mu_2, mu_gap) with grad lambda_eff + mu_1 grad e1 + mu_2 grad e2 - mu_gap grad gap ~ 0.

        Least squares over the nonzero w entries and all H2_I entries (where every function is smooth).
        Returns dict(mu_1, mu_2, mu_gap, rel_residual). mu_2 is d lambda_eff / d error_2 (Ha per Ha).
        """
        g, _ = self._grads(words_or_u, w, H2_I)
        nz = np.asarray(w) != 0
        vec = lambda k: np.concatenate([g[k][0][nz], g[k][1].ravel()])
        A = np.stack([vec('error_1'), vec('error_2'), -vec('E_gap')], 1)
        y = -vec('lambda_eff')
        mu, *_ = np.linalg.lstsq(A, y, rcond=None)
        res = np.linalg.norm(A @ mu - y) / max(np.linalg.norm(y), 1e-300)
        return dict(mu_1=float(mu[0]), mu_2=float(mu[1]), mu_gap=float(mu[2]), rel_residual=float(res))

    def lagrangian_delta(self, metrics_new, metrics_old, mu):
        """First-order lambda_eff change after an ideal refit: d lambda + mu1 d e1 + mu2 d e2 - mu_gap d gap.

        Uses only the part of each constraint change that moves toward or past its cap (a constraint that gets
        looser than at the incumbent is priced at the same rate, which is right for active caps).
        """
        d = lambda k: metrics_new[k] - metrics_old[k]
        return d('lambda_eff') + mu['mu_1'] * d('error_1') + mu['mu_2'] * d('error_2') - mu['mu_gap'] * d('E_gap')

    # ------------------------------------------------------------------ refit
    def refit(self, words_or_u, w0, H2_I0, margin=2e-9, gap_margin=2e-9, iters=150, outer=6, rho=1e3,
              log=None, time_limit=None):
        """min lambda_eff over (w, H2_I) at fixed words s.t. e1, e2 <= 0.02 - margin, E_gap >= floor + gap_margin.

        Augmented Lagrangian on L-BFGS-B with split L1 variables (w = w+ - w-, H2_I = h+ - h-), the scheme of
        scratchpad sweep/refit_al.py. Returns (w, H2_I, info). Always gate the result with official_metrics.
        """
        import time
        t_start = time.time()
        R, B, C = np.shape(w0)
        nw, nb = R * B * C, R * C
        u = self._vectors(words_or_u).detach()
        w0 = np.asarray(w0, np.float64)
        h0 = np.asarray(H2_I0, np.float64)
        cap = ERROR_CAP - margin
        gfl = E_GAP_FLOOR + gap_margin
        mul = [0.0, 0.0, 0.0]
        last = [0.0, 0.0, 0.0]
        best = [None]
        perm_cache = [None]

        def f(xn):
            x = torch.tensor(xn, dtype=self.dtype, device=self.device, requires_grad=True)
            wp, wn = x[:nw].reshape(R, B, C), x[nw:2 * nw].reshape(R, B, C)
            hp, hn = x[2 * nw:2 * nw + nb].reshape(R, C), x[2 * nw + nb:].reshape(R, C)
            w, h = wp - wn, hp - hn
            m = self.metrics(u, w, h)
            # split-L1 Lambda (equal to Lambda at complementarity, an upper bound otherwise)
            corr = 0.25 * (((wp + wn).sum(1) + hp + hn) ** 2).sum() - 0.25 * ((w.abs().sum(1) + h.abs()) ** 2).sum()
            lam_split = m['Lambda'] + corr
            leff2 = torch.sqrt(m['E_gap'] * (2 * lam_split - m['E_gap']))
            cs = [(m['error_1'] - cap) / ERROR_CAP, (m['error_2'] - cap) / ERROR_CAP, (gfl - m['E_gap']) / 4.0]
            pen = sum((torch.relu(mul[i] / rho + c) ** 2 - (mul[i] / rho) ** 2) * rho / 2 for i, c in enumerate(cs))
            obj = leff2 + pen
            obj.backward()
            last[:] = [float(c.detach()) for c in cs]
            le = float(m['lambda_eff'].detach())
            if all(c <= 0 for c in last) and (best[0] is None or le < best[0][0]):
                best[0] = (le, (wp - wn).detach().cpu().numpy().copy(), (hp - hn).detach().cpu().numpy().copy())
            return float(obj.detach()), x.grad.detach().cpu().numpy().astype(np.float64)

        xc = np.concatenate([np.maximum(w0, 0).ravel(), np.maximum(-w0, 0).ravel(),
                             np.maximum(h0, 0).ravel(), np.maximum(-h0, 0).ravel()])
        hist = []
        for o in range(outer):
            res = minimize(f, xc, jac=True, method='L-BFGS-B', bounds=[(0, None)] * xc.size,
                           options=dict(maxiter=iters, maxfun=int(iters * 1.5), maxcor=30, ftol=1e-16, gtol=1e-13))
            xc = res.x
            f(xc)
            mul = [max(0.0, mm + rho * c) for mm, c in zip(mul, last)]
            hist.append(dict(outer=o, viol=list(last), mul=list(mul), best=None if best[0] is None else best[0][0]))
            if log:
                log(f'refit outer {o} viol {last} mul {mul} best {hist[-1]["best"]}')
            if time_limit and time.time() - t_start > time_limit:
                break
        w = (xc[:nw] - xc[nw:2 * nw]).reshape(R, B, C)
        h = (xc[2 * nw:2 * nw + nb] - xc[2 * nw + nb:]).reshape(R, C)
        info = dict(history=hist, final_viol=list(last))
        if best[0] is not None:
            info['best_feasible_lambda'] = best[0][0]
            return best[0][1], best[0][2], info
        return w, h, info


def slack_breakdown(fit: ChemFit, words, w, H2_I):
    """lambda_eff via the slack identity (Syed Asad Ali): returns dict(K, slack, pos, gap, lambda_eff)."""
    m = fit.metrics_np(words, w, H2_I)
    return dict(K=fit.K, slack=m['slack'], pos=m['pos'], gap=m['E_gap'], lambda_eff=m['lambda_eff'],
                lambda_from_slack=float(np.sqrt(m['E_gap'] * (-fit.K + 2 * m['slack']))))
