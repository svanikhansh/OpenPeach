"""H2_I-only chemistry refit (stage_chem_h2i): soft refusal without angle words, and (when a 33.96825-style
chemistry folder is on disk, env VQCC_H2I_CHEM) a strict, gate-passing lambda_eff drop with only H2_I changed."""
import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'opensalt'))
os.environ.setdefault('VQCC_COMP', str(ROOT / 'data' / 'competition'))
import stage_chem_h2i as h2i  # noqa: E402


def test_refuses_a_folder_without_angle_words(tmp_path):
    np.savez(tmp_path / 'submission.npz', W=np.zeros((1, 1, 1)))
    r = h2i.cmd_chem_h2i_refit({'dir': str(tmp_path), 'out': str(tmp_path / 'out')})
    assert r['changed'] is False and 'angle_words' in r['reason']
    assert not (tmp_path / 'out').exists()


@pytest.mark.skipif(not os.environ.get('VQCC_H2I_CHEM'), reason='set VQCC_H2I_CHEM to a dfthcsos folder')
def test_strict_drop_changes_only_h2i(tmp_path):
    src = Path(os.environ['VQCC_H2I_CHEM'])
    r = h2i.cmd_chem_h2i_refit({'dir': str(src), 'out': str(tmp_path / 'chem')})
    assert r['changed'] and r['lambda_after'] < r['lambda_before']
    assert r['error_1'] <= 0.02 - h2i.E1_MARGIN and r['error_2'] <= 0.02
    a, b = np.load(src / 'submission.npz'), np.load(tmp_path / 'chem' / 'submission.npz')
    assert sorted(a.files) == sorted(b.files)
    for k in a.files:
        assert a[k].dtype == b[k].dtype and a[k].shape == b[k].shape
        assert np.array_equal(a[k], b[k]) == (k != 'H2_I'), k
    for p in src.glob('angle_k_*.kmb'):
        assert (tmp_path / 'chem' / p.name).read_bytes() == p.read_bytes()
