import numpy as np

def words_key(npz):
    try:
        with np.load(npz, allow_pickle=False) as z:
            w = np.ascontiguousarray(z['angle_words']).astype(np.int64)
            e = np.ascontiguousarray(z['tree_edges']).astype(np.int64)
            return hashlib.sha256(w.tobytes() + b'|' + e.tobytes()).hexdigest()[:20]
    except Exception:
        return None

def full_family(r):
    """A usable set has loaders angle_k_0 .. angle_k_{n-1}. 'complete_in_atlas' only means every listed file is
    present: some rows are single research loaders (e.g. one angle_k_14 at 258 Toffolis), which fail with
    'no angle_k_0.kmb' and, being the 'cheapest', used to crowd out every real family."""
    try:
        ks = sorted(int(i.split(':')[0]) for i in r['loader_sha12s'].split(';'))
    except ValueError:
        return False
    return ks == list(range(len(ks))) and len(ks) == int(r['n_loaders'] or 0)

chem_jobs, seen = [], set()
# Stage 1 (baseline parity): extra chemistry sets (kmx loaders are assembled here; kmb only when allowed).
for name, d, kind in extra_chem_dirs():
    if kind == 'kmx':
        loaders = [(int(p.stem.rsplit('_', 1)[1]), str(p)) for p in d.glob('angle_k_*.kmx')]
        chem_jobs.append(dict(name=name, loaders=sorted(loaders), npz=str(d / 'submission.npz'), source='extra input (kmx)'))
    else:
        chem_jobs.append(dict(name=name, dir=str(d), source='extra input (kmb, prebuilt)'))
if not FAST or not chem_jobs:   # FAST: the attached prebuilt sets are enough; otherwise Tony + Atlas families
    need(ATLAS, 'QCC Circuit Atlas')
    chem_jobs.insert(0, dict(name='tony_32.85_generator', dir=str(ensure_tony() / 'dfthcsos'), source='Tony Li generator'))
    fams = [r for r in csv.DictReader(open(ATLAS / 'families.csv'))
            if r['complete_in_atlas'] == 'True' and r['toffoli_static_sum'] and r['loader_sha12s'] and full_family(r)]
    fams.sort(key=lambda r: float(r['toffoli_static_sum']))
    best_tof = float(fams[0]['toffoli_static_sum'])
    fams = [r for r in fams if float(r['toffoli_static_sum']) <= best_tof + CHEM_TOF_SLACK][:CHEM_MAX_FAMILIES]
    print(f'{len(fams)} Atlas families at <= {best_tof + CHEM_TOF_SLACK:.0f} static loader Toffolis')

    by_words = {}
    for p in sorted((ATLAS / 'factorizations').glob('*.npz*')):
        k = words_key(p)
        if k:
            by_words.setdefault(k, []).append(p)

    for r in fams:
        loaders = []
        for item in r['loader_sha12s'].split(';'):
            k, s12 = item.split(':')
            p = atlas_file(f'kmx/chemistry/loaders/{s12}.kmx')
            loaders.append((int(k), str(p)))
        own = atlas_file(f"factorizations/{r['npz_sha12'].split(';')[0]}.npz")
        if own is None or any(p is None for p in [atlas_file(f'kmx/chemistry/loaders/{i.split(":")[1]}.kmx') for i in r['loader_sha12s'].split(';')]):
            continue
        for npz in by_words.get(words_key(own), [own]):
            key = (tuple(loaders), npz.name)
            if key in seen:
                continue
            seen.add(key)
            chem_jobs.append(dict(name=f"{r['family_id'][-12:]}+{npz.name.split('.')[0]}", loaders=loaders, npz=str(npz),
                                  family=r['family_id'], source='QCC Circuit Atlas kmx loaders + factorization'))
print(len(chem_jobs), 'chemistry candidates')

def run_chem(job):
    try:                                    # a failing candidate is recorded, never fatal
        if 'loaders' in job:
            job['dir'] = str(BUILD / 'chem' / job['name'].replace('+', '_'))
            lib('chem_family', quiet=True, loaders=job['loaders'], npz=job['npz'], out=job['dir'])
        r = lib('verify_chem', quiet=True, dir=job['dir'], salt=SALT)
    except Exception as e:  # noqa: BLE001
        r = dict(status='FAIL', error=f'{type(e).__name__}: {str(e)[-800:]}')
    job.update(result=r, status=r.get('status', 'FAIL'), cost=r.get('score'), lambda_eff=r.get('lambda_eff'),
               T=r.get('toffoli_count'), Q=r.get('num_qubits'), error=r.get('error'))
    return job

with ThreadPoolExecutor(CHEM_PARALLEL) as ex:
    chem_jobs = list(ex.map(run_chem, chem_jobs))
chem_jobs.sort(key=lambda j: (j['status'] != 'PASS', j['cost'] or math.inf))
save_json('dfthcsos_candidates.json', [{k: v for k, v in j.items() if k not in ('loaders', 'result')} for j in chem_jobs])
show(chem_jobs[:12], ['name', 'status', 'cost', 'lambda_eff', 'T', 'Q', 'source'])
chem_failures = [dict(name=j['name'], npz=j.get('npz'), dir=j.get('dir'), error=j.get('error')) for j in chem_jobs
                 if j['status'] != 'PASS']
save_json('dfthcsos_failures.json', chem_failures)
for f in chem_failures:
    print(f"FAIL {f['name']}: {f['error'] or '(verifier gave no message)'}")
print('passing:', sum(j['status'] == 'PASS' for j in chem_jobs), 'of', len(chem_jobs), '| elapsed', elapsed())
if chem_jobs[0]['status'] != 'PASS':
    raise RuntimeError('No chemistry candidate passed. Not packaging a submission.')