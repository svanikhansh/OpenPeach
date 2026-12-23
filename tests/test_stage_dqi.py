"""Fast checks for src/openpeach/stage_dqi.py (toy sizes only; about 10 s in total).

Run: python -m pytest tests/test_stage_dqi.py -q
Needs kickmix importable (macOS/Linux wheel, or the competition kickmix.so on Linux via VQCC_COMP).
"""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('VQCC_COMP', str(ROOT / 'data' / 'competition'))
sys.path.insert(0, str(ROOT / 'src'))

km = pytest.importorskip('kickmix')
from openpeach import stage_dqi as S  # noqa: E402

TOY = dict(m=31, n=6, degree=5)


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text)
    return p


def _verify_toy(path):
    from dqi import verify_submission_dqi as DV
    c = km.Circuit.from_file(str(path), format='kmx')
    spec = DV.ProblemSpecDQI.benchmark_instance(num_shots=4096, **TOY)
    return DV.verify(c, spec, max_workers=1)


@pytest.fixture(scope='module')
def toy_kmx(tmp_path_factory):
    from dqi import dqi_reference_circuit as RC
    p = tmp_path_factory.mktemp('toy') / 'toy.kmx'
    RC.build_reference_circuit(TOY['m'], TOY['n'], TOY['degree']).to_file(str(p), format='kmx')
    return p


# ------------------------------------------------------------------ live ranges / width, hand-built

HAND = """APPEND_TO_REGISTER q0 r0
APPEND_TO_REGISTER q1 r0
REGISTER r0 "A"
CCX q0 q1 q5
CX q5 q0
HMR q5 b0
CZ q0 q1 if b0
CCX q0 q1 q9
CX q9 q1
HMR q9 b1
CZ q0 q1 if b1
CX q0 q1
"""


def test_scan_segments_hand(tmp_path):
    sc = S.scan_segments(_write(tmp_path, 'h.kmx', HAND))
    assert sc['pinned'] == [0, 1]
    assert sc['num_qubits'] == 10
    # each ancilla lives from its CCX to its HMR; their live ranges do not overlap
    segs = sorted((q, k, s, e) for s, e, q, k in sc['segments'])
    assert segs == [(5, 0, 3, 5), (9, 0, 7, 9)]
    assert sc['hmr_ops'] == 2 and sc['toffoli_static'] == 2


def test_segment_reopens_after_zeroing(tmp_path):
    text = "CX q0 q5\nHMR q5 b0\nX q5\nCX q5 q0\nX q5\n"
    sc = S.scan_segments(_write(tmp_path, 'z.kmx', text))
    assert sorted((q, k) for _, _, q, k in sc['segments']) == [(0, 0), (5, 0), (5, 1)]


def test_colour_and_profile_hand(tmp_path):
    sc = S.scan_segments(_write(tmp_path, 'h.kmx', HAND))
    mapping, base, new_n, peak = S.colour_segments(sc)
    assert peak == 3 and new_n == 3          # 2 register qubits + 1 reusable ancilla
    assert S.live_profile(sc)['peak_live'] == 3


def test_conditional_reset_does_not_split(tmp_path):
    text = "CX q0 q2\nPUSH_CONDITION if b0\nR q2\nPOP_CONDITION\nHMR q3 b1 if b0\nCX q2 q4\nCX q3 q4\n"
    sc = S.scan_segments(_write(tmp_path, 'c.kmx', text))
    # neither the R under PUSH nor the inline-conditioned HMR proves |0>
    assert sorted((q, k) for _, _, q, k in sc['segments']) == [(0, 0), (2, 0), (3, 0), (4, 0)]
    assert sc['r_ops_conditional'] == 1


def test_compaction_preserves_behaviour_hand(tmp_path):
    src = _write(tmp_path, 'h.kmx', HAND)
    dst = tmp_path / 'h2.kmx'
    rep = S.compact_qubits_kmx(src, dst)
    assert rep['changed'] and rep['qubits_after'] == 3
    import numpy as np
    outs = []
    for p in (src, dst):
        c = km.Circuit.from_file(str(p), format='kmx')
        sim = km.Simulator(batch_size=4, seed=3)
        sim.use_same_registers_as(c)
        reg = km.array(list(c.register_data['A']))
        sim.write_across_shots(reg, np.array([[0, 1, 0, 1], [0, 0, 1, 1]], dtype=bool))
        sim.do(c)
        outs.append((sim.read_across_shots(reg).tolist(), sim.read_phase_flipped_across_shots().tolist(),
                     sim.read_across_shots(km.array([km.q(k) for k in range(c.num_qubits)])).sum()))
    assert outs[0][0] == outs[1][0] and outs[0][1] == outs[1][1]


# ------------------------------------------------------------------ width pass on a toy DQI circuit

def _inflate(src, dst, limit=40, start=1000):
    """Spread the first `limit` post-HMR/R segments of ancillas onto fresh qubits >= start."""
    import re
    pinned = set(S.scan_segments(src)['pinned'])
    qtok = re.compile(rb'\bq(\d+)\b')
    ren = {}
    nxt = start
    used = 0
    with open(src, 'rb') as f, open(dst, 'wb') as g:
        depth = 0
        for line in f:
            if line.startswith(b'APPEND') or line.startswith(b'INFO_TAG'):
                g.write(line)
                continue
            g.write(qtok.sub(lambda m: b'q%d' % ren.get(int(m.group(1)), int(m.group(1))), line))
            depth += line.startswith(b'PUSH')
            depth -= line.startswith(b'POP')
            op = line.split(None, 1)[0] if line.strip() else b''
            if op in (b'R', b'HMR') and depth == 0 and b' if ' not in line:
                q = int(qtok.search(line).group(1))
                if q not in pinned:
                    if used < limit:
                        ren[q] = nxt
                        nxt += 1
                        used += 1
                    else:
                        ren.pop(q, None)
    return nxt


def test_compaction_toy_dqi_verifies(toy_kmx, tmp_path):
    wide = tmp_path / 'wide.kmx'
    _inflate(toy_kmx, wide)
    before = _verify_toy(wide)
    assert before['status'] == 'PASS' and before['num_qubits'] > 1000
    rep = S.compact_qubits_kmx(wide, tmp_path / 'narrow.kmx')
    assert rep['changed'] and rep['qubits_after'] <= 160
    after = _verify_toy(tmp_path / 'narrow.kmx')
    assert after['status'] == 'PASS' and after['value_errors'] == 0 and after['phase_errors'] == 0
    assert after['num_qubits'] == rep['qubits_after']
    assert after['toffoli_count'] == pytest.approx(before['toffoli_count'], rel=0.02)
    assert after['score'] < before['score']


# ------------------------------------------------------------------ exact MBU pass

def test_mbu_hand(tmp_path):
    text = ("APPEND_TO_REGISTER q0 r0\nAPPEND_TO_REGISTER q1 r0\nREGISTER r0 \"A\"\n"
            "CCX q0 q1 q2\nCX q2 q3\nCCX q1 q0 q2\n"   # exact uncompute (controls swapped is fine)
            "CCX q0 q1 q4\nCX q3 q0\nCCX q0 q1 q4\n"    # control changed in between: not an uncompute
            "CX q3 q0\nCX q0 q3\nCX q1 q3\n")
    src = _write(tmp_path, 'm.kmx', text)
    lines, info = S.find_exact_uncomputes(src)
    assert lines == [5] and info['exact_uncomputes'] == 1
    dst = tmp_path / 'm2.kmx'
    S.apply_mbu(src, dst, lines)
    out = dst.read_text().splitlines()
    assert out[5].startswith('HMR q2 b') and out[6].startswith('CZ q1 q0 if b')
    c0 = km.Circuit.from_file(str(src), format='kmx')
    c1 = km.Circuit.from_file(str(dst), format='kmx')
    assert c1.operation_statistics().num_toffoli_like == c0.operation_statistics().num_toffoli_like - 1


def test_mbu_toy_dqi_verifies(toy_kmx, tmp_path):
    lines, info = S.find_exact_uncomputes(toy_kmx)
    assert len(lines) > 0
    dst = tmp_path / 'mbu.kmx'
    S.apply_mbu(toy_kmx, dst, lines)
    before = _verify_toy(toy_kmx)
    after = _verify_toy(dst)
    assert after['status'] == 'PASS' and after['value_errors'] == 0 and after['phase_errors'] == 0
    assert after['toffoli_count'] < before['toffoli_count']
    assert after['score'] < before['score']


def test_census(toy_kmx):
    hist = S.toffoli_blocks(toy_kmx, min_size=2)
    assert sum(v[1] for v in hist.values()) > 0


# ------------------------------------------------------------------ Dec 22 analyses (inverse search, loop, activity)

def test_block_operand_spans_hand(tmp_path):
    text = ("CCX q0 q1 q5\nCCX q1 q2 q6\nCCX q2 q0 q7\n"      # x_i * x_j inside one 3-bit word: self-product
            "HMR q5 b0\n"
            "CCX q0 q3 q9\nCCX q1 q4 q10\nCCX q0 q4 q11\n")  # (q0,q1) x (q3,q4): disjoint operands
    sp = S.block_operand_spans(_write(tmp_path, 's.kmx', text), min_ccx=3)
    assert [(s['n'], s['rL'], s['rR'], s['rU']) for s in sp] == [(3, 3, 3, 3), (3, 2, 2, 4)]
    sw = S.single_word_blocks(sp, word=3, min_ccx=3)
    assert sw['blocks'] == 1 and len(sw['self_products']) == 1 and not sw['disjoint_products']


def test_ccx_between_ccz_hand(tmp_path):
    text = "CCX q0 q1 q2\nCCZ q0 q1 q2\n" + "CCX q0 q1 q3\nCCX q3 q1 q4\nCCZ q4 q1 q2\n" * 3
    r = S.ccx_between_ccz(_write(tmp_path, 'l.kmx', text))
    assert r['hist'] == {2: 3} and r['ccx_before_first_ccz'] == 1 and r['ccz'] == 4


def test_gate_activity_toy(toy_kmx, tmp_path):
    # executed counts agree with kickmix's own operation statistics on the same kind of sample
    act = S.gate_activity(toy_kmx, shots=128, seed=5, **TOY)
    summ = S.activity_summary(act)
    ref = S.smoke_check(toy_kmx, shots=128, seed=5, **TOY)
    assert summ['executed_per_shot'] == pytest.approx(ref['mean_toffolis'], rel=0.05)
    assert 0 < summ['active_per_shot'] < summ['executed_per_shot']
    # a Toffoli on two clean ancillas appended at the end is executed on every shot and never active
    c = km.Circuit.from_file(str(toy_kmx), format='kmx')
    regq = {int(str(q)[1:]) for qs in c.register_data.values() for q in qs if str(q).startswith('q')}
    anc = [k for k in range(c.num_qubits) if k not in regq][:3]
    extra = tmp_path / 'extra.kmx'
    extra.write_text(Path(toy_kmx).read_text() + 'CCX q%d q%d q%d\n' % tuple(anc))
    act2 = S.gate_activity(extra, shots=64, seed=6, **TOY)
    assert act2['rec'][-1][1:] == (64, 0)
    # a stratified sweep over k is accepted
    act3 = S.gate_activity(toy_kmx, shots=32, seed=7, weights=[1 + s % 3 for s in range(32)], **TOY)
    assert list(act3['weights'][:4]) == [1, 2, 3, 1]
