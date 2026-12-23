# OpenSalt VQCC: best-of-portfolio build, guarded optimizer stages, verify and package

Google Quantum AI, *Verifiable Quantum Circuit Compilation*. This notebook builds every candidate circuit we have
source for. It scores each one with the **unchanged official verifiers** and keeps the cheapest passing circuit per
task. It then runs the OpenSalt optimizer stages, verifies the final three at the **full official shot count**, and
writes `/kaggle/working/submission.zip`.

Score = geometric mean over the three tasks of `reference_cost / cost`. The bar is the public 33.937 pair
(lijiancheng123 V30, LB 33.93702; Kaliden Aiarys v7, 33.93699 projected). Attach their outputs and this notebook
takes the cheapest verified file per task from them (V30's invsqrt, Kaliden's refitted chemistry, the shared J5 dqi)
and runs every OpenSalt stage on top.

| Stage | Task | What it does | Measured locally (Dec 21-22) | Expected gain |
|---|---|---|---|---|
| 1. Baseline parity | all | Candidate pool: Tony Li's generators, orecord's invsqrt generator, every Atlas invsqrt source of 37 qubits or fewer, the cheapest Atlas chemistry families × same-word factorizations, plus every attached notebook output (`EXTRA_CANDIDATE_ROOTS = ['auto']`; identical files are checked once). `.kmx` is assembled here; `.kmb` only with `ALLOW_PREBUILT_BINARIES` | Without attachments: the Atlas 33.62 frontier (invsqrt 60,128 / chemistry 244.30M / dqi 3.05e11). With V30 + Kaliden v7 attached (Dec 23): invsqrt 58,597.35 (36 qubits, 1,388.65 Toffolis/shot), dqi 3.046266e11, chemistry 244,109,794.94 → 33.93698 locally | The 33.937 parity |
| 2a. Chemistry optimize | dfthcsos | Swaps in cheaper loaders that load the same words (bit-exact on all 1,219 addresses); loader peephole; brot 7→6 and loader-count (J) probes, priced with λ×T×Q | Frontier: 0 removable Toffolis, cheapest loader already used at every k; brot 6 fails 20 mHa by ~200×; J break-even at best. Tony's build: −0.73% | 0 on the frontier (high confidence) |
| 2b. Chemistry weight refit | dfthcsos | orecord's fixed-word W/H2_I refit (λ is within 0.15% of its 46.79 floor) | — | ≤ 0.01% |
| 3. invsqrt optimize | invsqrt | Peephole (dead/implied Toffolis, uncomputes → HMR+CZ), merge of qubits with disjoint live ranges, LP re-fit of all rotation angles and rotation drops | 19ac00a3 and 13 other circuits: no change (angles already LP-optimal, 36 qubits all live at the peaks) | 0 on current candidates; useful on new inputs |
| 4. dqi optimize | dqi | Live-range qubit renaming (width), HMR+CZ for exact AND-uncomputes (reverse pass), census of GF product blocks | Tony's decoder: peak live 900 qubits, 0 exact uncomputes, all 12,140 fresh temporaries already erased by measurement | 0 on Tony's decoder |
| 5. Packaging | all | Format pre-flight, hash pinning, full-shot final verification, summary table with projected score | — | — |

**Guard.** Every stage runs through `guarded()`. A candidate replaces the winner only if the official verifier passes
and the cost strictly drops. A stage that fails or raises leaves the winner unchanged, and every stage's before/after
cost is logged to `reports/stage_log.json`. Switches and minute budgets are in the CONFIG cell. A stage is skipped if
running it would eat into the reserve for the final verification.

**Rules this notebook keeps.** Only the official verifiers decide. Every circuit is produced in this run from source
text or generator code. `ALLOW_PREBUILT_BINARIES` is on (the owner's decision, Dec 23):
attached `.kmb` files are used unchanged, as the 33.937 notebooks do under the host clarification they cite. Set it
to False for a build made only from source and generators (then the score falls back to about 33.62). Nothing resets
(R) garbage qubits: every R in the chosen dqi decoder was checked to act on a qubit already in |0> (instrumented on
256 shots). The archive holds exactly `invsqrt.kmb`, `dqi.kmb` and `dfthcsos/{angle_k_0..n-1.kmb, submission.npz}`.
Every verified file is hash-bound to the archive.

**Runtime.** About 1 to 1.5 hours on a Kaggle machine with 4 CPU cores. kickmix and the verifiers are CPU-only, and
the chemistry fits run on CPU in float64, so the GPUs are not used. The competition kickmix is built for CPython 3.13;
on another kernel version the heavy steps run in a Python 3.13 subprocess.

**Inputs** (Add Input): `competitions/google-verifiable-quantum-circuit-compilation`,
`datasets/asteriospanoras/qcc-circuit-atlas`, `datasets/tonylica/quantum-ai-32-85306-task-generators`,
`datasets/syed3000/vqcc-own-circuit-portfolio` (optional), and the outputs of the notebooks **VQCC Private Review
V30** (lijiancheng123) and **VQCC 33.91789 | 529 Phase Blocks to 529 CZ Gates** v7 (Kaliden Aiarys). Any other attached
notebook output with a `submission.zip` is picked up too; its NOTICE / LICENSE / CREDITS files go to `credits/`.
