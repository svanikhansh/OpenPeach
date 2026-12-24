# Copyright 2026 Syed Asad Ali and the OpenSalt contributors. Licensed under Apache-2.0.
# Credits: Syed Asad Ali is the original builder of the dfthcsos chemistry lineage and of the adapted fitters.
"""dfthcsos word co-design: torch metrics/fitters (fit) and loader-edit search (search). See docs/chem_compiler_design.md."""
from .fit import ChemFit, official_metrics, load_table, slack_breakdown  # noqa: F401

__all__ = ['ChemFit', 'official_metrics', 'load_table', 'slack_breakdown']
