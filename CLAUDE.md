# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

OpenPeach is a Kaggle entry for Google Quantum AI's *Verifiable Quantum Circuit Compilation* competition. Three tasks
(`invsqrt`, `dqi`, `dfthcsos` chemistry) are each scored by an official verifier. The score is the geometric mean
of `reference_cost / cost`. The deliverable is a Kaggle notebook that regenerates every circuit, verifies it and writes
`submission.zip`. Background and every verified number: `docs/research_brief.md`. Current task: `docs/task_spec.md`.

## Layout

- `notebooks/cells/NN_name.{py,md}`: the notebook, one file per cell. **Edit these, never the .ipynb.**
- `src/openpeach/*.py`: modules the notebook writes to disk with `%%writefile` and runs in a kickmix subprocess.
  `vqcc_lib.py` dispatches `python vqcc_lib.py COMMAND '{json}'` to a `cmd_COMMAND` in itself or in the
  `stage_*.py` modules, and returns JSON after `@@RESULT@@`.
- `tools/build_notebook.py`: assembles `notebooks/openpeach_vqcc_pipeline.ipynb`. It embeds the src modules after
  cell `03_*`. Rerun it after any change to cells or modules.
- `notebooks/vqcc_submission_pipeline_orig.ipynb`: the input notebook as received. It is reference only.
- `data/` (gitignored): `data/competition` holds the verifiers, the Linux-only kickmix.so and the sample submission.
  `data/ext/{tony,atlas,syed}` holds public Kaggle datasets (Apache-2.0); `tools/fetch_data.sh` re-downloads them.
- `docs/stage_*.md`: what each optimizer stage does, with measured results.

## Commands

```bash
tools/setup_local.sh .venv                      # venv with the PyPI kickmix wheel (macOS/Linux) + numpy/scipy/pytest
VQCC_COMP=$PWD/data/competition .venv/bin/python -m pytest tests -q
VQCC_COMP=$PWD/data/competition .venv/bin/python -m pytest tests/test_stage_chem.py -q -k <name>   # one test
python3 tools/build_notebook.py --check         # rebuild the .ipynb (fails if a module is missing / doesn't compile)
VQCC_COMP=$PWD/data/competition .venv/bin/python src/openpeach/vqcc_lib.py verify_chem '{"dir": "<chem dir>"}'
```

Verify costs on this Mac match the Kaggle receipts (for example, the Atlas frontier chemistry set scores
244,296,642.568 both here and in the receipt). Rough runtimes: chemistry verify ~15 s; invsqrt screen ~1 min
(3.13 M shots); full invsqrt 200 M shots ~15-60 min; full dqi verify, minutes and ~1-1.5 GB per worker. Don't run the
whole notebook locally; the user runs it on Kaggle.

## Rules that shape the code

- **Guarded stages.** Every optimizer stage goes through `guarded()` in `notebooks/cells/10_runner.py`. A candidate
  replaces the winner only if the official verifier passes and the cost strictly drops. A stage that raises an
  exception keeps the previous winner. Per-stage on/off switches and minute budgets live in `STAGES` in
  `01_config.py`.
- **Every circuit is regenerated in the notebook** from generator code or readable `.kmx` source. Prebuilt `.kmb`
  files are used only when `ALLOW_PREBUILT_BINARIES` is set; it is off by default because it is a rules question.
- **Never reset (R) garbage qubits instead of uncomputing.** Measurement-based uncompute (HMR + classically
  conditioned CZ) is fine. A reset of non-|0> garbage fools the verifier but risks disqualification.
- The competition kickmix.so needs CPython 3.13 on x86-64 Linux. `vqcc_lib` puts it on `sys.path` only on Linux;
  elsewhere the PyPI wheel is used.
- Credit public authors (Apache-2.0) in `notebooks/cells/90_credits.md`. Syed Asad Ali's licence requires that he be
  named first in any work derived from his.
