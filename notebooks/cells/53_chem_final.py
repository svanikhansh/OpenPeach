# Chemistry winner: copy, re-verify with the official verifier and pin its hashes.
CHEM_FINAL = BUILD / 'chem_final'
shutil.rmtree(CHEM_FINAL, ignore_errors=True)
shutil.copytree(CHEM_WIN['target'], CHEM_FINAL)
CHOSEN['dfthcsos'] = dict(name=CHEM_WIN['name'], dir=str(CHEM_FINAL), source=CHEM_WIN['source'])
for p in list(CHEM_FINAL.iterdir()):       # keep only submission files (a stage may leave reports behind)
    if not (p.is_file() and (p.name == 'submission.npz' or (p.name.startswith('angle_k_') and p.suffix == '.kmb'))):
        shutil.rmtree(p) if p.is_dir() else p.unlink()
_files = lambda d: {p.name: sha(p) for p in sorted(Path(d).iterdir()) if p.is_file() and
                    (p.name == 'submission.npz' or (p.name.startswith('angle_k_') and p.suffix == '.kmb'))}
if FAST and _files(CHEM_FINAL) == _files(best['dir']) and CHEM_WIN.get('result', {}).get('status') == 'PASS':
    RESULTS['dfthcsos'] = dict(CHEM_WIN['result'])   # same bytes, same salt: verified seconds ago; SECOND_SALT re-checks
else:
    RESULTS['dfthcsos'] = verify_chem_dir(CHEM_FINAL)
assert RESULTS['dfthcsos']['status'] == 'PASS', RESULTS['dfthcsos']
check_chem_choice(RESULTS['dfthcsos']['score'], chem_jobs)   # never worse than any passing candidate
RESULTS['dfthcsos']['file_sha256'] = {f'dfthcsos/{p.name}': sha(p) for p in sorted(CHEM_FINAL.iterdir()) if p.is_file()}
save_json('verified_dfthcsos.json', RESULTS['dfthcsos'])
print('dfthcsos:', CHOSEN['dfthcsos']['name'], RESULTS['dfthcsos']['score'], 'lambda_eff',
      RESULTS['dfthcsos']['lambda_eff'], '| elapsed', elapsed())
