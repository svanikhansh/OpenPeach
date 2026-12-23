"""Checks for tools/invsqrt_audit.py (analysis only; see RESEARCH_LOG.md session 1).

    VQCC_COMP=<competition root> python -m pytest -q tests/test_invsqrt_audit.py
"""
import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('VQCC_COMP', str(ROOT / 'data' / 'competition'))
sys.path.insert(0, str(ROOT / 'tools'))
import invsqrt_audit as A  # noqa: E402

S = A.S
ATLAS_19AC = ROOT / 'data' / 'ext' / 'atlas' / 'kmx' / 'invsqrt' / '19ac00a3612d.kmx'
HEADER = [f'APPEND_TO_REGISTER q{i} r0' for i in range(22)] + ['REGISTER r0 "x"']


def prog_of(lines):
    return S.Prog.from_text('\n'.join(HEADER + lines))


def test_acting_counts_and_phase_temps_on_toy():
    # q22 = x0 & x1 (acts when both set), used only by Z, then HMR-erased with its CZ fix-up: a free Toffoli.
    p = prog_of(['CCX q0 q1 q22', 'Z q22', 'HMR q22 b0', 'CZ q0 q1 if b0',
                 'CCX q20 q21 q23', 'CCX q20 q21 q23'])  # x20 & x21 is 1 only for x >= 3 * 2^20
    xs = np.arange(1, S.MAX_X + 1, dtype=np.int64)
    cnt, n = A.acting_counts(p, xs)
    assert cnt[0] == (int(((xs & 3) == 3).sum()), n)
    assert cnt[4][0] == int((((xs >> 20) & 3) == 3).sum())
    simple = type('a', (), {'seed': 0})()
    import io, contextlib, json
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        A.cmd_phase_temps(p, xs[::97], simple)
    rows = [json.loads(line) for line in buf.getvalue().splitlines()]
    assert rows[-1]['z_only'] == 1 and rows[0]['ccx'] == 0


def test_condition_hit_is_exact_on_toy():
    # a gate placed under "if b0" that only acts when b0 = 1 already: no new condition can help;
    # a gate that acts only when a fix-up bit is 1 but is unconditioned: the audit must propose that bit.
    p = prog_of(['CCX q0 q1 q22', 'HMR q22 b0', 'PUSH_CONDITION if b0', 'CCX q0 q1 q23', 'POP_CONDITION',
                 'CCX q0 q23 q24', 'CCX q0 q23 q24', 'PUSH_CONDITION if b0', 'CCX q0 q1 q23', 'CZ q0 q1',
                 'POP_CONDITION'])
    xs = np.arange(1, 1 << 12, dtype=np.int64)
    import io, contextlib, json
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        A.cmd_conditions(p, xs, type('a', (), {'seed': 3})())
    rows = [json.loads(line) for line in buf.getvalue().splitlines()[:-1]]
    hits = {r['op']: r for r in rows}
    assert 5 in hits and hits[5]['bit'] == 0 and hits[5]['polarity'] == 1   # CCX q0 q23 q24 acts only if b0


@pytest.mark.skipif(not ATLAS_19AC.exists(), reason='Atlas 19ac00a3 not present')
def test_classes_on_19ac_sum_to_mean():
    prog = S.Prog.load(str(ATLAS_19AC))
    xs = np.arange(1, S.MAX_X + 1, dtype=np.int64)
    cnt, n = A.acting_counts(prog, xs)
    small = sum(runs for nt, runs in cnt.values() if nt <= 4095) / n
    assert abs(sum(r for _, r in cnt.values()) / n - 1433.257) < 0.01
    assert abs(small - 47.5) < 0.01   # RESEARCH_LOG: gates acting only for x <= 4095
