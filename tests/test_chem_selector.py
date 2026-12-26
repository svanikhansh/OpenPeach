"""Kirill Tymchishin's four-selector loader rebuild: refuses other inputs and (when the V5 chemistry folder is on
disk, env VQCC_V5_CHEM) rebuilds his 15 loaders byte for byte: 3,217 -> 3,210 CCX per pass."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'opensalt'))
import stage_chem_selector as cs  # noqa: E402


def test_tables_and_pins_are_complete():
    assert sorted(map(int, cs.TABLES)) == [2, 3, 4, 6, 8, 9, 12]
    assert len(cs.PINS) == len(cs.SDK15) == len(cs.OPTIMIZED15) == len(cs.OUTPUTS) == 15
    assert len(cs.EXPECTED_WIDTHS) == 15


def test_refuses_other_loaders(tmp_path):
    for k in range(15):
        (tmp_path / f'angle_k_{k}.kmb').write_bytes(b'x')
    assert not cs.input_matches(tmp_path)
    with pytest.raises(ValueError):
        cs.cmd_chem_selector({'dir': str(tmp_path), 'out': str(tmp_path / 'out')})


@pytest.mark.skipif(not os.environ.get('VQCC_V5_CHEM'), reason='set VQCC_V5_CHEM to the V5 dfthcsos folder')
def test_rebuild_matches_the_published_loaders(tmp_path):
    r = cs.cmd_chem_selector({'dir': os.environ['VQCC_V5_CHEM'], 'out': str(tmp_path / 'chem')})
    assert r['match'] and all(row['sdk'] and row['kmx'] and row['kmb'] for row in r['rows'])
    assert (r['ccx_before'], r['ccx'], r['ops_before'], r['ops']) == (3217, 3210, 459656, 302740)
    assert (tmp_path / 'chem' / 'submission.npz').is_file()
