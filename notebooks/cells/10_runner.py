# 4. Runner: every kickmix step runs in a fresh CPython 3.13 process (frees memory between tasks)
ENV = dict(os.environ, VQCC_COMP=str(COMP), PYTHONDONTWRITEBYTECODE='1',
           OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', TMPDIR=str(BUILD))

def lib(command, quiet=False, **args):
    proc = subprocess.run([PY, str(PIPE / 'vqcc_lib.py'), command, json.dumps(args, default=str)],
                          env=ENV, capture_output=True, text=True)
    if proc.returncode != 0 or '@@RESULT@@' not in proc.stdout:
        raise RuntimeError(f'{command} failed (exit {proc.returncode}):\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}')
    if not quiet and proc.stdout.split('@@RESULT@@')[0].strip():
        print(proc.stdout.split('@@RESULT@@')[0].strip()[-2000:])
    return json.loads(proc.stdout.split('@@RESULT@@')[-1])

def sha(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def save_json(name, data):
    (REPORTS / name).write_text(json.dumps(data, indent=2, default=str))

def show(rows, cols):
    """Plain-text table: printed, so it lands in the Kaggle log (display() only reaches the HTML)."""
    try:
        import pandas as pd
        with pd.option_context('display.width', 250, 'display.max_colwidth', 60):
            print(pd.DataFrame([{c: r.get(c) for c in cols} for r in rows], columns=cols).to_string(index=False))
    except Exception:
        for r in rows:
            print({c: r.get(c) for c in cols})

def check_chem_choice(chosen_cost, jobs, rtol=1e-9):
    """The chemistry winner may never cost more than any candidate that passed the verifier."""
    passing = [float(j['cost']) for j in jobs if j.get('status') == 'PASS' and j.get('cost') is not None]
    if passing and float(chosen_cost) > min(passing) * (1 + rtol):
        raise AssertionError(f'chemistry winner {chosen_cost:,.0f} costs more than a passing candidate '
                             f'{min(passing):,.0f}: candidate selection is broken')
    return min(passing) if passing else None

def score_warning(gm, floor=None):
    """Loud banner when the projected score falls below SCORE_WARN_BELOW; returns the message or None."""
    floor = SCORE_WARN_BELOW if floor is None else floor
    if gm >= floor:
        return None
    msg = (f'WARNING: projected score {gm:.5f} is below {floor}. A task fell back to a weaker circuit: '
           f'check reports/*_candidates.json and reports/dfthcsos_failures.json before submitting.')
    bar = '!' * min(len(msg), 110)
    print(f'\n{bar}\n{msg}\n{bar}\n')
    return msg

def elapsed():
    return f'{(time.monotonic() - T0) / 60:.1f} min'

print(lib('stats', paths=[str(COMP / 'sample_submission' / 'invsqrt.kmb')]))

# ---- Guarded stages -------------------------------------------------------------------------------------------
STAGE_LOG = []      # one row per stage: task, cost before/after, kept or not, why, minutes

def minutes_used():
    return (time.monotonic() - T0) / 60

def stage_allowed(name, task):
    cfg = STAGES.get(name, {})
    spare = KAGGLE_LIMIT_MIN - SAFETY_MARGIN_MIN - FINAL_VERIFY_RESERVE_MIN - minutes_used()
    why = None if cfg.get('on') else 'off in CONFIG'
    if why is None and spare < cfg.get('minutes', 0):
        why = f'skipped: {spare:.0f} min spare < budget {cfg["minutes"]} min'
    if why:
        STAGE_LOG.append(dict(stage=name, task=task, before=None, after=None, kept=False, note=why, minutes=0.0))
        print(f'[{name}] {why}')
    return why is None

def guarded(name, task, current, propose, verify):
    """Run one optimizer stage under the guard.

    current: the winner so far, a dict with at least 'cost' (official verifier) and 'target' (file or folder).
    propose(budget_s) -> dict(target=..., info=...) for a candidate, or None when the stage has nothing to offer.
    verify(target) -> the official verifier's result dict (status, score, ...).
    The candidate replaces the winner only if the verifier passes and its cost is strictly lower.
    """
    if not stage_allowed(name, task):
        return current
    t = time.monotonic()
    row = dict(stage=name, task=task, before=current['cost'], after=None, kept=False, note='')
    try:
        prop = propose(STAGES[name]['minutes'] * 60)
        if not prop:
            row['note'] = 'no candidate'
        else:
            r = verify(prop['target'])
            row['after'] = r.get('score')
            if r.get('status') != 'PASS':
                row['note'] = f"verifier: {r.get('status')} {str(r.get('error', ''))[:160]}"
            elif not float(r['score']) < float(current['cost']):
                row['note'] = 'not cheaper'
            else:
                row.update(kept=True, note=str(prop.get('info', ''))[:200])
                current = dict(current, target=prop['target'], cost=float(r['score']), result=r,
                               name=f"{current.get('name', '')} + {name}")
    except Exception as e:  # noqa: BLE001  (a broken stage must never break the submission)
        row['note'] = f'error: {type(e).__name__}: {str(e)[:300]}'
    row['minutes'] = round((time.monotonic() - t) / 60, 1)
    STAGE_LOG.append(row)
    b, a = row['before'], row['after']
    delta = f'{(a / b - 1) * 100:+.3f}%' if (a and b) else ''
    print(f"[{name}] before {b:.6g} after {a if a is None else f'{a:.6g}'} {delta} -> "
          f"{'KEPT' if row['kept'] else 'kept previous'} ({row['note']}) {row['minutes']} min", flush=True)
    save_json('stage_log.json', STAGE_LOG)
    return current


# ---- Stage 1 helpers: extra candidate sources ------------------------------------------------------------------
def unpacked(p):
    """A frontier set may arrive as a .zip or (Kaggle unpacks uploads) as a folder of the same stem."""
    p = Path(p)
    if p.is_dir():
        return p
    if p.suffix == '.zip' and p.exists():
        out = BUILD / 'unzipped' / p.stem
        if not out.exists():
            with zipfile.ZipFile(p) as z:
                z.extractall(out)
        return out
    return None

def extra_roots():
    roots = [Path(r) for r in EXTRA_CANDIDATE_ROOTS if Path(r).exists()]
    # Notebook outputs usually arrive as submission.zip (Kaggle does not unpack notebook outputs): look inside.
    roots += [r for r in (unpacked(z) for root in list(roots) for z in sorted(root.rglob('*.zip'))) if r]
    if ALLOW_PREBUILT_BINARIES and ATLAS:
        roots += [r for r in (unpacked(z) for z in sorted((ATLAS / 'frontier').glob('qcc_33_*_submission*'))) if r]
    return roots

def extra_files(task):
    """(name, path, kind) for every invsqrt/dqi circuit under the extra roots; kind is 'kmx' (source) or 'kmb'."""
    out = []
    for root in extra_roots():
        for p in sorted(root.rglob('*')):
            n = p.name.lower()
            if p.is_file() and task in n and (n.endswith('.kmx') or n.endswith('.kmx.gz') or n.endswith('.kmb')):
                kind = 'kmb' if n.endswith('.kmb') else 'kmx'
                if kind == 'kmb' and not ALLOW_PREBUILT_BINARIES:
                    continue
                out.append((f'extra_{root.name}_{p.stem}'[:60], p, kind))
    return out

def extra_chem_dirs():
    out = []
    for root in extra_roots():
        for npz in sorted(root.rglob('submission.npz')):
            d = npz.parent
            kmx = sorted(d.glob('angle_k_*.kmx'))
            kmb = sorted(d.glob('angle_k_*.kmb'))
            if kmx:
                out.append((f'extra_{root.name}_{d.name}'[:60], d, 'kmx'))
            elif kmb and ALLOW_PREBUILT_BINARIES:
                out.append((f'extra_{root.name}_{d.name}'[:60], d, 'kmb'))
    return out
