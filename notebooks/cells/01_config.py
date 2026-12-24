# 1. CONFIG: paths, per-stage switches and time budgets (edit this cell only)
import os, sys, json, time, math, shutil, hashlib, zipfile, subprocess, platform, gzip, csv, zlib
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
SECOND_SALT = 'opensalt-second-salt'   # re-verify the final files under a second salt (None = off). The board draws
                                        # its own salt: a dqi failure costs ~0.5% of dqi, so a lucky default salt can hide one.
SECOND_SALT_TASKS = ('dqi', 'dfthcsos')  # invsqrt phase is deterministic per x (same margin for every seed): skip its 12 min
# The dqi lottery. The leaderboard seeds each check from the file's SHA-256 and its own fixed salt, and every failed
# dqi shot out of 102,400 raises the dqi cost by ~0.45% (~0.05 points). A file whose leaderboard result is public
# keeps that draw, so its default-salt cost stands; any other dqi file is judged by its mean cost over SALT and
# DQI_EXTRA_SALTS, so a lucky single draw cannot win. Measured on the J5 dqi: 0 failures (default), 1 (-alt), 1 (x1).
LB_CONFIRMED = {'dqi': {'a245d193675198e073675895a0bff2b2877d027625ad53ed8438a9f6113d5cb1':
                        'J5/M15 dqi in V30 (LB 33.93702 = its 0-failure default draw)',
                        '8cc4841a1d999a3699f7d94ea2d53d529ba471c0891ceec9b8a76c24bd14f331':
                        'Atakan Aldemir M15/M28/M15 decoder (V12 LB 33.93825 = its 0-failure default draw)',
                        'f49a11922191ac96babec2aff5e42f61efa242c877b688cd8ce1cdfeb6e23170':
                        'Atakan Aldemir V2 phase-checks decoder (LB 33.94667 in 12 public notebooks = its 0-failure default draw)'}}

# ---- FAST mode (the default): a run of ~10-20 minutes instead of hours ------------------------------------------
# A file whose full official run is public (every shot, default salt, the same verifier SHA-256) is not re-run: its
# cost is taken from that report, keyed on the file's SHA-256, as the public 33.94 notebooks do. The chemistry is
# always verified here (seconds per set) and again under SECOND_SALT. The optimizers that act on the submitted files
# run on short budgets (FAST_STAGE_MINUTES below); the GPU stages, the Tony build and the Atlas screens are off. When no trusted file
# is attached for a task, that task falls back to the full search below. FAST = False restores the full pipeline.
FAST = os.environ.get('VQCC_FAST', '1') != '0'   # VQCC_FAST=0 for the full pipeline
# FAST also gives every attached dqi file WITHOUT a published run (a newer public archive, say) one full official check
# (~7 min each); it can replace a leaderboard-confirmed file only on its mean cost over SALT + DQI_EXTRA_SALTS.
FAST_VERIFY_UNTRUSTED_DQI = True
# A trusted report counts only if this session's verifier is byte-identical to the one that produced it.
TRUSTED_VERIFIER_SHA = {
    'invsqrt': ('invsqrt/verify_submission_invsqrt.py', 'ddef520dec6b68d1cf0a6f328ddd36d79eb84570b9192cf3f7acaf073f06733a'),
    'dqi': ('dqi/verify_submission_dqi.py', 'f14274bc0943fb9769ddb01131be6063191a15009fe1caf1d4bdd9fd25194e65'),
}
TRUSTED = {   # sha256 -> the published full official result
    '064a11bfb481ac0cfb3edc58b718b83d3b5194c1b5b1aaff5d2207570f2d6beb': dict(
        task='invsqrt', score=58597.438634510036, num_qubits=36, toffoli_count=1388.655630994188,
        verified_shots=200540928, note='lijiancheng123 V30 inverse; full run in Atakan Aldemir V12 (verifier ddef520d)'),
    '8cc4841a1d999a3699f7d94ea2d53d529ba471c0891ceec9b8a76c24bd14f331': dict(
        task='dqi', score=304591841522.0662, num_qubits=900, toffoli_count=315665.0637109375, verified_shots=102400,
        value_errors=0, phase_errors=0,
        note='Atakan Aldemir V12/V13 decoder; 0 failures under both of its salts; LB 33.93825 (verifier f14274bc)'),
    'f49a11922191ac96babec2aff5e42f61efa242c877b688cd8ce1cdfeb6e23170': dict(
        task='dqi', score=304509667136.71143, num_qubits=900, toffoli_count=315579.9019, verified_shots=102400,
        value_errors=0, phase_errors=0,
        note='Atakan Aldemir V2 phase-checks decoder; full run in goodpjw2008 kink and in our local check; LB 33.94667'),
    'a245d193675198e073675895a0bff2b2877d027625ad53ed8438a9f6113d5cb1': dict(
        task='dqi', score=304626614249.2581, num_qubits=900, verified_shots=102400, value_errors=0, phase_errors=0,
        note='J5/M15 decoder in V30; full run in V30 and in our Kaggle run; LB 33.93702'),
}
DQI_EXTRA_SALTS = ['-alt', 'x1']   # each extra check is a full dqi verify (~7 min on 4 cores)
FULL_VERIFY = True              # never False for a real submission

# ---- Stage 1: baseline parity (candidate pool) ----------------------------------------------------------------
# Prebuilt .kmb files from attached inputs are used unchanged only when this is True. Rules question: the host's
# milestone rule asks that the notebook contain the logic that generates its circuits, and winners must hand over
# reproducible code. The public 33.937 notebooks (lijiancheng123 V30, Kaliden Aiarys v7) state that a host
# clarification allows precompiled components for leaderboard evaluation. Turned on by the owner on 2026-12-23.
ALLOW_PREBUILT_BINARIES = True
# Extra attached folders scanned for invsqrt / dqi / dfthcsos sets. The OpenSalt inputs dataset holds the V30 and
# Kaliden v7 outputs (see its CREDITS.md and MANIFEST.json). 'auto' is the fallback when no listed folder is attached:
# it adds every attached input that holds a submission set, besides the competition, Atlas, Tony and Syed inputs.
# Readable .kmx sources are always assembled and screened; .kmb files only with ALLOW_PREBUILT_BINARIES.
OPENSALT_INPUTS = INPUT / 'datasets' / 'svanikkolli' / 'opensalt-inputs'   # /kaggle/input/datasets/svanikkolli/opensalt-inputs
# The top public set (Dec 24): Atakan Aldemir, "QCC: phase checks and shorter XOR networks" V2, leaderboard 33.94667.
# Its invsqrt is V30 byte for byte and its chemistry words equal V13's; its 15 loaders and dqi differ. The CRC-32 and
# size of each member come from the public refit notebook built on it. Its board draw is public, so a byte-identical
# dqi counts as leaderboard-confirmed (no extra salts), as LB_CONFIRMED does by SHA-256.
TOP_PUBLIC = dict(
    name='Atakan Aldemir phase-checks/shorter-XOR V2 (as kept by goodpjw2008)', lb=33.94667,
    # Atakan's notebook now holds a newer dqi (deb7a173, 1 failed shot in 3 salts on our Dec 24 run); the V2 files
    # (dqi f49a1192) are kept in goodpjw2008's notebook, which also has the 243,995,920.054 chemistry refit.
    roots=[INPUT / 'notebooks' / 'goodpjw2008' / 'qcc-past-the-one-norm-kink-lb-33-9466',
           INPUT / 'notebooks' / 'atakanaldemir' / 'qcc-phase-checks-and-shorter-xor-networks'],
    members={'dfthcsos/angle_k_0.kmb': (2469577496, 410400), 'dfthcsos/angle_k_1.kmb': (809339770, 420995),
             'dfthcsos/angle_k_2.kmb': (1892290317, 212976), 'dfthcsos/angle_k_3.kmb': (435709557, 219327),
             'dfthcsos/angle_k_4.kmb': (370784779, 214781), 'dfthcsos/angle_k_5.kmb': (1138630944, 433456),
             'dfthcsos/angle_k_6.kmb': (4257271410, 219686), 'dfthcsos/angle_k_7.kmb': (1047402055, 413909),
             'dfthcsos/angle_k_8.kmb': (666718500, 221483), 'dfthcsos/angle_k_9.kmb': (4250917826, 216466),
             'dfthcsos/angle_k_10.kmb': (3609291176, 216946), 'dfthcsos/angle_k_11.kmb': (4172671695, 430582),
             'dfthcsos/angle_k_12.kmb': (2416781741, 225358), 'dfthcsos/angle_k_13.kmb': (1332147964, 216032),
             'dfthcsos/angle_k_14.kmb': (1404824101, 214040), 'dfthcsos/submission.npz': (3650240020, 1855700),
             'dqi.kmb': (3089289650, 1002128979), 'invsqrt.kmb': (2897719935, 296736)})
EXTRA_CANDIDATE_ROOTS = [OPENSALT_INPUTS, *TOP_PUBLIC['roots'], 'auto']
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
    'chem_compile':      dict(on=True, minutes=5),    # Stage 2c: OpenSalt chem_compiler, cheapest exact loader per slot
    'invsqrt_optimize':  dict(on=True, minutes=30),   # Stage 3: peephole/MBU, qubit merge, rotation LP + drops
    'invsqrt_carry':     dict(on=True, minutes=15),   # Stage 3b: region / T-group phase resynthesis (0 found on 19ac00a3)
    'dqi_optimize':      dict(on=True, minutes=30),   # Stage 4: width, reverse-pass MBU, GF product census
    # Optional GPU search (torch; uses every visible GPU, CPU fallback). Research only: reports and checkpoints,
    # never a submission file. Set VQCC_NO_GPU=1 to force the CPU path.
    'gpu_chem_fit':      dict(on=True, minutes=20),   # integer coordinate descent on the chemistry two-body words
    'gpu_dqi_failsim':   dict(on=True, minutes=5),    # batched Berlekamp-Massey failure statistics, 102,400 shots
}
GPU_STAGES_ON_CPU = False       # the GPU stages are research reports; without CUDA they only burn the time budget
# FAST keeps every optimizer that works on the submitted files, on short budgets (each stage stops at its budget and
# the guard keeps a candidate only if the official verifier passes with a strictly lower cost). Off in FAST:
# dqi_optimize (it edits Tony Li's generator build, which FAST skips, never the winning dqi file) and the GPU stages
# (research reports, never a submission file).
FAST_STAGE_MINUTES = {'chem_optimize': 4, 'chem_weight_refit': 3, 'chem_compile': 2,
                      'invsqrt_optimize': 6, 'invsqrt_carry': 3}
if FAST:
    for _name, _cfg in STAGES.items():
        _cfg['on'] = _cfg['on'] and _name in FAST_STAGE_MINUTES
        _cfg['minutes'] = FAST_STAGE_MINUTES.get(_name, _cfg['minutes'])
    SECOND_SALT_TASKS = ('dfthcsos',)   # the trusted invsqrt/dqi reports already cover two salts (V12 audit)
CHECKPOINTS = Path(os.environ.get('VQCC_CHECKPOINTS', WORK / 'checkpoints'))   # long GPU jobs resume from here
os.environ['VQCC_CHECKPOINTS'] = str(CHECKPOINTS)
CHEM_REFIT_ROUNDS = 150

# ---- Time limit ------------------------------------------------------------------------------------------------
KAGGLE_LIMIT_MIN = 12 * 60      # Kaggle session limit
SAFETY_MARGIN_MIN = 45          # packaging, zip, slack
FINAL_VERIFY_RESERVE_MIN = 75   # full invsqrt (~15-60 min) + full dqi (~5-15 min) + chemistry at the end

REFERENCE_COSTS = {'invsqrt': 2076774.233715282, 'dqi': 24439474177519.598, 'dfthcsos': 3355599588.3155365}
PUBLIC_33_68 = {'invsqrt': 59875.75, 'dqi': 3.0497e11, 'dfthcsos': 244109870.0}   # the bar (from the brief)
# The 33.94 bar: Atakan Aldemir V13 (local 33.94354), full-verifier costs from its own output.
PUBLIC_BEST = {'invsqrt': 58597.438634510036, 'dqi': 304591841522.0662, 'dfthcsos': 243995920.2960325}
T0 = time.monotonic()
print('work dir:', WORK, '| cpus:', CPUS, '| workers:', WORKERS)
print('FAST mode:', FAST, '| stages:', {k: (v['on'], v['minutes']) for k, v in STAGES.items()})
