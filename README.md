# OpenPeach

Our entry for Google Quantum AI's *Verifiable Quantum Circuit Compilation* Kaggle competition.

- **Notebook to run on Kaggle:** `notebooks/openpeach_vqcc_pipeline.ipynb`. It is generated from
  `notebooks/cells/` and `src/openpeach/` by `python3 tools/build_notebook.py`.
- **What each stage does and what it measured:** `docs/stage_chem.md`, `docs/stage_invsqrt.md`, `docs/stage_dqi.md`.
- **Background:** `docs/research_brief.md`. Current task: `docs/task_spec.md`.
- **Local setup:** `tools/fetch_data.sh` downloads the public datasets. The competition data goes in
  `data/competition`. `tools/setup_local.sh` builds a venv, and `pytest tests` runs the unit checks.
