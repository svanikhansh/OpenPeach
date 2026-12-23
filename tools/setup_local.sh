#!/usr/bin/env bash
# Local (macOS/Linux) environment for unit checks: Python venv with the PyPI kickmix wheel, numpy, scipy, pytest.
# The competition's own kickmix.so (data/competition/kickmix) is x86-64 Linux / CPython 3.13 only; Kaggle uses that.
set -euo pipefail
VENV="${1:-.venv}"
python3 -m venv "$VENV"
"$VENV/bin/pip" install -q kickmix==1.0.0 numpy scipy pytest
echo "venv ready: $VENV  (run tests with: VQCC_COMP=\$PWD/data/competition $VENV/bin/python -m pytest tests -q)"
