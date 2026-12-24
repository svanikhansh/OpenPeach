# Copyright 2026 OpenSalt contributors. Licensed under the Apache License, Version 2.0.
# Syed Asad Ali is the original builder of the chemistry loader compiler lineage; this is an
# independent implementation benchmarked against the public loaders.
import sys

from .cli import main

sys.exit(main())
