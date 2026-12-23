# Full official check (200,540,928 shots) of the winner; on failure, the next cheapest screened circuit.
RESULTS, CHOSEN = {}, {}
for c in [c for c in inv_cands if c['status'] == 'PASS']:
    if c.get('trusted'):   # FAST: the published full run of this exact file (200,540,928 shots)
        print(c['name'], 'PASS', c['trusted']['score'], '(trusted:', c['trusted']['trusted'] + ')', flush=True)
        RESULTS['invsqrt'], CHOSEN['invsqrt'] = dict(c['trusted']), c
        break
    if not FULL_VERIFY:
        RESULTS['invsqrt'] = dict(status='NOT_VERIFIED', score=c['screen_cost']); CHOSEN['invsqrt'] = c; break
    print('full check of', c['name'], '...', flush=True)
    r = lib('verify_invsqrt', path=c['path'], workers=WORKERS, salt=SALT)
    print(c['name'], r['status'], r.get('score'), f"{r.get('wall_seconds', 0) / 60:.1f} min", flush=True)
    if r['status'] == 'PASS':
        RESULTS['invsqrt'], CHOSEN['invsqrt'] = r, c
        break
if 'invsqrt' not in CHOSEN:
    raise RuntimeError('No invsqrt candidate passed the full check. Not packaging a submission.')
RESULTS['invsqrt']['file_sha256'] = {'invsqrt.kmb': sha(CHOSEN['invsqrt']['path'])}
save_json('verified_invsqrt.json', RESULTS['invsqrt'])
print('invsqrt:', CHOSEN['invsqrt']['name'], RESULTS['invsqrt']['score'], '| elapsed', elapsed())