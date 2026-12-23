TONY_OUT = BUILD / 'tony'

def ensure_tony():
    """Tony Li's generators (a few minutes): run once, only when a task needs the full candidate search."""
    if (TONY_OUT / 'invsqrt.kmb').exists():
        return TONY_OUT
    need(TONY, "Tony Li's task generators")
    shutil.rmtree(TONY_OUT, ignore_errors=True)
    subprocess.run([PY, str(TONY / 'generate.py'), 'all', '--output', str(TONY_OUT)], cwd=TONY, env=ENV, check=True)
    (TONY_OUT / 'submission.zip').unlink(missing_ok=True)   # rebuilt from verified files at the end
    print(sorted(str(p.relative_to(TONY_OUT)) for p in TONY_OUT.rglob('*') if p.is_file()))
    return TONY_OUT

if not FAST:
    ensure_tony()
else:
    print('FAST: Tony build deferred (runs only if a task has no trusted file)')
print('elapsed', elapsed())
