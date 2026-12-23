# OpenPeach VQCC: best-of-portfolio build, guarded optimizer stages, verify and package

Google Quantum AI, *Verifiable Quantum Circuit Compilation*. This notebook builds every candidate circuit we have
source for. It scores each one with the **unchanged official verifiers** and keeps the cheapest passing circuit per
task. It then runs the OpenPeach optimizer stages, verifies the final three at the **full official shot count**, and
writes `/kaggle/working/submission.zip`.

Score = geometric mean over the three tasks of `reference_cost / cost`. The public 33.68 build is the bar.

| Stage | Task | What it does | Measured locally (Dec 21-22) | Expected gain |
|---|---|---|---|---|
| 1. Baseline parity | all | Candidate pool: Tony Li's generators, orecord's invsqrt generator, every Atlas invsqrt source of 37 qubits or fewer, the cheapest Atlas chemistry families × same-word factorizations, plus any folder in `EXTRA_CANDIDATE_ROOTS`. `.kmx` is assembled here; `.kmb` only with `ALLOW_PREBUILT_BINARIES` | The pool reaches the Atlas 33.62 frontier (invsqrt 60,128 / chemistry 244.30M / dqi 3.05e11) | The 0.06 to 33.68 needs that build's invsqrt (−7 Toffolis) and chemistry loaders (−10 T): attach its output and list it in `EXTRA_CANDIDATE_ROOTS` |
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
text or generator code. Set `ALLOW_PREBUILT_BINARIES = True` only after checking that the competition rules allow
submitting attached `.kmb` files unchanged (the host's milestone rule asks for the generating logic). Nothing resets
(R) garbage qubits: every R in the chosen dqi decoder was checked to act on a qubit already in |0> (instrumented on
256 shots). The archive holds exactly `invsqrt.kmb`, `dqi.kmb` and `dfthcsos/{angle_k_0..n-1.kmb, submission.npz}`.
Every verified file is hash-bound to the archive.

**Runtime.** About 1 to 1.5 hours on a Kaggle machine with 4 CPU cores. kickmix and the verifiers are CPU-only, and
the chemistry fits run on CPU in float64, so the GPUs are not used. The competition kickmix is built for CPython 3.13;
on another kernel version the heavy steps run in a Python 3.13 subprocess.

**Inputs** (Add Input): `competitions/google-verifiable-quantum-circuit-compilation`,
`datasets/asteriospanoras/qcc-circuit-atlas`, `datasets/tonylica/quantum-ai-32-85306-task-generators`,
`datasets/syed3000/vqcc-own-circuit-portfolio` (optional), and optionally the output of the public 33.68 notebook for
Stage 1.
