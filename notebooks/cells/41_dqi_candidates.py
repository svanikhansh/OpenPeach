dqi_cands = []
if FAST:   # attached files with a published full run (102,400 shots): used in place, no copy, no re-run
    for name, p, kind in extra_files('dqi'):
        r = trusted_result('dqi', p) if kind == 'kmb' else None
        if r:
            dqi_cands.append(dict(name=name, path=str(p), source=f"extra input (kmb, trusted: {r['trusted']})",
                                  status='PASS', cost=r['score'], failures=dqi_failures(r), qubits=r['num_qubits'],
                                  toffoli=r.get('toffoli_count'), result=r))
            print(f"{name:28s} PASS  cost {r['score']:.6g}  (trusted: {r['trusted']})", flush=True)
    if not dqi_cands:
        print('FAST: no trusted dqi file attached: running the full search')
if not dqi_cands:
    dqi_cands = [dict(name='tony_32.85_generator', path=str(ensure_tony() / 'dqi.kmb'), source='Tony Li generator')]
    if ALLOW_PREBUILT_BINARIES and SYED and (SYED / 'dqi.kmb').exists():
        dqi_cands.append(dict(name='syed_prebuilt', path=str(SYED / 'dqi.kmb'), source='Syed Asad Ali (prebuilt)'))
    # Stage 1 (baseline parity): extra sources (Atlas frontier sets and EXTRA_CANDIDATE_ROOTS; .kmb only when allowed).
    for name, p, kind in extra_files('dqi'):
        out = BUILD / 'dqi' / f'{name}.kmb'
        out.parent.mkdir(parents=True, exist_ok=True)
        if kind == 'kmx':
            lib('assemble', src=str(p), out=str(out))
        else:
            shutil.copyfile(p, out)
        dqi_cands.append(dict(name=name, path=str(out), source=f'extra input ({kind})'))

    for c in dqi_cands:
        print('full check of', c['name'], '...', flush=True)
        r = lib('verify_dqi', path=c['path'], workers=WORKERS, salt=SALT)
        c.update(status=r['status'], cost=r.get('score'), failures=(r.get('value_errors', 0) or 0) + (r.get('phase_errors', 0) or 0),
                 qubits=r.get('num_qubits'), toffoli=r.get('toffoli_count'), result=r)
        print(f"{c['name']:28s} {c['status']:5s} cost {c['cost'] or float('nan'):.6g}  failures {c['failures']}  "
              f"{r.get('wall_seconds', 0) / 60:.1f} min", flush=True)
passing = [c for c in dqi_cands if c['status'] == 'PASS']
if not passing:
    raise RuntimeError('No dqi candidate passed the full check. Not packaging a submission.')
# The dqi lottery: rank by expected leaderboard cost, confirmed files first so they set the bar for the others.
passing.sort(key=lambda c: (LB_CONFIRMED.get('dqi', {}).get(sha(c['path'])) is None, c['cost']))
bar = None
for c in passing:
    c['expected'], c['lb_note'] = dqi_expected(c['path'], c['result'], bar)
    bar = c['expected'] if bar is None else min(bar, c['expected'])
    print(f"{c['name']:28s} expected leaderboard cost {c['expected']:.6g}  ({c['lb_note']})", flush=True)
passing.sort(key=lambda c: (c['expected'], c['cost']))
CHOSEN['dqi'] = passing[0]
RESULTS['dqi'] = passing[0].pop('result')
RESULTS['dqi'].update(file_sha256={'dqi.kmb': sha(CHOSEN['dqi']['path'])}, expected_lb_cost=CHOSEN['dqi']['expected'],
                      lb_note=CHOSEN['dqi']['lb_note'])
for c in dqi_cands:
    c.pop('result', None)
save_json('dqi_candidates.json', dqi_cands); save_json('verified_dqi.json', RESULTS['dqi'])
print('dqi:', CHOSEN['dqi']['name'], RESULTS['dqi']['score'], '| elapsed', elapsed())