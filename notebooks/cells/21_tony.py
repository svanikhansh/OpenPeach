TONY_OUT = BUILD / 'tony'
shutil.rmtree(TONY_OUT, ignore_errors=True)
subprocess.run([PY, str(TONY / 'generate.py'), 'all', '--output', str(TONY_OUT)],
               cwd=TONY, env=ENV, check=True)
(TONY_OUT / 'submission.zip').unlink(missing_ok=True)   # rebuilt from verified files at the end
print(sorted(str(p.relative_to(TONY_OUT)) for p in TONY_OUT.rglob('*') if p.is_file()))
print('elapsed', elapsed())