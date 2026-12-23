# 3. Inputs (found at the given paths, or anywhere under /kaggle/input)
def find_root(hint, marker, what, required=True):
    if (hint / marker).exists():
        return hint.resolve()
    hits = sorted(p for p in INPUT.rglob(marker) if p.exists())
    if hits:
        root = hits[0]
        for _ in Path(marker).parts:
            root = root.parent
        return root.resolve()
    if required:
        raise FileNotFoundError(f'Missing input: {what}. Attach it under Add Input (expected at {hint}).')
    return None

COMP  = find_root(COMP_HINT, 'verifiers/invsqrt/verify_submission_invsqrt.py', 'competition data')
ATLAS = find_root(ATLAS_HINT, 'families.csv', 'QCC Circuit Atlas (asteriospanoras/qcc-circuit-atlas)')
TONY  = find_root(TONY_HINT, 'generate.py', "Tony Li's task generators (tonylica/quantum-ai-32-85306-task-generators)")
SYED  = find_root(SYED_HINT, 'NOTICE', "Syed Asad Ali's portfolio", required=False) if SYED_HINT.exists() else None
for name, p in [('competition', COMP), ('atlas', ATLAS), ('tony', TONY), ('syed (optional)', SYED)]:
    print(f'{name:16s}', p)