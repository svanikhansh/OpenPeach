"""Mingkang Yan's relayout of the V5 dqi decoder: the XOR networks are exact, and (when V5's file is on disk) the
rebuild is byte-identical to his published beam file."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'opensalt'))
import stage_dqi_relayout as rl  # noqa: E402


def direct(x, cols):
    y = 0
    for i, v in enumerate(cols):
        if x >> i & 1:
            y ^= v
    return y


def test_networks_are_exact_and_keep_every_sign():
    network, shared, independent, bit_order = rl.networks()
    assert (len(network), len(shared), len(independent)) == (39, 39, 37)
    gates, order = rl.beam(1024, rl.TCOLS)
    assert len(gates) == 26 and rl.apply_rows(order, gates) == rl.TCOLS and sorted(order) == rl.UNIT
    T = rl.TCOLS

    def run(x, gates):
        for a, b in gates:
            x ^= ((x >> a) & 1) << b
        return x
    for x in range(4096):   # T is an involution, and the transposed (mask) path keeps every sign (-1)^(x.m)
        y = run(x, network)
        assert y == direct(x, T) and direct(y, T) == x
        assert all(bin(y & run(m, shared)).count('1') % 2 == bin(x & m).count('1') % 2 for m in rl.UNIT)


@pytest.mark.parametrize('layout', ['beam'])
def test_rebuild_matches_the_published_file(tmp_path, layout):
    src = os.environ.get('VQCC_V5_DQI')
    if not src or not Path(src).exists():
        pytest.skip('set VQCC_V5_DQI to the V5 dqi.kmb (f05f4d57) to run the byte check')
    r = rl.cmd_dqi_relayout(dict(src=src, out=str(tmp_path / 'out.kmb'), layout=layout))
    assert r['match'] and r['sha256'] == rl.EXPECTED[layout] and r['instructions_removed'] == 192591
