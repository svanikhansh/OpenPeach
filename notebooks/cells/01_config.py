# 1. CONFIG: paths, per-stage switches and time budgets (edit this cell only)
import os, sys, json, time, math, shutil, hashlib, zipfile, subprocess, platform, gzip, csv
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

INPUT = Path(os.environ.get('VQCC_INPUT', '/kaggle/input'))
WORK = Path(os.environ.get('VQCC_WORK', '/kaggle/working'))
PIPE = WORK / 'vqcc_pipeline'          # helper modules written by this notebook
BUILD = WORK / 'vqcc_build'            # candidates (deleted at the end, only submission.zip and reports stay)
SUB = WORK / 'vqcc_submission'         # the exact folder that is zipped
REPORTS = WORK / 'reports'
for p in (PIPE, BUILD, REPORTS):
    p.mkdir(parents=True, exist_ok=True)

COMP_HINT  = INPUT / 'competitions' / 'google-verifiable-quantum-circuit-compilation'
ATLAS_HINT = INPUT / 'datasets' / 'asteriospanoras' / 'qcc-circuit-atlas'
TONY_HINT  = INPUT / 'datasets' / 'tonylica' / 'quantum-ai-32-85306-task-generators'
SYED_HINT  = INPUT / 'datasets' / 'syed3000' / 'vqcc-own-circuit-portfolio'

CPUS = os.cpu_count() or 4
WORKERS = int(os.environ.get('VQCC_WORKERS', min(4, CPUS)))
SALT = ''                       # the verifiers' default salt; the board draws its own
SECOND_SALT = 'openpeach-second-salt'   # re-verify the final files under a second salt (None = off). The board draws
                                        # its own salt: a dqi failure costs ~0.5% of dqi, so a lucky default salt can hide one.
SECOND_SALT_TASKS = ('dqi', 'dfthcsos')  # invsqrt phase is deterministic per x (same margin for every seed): skip its 12 min
FULL_VERIFY = True              # never False for a real submission

# ---- Stage 1: baseline parity (candidate pool) ----------------------------------------------------------------
# Prebuilt .kmb files from attached datasets are used unchanged only when this is True. Rules question: the host's
# milestone rule asks that the notebook contain the logic that generates its circuits, and winners must hand over
# reproducible code. Check the competition's Rules tab before turning this on; it stays off by default.
ALLOW_PREBUILT_BINARIES = False
# Extra attached folders (e.g. the output of the public 33.68 notebook) scanned for invsqrt / dqi / dfthcsos sets.
# Readable .kmx sources are always assembled and screened; .kmb files only with ALLOW_PREBUILT_BINARIES.
EXTRA_CANDIDATE_ROOTS = []      # e.g. [INPUT / 'notebooks' / 'someone' / 'borrowed-carry-and-delayed-phase-correction']
INV_MAX_QUBITS = 37             # Atlas invsqrt sources wider than this are not screened (each qubit is ~2.8% of cost)
SCORE_WARN_BELOW = 33.6         # print a loud warning in the summary if the projected score is below this
CHEM_TOF_SLACK = 8              # Atlas chemistry families within this many static loader Toffolis of the cheapest
CHEM_MAX_FAMILIES = 20          # cap on families (each is paired with every same-words factorization)
CHEM_PARALLEL = WORKERS         # chemistry verifier runs in parallel (one core each)

# ---- Guarded optimizer stages: (on/off, time budget in minutes) --------------------------------------------------
# Every stage below is guarded: its candidate is kept only if the official verifier passes and the cost strictly
# drops; otherwise the current winner stays. A stage is skipped when its budget would eat the reserve for the final
# full-shot verification.
STAGES = {   # minutes = budget; measured locally on 10 cores: chem ~1 min, invsqrt ~1-2 min, dqi ~2.5 min (x2-3 on Kaggle)
    'chem_optimize':     dict(on=True, minutes=15),   # Stage 2a: cheaper same-word loaders, peephole, brot/J probes
    'chem_weight_refit': dict(on=True, minutes=10),   # Stage 2b: orecord's fixed-word W/H2_I refit
    'invsqrt_optimize':  dict(on=True, minutes=30),   # Stage 3: peephole/MBU, qubit merge, rotation LP + drops
    'invsqrt_carry':     dict(on=True, minutes=15),   # Stage 3b: region / T-group phase resynthesis (0 found on 19ac00a3)
    'dqi_optimize':      dict(on=True, minutes=30),   # Stage 4: width, reverse-pass MBU, GF product census
    # Optional GPU search (torch; uses every visible GPU, CPU fallback). Research only: reports and checkpoints,
    # never a submission file. Set VQCC_NO_GPU=1 to force the CPU path.
    'gpu_chem_fit':      dict(on=True, minutes=20),   # integer coordinate descent on the chemistry two-body words
    'gpu_dqi_failsim':   dict(on=True, minutes=5),    # batched Berlekamp-Massey failure statistics, 102,400 shots
}
CHECKPOINTS = Path(os.environ.get('VQCC_CHECKPOINTS', WORK / 'checkpoints'))   # long GPU jobs resume from here
os.environ['VQCC_CHECKPOINTS'] = str(CHECKPOINTS)
CHEM_REFIT_ROUNDS = 150

# ---- Time limit ------------------------------------------------------------------------------------------------
KAGGLE_LIMIT_MIN = 12 * 60      # Kaggle session limit
SAFETY_MARGIN_MIN = 45          # packaging, zip, slack
FINAL_VERIFY_RESERVE_MIN = 75   # full invsqrt (~15-60 min) + full dqi (~5-15 min) + chemistry at the end

REFERENCE_COSTS = {'invsqrt': 2076774.233715282, 'dqi': 24439474177519.598, 'dfthcsos': 3355599588.3155365}
PUBLIC_33_68 = {'invsqrt': 59875.75, 'dqi': 3.0497e11, 'dfthcsos': 244109870.0}   # the bar (from the brief)
T0 = time.monotonic()
print('work dir:', WORK, '| cpus:', CPUS, '| workers:', WORKERS)
print('stages:', {k: (v['on'], v['minutes']) for k, v in STAGES.items()})
