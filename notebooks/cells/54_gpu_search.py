# 5b. Optional GPU search stages (off by default). Research only: they write reports/ and checkpoints/, never a
# circuit or a submission file. Scoring stays CPU-only: every candidate still has to pass the official verifier.
GPU_REPORT = {}

def _gpu_modules():
    sys.path.insert(0, str(PIPE))
    import gpu, gpu_kernels      # needs torch in the kernel Python (Kaggle images have it)
    return gpu, gpu_kernels

def gpu_chem_fit(budget_min):
    """Integer coordinate descent on the chemistry winner's two-body words, one random vector order per GPU.
    Float32 search when CUDA is present; every result is re-measured in float64 on the CPU with the verifier's code."""
    gpu, GK = _gpu_modules()
    from concurrent.futures import ThreadPoolExecutor as _TPE
    d = dict(np.load(Path(CHOSEN['dfthcsos']['dir']) / 'submission.npz'))
    words, edges, w = d['angle_words'], d['tree_edges'], d['W']
    W = d['H2_I'] - w.sum(1)
    brot = max(1, int(words.max()).bit_length())
    N = words.shape[1] + 1
    verifiers = COMP / 'verifiers'
    shifts = GK.chem_shifts(verifiers)
    base = GK.chem_official_metrics(words, w, W, edges, brot, verifiers, shifts)
    devs = gpu.devices() or ['cpu']
    gpu.strict_precision()
    seeds = [gpu.seed_all(1000 + i) for i in range(len(devs))]
    deadline = time.monotonic() + 60 * budget_min
    ck = gpu.Checkpointer('gpu_chem_fit', every_min=5, root=CHECKPOINTS)

    def run(i):
        dev = devs[i]
        dt = GK.torch.float32 if str(dev).startswith('cuda') else GK.torch.float64
        P = GK.chem_problem(verifiers, device=dev, dtype=dt, shifts=shifts)
        rng = np.random.default_rng(seeds[i])
        cur, best, sweeps = words[N:].copy(), None, 0
        while time.monotonic() < deadline:
            cur, e, acc = GK.two_body_cd_sweep(cur, w, edges, P, brot, order=rng.permutation(len(cur)),
                                                deadline=deadline)
            sweeps += 1
            best = e
            if acc == 0:
                break
        return dict(device=str(dev), seed=seeds[i], sweeps=sweeps, err2_search=best, words=cur)

    with _TPE(len(devs)) as ex:
        runs = list(ex.map(run, range(len(devs))))
    out = []
    for r in runs:
        full = np.concatenate([words[:N], r.pop('words')])
        m = GK.chem_official_metrics(full, w, W, edges, brot, verifiers, shifts)     # float64, verifier code
        r.update(error_1=float(m['error_1']), error_2=float(m['error_2']), lambda_eff=float(m['lambda_eff']))
        r['feasible'] = bool(r['error_1'] <= 0.02 and r['error_2'] <= 0.02)   # the search sees error_2 only;
        # the two-body words also feed h1', so error_1 must be re-checked here
        out.append(r)
        ck.save({'words': full, 'meta': {k: v for k, v in r.items() if not isinstance(v, np.ndarray)}})
    return dict(brot=brot, base=dict(error_1=float(base['error_1']), error_2=float(base['error_2']),
                                     lambda_eff=float(base['lambda_eff'])), runs=out,
                note='words only: a new word table needs new loaders before it can become a candidate')

def gpu_dqi_failsim(budget_min):
    """Batched Berlekamp-Massey on syndromes drawn from the verifier's error-weight law: per-round fraction of shots
    with a non-zero discrepancy (input to the dqi failure-budget stage)."""
    gpu, GK = _gpu_modules()
    seed = gpu.seed_all(2024)
    probs = GK.dqi_weight_probs()
    synd, _ = GK.sample_syndromes(102400, probs, seed=seed)
    (res, batch) = gpu.oom_retry(lambda b: GK.bm_batch(synd[:b], device=gpu.get_device(0)), len(synd))
    return dict(seed=seed, shots=int(batch), max_L=int(res['L'].max()),
                discrepancy_nonzero=[float(v) for v in res['stats']['discrepancy_nonzero']])

try:
    import torch as _torch
    _cuda = bool(_torch.cuda.is_available())
except Exception:  # noqa: BLE001
    _cuda = False
for _name, _fn in (('gpu_chem_fit', gpu_chem_fit), ('gpu_dqi_failsim', gpu_dqi_failsim)):
    if STAGES[_name]['on'] and not _cuda and not GPU_STAGES_ON_CPU:
        STAGE_LOG.append(dict(stage=_name, task='gpu', before=None, after=None, kept=False,
                              note='skipped: no CUDA device (GPU_STAGES_ON_CPU=False)', minutes=0.0))
        print(f'[{_name}] skipped: no CUDA device; it is report-only, and on CPU it spent 20 min for nothing')
        continue
    if not stage_allowed(_name, 'gpu'):
        continue
    _t = time.monotonic()
    try:
        GPU_REPORT[_name] = _fn(STAGES[_name]['minutes'])
        _note = 'report only'
    except Exception as exc:        # a GPU stage can never stop the submission
        GPU_REPORT[_name] = dict(error=repr(exc))
        _note = f'failed: {exc!r}'[:200]
    STAGE_LOG.append(dict(stage=_name, task='gpu', before=None, after=None, kept=False, note=_note,
                          minutes=round((time.monotonic() - _t) / 60, 2)))
    print(f'[{_name}] {_note} | elapsed', elapsed())
if GPU_REPORT:
    save_json('gpu_stages.json', GPU_REPORT)
