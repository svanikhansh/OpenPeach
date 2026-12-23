shutil.rmtree(SUB, ignore_errors=True)
(SUB / 'dfthcsos').mkdir(parents=True)
shutil.copyfile(CHOSEN['invsqrt']['path'], SUB / 'invsqrt.kmb')
shutil.copyfile(CHOSEN['dqi']['path'], SUB / 'dqi.kmb')
for p in sorted(Path(CHOSEN['dfthcsos']['dir']).iterdir()):
    if p.is_file() and (p.name == 'submission.npz' or (p.name.startswith('angle_k_') and p.suffix == '.kmb')):
        shutil.copyfile(p, SUB / 'dfthcsos' / p.name)

pf = lib('preflight', root=str(SUB))
print({k: v for k, v in pf.items() if k != 'members'})

for task, r in RESULTS.items():                       # every verified file must be unchanged
    assert r.get('status') == 'PASS' or not FULL_VERIFY, (task, r.get('status'))
    for name, digest in r['file_sha256'].items():
        assert sha(SUB / name) == digest, f'{name} changed after verification'
assert set(pf['members']) == {n for r in RESULTS.values() for n in r['file_sha256']}, 'verified set != archive set'

if SECOND_SALT:
    runs = {'invsqrt': lambda: lib('verify_invsqrt', path=str(SUB / 'invsqrt.kmb'), workers=WORKERS, salt=SECOND_SALT),
            'dqi': lambda: lib('verify_dqi', path=str(SUB / 'dqi.kmb'), workers=WORKERS, salt=SECOND_SALT),
            'dfthcsos': lambda: lib('verify_chem', dir=str(SUB / 'dfthcsos'), salt=SECOND_SALT)}
    s2 = {t: runs[t]() for t in SECOND_SALT_TASKS}
    for t, v in s2.items():
        fails = (v.get('value_errors') or 0) + (v.get('phase_errors') or 0)
        d = (float(v['score']) / float(RESULTS[t]['score']) - 1) * 100 if v.get('score') else float('nan')
        print(f"second salt {t:8s} {v['status']:4s} cost {v.get('score') or float('nan'):.6g} ({d:+.3f}% vs default salt)"
              + (f'  failures {fails}' if t == 'dqi' else ''))
        if t == 'dqi' and fails:
            print(f'WARNING: {fails} dqi failure(s) under the second salt: the board salt may cost ~{0.5 * fails:.1f}% of dqi.')
    assert all(v['status'] == 'PASS' for v in s2.values()), 'second-salt check failed'
    save_json('verified_second_salt.json', s2)

dest = WORK / 'submission.zip'
tmp = WORK / 'submission.partial.zip'
with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for name in pf['members']:
        info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        with open(SUB / name, 'rb') as src, z.open(info, 'w') as dst:
            shutil.copyfileobj(src, dst, 1 << 22)
with zipfile.ZipFile(tmp) as z:
    assert z.testzip() is None and z.namelist() == pf['members']
    for name in pf['members']:
        with z.open(name) as f:
            assert hashlib.file_digest(f, 'sha256').hexdigest() == sha(SUB / name), name
tmp.replace(dest)
print(f'submission.zip: {dest} ({dest.stat().st_size / 1e6:.1f} MB, {len(pf["members"])} files) sha256 {sha(dest)}')