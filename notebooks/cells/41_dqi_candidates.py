dqi_cands = []
for _name, _p, _kind in extra_files('dqi'):   # a byte-identical copy of the top public dqi keeps its public board draw
    if _kind == 'kmb' and same_crc(_p, TOP_PUBLIC['members']['dqi.kmb']):
        LB_CONFIRMED.setdefault('dqi', {})[sha(_p)] = f"{TOP_PUBLIC['name']} (LB {TOP_PUBLIC['lb']})"
        print(f"{_name}: byte-identical to the dqi of {TOP_PUBLIC['name']}: leaderboard-confirmed draw")
if FAST:   # attached files with a published full run (102,400 shots): used in place, no copy, no re-run
    for name, p, kind in extra_files('dqi'):
        r = trusted_result('dqi', p) if kind == 'kmb' else None
        if r:
            dqi_cands.append(dict(name=name, path=str(p), source=f"extra input (kmb, trusted: {r['trusted']})",
                                  status='PASS', cost=r['score'], failures=dqi_failures(r), qubits=r['num_qubits'],
                                  toffoli=r.get('toffoli_count'), result=r))
            print(f"{name:28s} PASS  cost {r['score']:.6g}  (trusted: {r['trusted']})", flush=True)
    if dqi_cands and FAST_VERIFY_UNTRUSTED_DQI:   # e.g. a newer public archive: full official check, then the lottery guard
        seen = {sha(c['path']) for c in dqi_cands}
        for name, p, kind in extra_files('dqi'):
            if kind != 'kmb' or sha(p) in seen:
                continue
            seen.add(sha(p))
            print(f'FAST: full check of untrusted {name} ...', flush=True)
            r = lib('verify_dqi', path=str(p), workers=WORKERS, salt=SALT)
            dqi_cands.append(dict(name=name, path=str(p), source='extra input (kmb, full check)', status=r['status'],
                                  cost=r.get('score'), failures=dqi_failures(r) if r.get('status') == 'PASS' else None,
                                  qubits=r.get('num_qubits'), toffoli=r.get('toffoli_count'), result=r))
            print(f"{name:28s} {r['status']:5s} cost {r.get('score') or float('nan'):.6g}", flush=True)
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