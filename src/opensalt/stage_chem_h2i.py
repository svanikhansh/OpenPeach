# Licensed under the Apache License, Version 2.0.
# OpenSalt. Works on any dfthcsos folder; on the 33.96825 set it refits the H2_I of Kydyrbek Kozykorpesh's
# df0d5862 factor file (Kirill Tymchishin's five-word QROM chemistry).
"""Fixed-word refit of H2_I alone (stage chem_h2i_refit).

Why H2_I only. In the public factor files lambda_eff no longer depends on the lowercase w: for every (rho, c) the
signs are arranged so that sum_b |w| + |H2_I| = |W_native| (goodpjw2008's one-norm kink), and error_2 depends on w
alone. So with the angle words fixed, lambda_eff, error_1 and E_gap are functions of W_native = H2_I - sum_b w,
R x C = 405 numbers, and every metric is cheap (76 x 76 matrices). The public table sits on an error_1 knife edge
(a 1e-9 move can flip the eigenvector assignment and raise error_1 by 2.5e-4), so the step is a small SLSQP move
with explicit margins, and it is kept only when the official ``evaluate_words`` confirms a strictly lower
lambda_eff with every accuracy gate passing.

Measured on the 33.96825 chemistry (Dec 26, 2026): lambda_eff 46.86209259951303 -> 46.86209259951297
(-6.4e-14), official verifier 243,730,212.23099327 -> 243,730,212.23099297, final score +2 float ulps. That only
breaks the tie with teams shipping the same files; it does not show at the board's 5 decimals.
"""
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np

import stage_chem  # noqa: F401  (puts the competition verifiers on sys.path when VQCC_COMP is set)

E1_MARGIN = 2e-12        # error_1 must stay this far under its 20 mHa limit
GAP_MARGIN = 2e-12       # E_gap must stay this far above its floor
STEP_SCALE = 1e-3        # optimizer variable = W_native change in units of 1e-3 Ha
TRUSTS = (1e-2, 1e-1, 1.0)


def _brot(chem_dir):
    import kickmix as km
    from dfthcsos.scoreinfra.circuits import register_layout
    circ = km.Circuit.from_file(str(Path(chem_dir) / 'angle_k_0.kmb'), format='kmb')
    return len(register_layout([circ]).words[0])


def cmd_chem_h2i_refit(a):
    """a = {'dir': input dfthcsos folder (never modified), 'out': output folder, 'maxiter': SLSQP iterations}.

    Returns changed, lambda_before/after and the official metrics. `out` is written only when changed."""
    from scipy.optimize import minimize
    from dfthcsos.verify import E_GAP_FLOOR, ERROR_1_THRESHOLD, evaluate_words, load_inputs, passes_accuracy
    from dfthcsos.scoreinfra import dfthc_math as mm
    t0 = time.monotonic()
    src, out = Path(a['dir']), Path(a['out'])
    maxiter = int(a.get('maxiter', 60))
    npz = src / 'submission.npz'
    with np.load(npz, allow_pickle=False) as z:
        data = {k: np.array(z[k], copy=True) for k in z.files}
    if 'angle_words' not in data:
        return dict(changed=False, reason='submission.npz has no angle_words', seconds=time.monotonic() - t0)
    words, edges = np.asarray(data['angle_words'], dtype=np.int64), np.asarray(data['tree_edges'], dtype=np.int64)
    brot = int(a['brot']) if a.get('brot') else _brot(src)
    inp = load_inputs(npz)
    ref, S, beta_1, eu = inp.ref, inp.S, inp.beta_1, inp.energy_upper
    w0, W0 = inp.w, inp.W
    R, _, C = w0.shape
    start = evaluate_words(inp, words, edges, brot)
    if not passes_accuracy(start):
        return dict(changed=False, reason='input fails the accuracy gates', seconds=time.monotonic() - t0)

    vec = mm.reconstruct_u_vectors(words / (1 << (brot - 1)), edges)
    vec = vec / np.linalg.norm(vec, axis=1, keepdims=True)
    one_body, u2 = mm.split_u_vectors(vec, w0)
    X = mm.reconstruct_x(u2, w0)
    X = np.tril(X) + np.swapaxes(np.tril(X, k=-1), -1, -2)
    h1_thc = ref['oei'] - 0.5 * np.einsum('prrq->pq', ref['tei'])
    eta = ref['electrons']

    def fast(W):
        ev = np.linalg.eigvalsh(mm.build_h1_prime(h1_thc, S, beta_1, eta, W, X))
        e1 = mm.h1_thc_reconstruction_error(one_body, h1_thc, S, beta_1, eta, W, X)
        lam = float(np.sum(np.abs(ev))) + mm.lambda_h2(w0, W)
        e_sos = ref['ecore'] - eta * beta_1 - (np.sum(np.abs(ev)) - np.sum(ev)) - 0.5 * np.sum(W ** 2)
        gap = eu - e_sos
        return float(np.sqrt(gap * (2 * lam - gap))), float(e1), float(gap)

    e1_max, gap_min = ERROR_1_THRESHOLD - E1_MARGIN, E_GAP_FLOOR + GAP_MARGIN
    as_W = lambda x: W0 + STEP_SCALE * x.reshape(R, C)
    cons = [dict(type='ineq', fun=lambda x: (e1_max - fast(as_W(x))[1]) * 1e6),
            dict(type='ineq', fun=lambda x: (fast(as_W(x))[2] - gap_min) * 1e6)]
    tmp = out.parent / (out.name + '_trial.npz')
    out.parent.mkdir(parents=True, exist_ok=True)
    best, x0, log = None, np.zeros(R * C), []

    def official(W):
        trial = dict(data)
        trial['H2_I'] = W + w0.sum(axis=1)
        np.savez(tmp, **trial)
        m = evaluate_words(load_inputs(tmp), words, edges, brot)
        return m, trial

    for trust in TRUSTS:
        res = minimize(lambda x: fast(as_W(x))[0], x0, method='SLSQP', constraints=cons,
                       bounds=[(-trust, trust)] * (R * C), options=dict(maxiter=maxiter, ftol=1e-16))
        m, trial = official(as_W(res.x))
        ok = bool(passes_accuracy(m)) and m['error_1'] <= e1_max and m['E_gap'] >= gap_min
        log.append(dict(trust=trust, lambda_eff=m['lambda_eff'], error_1=m['error_1'], E_gap=m['E_gap'], ok=ok))
        if ok and m['lambda_eff'] < (best[0]['lambda_eff'] if best else start['lambda_eff']):
            best, x0 = (m, trial), res.x
    tmp.unlink(missing_ok=True)
    if best is None:
        return dict(changed=False, lambda_before=start['lambda_eff'], log=log, seconds=time.monotonic() - t0)
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(src, out)
    np.savez(out / 'submission.npz', **best[1])
    m = best[0]
    return dict(changed=True, lambda_before=start['lambda_eff'], lambda_after=m['lambda_eff'],
                gain=start['lambda_eff'] - m['lambda_eff'], error_1=m['error_1'], error_2=m['error_2'],
                E_gap=m['E_gap'], log=log, seconds=time.monotonic() - t0)


if __name__ == '__main__':
    print(json.dumps(cmd_chem_h2i_refit(json.loads(sys.argv[1])), default=float))
