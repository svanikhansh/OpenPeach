dqi_cands = [dict(name='tony_32.85_generator', path=str(TONY_OUT / 'dqi.kmb'), source='Tony Li generator')]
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
passing = sorted([c for c in dqi_cands if c['status'] == 'PASS'], key=lambda c: c['cost'])
if not passing:
    raise RuntimeError('No dqi candidate passed the full check. Not packaging a submission.')
CHOSEN['dqi'] = passing[0]
RESULTS['dqi'] = passing[0].pop('result')
RESULTS['dqi']['file_sha256'] = {'dqi.kmb': sha(CHOSEN['dqi']['path'])}
for c in dqi_cands:
    c.pop('result', None)
save_json('dqi_candidates.json', dqi_cands); save_json('verified_dqi.json', RESULTS['dqi'])
print('dqi:', CHOSEN['dqi']['name'], RESULTS['dqi']['score'], '| elapsed', elapsed())