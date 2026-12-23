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
# FAST needs neither (they feed only the full search): a missing one stops the run only if a task falls back to it
ATLAS = find_root(ATLAS_HINT, 'families.csv', 'QCC Circuit Atlas (asteriospanoras/qcc-circuit-atlas)', required=not FAST)
TONY  = find_root(TONY_HINT, 'generate.py', "Tony Li's task generators (tonylica/quantum-ai-32-85306-task-generators)",
                  required=not FAST)

def need(root, what):
    if root is None:
        raise FileNotFoundError(f'{what} is not attached, and a task has no trusted file (FAST fallback needs it)')
    return root
SYED  = find_root(SYED_HINT, 'NOTICE', "Syed Asad Ali's portfolio", required=False) if SYED_HINT.exists() else None
for name, p in [('competition', COMP), ('atlas', ATLAS), ('tony', TONY), ('syed (optional)', SYED)]:
    print(f'{name:16s}', p)
if OPENSALT_INPUTS.exists():
    # Kaggle unpacks uploaded zips, so list the folders that hold a set, zipped or not
    _sets = sorted({str(p.parent.relative_to(OPENSALT_INPUTS)) for n in ('submission.zip', 'invsqrt.kmb', 'dqi.kmb')
                    for p in OPENSALT_INPUTS.rglob(n)} |
                   {str(p.parent.parent.relative_to(OPENSALT_INPUTS)) for p in OPENSALT_INPUTS.rglob('submission.npz')
                    if p.parent.name == 'dfthcsos'})
    print(f'{"opensalt":16s}', OPENSALT_INPUTS, '| sets:', _sets or 'NONE FOUND')
else:
    print(f'{"opensalt":16s} NOT ATTACHED ({OPENSALT_INPUTS}): Add Input svanikkolli/opensalt-inputs for the V30 / '
          'Kaliden v7 sets, or the build falls back to source-only (~33.62). Other attached outputs are searched instead.')
