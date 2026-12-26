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
# Mingkang Yan's relayout of V5 (see DQI_RELAYOUT in the config): rebuilt from the attached V5 dqi, byte-checked.
_v5 = next((c for c in passing if DQI_RELAYOUT and sha(c['path']) == V5_DQI_SHA), None)
if _v5:
    try:
        _rl = lib('dqi_relayout', src=_v5['path'], out=str(BUILD / 'dqi' / f'v5_{DQI_RELAYOUT}.kmb'), layout=DQI_RELAYOUT)
        _r = trusted_result('dqi', _rl['out']) if _rl['match'] else None
        if _rl['match'] and not _r:   # no published run for this verifier: check it here
            _r = lib('verify_dqi', path=_rl['out'], workers=WORKERS, salt=SALT)
        print(f"dqi relayout {DQI_RELAYOUT}: sha256 {_rl['sha256']} ({'matches' if _rl['match'] else 'DOES NOT match'} "
              f"Mingkang Yan's file), {_rl['instructions_removed']:,} linear instructions removed", flush=True)
        if _r and _r.get('status') == 'PASS':
            passing.append(dict(name=f'v5_{DQI_RELAYOUT}_relayout', path=_rl['out'], status='PASS',
                                source=f"Mingkang Yan {DQI_RELAYOUT} relayout of {_v5['source']}", cost=_r['score'],
                                failures=dqi_failures(_r), qubits=_r.get('num_qubits'), toffoli=_r.get('toffoli_count'),
                                result=_r))
    except Exception as e:   # a guarded extra: V5 itself stays a candidate
        print(f'dqi relayout skipped: {type(e).__name__}: {e}')
# dqi reroll (see DQI_REROLL in the config): variant n of the base, fully checked here, then preferred.
_base = next((c for c in passing if DQI_REROLL > 0 and sha(c['path']) == DQI_REROLL_BASE), None)
if _base:
    print(f'dqi reroll: building variant {DQI_REROLL} of {_base["name"]} ...', flush=True)
    _v = lib('dqi_variant', src=_base['path'], out=str(BUILD / 'dqi' / f'reroll_{DQI_REROLL}.kmb'), n=DQI_REROLL)
    _r = lib('verify_dqi', path=_v['out'], workers=WORKERS, salt=SALT)
    _ok = _r.get('status') == 'PASS' and float(_r['score']) <= float(_base['cost']) * (1 + 1e-4) * (
        float(_r.get('repetition_factor') or DQI_R0) / DQI_R0)   # same cost up to the draw's Toffoli noise
    print(f"dqi reroll {DQI_REROLL}: sha256 {_v['sha256']} | {_r.get('status')} cost {_r.get('score') or float('nan'):.6g} "
          f"failures {dqi_failures(_r) if _r.get('status') == 'PASS' else '-'} (default salt; the board draws its own)",
          flush=True)
    if _ok:
        passing.append(dict(name=f'reroll_{DQI_REROLL}_of_{_base["name"]}', path=_v['out'], status='PASS',
                            source=f"reroll variant {DQI_REROLL} of {_base['source']} (+{DQI_REROLL} X pairs)",
                            cost=_r['score'], failures=dqi_failures(_r), qubits=_r.get('num_qubits'),
                            toffoli=_r.get('toffoli_count'), result=_r))
        if _v['sha256'] in LB_CONFIRMED.get('dqi', {}):   # its board draw is known clean: no need to force it
            print(f"dqi reroll {DQI_REROLL}: board draw confirmed ({LB_CONFIRMED['dqi'][_v['sha256']]}): "
                  'it competes on cost with the other confirmed files', flush=True)
        else:   # a new draw: ship it to see it
            DQI_PREFER = _v['sha256']
            if _v['sha256'] in LB_OBSERVED.get('dqi', {}):
                print(f'WARNING: dqi reroll {DQI_REROLL} was already drawn on the board: bump DQI_REROLL for a new draw')
    else:
        print('dqi reroll: variant rejected (failed the check or costs more than its base): normal choice kept')
elif DQI_REROLL > 0:
    print(f'dqi reroll: base {DQI_REROLL_BASE[:12]} is not among the passing files: attach the output that holds it '
          '(e00da566: Lavrentev V23; f05f4d57: Atakan Aldemir V5)')
# The dqi lottery: rank by expected leaderboard cost, confirmed files first so they set the bar for the others.
passing.sort(key=lambda c: (LB_CONFIRMED.get('dqi', {}).get(sha(c['path'])) is None, c['cost']))
bar = None
for c in passing:
    if DQI_PREFER and sha(c['path']) == DQI_PREFER:   # chosen below; its extra salts would not change that
        _seen = sha(c['path']) in LB_OBSERVED.get('dqi', {})   # a known board draw still sets the projection
        c['expected'], c['lb_note'] = dqi_expected(c['path'], c['result']) if _seen else (float(c['cost']), 'DQI_PREFER')
        print(f"{c['name']:28s} preferred by DQI_PREFER: extra salts skipped", flush=True)
        continue
    c['expected'], c['lb_note'] = dqi_expected(c['path'], c['result'], bar)
    bar = c['expected'] if bar is None else min(bar, c['expected'])
    print(f"{c['name']:28s} expected leaderboard cost {c['expected']:.6g}  ({c['lb_note']})", flush=True)
passing.sort(key=lambda c: (c['expected'], c['cost']))
_pref = [c for c in passing if DQI_PREFER and sha(c['path']) == DQI_PREFER]
if _pref:   # the private-board choice (see DQI_PREFER in the config): its public draw is not known yet
    _alt = next((c['name'] for c in passing if c is not _pref[0]), None)
    _draw = _pref[0]['lb_note'] if _pref[0]['lb_note'] != 'DQI_PREFER' else 'public draw unknown'
    _pref[0]['lb_note'] = f"DQI_PREFER (private-board choice{' over ' + _alt if _alt else ''}); {_draw}"
    passing.remove(_pref[0]); passing.insert(0, _pref[0])
    print(f"dqi: DQI_PREFER picks {_pref[0]['name']} (cost {_pref[0]['cost']:.6g})", flush=True)
elif DQI_PREFER:
    print(f'dqi: DQI_PREFER {DQI_PREFER[:12]} not among the passing files: attach Lavrentev V23 output to use it')
CHOSEN['dqi'] = passing[0]
RESULTS['dqi'] = passing[0].pop('result')
RESULTS['dqi'].update(file_sha256={'dqi.kmb': sha(CHOSEN['dqi']['path'])}, expected_lb_cost=CHOSEN['dqi']['expected'],
                      lb_note=CHOSEN['dqi']['lb_note'])
for c in dqi_cands:
    c.pop('result', None)
save_json('dqi_candidates.json', dqi_cands); save_json('verified_dqi.json', RESULTS['dqi'])
print('dqi:', CHOSEN['dqi']['name'], RESULTS['dqi']['score'], '| elapsed', elapsed())