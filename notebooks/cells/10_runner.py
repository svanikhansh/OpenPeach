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

_SHA = {}

def sha(path):
    """SHA-256 of a file, cached on (path, size, mtime): the ~1 GB dqi files are hashed by several cells."""
    st = os.stat(path)
    key = (str(Path(path).resolve()), st.st_size, st.st_mtime_ns)
    if key not in _SHA:
        with open(path, 'rb') as f:
            _SHA[key] = hashlib.file_digest(f, 'sha256').hexdigest()
    return _SHA[key]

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


# ---- The dqi lottery -------------------------------------------------------------------------------------------
DQI_R0 = 1.1912604648115832   # the verifier's repetition factor at 0 failed shots of 102,400 (Clopper-Pearson, 2^-128)
# ... and at k = 0..5 failed shots (from the official repetition_overhead(clopper_pearson_upper_bound(k, 102400)))
DQI_R = [DQI_R0, 1.1967314991687559, 1.2013880602795501, 1.2055843238398525, 1.209464049815962, 1.2131052140444296]

def dqi_failures(r):
    return (r.get('value_errors') or 0) + (r.get('phase_errors') or 0)

def dqi_board_cost(path):
    """The dqi cost a confirmed file drew on the public board, backed out of its LB score (LB_BOARD), or None."""
    b = LB_BOARD.get('dqi', {}).get(sha(path))
    if not b:
        return None
    lb, inv, chem = b
    ref = REFERENCE_COSTS
    return ref['dqi'] * (ref['invsqrt'] / inv) * (ref['dfthcsos'] / chem) / lb ** 3

def dqi_expected(path, r0, bar=None):
    """Expected leaderboard cost of a dqi file, from its default-salt result r0. Returns (cost, note).

    A file in LB_CONFIRMED keeps its public leaderboard draw: its board cost (LB_BOARD) or else its default cost
    stands. A file in LB_OBSERVED is costed
    at its known board draw (k failed shots: the 0-failure cost x DQI_R[k] / DQI_R0). Any other file gets the mean
    over SALT + DQI_EXTRA_SALTS (a failing salt makes it inf). The extra checks are skipped when even a 0-failure draw
    of the file could not beat `bar`, or when time is short; the note says which."""
    if r0.get('status') != 'PASS':
        return math.inf, 'failed the default check'
    cost0 = float(r0['score'])
    known = LB_CONFIRMED.get('dqi', {}).get(sha(path))
    if known:
        board = dqi_board_cost(path)
        if board:
            return board, f'leaderboard-confirmed, board cost from its LB score ({known})'
        return cost0, f'leaderboard-confirmed ({known})'
    floor = cost0 * DQI_R0 / float(r0.get('repetition_factor') or DQI_R0)   # its cost if no shot had failed
    seen = LB_OBSERVED.get('dqi', {}).get(sha(path))
    if seen:   # its public draw is known: that is its leaderboard cost, whatever the default salt gave
        k, note = seen
        if k >= len(DQI_R):
            return math.inf, f'leaderboard draw had {k} failed shots ({note})'
        return floor * DQI_R[k] / DQI_R0, f'leaderboard draw: {k} failed shot(s) ({note})'
    if bar is not None and floor * 0.999 >= bar:
        return max(cost0, floor), 'cannot beat the confirmed file even with 0 failures: extra salts skipped'
    costs, fails = [cost0], [dqi_failures(r0)]
    for s in DQI_EXTRA_SALTS:
        spare = KAGGLE_LIMIT_MIN - SAFETY_MARGIN_MIN - FINAL_VERIFY_RESERVE_MIN - minutes_used()
        if spare < 20:
            return math.inf, f'out of time after {len(costs)} salt(s): not trusted over a confirmed file'
        r = lib('verify_dqi', path=str(path), workers=WORKERS, salt=s)
        if r.get('status') != 'PASS':
            return math.inf, f'fails under salt {s!r}'
        costs.append(float(r['score'])); fails.append(dqi_failures(r))
    return sum(costs) / len(costs), f'mean over {len(costs)} salts, failed shots {fails}'


# ---- FAST mode: files with a published full official run ---------------------------------------------------------
_VERIFIER_OK = {}

def verifier_matches(task):
    """True when this session's official verifier for `task` is the one the trusted reports were made with."""
    if task not in _VERIFIER_OK:
        rel, want = TRUSTED_VERIFIER_SHA.get(task, (None, None))
        p = COMP / 'verifiers' / rel if rel else None
        _VERIFIER_OK[task] = bool(p and p.exists() and sha(p) == want)
        if not _VERIFIER_OK[task]:
            print(f'WARNING: the {task} verifier differs from the one behind the trusted reports: {task} runs in full')
    return _VERIFIER_OK[task]

def trusted_result(task, path):
    """The published full result for this exact file (TRUSTED, keyed on SHA-256), or None."""
    t = TRUSTED.get(sha(path))
    if not t or t['task'] != task or not verifier_matches(task):
        return None
    r = {k: v for k, v in t.items() if k not in ('task', 'note')}
    return dict(r, status='PASS', trusted=t['note'], file_sha256={f'{task}.kmb': sha(path)})


# ---- Stage 1 helpers: extra candidate sources ------------------------------------------------------------------
def unpacked(p):
    """A frontier set may arrive as a .zip or (Kaggle unpacks uploads) as a folder of the same stem."""
    p = Path(p)
    if p.is_dir():
        return p
    if p.suffix == '.zip' and p.exists():
        # Every attached notebook output is called submission.zip: key the folder on the zip's own path.
        tag = hashlib.sha256(str(p.resolve()).encode()).hexdigest()[:8]
        out = BUILD / 'unzipped' / f'{p.parent.name}_{p.stem}_{tag}'
        if not out.exists():
            with zipfile.ZipFile(p) as z:
                z.extractall(out)
        return out
    return None

def same_crc(path, crc_size):
    """True when the file has this (CRC-32, size): sizes first, so only a same-size file is read."""
    crc, size = crc_size
    if os.path.getsize(path) != size:
        return False
    c = 0
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 24), b''):
            c = zlib.crc32(block, c)
    return c == crc

def auto_roots():
    """Attached inputs that hold a submission set (notebook outputs), apart from the inputs this notebook knows.
    A set is a submission.zip, or its unpacked form (Kaggle may unpack an uploaded zip): a folder holding
    invsqrt.kmb or dqi.kmb, or a dfthcsos/submission.npz."""
    known = [Path(p).resolve() for p in (COMP, ATLAS, TONY, SYED) if p]
    found = set()
    if not INPUT.exists():
        return []
    hits = [z.parent for z in INPUT.rglob('submission.zip')]
    hits += [p.parent for n in ('invsqrt.kmb', 'dqi.kmb') for p in INPUT.rglob(n)]
    hits += [p.parent.parent for p in INPUT.rglob('submission.npz') if p.parent.name == 'dfthcsos']
    for r in hits:
        r = r.resolve()
        if not any(r == k or k in r.parents for k in known):
            found.add(r)
    return sorted(found)

def extra_roots():
    want = list(EXTRA_CANDIDATE_ROOTS)
    listed = [Path(r) for r in want if str(r) != 'auto']
    roots = [r for r in listed if r.exists()]
    if 'auto' in [str(r) for r in want]:      # every other attached notebook output too (e.g. the V13 decoder)
        roots += [r for r in auto_roots() if not any(r == l or l in r.parents for l in roots)]
    # Notebook outputs usually arrive as submission.zip (Kaggle does not unpack notebook outputs): look inside.
    roots += [r for r in (unpacked(z) for root in list(roots) for z in sorted(root.rglob('*.zip'))) if r]
    if ALLOW_PREBUILT_BINARIES and ATLAS:
        roots += [r for r in (unpacked(z) for z in sorted((ATLAS / 'frontier').glob('qcc_33_*_submission*'))) if r]
    return roots

def extra_files(task):
    """(name, path, kind) for every invsqrt/dqi circuit under the extra roots; kind is 'kmx' (source) or 'kmb'.
    A file met again in another input (same bytes) is listed once: a full dqi check takes minutes."""
    out, seen = [], set()
    for root in extra_roots():
        for p in sorted(root.rglob('*')):
            n = p.name.lower()
            if p.is_file() and task in n and (n.endswith('.kmx') or n.endswith('.kmx.gz') or n.endswith('.kmb')):
                kind = 'kmb' if n.endswith('.kmb') else 'kmx'
                if kind == 'kmb' and not ALLOW_PREBUILT_BINARIES:
                    continue
                digest = sha(p)
                if digest in seen:
                    continue
                seen.add(digest)
                # folder + short hash in the name: two inputs can both hold an invsqrt.kmb, and candidates are
                # copied to BUILD/<task>/<name>.kmb, so equal names would overwrite each other
                sub = p.parent.name if p.parent != root else ''
                out.append((f'extra_{root.name}_{sub}_{p.stem}'[:52] + f'_{digest[:6]}', p, kind))
    return out

CHEM_SELECTOR_INPUT_K0 = '5a6210db9527c43f84db9a6b97270b133f30080a14f3ea60f35cf9eafb4f8782'   # V5 angle_k_0.kmb

def chem_selector_applies(d):
    """Cheap pre-check for stage chem_selector (the module checks all 15 pins): the V5 loader 0 is present."""
    p = Path(d) / 'angle_k_0.kmb'
    return p.is_file() and sha(p) == CHEM_SELECTOR_INPUT_K0

def extra_chem_dirs():
    out, seen = [], set()
    for root in extra_roots():
        for npz in sorted(root.rglob('submission.npz')):
            d = npz.parent
            kmx = sorted(d.glob('angle_k_*.kmx'))
            kmb = sorted(d.glob('angle_k_*.kmb'))
            files = kmx or kmb
            key = tuple(sha(p) for p in [npz, *files])
            if key in seen:
                continue
            tag = f'extra_{root.name}_{d.parent.name}_{d.name}'[:52] + f'_{sha(npz)[:6]}'
            if kmx:
                out.append((tag, d, 'kmx'))
            elif kmb and ALLOW_PREBUILT_BINARIES:
                out.append((tag, d, 'kmb'))
            else:
                continue
            seen.add(key)
    return out

def extra_notices():
    """NOTICE / LICENSE / CREDITS files of the extra inputs (Apache-2.0 section 4: they travel with the output)."""
    out = []
    for root in extra_roots():
        for p in sorted(root.rglob('*')):
            up = p.name.upper()
            if p.is_file() and p.stat().st_size < 16 << 20 and any(k in up for k in ('NOTICE', 'LICENSE', 'CREDITS')):
                out.append((root, p))
    return out


# ---- What this run will use (printed before any long step) -----------------------------------------------------
print('candidate roots:', [str(r) for r in extra_roots()] or 'NONE')
if FAST:
    for _t in ('invsqrt', 'dqi'):
        _found = [(n, trusted_result(_t, p)) for n, p, k in extra_files(_t) if k == 'kmb']
        _ok = [(n, r['score']) for n, r in _found if r]
        _skip = [n for n, r in _found if not r]
        print(f'FAST {_t}: trusted {_ok or "NONE (full search for this task)"}' +
              (f' | not trusted, skipped: {_skip}' if _skip else ''))
    print('FAST chemistry sets:', [n for n, _, _ in extra_chem_dirs()] or 'NONE (full search)')

