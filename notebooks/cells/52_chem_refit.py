# Stage 2. Chemistry (guarded), in two steps on the winner of the candidate pool:
#  (a) chem_optimize: loader swaps that load identical words more cheaply (Atlas / Tony / extra pools), a peephole pass
#      on the loaders, and the rotation-bit / loader-count probes, all priced with the verifier's lambda x T x Q;
#  (b) orecord's fixed-word W/H2_I refit (column rotations + offset L-BFGS); the loaders do not change.
best = chem_jobs[0]
CHEM_DIR0 = BUILD / 'chem_start'
shutil.rmtree(CHEM_DIR0, ignore_errors=True)
shutil.copytree(best['dir'], CHEM_DIR0)
r0 = best.get('result') if FAST else None   # FAST: the candidate pass already verified these exact files
if not r0 or r0.get('status') != 'PASS':
    r0 = lib('verify_chem', quiet=True, dir=str(CHEM_DIR0), salt=SALT)
assert r0['status'] == 'PASS', r0
CHEM_WIN = dict(name=best['name'], target=str(CHEM_DIR0), cost=float(r0['score']), result=r0, source=best['source'])
verify_chem_dir = lambda d: lib('verify_chem', quiet=True, dir=str(d), salt=SALT)

def propose_chem_selector(budget_s):
    """Kirill Tymchishin's four-selector loader rebuild (V27): only when the winner carries the pinned V5 loaders.
    Same words, same factor file; 3,217 -> 3,210 CCX per pass (12,856 -> 12,842 Toffolis)."""
    if not chem_selector_applies(CHEM_WIN['target']):
        return None
    out = BUILD / 'chem_selector'
    r = lib('chem_selector', dir=CHEM_WIN['target'], out=str(out))
    save_json('chem_selector.json', r)
    print('    chem_selector:', {k: r.get(k) for k in ('match', 'ccx_before', 'ccx', 'ops_before', 'ops', 'seconds')})
    return dict(target=str(out), info=f"loaders CCX {r['ccx_before']} -> {r['ccx']} per pass, pins {r['match']}")

CHEM_WIN = guarded('chem_selector', 'dfthcsos', CHEM_WIN, propose_chem_selector, verify_chem_dir)

def propose_chem(budget_s):
    out = BUILD / 'chem_optimized'
    shutil.rmtree(out, ignore_errors=True)
    pools = [ATLAS / 'kmx' / 'chemistry' / 'loaders', TONY / 'chemistry' / 'loaders_kmx']
    pools += [d for _, d, kind in extra_chem_dirs() if kind == 'kmx' or ALLOW_PREBUILT_BINARIES]
    r = lib('chem_optimize', dir=CHEM_WIN['target'], out=str(out), budget_s=budget_s, salt=SALT,
            pools=[str(p) for p in pools if Path(p).exists()], pool_same_k=True, peephole=True,
            probe_brot=True, shape_table=True)
    save_json('chem_optimize.json', r)
    for step in r.get('log', [])[:40]:
        print('   ', step)
    return dict(target=str(out), info=f"T {r['before'].get('T')} -> {r['after'].get('T')}") if r.get('changed') else None

CHEM_WIN = guarded('chem_optimize', 'dfthcsos', CHEM_WIN, propose_chem, verify_chem_dir)

def propose_refit(budget_s):
    trial = BUILD / 'chem_refit'
    shutil.rmtree(trial, ignore_errors=True)
    shutil.copytree(CHEM_WIN['target'], trial)
    rr = lib('chem_refine', dir=str(trial), rounds=CHEM_REFIT_ROUNDS)
    for step in rr['log']:
        print('   ', step)
    return dict(target=str(trial), info=f"lambda {rr.get('lambda_before')} -> {rr.get('lambda_after')}") if rr['changed'] else None

CHEM_WIN = guarded('chem_weight_refit', 'dfthcsos', CHEM_WIN, propose_refit, verify_chem_dir)

def propose_compile(budget_s):
    """OpenSalt chem_compiler: re-check every loader exactly (words, clean workspace, phase fixups) and keep, per
    loader, the cheapest of the input, its exact peephole and our own synthesis. No change -> no candidate."""
    out = BUILD / 'chem_compiled'
    shutil.rmtree(out, ignore_errors=True)
    per_loader = max(5.0, budget_s / 3 / 15 * min(WORKERS, 6))
    proc = subprocess.run([PY, '-m', 'chem_compiler', 'compile', CHEM_WIN['target'], str(out), '--no-verify',
                           '--budget', str(round(per_loader, 1)), '--workers', str(min(WORKERS, 6))],
                          cwd=str(PIPE), env=ENV, capture_output=True, text=True, timeout=budget_s + 120)
    if proc.returncode != 0:
        raise RuntimeError(f'chem_compiler exit {proc.returncode}: {proc.stderr[-600:]}')
    rep = json.loads(proc.stdout[proc.stdout.index('{'):])
    save_json('chem_compile.json', rep)
    chosen = [r.get('chosen') for r in rep['loaders']]
    print('    chem_compiler choices:', {c: chosen.count(c) for c in set(chosen)},
          '| static Toffoli per pass', rep.get('angles_toffoli_expected', 0) // 2)
    if all(c == 'input' for c in chosen):
        return None
    return dict(target=str(out), info=f"loaders {chosen}")

CHEM_WIN = guarded('chem_compile', 'dfthcsos', CHEM_WIN, propose_compile, verify_chem_dir)

def propose_h2i(budget_s):
    """OpenSalt H2_I-only refit at fixed words and fixed lowercase w (stage_chem_h2i): lambda_eff depends only on
    H2_I in the public tables, and the step is kept only on a strict official lambda_eff drop with every gate passing.
    On the 33.96825 set: 46.86209259951303 -> ...297, which only breaks the tie with teams shipping the same files."""
    out = BUILD / 'chem_h2i'
    r = lib('chem_h2i_refit', dir=CHEM_WIN['target'], out=str(out))
    save_json('chem_h2i_refit.json', r)
    print('    chem_h2i_refit:', {k: r.get(k) for k in ('changed', 'lambda_before', 'lambda_after', 'gain', 'reason')})
    return dict(target=str(out), info=f"lambda_eff {r['lambda_before']!r} -> {r['lambda_after']!r}") if r.get('changed') else None

CHEM_WIN = guarded('chem_h2i_refit', 'dfthcsos', CHEM_WIN, propose_h2i, verify_chem_dir)
