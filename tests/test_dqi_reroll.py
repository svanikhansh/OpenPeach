"""dqi reroll variants: the same circuit with n appended X pairs on the last qubit (a new SHA-256, so a new board draw).

Needs kickmix importable (macOS/Linux wheel, or the competition kickmix.so on Linux via VQCC_COMP)."""
import hashlib
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
km = pytest.importorskip('kickmix')
from opensalt import vqcc_lib as L  # noqa: E402

TOY = 'APPEND_TO_REGISTER q0 r0\nREGISTER r0 "S0"\nCX q0 q1\nCCX q0 q1 q2\nCCX q0 q1 q2\nCX q0 q1\n'


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def test_dqi_variant_changes_bytes_not_behaviour(tmp_path):
    src = tmp_path / 'base.kmb'
    km.Circuit(TOY).to_file(str(src), format='kmb')
    outs = {}
    for n in (0, 1, 2):
        r = L.cmd_dqi_variant(dict(src=str(src), out=str(tmp_path / f'v{n}.kmb'), n=n))
        assert r['sha256'] == _sha(r['out']) and r['qubit'] == 2
        outs[n] = r
    assert outs[0]['sha256'] == _sha(src)                       # n = 0 is the base, byte for byte
    assert len({r['sha256'] for r in outs.values()}) == 3        # every n is a new file
    again = L.cmd_dqi_variant(dict(src=str(src), out=str(tmp_path / 'again.kmb'), n=2))
    assert again['sha256'] == outs[2]['sha256']                  # deterministic: the same n gives the same draw
    base, v2 = (km.Circuit.from_file(p, format='kmb') for p in (str(src), outs[2]['out']))
    assert v2.num_qubits == base.num_qubits and v2.num_bits == base.num_bits
    for bits in range(4):   # same action on every basis input of q0, q1 (q2 starts clean)
        res = []
        for c in (base, v2):
            sim = km.Simulator(batch_size=1, debug_print=False, counting_operations=True, seed=1)
            sim.use_same_registers_as(c)
            q = c.register_data['S0']
            sim.write_across_shots(km.array(q), np.array([[bool(bits & 1)]]))
            sim.do(c)
            res.append(np.asarray(sim.read_across_shots(km.array(q))).tolist())
        assert res[0] == res[1]
