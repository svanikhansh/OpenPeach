"""Carry reuse on the V30 inverse (kozykappa V36 + Atakan Aldemir V6, KMB form by Kaliden Aiarys).

The algebra helpers are checked directly. When the V30 file is on disk (env VQCC_V30_INV), the rebuild must be
byte-identical to Kaliden's published 6e067667, cost exactly 0.375 fewer expected Toffolis per shot, and keep the
T and rotation counts."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'opensalt'))
import stage_invsqrt_parity as ip  # noqa: E402


def test_guard_polynomials():
    # one uniform bit, a product of two bits, and their XOR (a parity test of two records)
    assert ip._expected({1: 1}) == 0.5
    assert ip._expected({0b11: 1}) == 0.25
    assert ip._expected({1: 1, 2: 1}) == 0.5          # b0 xor b1
    assert ip._expected({0: 1, 1: 1}) == 0.5          # not b0
    assert ip._expected({}) == 0.0
    a = {1: 1, 0: 1}
    assert ip._times(a, ip._plus({0: 1}, a)) == {}      # x * (1 + x) = 0 over GF(2)


def test_refuses_other_sources(tmp_path):
    p = tmp_path / 'x.kmb'
    p.write_bytes(b'not v30')
    with pytest.raises(ValueError):
        ip.cmd_invsqrt_parity({'src': str(p), 'out': str(tmp_path / 'y.kmb')})


@pytest.mark.skipif(not os.environ.get('VQCC_V30_INV'), reason='set VQCC_V30_INV to the V30 invsqrt.kmb (064a11bf)')
def test_rebuild_matches_the_published_file(tmp_path):
    r = ip.cmd_invsqrt_parity({'src': os.environ['VQCC_V30_INV'], 'out': str(tmp_path / 'inv.kmb')})
    assert r['parity_match'] and r['match'] and r['sha256'] == ip.WINDOW_SHA
    assert r['charge_before'] == (1388.65625, 5.5, 33.0)
    assert r['charge_after'] == (1388.28125, 5.5, 33.0)
    assert r['toffoli_saved'] == 0.375
