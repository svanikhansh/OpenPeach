# Summary: per-task verified cost, ratio (reference / cost), projected score, and every stage's before/after
rows, ratios = [], []
for task in ('invsqrt', 'dqi', 'dfthcsos'):
    r = RESULTS[task]
    ratio = REFERENCE_COSTS[task] / float(r['score'])
    ratios.append(ratio)
    rows.append(dict(task=task, circuit=CHOSEN[task]['name'], source=CHOSEN[task]['source'], status=r['status'],
                     qubits=r.get('num_qubits'), toffoli=r.get('toffoli_count'), verified_cost=float(r['score']),
                     ratio=round(ratio, 4), vs_public_33_68=round(float(r['score']) / PUBLIC_33_68[task], 5),
                     vs_public_best=round(float(r['score']) / PUBLIC_BEST[task], 6)))
gm = math.prod(ratios) ** (1 / 3)
public_gm = math.prod(REFERENCE_COSTS[t] / PUBLIC_33_68[t] for t in REFERENCE_COSTS) ** (1 / 3)
best_gm = math.prod(REFERENCE_COSTS[t] / PUBLIC_BEST[t] for t in REFERENCE_COSTS) ** (1 / 3)
show(rows, ['task', 'circuit', 'status', 'qubits', 'toffoli', 'verified_cost', 'ratio', 'vs_public_33_68', 'vs_public_best', 'source'])
print('\nStage log (cost before -> after; kept only if the official verifier passed and the cost fell):')
show(STAGE_LOG, ['stage', 'task', 'before', 'after', 'kept', 'minutes', 'note'])
print(f'\nPROJECTED SCORE (local, default salt): {gm:.5f}   | by the same formula: public 33.68 build {public_gm:.5f}, '
      f'public V13 (Atakan Aldemir, 33.94354) {best_gm:.5f} | best public LB {BEST_PUBLIC["lb"]} ({BEST_PUBLIC["name"]})')
score_warning(gm)
for task in ('invsqrt', 'dqi', 'dfthcsos'):
    if RESULTS[task].get('trusted'):
        print(f"{task}: cost from the published full run of this exact file, not re-run here ({RESULTS[task]['trusted']})")
d = RESULTS['dqi']
if d.get('expected_lb_cost') and float(d['expected_lb_cost']) != float(d['score']):
    exp_gm = gm * (float(d['score']) / float(d['expected_lb_cost'])) ** (1 / 3)
    print(f"dqi lottery: expected leaderboard cost {float(d['expected_lb_cost']):.6g} ({d.get('lb_note')}) "
          f"-> expected score {exp_gm:.5f}")
elif d.get('lb_note'):
    print('dqi lottery:', d['lb_note'])
save_json('summary.json', dict(rows=rows, stages=STAGE_LOG, geometric_mean=gm,
                               submission_sha256=sha(WORK / 'submission.zip'),
                               members={n: sha(SUB / n) for n in pf['members']}, minutes=minutes_used()))

# Credits travel with the output (Apache-2.0 section 4); the zip itself holds only the 18 submission files.
CRED = WORK / 'credits'
CRED.mkdir(exist_ok=True)
for src, name in [(SYED / 'NOTICE' if SYED else None, 'SYED_ASAD_ALI_NOTICE.txt'),
                  (ATLAS / 'best' / 'SYED_NOTICE.txt' if ATLAS else None, 'SYED_ASAD_ALI_NOTICE_from_atlas.txt'),
                  (TONY / 'notices' / 'RELEASE_NOTICES.txt' if TONY else None, 'TONY_LI_RELEASE_NOTICES.txt')]:
    if src is not None and Path(src).exists():
        shutil.copyfile(src, CRED / name)
lic = ATLAS / 'frontier' / 'licenses' if ATLAS else None
if lic and lic.is_dir():
    shutil.copytree(lic, CRED / 'atlas_frontier_licenses', dirs_exist_ok=True)
for root, p in extra_notices():                       # attached notebook outputs (V30, Kaliden, J5, ...)
    dst = CRED / 'extra_inputs' / root.name / p.relative_to(root)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(p, dst)

shutil.rmtree(BUILD, ignore_errors=True)      # keep /kaggle/working small: submission.zip, reports/, credits/
shutil.rmtree(SUB, ignore_errors=True)
print('done in', elapsed(), '| outputs:', sorted(p.name for p in WORK.iterdir()))