"""OpenPeach GPU helpers: device discovery, CPU fallback, seeding, OOM back-off and checkpoints.

The GPUs (Kaggle: 2 x T4) are used ONLY for search and fitting. The official verifiers and kickmix are CPU-only, and
every candidate found on a GPU is re-checked in float64 on the CPU (and then by the official verifier) before it can
replace anything. Everything here works without torch or without CUDA: callers get the CPU and a printed notice.

    from gpu import get_device, devices, info, seed_all, oom_retry, Checkpointer
    dev = get_device(0)            # cuda:0, or cpu (with a notice) when CUDA is absent or VQCC_NO_GPU=1

Environment: VQCC_NO_GPU=1 forces the CPU. VQCC_CHECKPOINTS overrides the checkpoint folder
(default /kaggle/working/checkpoints when /kaggle/working exists, else ./checkpoints).
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path

_NOTICE_SHOWN = False


def _torch():
    try:
        import torch
        return torch
    except Exception:
        return None


def _notice(msg):
    global _NOTICE_SHOWN
    if not _NOTICE_SHOWN:
        print(f'[gpu] {msg}', file=sys.stderr, flush=True)
        _NOTICE_SHOWN = True


def forced_cpu() -> bool:
    return os.environ.get('VQCC_NO_GPU', '').strip() not in ('', '0', 'false', 'False')


def available() -> bool:
    """True if torch imports, CUDA is available and VQCC_NO_GPU is not set."""
    t = _torch()
    return bool(t is not None and not forced_cpu() and t.cuda.is_available())


def count() -> int:
    t = _torch()
    return t.cuda.device_count() if available() else 0


def info() -> dict:
    """Torch version, CUDA availability and per-device name / memory (GiB)."""
    t = _torch()
    out = {'torch': getattr(t, '__version__', None), 'cuda': available(), 'forced_cpu': forced_cpu(), 'devices': []}
    if available():
        for i in range(t.cuda.device_count()):
            p = t.cuda.get_device_properties(i)
            out['devices'].append({'index': i, 'name': p.name, 'memory_gib': round(p.total_memory / 2 ** 30, 2),
                                   'capability': f'{p.major}.{p.minor}'})
    return out


def get_device(i: int = 0):
    """cuda:i (wrapped modulo the device count), or the CPU with a one-time notice."""
    t = _torch()
    if t is None:
        _notice('torch is not installed: GPU paths fall back to the CPU')
        return 'cpu'
    if not available():
        _notice('VQCC_NO_GPU=1: using the CPU' if forced_cpu() else 'CUDA not available: using the CPU')
        return t.device('cpu')
    n = t.cuda.device_count()
    return t.device(f'cuda:{i % n}')


def devices() -> list:
    """All CUDA devices, or [cpu]."""
    return [get_device(i) for i in range(max(count(), 1))]


def strict_precision():
    """Turn TF32 off (accuracy checks); float32 search code may leave it on."""
    t = _torch()
    if t is not None:
        t.backends.cuda.matmul.allow_tf32 = False
        t.backends.cudnn.allow_tf32 = False


def seed_all(seed: int, log: list | None = None) -> int:
    """Seed python, numpy and torch (all devices); append the seed to `log` if given."""
    seed = int(seed)
    random.seed(seed)
    try:
        import numpy as np
        np.random.seed(seed % 2 ** 32)
    except Exception:
        pass
    t = _torch()
    if t is not None:
        t.manual_seed(seed)
        if available():
            t.cuda.manual_seed_all(seed)
    if log is not None:
        log.append(seed)
    print(f'[gpu] seed {seed}', file=sys.stderr, flush=True)
    return seed


def is_oom(exc: BaseException) -> bool:
    t = _torch()
    if t is not None and isinstance(exc, getattr(t.cuda, 'OutOfMemoryError', ())):
        return True
    return 'out of memory' in str(exc).lower()


def oom_retry(fn, batch: int, min_batch: int = 1):
    """Call fn(batch); on CUDA out-of-memory halve the batch and retry. Returns (result, batch used)."""
    t = _torch()
    while True:
        try:
            return fn(batch), batch
        except Exception as exc:  # noqa: BLE001 (only OOM is retried)
            if not is_oom(exc) or batch <= min_batch:
                raise
            batch = max(min_batch, batch // 2)
            if t is not None and available():
                t.cuda.empty_cache()
            print(f'[gpu] out of memory: retrying with batch {batch}', file=sys.stderr, flush=True)


def default_checkpoint_dir() -> Path:
    env = os.environ.get('VQCC_CHECKPOINTS')
    if env:
        return Path(env)
    kw = Path('/kaggle/working')
    return (kw if kw.is_dir() else Path.cwd()) / 'checkpoints'


class Checkpointer:
    """Save a dict of numpy arrays + JSON-able metadata every `every_min` minutes, atomically; resume with load().

        ck = Checkpointer('chem_fit_9_127_45', every_min=10)
        state = ck.load() or fresh_state()
        ... ck.maybe_save(state) inside the loop; ck.save(state) at the end
    """

    def __init__(self, name: str, every_min: float = 10.0, root: str | Path | None = None):
        self.dir = Path(root) if root else default_checkpoint_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / f'{name}.npz'
        self.every_s = float(every_min) * 60
        self._last = time.monotonic()

    def save(self, state: dict):
        import numpy as np
        arrays = {k: np.asarray(v) for k, v in state.items() if k != 'meta'}
        meta = json.dumps(state.get('meta', {}), default=str)
        tmp = self.path.with_suffix('.tmp.npz')
        np.savez(tmp, __meta__=np.array(meta), **arrays)
        os.replace(tmp, self.path)
        self._last = time.monotonic()

    def maybe_save(self, state: dict) -> bool:
        if time.monotonic() - self._last >= self.every_s:
            self.save(state)
            return True
        return False

    def load(self) -> dict | None:
        import numpy as np
        if not self.path.exists():
            return None
        with np.load(self.path, allow_pickle=False) as d:
            state = {k: d[k] for k in d.files if k != '__meta__'}
            state['meta'] = json.loads(str(d['__meta__'])) if '__meta__' in d.files else {}
        return state


if __name__ == '__main__':
    print(json.dumps(info(), indent=1))
