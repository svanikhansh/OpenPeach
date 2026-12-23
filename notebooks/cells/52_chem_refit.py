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
