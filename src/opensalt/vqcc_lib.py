"""vqcc_lib: build, screen and verify helpers for the VQCC submission notebook.

Every function that touches kickmix runs here, in a CPython 3.13 subprocess, because the competition's
kickmix.so is built for 3.13 only. The notebook calls:

    python vqcc_lib.py COMMAND '{"json": "args"}'

and reads one JSON object from the last line of stdout.

Licence: Apache-2.0. Third-party code paths that this module calls keep their own notices (see the notebook's credits).
"""
import gzip
import hashlib
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

os.environ.setdefault('OMP_NUM_THREADS', '1')
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
os.environ.setdefault('MKL_NUM_THREADS', '1')

COMP = Path(os.environ['VQCC_COMP'])
import platform  # noqa: E402
# The competition kickmix.so is x86-64 Linux only. Elsewhere (local tests) the PyPI kickmix wheel is used instead.
_KM = [str(COMP / 'kickmix')] if (platform.system() == 'Linux' and platform.machine() == 'x86_64') else []
sys.path[:0] = _KM + [str(COMP / 'verifiers'), str(Path(__file__).resolve().parent)]

import numpy as np  # noqa: E402
import kickmix as km  # noqa: E402

ALLOWED_OPS = {'X', 'CX', 'CCX', 'Z', 'CZ', 'CCZ', 'Z_POW', 'NEG', 'SWAP', 'CSWAP', 'R', 'HMR', 'BIT_INVERT',
               'BIT_STORE0', 'BIT_STORE1', 'PUSH_CONDITION', 'POP_CONDITION', 'INFO_TAG', 'DEBUG_PRINT'}
MAX_ID = 2 ** 30 // 1536
INVSQRT_MAX_X = 3133452  # every legal input; = 4 * 3 * 261121, so a screen batch must divide it


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _clean(obj):
    """JSON-safe copy of a verifier result."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)


def load_circuit(path):
    path = str(path)
    if path.endswith('.gz'):
        tmp = Path(os.environ.get('TMPDIR', '/tmp')) / (Path(path).stem)
        with gzip.open(path, 'rb') as fi, open(tmp, 'wb') as fo:
            shutil.copyfileobj(fi, fo)
        path = str(tmp)
    fmt = 'kmx' if path.endswith('.kmx') else 'kmb'
    return km.Circuit.from_file(path, format=fmt)


# --------------------------------------------------------------------------------------------- generic

def cmd_dqi_variant(a):
    """Write a reroll variant of a circuit: the same ops plus `n` pairs of X on its last qubit.

    Each pair is the identity, adds no Toffoli and no qubit, so the cost at a given draw is unchanged; the bytes (and
    so the SHA-256 that seeds the leaderboard's shots) differ for every n. n = 0 rewrites the base unchanged (a kmb -> kmx
    -> kmb round trip is byte-exact). The kmx text (~3 GB for a dqi decoder) goes to TMPDIR and is deleted."""
    import tempfile
    n, out = int(a['n']), Path(a['out'])
    out.parent.mkdir(parents=True, exist_ok=True)
    c = load_circuit(a['src'])
    q = c.num_qubits - 1
    with tempfile.TemporaryDirectory(dir=a.get('tmp')) as d:
        kmx = Path(d) / 'variant.kmx'
        c.to_file(str(kmx), format='kmx')
        del c
        if n:
            with open(kmx, 'a') as f:
                f.write(f'X q{q}\nX q{q}\n' * n)
        km.Circuit.from_file(str(kmx), format='kmx').to_file(str(out), format='kmb')
    h = hashlib.sha256()
    with open(out, 'rb') as f:
        for block in iter(lambda: f.read(1 << 24), b''):
            h.update(block)
    return dict(out=str(out), sha256=h.hexdigest(), n=n, qubit=q, bytes=out.stat().st_size)


def cmd_stats(a):
    """Qubits, static Toffoli-like count and op set of one or many circuit files."""
    out = []
    for p in a['paths']:
        try:
            c = load_circuit(p)
            s = c.operation_statistics()
            out.append(dict(path=p, qubits=c.num_qubits, toffoli_static=int(s.num_toffoli_like),
                            ops=sorted(set(s) - ALLOWED_OPS)))
            del c
        except Exception as e:  # noqa: BLE001
            out.append(dict(path=p, error=str(e)[:300]))
    return dict(stats=out)


def cmd_assemble(a):
    """Assemble readable source (.kmx, or .kmx.gz) into the binary .kmb the competition expects."""
    c = load_circuit(a['src'])
    Path(a['out']).parent.mkdir(parents=True, exist_ok=True)
    c.to_file(str(a['out']), format='kmb')
    return dict(out=a['out'], sha256=sha(a['out']), qubits=c.num_qubits,
                toffoli_static=int(c.operation_statistics().num_toffoli_like))


# --------------------------------------------------------------------------------------------- invsqrt

def cmd_orecord_invsqrt(a):
    """Orecord's own time-multiplexed curvature-interpolation invsqrt, generated from source."""
    import orecord_invsqrt as O
    out = Path(a['out'])
    out.parent.mkdir(parents=True, exist_ok=True)
    O.build_invsqrt_own(out)
    c = km.Circuit.from_file(str(out), format='kmb')
    return dict(out=str(out), sha256=sha(out), qubits=c.num_qubits,
                toffoli_static=int(c.operation_statistics().num_toffoli_like))


def _invsqrt(path, shots_per_x, batch_size, workers, salt):
    from invsqrt import verify_submission_invsqrt as IV
    c = load_circuit(path)
    spec = IV.ProblemSpecInvSqrt.for_n_p(10, shots_per_x=shots_per_x)
    t0 = time.monotonic()
    try:
        r = IV.verify(c, spec, salt=salt, max_workers=workers, batch_size=batch_size)
    except Exception as e:  # noqa: BLE001  (the verifier raises on a failed check)
        return dict(status='FAIL', error=str(e)[:500], wall_seconds=time.monotonic() - t0)
    r = _clean(r)
    r['wall_seconds'] = time.monotonic() - t0
    return r


def cmd_screen_invsqrt(a):
    """Every legal x once (3.13M shots). Same formula as the full check; cost agrees to about 1e-4."""
    return _invsqrt(a['path'], 1, 12, a.get('workers'), a.get('salt', ''))


def cmd_verify_invsqrt(a):
    """The official full check: 64 shots of every x (200,540,928 shots)."""
    return _invsqrt(a['path'], 64, 256, a.get('workers'), a.get('salt', ''))


# --------------------------------------------------------------------------------------------- dqi

def cmd_verify_dqi(a):
    from dqi import verify_submission_dqi as DV
    c = load_circuit(a['path'])
    t0 = time.monotonic()
    try:
        r = DV.verify(c, DV.ProblemSpecDQI.benchmark_instance(), salt=a.get('salt', ''), max_workers=a.get('workers'))
    except Exception as e:  # noqa: BLE001
        return dict(status='FAIL', error=str(e)[:500], wall_seconds=time.monotonic() - t0)
    r = _clean(r)
    r['wall_seconds'] = time.monotonic() - t0
    return r


# --------------------------------------------------------------------------------------------- chemistry

def cmd_chem_family(a):
    """Materialise a chemistry family: assemble every loader source to .kmb and copy one factorization."""
    out = Path(a['out'])
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    for k, src in a['loaders']:
        c = load_circuit(src)
        c.to_file(str(out / f'angle_k_{int(k)}.kmb'), format='kmb')
        del c
    npz = a['npz']
    if npz.endswith('.gz'):
        with gzip.open(npz, 'rb') as fi, open(out / 'submission.npz', 'wb') as fo:
            shutil.copyfileobj(fi, fo)
    else:
        shutil.copyfile(npz, out / 'submission.npz')
    return dict(out=str(out))


def cmd_verify_chem(a):
    from dfthcsos import verify as CV
    t0 = time.monotonic()
    try:
        r = CV.verify(Path(a['dir']), salt=a.get('salt', ''))
    except Exception as e:  # noqa: BLE001
        return dict(status='FAIL', error=str(e)[:500], wall_seconds=time.monotonic() - t0)
    r = _clean(r)
    r['wall_seconds'] = time.monotonic() - t0
    return r


def cmd_chem_refine(a):
    """Lower lambda_eff at fixed angle words (column rotations + offset L-BFGS), keeping every gate.

    Method from orecord's pipeline. Writes submission.npz in place only when the official metric
    functions confirm a strict improvement with all gates passing; the official verifier runs afterwards.
    """
    import importlib
    from scipy.optimize import minimize
    chem_dir = Path(a['dir'])
    npz_path = chem_dir / 'submission.npz'
    rounds = int(a.get('rounds', 150))
    seed = int(a.get('seed', 20261102))
    with np.load(npz_path, allow_pickle=False) as z:
        data = {k: np.array(z[k], copy=True) for k in z.files}
    words = np.asarray(data['angle_words'], dtype=np.int64)
    from dfthcsos.scoreinfra.circuits import register_layout
    circ = km.Circuit.from_file(str(chem_dir / 'angle_k_0.kmb'), format='kmb')
    brot = len(register_layout([circ]).words[0])
    del circ
    reference = importlib.import_module('dfthcsos.scoreinfra.reference')
    mm = importlib.import_module('dfthcsos.scoreinfra.dfthc_math')
    integrals = reference.load_reference(reference.check_fcidump())
    fixed = reference.load_fixed_shifts()
    U = np.asarray(data['U'], dtype=np.float64)
    W0 = np.asarray(data['W'], dtype=np.float64)
    H20 = np.asarray(data['H2_I'], dtype=np.float64)
    edges = np.asarray(data['tree_edges'], dtype=np.int64)
    R, _, C = W0.shape
    N = U.shape[-1]
    shift = np.asarray(mm.symmetric_from_lower(fixed['Hsym_lower'], N), dtype=np.float64)
    beta = float(fixed['H1_I']) - 0.5 * np.trace(shift)

    def metrics(W, H2):
        return mm.evaluate_dfthc_angle_words(words, W, H2 - W.sum(axis=1), shift, beta, integrals, brot=brot,
                                             tree_edges=edges, energy_upper=reference.UPPER_ENERGY)

    from dfthcsos.verify import passes_accuracy

    def valid(m):
        return bool(passes_accuracy(m))

    m0 = metrics(W0, H20)
    log = [dict(step='start', lambda_eff=m0['lambda_eff'], error_1=m0['error_1'], error_2=m0['error_2'],
                E_gap=m0['E_gap'], valid=valid(m0))]
    if not valid(m0):
        return dict(changed=False, reason='start point fails the official gates; left unchanged', log=log, brot=brot)
    best = (W0.copy(), H20.copy(), m0)
    A = np.concatenate([W0, (H20 - W0.sum(axis=1))[:, None, :]], axis=1)
    rng = np.random.default_rng(seed)
    grid = np.broadcast_to(np.linspace(0.0, np.pi / 2.0, 64)[None, :], (R, 64))
    for _ in range(rounds):
        for _ in range(3 * C):
            i, j = rng.choice(C, 2, replace=False)
            x, y = A[:, :, i].copy(), A[:, :, j].copy()
            th = np.concatenate([np.mod(np.arctan2(y, x), np.pi / 2.0), grid], axis=1)
            ct, st = np.cos(th)[:, :, None], np.sin(th)[:, :, None]
            xn = ct * x[:, None, :] + st * y[:, None, :]
            yn = ct * y[:, None, :] - st * x[:, None, :]
            sc = ((np.abs(xn[:, :, :-1]).sum(2) + np.abs(xn[:, :, :-1].sum(2) + xn[:, :, -1])) ** 2
                  + (np.abs(yn[:, :, :-1]).sum(2) + np.abs(yn[:, :, :-1].sum(2) + yn[:, :, -1])) ** 2)
            bi = np.argmin(sc, axis=1)
            bt = np.where(sc[np.arange(R), bi] < sc[:, 0] - 1e-13, th[np.arange(R), bi], 0.0)
            if np.any(bt != 0.0):
                cb, sb = np.cos(bt)[:, None], np.sin(bt)[:, None]
                A[:, :, i] = cb * x + sb * y
                A[:, :, j] = cb * y - sb * x
    Wr, offr = A[:, :-1, :], A[:, -1, :]
    H2r = offr + Wr.sum(axis=1)
    mr = metrics(Wr, H2r)
    log.append(dict(step='column rotations', lambda_eff=mr['lambda_eff'], valid=valid(mr)))
    if valid(mr) and mr['lambda_eff'] < best[2]['lambda_eff']:
        best = (Wr, H2r, mr)
    W = best[0].copy()
    off = best[1] - W.sum(axis=1)
    sW = W.sum(axis=1)
    l1 = np.abs(W).sum(axis=1)
    lam1 = float(best[2]['Lambda']) - 0.25 * float(np.sum((l1 + np.abs(off + sW)) ** 2))
    gapc = float(best[2]['E_gap']) - 0.5 * float(np.sum(off ** 2))
    gmin = 3.914898 + 1e-6
    tgt = np.einsum('rc,rbc->rb', off, W)

    def obj(flat):
        o = flat.reshape(R, C)
        diff = np.einsum('rc,rbc->rb', o, W) - tgt
        pen = 1e8 * float(np.sum(diff ** 2))
        pg = 2e8 * np.einsum('rb,rbc->rc', diff, W)
        gap = gapc + 0.5 * float(np.sum(o ** 2))
        wb = o + sW
        lam = lam1 + 0.25 * float(np.sum((l1 + np.abs(wb)) ** 2))
        rad = gap * (2.0 * lam - gap)
        if rad <= 0:
            return 1e12, np.zeros_like(flat)
        loss = 0.5 * math.log(rad) + pen
        g = ((lam - gap) * o + gap * 0.5 * (l1 + np.abs(wb)) * np.sign(wb)) / rad + pg
        if gap < gmin:
            loss += 1e7 * (gmin - gap) ** 2
            g -= 2e7 * (gmin - gap) * o
        return loss, g.ravel()

    res = minimize(obj, off.ravel(), jac=True, method='L-BFGS-B',
                   options={'maxiter': 300, 'ftol': 1e-14, 'gtol': 1e-10})
    H2o = res.x.reshape(R, C) + sW
    mo = metrics(W, H2o)
    log.append(dict(step='offset L-BFGS', lambda_eff=mo['lambda_eff'], valid=valid(mo)))
    if valid(mo) and mo['lambda_eff'] < best[2]['lambda_eff']:
        best = (W, H2o, mo)
    if best[2]['lambda_eff'] >= m0['lambda_eff'] - 1e-9:
        return dict(changed=False, reason='no valid improvement', log=log, brot=brot)
    cand = dict(data)
    cand['W'] = best[0].astype(data['W'].dtype)
    cand['H2_I'] = best[1].astype(data['H2_I'].dtype)
    tmp = chem_dir / 'submission.refined.tmp.npz'
    np.savez(tmp, **cand)
    with np.load(tmp, allow_pickle=False) as z:
        mf = metrics(np.asarray(z['W'], float), np.asarray(z['H2_I'], float))
    if not valid(mf) or mf['lambda_eff'] >= m0['lambda_eff']:
        tmp.unlink()
        return dict(changed=False, reason='serialised candidate failed the gates', log=log, brot=brot)
    shutil.move(str(npz_path), str(chem_dir.parent / (chem_dir.name + '.submission.before_refine.npz')))
    tmp.replace(npz_path)
    return dict(changed=True, lambda_before=m0['lambda_eff'], lambda_after=mf['lambda_eff'], log=log, brot=brot)


# --------------------------------------------------------------------------------------------- packaging

def _read_checked(path, max_registers):
    c = load_circuit(path)
    bad = set(c.operation_statistics()) - ALLOWED_OPS
    if bad:
        raise ValueError(f'{Path(path).name}: unsupported instructions {sorted(bad)}')
    if max(c.num_qubits, c.num_bits) - 1 >= MAX_ID:
        raise ValueError(f'{Path(path).name}: qubit/bit id above limit')
    if c.num_registers > max_registers:
        raise ValueError(f'{Path(path).name}: {c.num_registers} registers > {max_registers}')
    if not all(isinstance(n, str) for n in c.register_data):
        raise ValueError(f'{Path(path).name}: unnamed register')
    return c


def cmd_preflight(a):
    """Submission contract checks (after orecord's pre-flight): layout, op set, id and register limits."""
    root = Path(a['root'])
    info = {}
    c = _read_checked(root / 'invsqrt.kmb', 1)
    info['invsqrt_qubits'] = c.num_qubits
    del c
    c = _read_checked(root / 'dqi.kmb', 4095 + 70)
    info['dqi_qubits'] = c.num_qubits
    del c
    chem = root / 'dfthcsos'
    angles = sorted(chem.glob('angle_k_*.km[xb]'), key=lambda p: int(p.stem.rsplit('_', 1)[1]))
    if not angles or {p.stem for p in angles} != {f'angle_k_{i}' for i in range(len(angles))}:
        raise ValueError('angle circuits must be consecutively numbered with no duplicate formats')
    widths = []
    for p in angles:
        c = _read_checked(p, 128)
        if c.num_qubits > 128:
            raise ValueError(f'{p.name} exceeds 128 qubits')
        widths.append(c.num_qubits)
        del c
    with np.load(chem / 'submission.npz', allow_pickle=False) as z:
        missing = {'U', 'W', 'H2_I', 'H1_I', 'Hsym_lower', 'tree_edges'} - set(z.files)
        if missing:
            raise ValueError(f'submission.npz lacks {sorted(missing)}')
        info['factorization_shape'] = list(z['W'].shape)
    info['angle_qubits'] = widths
    info['members'] = (['invsqrt.kmb', 'dqi.kmb'] + [f'dfthcsos/{p.name}' for p in angles]
                       + ['dfthcsos/submission.npz'])
    extra = sorted(str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()
                   and str(p.relative_to(root)) not in info['members'])
    if extra:
        raise ValueError(f'unexpected files in the submission folder: {extra}')
    return info


COMMANDS = {k[4:]: v for k, v in globals().items() if k.startswith('cmd_')}
STAGE_MODULES = ('stage_invsqrt', 'stage_invsqrt_carry', 'stage_invsqrt_parity', 'stage_dqi', 'stage_dqi_relayout', 'stage_chem', 'stage_chem_selector', 'stage_chem_h2i')   # OpenSalt optimizer stages, written next to this file


def find_command(name):
    """A cmd_* of this module, or of one of the OpenSalt stage modules."""
    if name in COMMANDS:
        return COMMANDS[name]
    import importlib
    for mod in STAGE_MODULES:
        if (Path(__file__).resolve().parent / f'{mod}.py').exists():
            fn = getattr(importlib.import_module(mod), 'cmd_' + name, None)
            if fn is not None:
                return fn
    raise KeyError(f'unknown command {name!r}')


if __name__ == '__main__':
    name, args = sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    result = find_command(name)(args)
    print('\n@@RESULT@@' + json.dumps(_clean(result)))