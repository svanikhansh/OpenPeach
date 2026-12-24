# Copyright 2026 OpenSalt contributors. Licensed under the Apache License, Version 2.0.
# Syed Asad Ali is the original builder of the chemistry loader compiler lineage; this is an
# independent implementation benchmarked against the public loaders.
"""OpenSalt chemistry (dfthcsos) ANGLE_k loader compiler: exact checker, synthesizer, CLI."""
from .spec import Family, load_family, loader_targets, dont_cares, care_mask  # noqa: F401
from .check import check_loader, check_loader_kickmix  # noqa: F401
from .synth import compile_loader, improve_loader  # noqa: F401
from .tensor import compile_tensor, plan_cost  # noqa: F401
