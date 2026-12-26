"""Assemble notebooks/opensalt_vqcc_pipeline.ipynb from notebooks/cells/ and src/opensalt/.

Cells are taken in file-name order (NN_name.py -> code cell, NN_name.md -> markdown cell). The helper modules in
src/opensalt/ are embedded as `%%writefile {PIPE}/<module>.py` cells right after the inputs cell (03_*), so the
notebook stays self-contained on Kaggle while the modules stay testable locally.

    python3 tools/build_notebook.py            # writes the notebook
    python3 tools/build_notebook.py --check    # also fails if a module listed below is missing or does not compile
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CELLS = ROOT / 'notebooks' / 'cells'
SRC = ROOT / 'src' / 'opensalt'
OUT = ROOT / 'notebooks' / 'opensalt_vqcc_pipeline.ipynb'
MODULES = ['orecord_invsqrt', 'vqcc_lib', 'stage_invsqrt', 'stage_invsqrt_carry', 'stage_invsqrt_parity', 'stage_dqi', 'stage_dqi_relayout', 'stage_chem', 'stage_chem_selector', 'stage_chem_h2i', 'gpu', 'gpu_kernels']
PACKAGES = ['chem_compiler', 'chem_codesign']   # embedded file by file under {PIPE}/<package>/ when present
INSERT_AFTER = '03_'


def lines(text):
    text = text.rstrip('\n')
    parts = text.split('\n')
    return [p + '\n' for p in parts[:-1]] + [parts[-1]]


def cell(kind, text):
    c = {'cell_type': kind, 'metadata': {}, 'source': lines(text)}
    if kind == 'code':
        c.update(execution_count=None, outputs=[])
    return c


def main(check=False):
    cells = []
    for f in sorted(CELLS.iterdir()):
        if f.suffix not in ('.py', '.md'):
            continue
        text = f.read_text()
        if f.suffix == '.py':      # a syntax error in a cell would only show up on Kaggle: catch it here
            compile('\n'.join('' if ln.lstrip().startswith(('%', '!')) else ln for ln in text.splitlines()),
                    str(f), 'exec')
        cells.append(cell('markdown' if f.suffix == '.md' else 'code', text))
        if f.name.startswith(INSERT_AFTER):
            for m in MODULES:
                p = SRC / f'{m}.py'
                if not p.exists():
                    if check:
                        sys.exit(f'missing module {p}')
                    print('warning: missing', p)
                    continue
                body = p.read_text()
                compile(body, str(p), 'exec')
                cells.append(cell('code', f'%%writefile {{PIPE}}/{m}.py\n' + body))
            pkgs = [(pk, sorted((SRC / pk).rglob('*.py'))) for pk in PACKAGES if (SRC / pk).is_dir()]
            if pkgs:
                dirs = sorted({str(f.parent.relative_to(SRC)) for _, fs in pkgs for f in fs})
                cells.append(cell('code', '# package folders for the embedded packages below\n'
                                  + ''.join(f"(PIPE / '{d}').mkdir(parents=True, exist_ok=True)\n" for d in dirs)))
            for pk, files in pkgs:
                for f in files:
                    if '__pycache__' in f.parts:
                        continue
                    body = f.read_text()
                    compile(body, str(f), 'exec')
                    cells.append(cell('code', f'%%writefile {{PIPE}}/{f.relative_to(SRC).as_posix()}\n' + body))
    nb = {'cells': cells,
          'metadata': {'kernelspec': {'display_name': 'Python 3', 'language': 'python', 'name': 'python3'},
                       'language_info': {'name': 'python'}},
          'nbformat': 4, 'nbformat_minor': 5}
    for i, c in enumerate(nb['cells']):
        c['id'] = f'cell-{i:02d}'
    OUT.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + '\n')
    print(f'wrote {OUT.relative_to(ROOT)}: {len(cells)} cells')


if __name__ == '__main__':
    main(check='--check' in sys.argv)
