# Copyright 2026 OpenSalt contributors. Licensed under the Apache License, Version 2.0.
# Syed Asad Ali is the original builder of the chemistry loader compiler lineage; this is an
# independent implementation benchmarked against the public loaders.
"""Family I/O and loader targets for the dfthcsos ANGLE_k loaders.

A family directory holds ``angle_k_0..K-1.kmb`` (or ``.kmx``) and ``submission.npz``. Loader ``k`` maps the word
registers from batch ``k-1`` (batch ``-1`` = 0) to batch ``k`` on the forward pass and back on the reverse pass, so
its job is ``words ^= prev(a) ^ cur(a)`` as a function of the address ``a``.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

TOFF_OPS = ('CCX', 'CCZ', 'CSWAP')


def setup_paths() -> None:
    """Put ``$VQCC_COMP/verifiers`` (official dfthcsos verifier) on ``sys.path``; never the Linux-only kickmix."""
    comp = os.environ.get('VQCC_COMP')
    if not comp:
        here = Path(__file__).resolve()
        for parent in here.parents:
            cand = parent / 'data' / 'competition'
            if (cand / 'verifiers' / 'dfthcsos').is_dir():
                comp = str(cand)
                break
    if comp:
        extra = [str(Path(comp) / 'verifiers')]
        if sys.platform.startswith('linux') and (Path(comp) / 'kickmix').is_dir():
            extra.insert(0, str(Path(comp) / 'kickmix'))
        for p in reversed(extra):
            if p not in sys.path:
                sys.path.insert(0, p)


def km():
    import kickmix
    return kickmix


def read_text(path) -> str:
    """kickmix text of one ``.kmb`` / ``.kmx`` circuit file."""
    path = str(path)
    fmt = 'kmx' if path.endswith('.kmx') else 'kmb'
    return str(km().Circuit.from_file(path, format=fmt))


def write_kmb(text: str, path) -> None:
    km().Circuit(text).to_file(str(path), format='kmb')


def family_files(d) -> list[Path]:
    d = Path(d)
    out = []
    while True:
        k = len(out)
        for ext in ('kmb', 'kmx'):
            if (d / f'angle_k_{k}.{ext}').is_file():
                out.append(d / f'angle_k_{k}.{ext}')
                break
        else:
            break
    if not out:
        raise FileNotFoundError(f'no angle_k_0.kmb/.kmx in {d}')
    return out


def static_toffolis(text: str) -> int:
    """Toffoli-like instructions in a loader text (conditioned ones included, as ``max_magic`` does)."""
    n = 0
    for line in text.splitlines():
        op = line.split(' ', 1)[0]
        if op in TOFF_OPS:
            n += 1
    return n


@dataclass
class Family:
    dir: Path
    files: list
    texts: list
    angle_words: np.ndarray          # (NV, N-1) int64
    tree_edges: np.ndarray           # (N-1, 2) int64
    J: int
    brot: int
    NV: int
    N: int
    K: int
    static: list = field(default_factory=list)

    @property
    def padded(self) -> np.ndarray:
        out = np.zeros((self.NV, self.J * self.K), dtype=np.int64)
        out[:, :self.angle_words.shape[1]] = self.angle_words
        return out


def load_family(d, recover: bool = True) -> Family:
    """Texts, words and shape of a family. Words come from the official simulator (1 shot, seed 0)."""
    setup_paths()
    d = Path(d)
    files = family_files(d)
    texts = [read_text(f) for f in files]
    with np.load(d / 'submission.npz', allow_pickle=False) as z:
        W = np.asarray(z['W'])
        U = np.asarray(z['U'])
        edges = np.asarray(z['tree_edges']).astype(np.int64)
    R, B, _ = W.shape
    N = U.shape[-1]
    nv = N + R * B
    from dfthcsos.scoreinfra.circuits import load_circuits, recover_words_from_circuits, register_layout
    circuits = load_circuits([str(f) for f in files])
    layout = register_layout(circuits)
    if recover:
        words, layout, _ = recover_words_from_circuits(
            circuits, num_vectors=nv, num_angles=N - 1, shots_per_address=1, seed=0)
    else:
        words = np.zeros((nv, N - 1), dtype=np.int64)
    return Family(dir=d, files=files, texts=texts, angle_words=np.asarray(words, dtype=np.int64),
                  tree_edges=edges, J=layout.batch_size, brot=layout.brot, NV=nv, N=N, K=len(circuits),
                  static=[static_toffolis(t) for t in texts])


def loader_targets(words, k, J=5, brot=7):
    """``(prev, cur)``: batch ``k-1`` (zeros for k = 0) and batch ``k`` of the words, each (NV, J) int64."""
    words = np.asarray(words, dtype=np.int64)
    nv, na = words.shape
    K = -(-na // J)
    padded = np.zeros((nv, J * K), dtype=np.int64)
    padded[:, :na] = words
    cur = padded[:, k * J:(k + 1) * J].copy()
    prev = padded[:, (k - 1) * J:k * J].copy() if k else np.zeros_like(cur)
    return prev, cur


def dont_cares(words, tree_edges, brot=7, tol=1e-12) -> np.ndarray:
    """(NV, N-1) bool: True where the angle word has (numerically) no effect on the decoded vector of that row.

    The rows are decoded exactly as the verifier does (``reconstruct_u_vectors``: rotations applied to e_0 in
    tree order). An angle has no effect when its edge's parent amplitude is zero at that point (the child is
    still zero, so the rotation maps (0, 0) to (0, 0)). With ``tol = 0`` only exact zeros count (word 0 on the
    path); the default ``1e-12`` also counts the 1e-16 residues of sin(pi) and cos(pi/2), whose effect on the
    metrics is below 1e-12 (2,315 pairs on the V13 table). The MSB of angle 0 is free in addition (adding pi to
    the first rotation negates the whole vector; the verifier uses u u^T and |overlap|); it is not marked here,
    see ``care_mask``. Whatever a caller changes must still pass the official verifier.
    """
    words = np.asarray(words, dtype=np.int64)
    edges = np.asarray(tree_edges, dtype=np.int64)
    nv, na = words.shape
    vec = np.zeros((nv, na + 1), dtype=np.float64)
    vec[:, 0] = 1.0
    free = np.zeros((nv, na), dtype=bool)
    for i, (p, c) in enumerate(edges):
        par = vec[:, p].copy()
        ch = vec[:, c].copy()
        free[:, i] = (np.abs(par) <= tol) & (np.abs(ch) <= tol)
        th = np.pi * (words[:, i] / float(1 << (brot - 1)))
        cs, sn = np.cos(th), np.sin(th)
        vec[:, p] = cs * par - sn * ch
        vec[:, c] = sn * par + cs * ch
    return free


def care_mask(words, tree_edges, k, J=5, brot=7, tol=1e-12) -> np.ndarray:
    """(NV, J*brot) bool care mask for loader ``k``'s *current* batch (True = bit must be exact).

    Bit b of slot j of address a is free when the angle (a, k*J+j) has no effect, or when it is the
    MSB of angle 0. Only the current batch is relaxed; callers must propagate the words they emit.
    """
    words = np.asarray(words, dtype=np.int64)
    dc = dont_cares(words, tree_edges, brot, tol)
    nv, na = words.shape
    care = np.ones((nv, J * brot), dtype=bool)
    for j in range(J):
        col = k * J + j
        if col >= na:  # zero padding: the verifier checks it, so it stays exact
            continue
        care[dc[:, col], j * brot:(j + 1) * brot] = False
        if col == 0:
            care[:, j * brot + brot - 1] = False
    return care
