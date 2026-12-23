# RESEARCH_LOG

Living log of the first-principles research loop. Every number here was produced by a script in `experiments/`
run in the terminal (stdout quoted). Earlier work is in `docs/` (see `docs/next_gains.md` for the ranked list
of mechanisms already killed). This log does not repeat it.

Environment: Apple M5, 10 cores, 16 GB RAM. Python with kickmix 1.0 (PyPI wheel):
`/private/tmp/claude-501/s/366890145034/scratchpad/venv/bin/python` (session scratch; `tools/setup_local.sh .venv`
rebuilds an equivalent venv). `.venv` does not exist in the repo yet.

---

## Session 1 (2026-12-22): target and goal

The target and goal placeholders in the request were empty. Chosen goal: **raise the verified competition score**
(geometric mean of `reference_cost / cost` over the three tasks; 1% on one task = +0.113 points at our 33.62).

### Step 1: Probe

Verifier facts (read from source in `data/competition/verifiers`):

- invsqrt: `cost = Q * (mean executed Toffoli-like + T/4)`, rotations cost `0.56 log2(1/eps) + 5.3` T each,
  `eps = pi * min_margin / 2^64 / n_rot` (mean executed rotations). Gates under a classical condition count only
  when they run.
- dqi: `R(eps_plus) * Q^2 * T`, `eps_plus` is the Clopper-Pearson bound at delta = 2^-128. With 0 failures in
  102,400 shots R = 1.19 is fixed, so it is not a lever.
- dfthcsos: `lambda_eff * T * Q`. Heuristic part from `SpinFreeData_V1`. Probe of nearby shapes
  (`heuristic_costs`): (9,127,45) gives T_h 6,422 and Q_h 370. (9,126,45) saves only 2 Toffolis. C = 44 saves 81 T, but the
  brief already measured +5 mHa error_2 per dropped column at frozen words. **Chemistry has no new lever
  from the cost model.**

invsqrt circuit (Atlas 19ac00a3, 36 qubits). Profile by `experiments/exp_00_profile.py` (stride 31, 101,080 x):

```
{"circuit": "19ac00a3612d.kmx", "ops": 35426, "qubits": 36, "toff_mean": 1433.265, "toff_static": 1762, ...}
{"circuit": "q33_ref.kmx", "ops": 33257, "qubits": 36, "toff_mean": 1408.131, "toff_static": 1545, ...}
```

Segment costs (Toffolis/shot):

| segment | ops | mean | static | note |
|---|---|---|---|---|
| forward | 0-10151 | 622.50 | 623 | every Toffoli unconditional; carries erased by HMR, phases **deferred** to the uncompute |
| window | 10151-11620 | 87.00 | 89 | 33 rotations + division; 6 CSWAP (ctrl q32) before and their 6 mirrors after |
| uncompute head | 11620-12230 | 34.50 | 35 | |
| adders A1-A4 | 12230-12940 | 29.49 | 36 | |
| adders A5-A18 | 12940-21110 | 143.51 | 336 | 14 x 10.25; nested 1/2, 1/8 fix-up branches |
| adders B1-B4 | 21300-23690 | ~29.6 | 83 | |
| tail | 23690-35426 | 472.63 | 543 | 28 CSWAP un-normalisation; 9 normalisation flags erased by HMR at 0.5 each |

Mechanism found by reading the forward adder (ops 8518-8586) against its uncompute (ops 12976-13300):
the forward ripple adder keeps only 2 carry slots (q22/q27) and erases each carry by HMR **without paying**
its phase. The phase `(-1)^{m c_i}` is paid in the uncompute (`Z q34 if b438`) at the moment the uncompute
recomputes the same carry. The uncompute's own erasures have no later chance to be paid. That is the
+3.25/adder nested fix-up overhead (DP-optimal for 3 slots: `tools/invsqrt_adder_dp.py`).

Liveness (`experiments/lib_trace.py`, stride 7): **no qubit is zero for the whole span of any adder**
(A5-A18, B1, B2, B3, B4). Untouched in A5-A18: only q28/q32/q33 (the 3-bit normalisation shift).

Rejected after the probe, before any experiment:

- *MBU of the comparison bit in the uncompute adders* (clear the bit by HMR, pay `(-1)^{m cmp}` with a phase comparator
  at probability 1/2). It fails because these are in-place adders `b += a`. Un-adding needs every carry to restore the
  sum bits, so the chain is recomputed anyway.
- *Compose the 28 tail CSWAPs into fewer transpositions.* The control qubit q23 is re-encoded by CX between each
  CSWAP group, so every group has a different control (barrel shifter). Nothing composes.
- *Trading arithmetic precision for Toffolis.* min margin 5.88e7 units is 9.5% of tol(max_x) = 6.21e8 units. The
  smallest rotation weight (2^-36 turn = 2.7e8 units) is already larger than the margin.

### Step 2: Theorize (3 hypotheses)

- **H1: classical-condition strengthening.** A Toffoli-like gate costs only when it runs. If, on every shot where
  the gate acts non-trivially (product `c1 c2 act`, `c1 c2 c3 act`, or `c (a xor b) act`), some classical bit `b` that is
  already known is 1 (or 0), then adding that condition is exact and lowers the mean count. The existing peephole
  only uses global facts (a control that is constant on all shots), never facts that hold given a classical bit. Expected: small
  (the hand-written fix-up code is already branchy), but exact and generic.
- **H2: joint-support slot freeing.** A 4th clean carry slot over A5-A18 is worth ≤ 0.75 x 14 = 10.5 Toffolis/shot
  (DP: 10.25 → 9.5 per N=7 adder). The prior "35-qubit" study only tested whether one qubit is a *function* of
  the others. A weaker, sufficient condition: some k idle qubits whose joint support has ≤ 2^(k-1) values can be
  re-encoded into k-1 qubits by a small reversible circuit. Test: the joint support of idle subsets over the span.
- **H3: B-adder schedule gap.** Measured B1-B4 = 8.874 + 7.251 + 5.75 + 4.25 = 26.125 against the 3-slot DP
  optimum 8.5 + 7.0 + 5.5 + 4.0 = 25.0. So 1.125 Toffolis/shot (+40 cost units) is lost to scheduling, not to the
  slot count. Find out why from the gates and re-schedule.

### Step 3: Experiments

#### exp_01: H1 classical-condition strengthening → **killed (0 structural candidates)**

`python experiments/exp_01_condition_strengthen.py <19ac00a3> STRIDE SEED`

| run | candidates | "saving" | verdict |
|---|---|---|---|
| stride 31, seed 0 (101k x) | 33 | 16.47 Toffolis/shot | every hit acts on 1-6 shots: chance matches |
| stride 1, seed 0 (3.13M x) | 9 | 4.51 | same gates, different bits |
| stride 1, seed 1 | 10 | 5.01 | same gates, different bits again |

Every surviving candidate is a gate that is non-trivial on 1-12 of 3,133,452 inputs (for example op 10133
`CCX q18 q15 q19`: 1 input). With ~2,000 random bits a chance match is certain, and the bit changes with the seed.
**No Toffoli has a structural classical condition left to add.** The hand-written fix-up code is already
fully conditioned.

Side result kept for Step 4: **some unconditional Toffolis do work for almost no inputs.** They are edge-case gates
that cost 1 Toffoli/shot each.

#### exp_02: H2 joint-support slot freeing → **killed**

`python experiments/exp_02_joint_support.py <19ac00a3> 7` (447k x, 4 min)

- Qubits frozen for ≥ 2 adders (1,174 ops) inside A5-A18: q0-q5, q8-q14, q23-q26, q28-q33, q35 over sub-stretches.
  Only q28/q32/q33 are frozen across the whole span.
- 30,251 subsets of 2-6 frozen qubits with a common stretch ≥ 1,174 ops: **0 compressible**. The tightest is
  {q8, q9, q28, q32, q33}, ops 12940-14666, with 31 of 32 joint values, so it is one pattern short of incompressible.
- So no idle set can be re-encoded to free a 4th carry slot. This agrees with the earlier "35 qubits" result and is a
  stronger statement: no small group compresses either, not just no single qubit.

#### exp_03: H3 B-adder schedule gap → **killed (the B adders are exactly at the branch-wise optimum)**

`python experiments/exp_03_badder_branches.py <19ac00a3>` (all x). Each B adder runs in one of two complementary
classical branches (p = 1/2 each):

- branch "data": the carry-out is written into a data qubit. DP `clean(N, 3, top)` = 4.0 / 5.5 / 7.0 / 8.5 for N = 3..6;
- branch "phase": the carry-out goes into a 4th temporary that also feeds phases. DP `clean(N+1, 3, no top)` = 4.5 / 6.0 / 7.5 / 9.25.

| adder | N | measured | branch-mix DP |
|---|---|---|---|
| B2 | 5 | 7.2509 | 7.25 |
| B4 | 3 | 4.2503 | 4.25 |
| B1, B3 | 6, 4 | 8.874, 5.75 (exact extents from docs/stage_invsqrt_adder.md) | 8.875, 5.75 |

So the 1.125/shot "gap" was a modelling error in H3: the phase branch has one more live value. Freeing it would be
worth exactly 1.125 Toffolis/shot (40.5 cost units). See exp_04 for why it cannot be freed.

### Step 4: Synthesize and mutate

The only mechanism with a priced prize was H3's: a temporary whose value only feeds phases needs no qubit, because
`Z s → CZ a b` (0 Toffolis) and `CZ s y → CCZ a b y` (1).

#### exp_04: phase-only temporaries → **0 gain**

`python experiments/exp_04_phase_only_temps.py <19ac00a3>`:
`{"candidates": 11, "z_only": 0, "z_only_toffoli": 0, "one_cz": 11, "multi_cz": 0}`.
All 11 are `CCX; CZ; HMR` = one CCZ already (the 9 normalisation-flag erasures at ops 35324-35412, plus 24013 and 24214).
None is Z-only (that would have been a free Toffoli). In the B adders the phase-branch carry-out is **not** phase-only:
`CX q34 q30` (op 23628) XORs it into data q30, and the phase term `t · q30_old` needs t and the old q30 together. Making
it slot-free costs one extra CCZ (5.0 against 4.5 now), so it does not pay.

#### exp_05: rare-path gates (from exp_01's side result) → **0 deletable; locates part of the public gap**

`python experiments/exp_05_rare_gates.py <19ac00a3> 64` (all x, 3 min):

- Toffoli-like gates by the number of inputs on which they act non-trivially: 48 never run (0 cost);
  **21 act on ≤ 64 inputs (20.5 Toffolis/shot)**; 22 act on 65-3,133 inputs (22.0/shot); 298 on ≤ 10% (114.5); 1,373 on more (1,276.3).
- Deleting any one of the 21 rarest fails the exact model (x not restored or phase wrong).
- **All 43 rare gates serve only x ≤ 4095 (x < 2^12, 0.13% of inputs).** Ops 94-184 are a cascade of
  `[x < 2^k]` flags, k = 12..2, one Toffoli each, every shot. Small-x normalisation costs ~42.5 Toffolis/shot (3% of
  invsqrt, ~0.3 points if it were free).
- Same breakdown on the public q33 reference (design reference only):

  | Toffolis/shot by input class | ours | q33 | difference |
  |---|---|---|---|
  | acts on ≤ 4,095 inputs (x < 2^12 paths) | 47.50 | 40.00 | **−7.5** |
  | 0.13% to 1% | 21.38 | 24.50 | +3.1 |
  | 1% to 10% | 88.13 | 79.13 | −9.0 |
  | > 10% | 1,276.26 | 1,264.50 | −11.8 |
  | total | 1,433.26 | 1,408.13 | −25.1 |

  This is new information. About 30% of the public circuit's advantage (7.5 of 25.1) is in its handling of small x,
  not in the carry or uncompute structure that earlier sessions looked at.

### Step 5: Productionize

**No circuit change survived, so nothing in the notebook or `src/` changes.** The projected score stays 33.62274
(invsqrt 60,127.79, dqi 3.050416e11, dfthcsos 244,296,642.6). Every candidate was rejected by the exact model before
any official verifier run was needed.

The reusable logic is consolidated into **`tools/invsqrt_audit.py`** (analysis only, documented, JSON output), with
`tests/test_invsqrt_audit.py` (3 tests, 2.4 s). The scratch `experiments/` scripts were deleted. Mapping:

| experiment | now | reproduced after the refactor (stdout) |
|---|---|---|
| exp_00 / exp_05 class split | `invsqrt_audit.py classes` | ours `{"acts on <= 4095 inputs": 47.5, "0.13%-1%": 21.376, "1%-10%": 88.125, ">10%": 1276.256}`; q33 40.001 / 24.5 / 79.129 / 1264.5 |
| exp_01 | `invsqrt_audit.py conditions` | stride 31: `{"candidates": 33, "total_saving": 16.4689}` (all chance matches, as above) |
| exp_04 | `invsqrt_audit.py phase-temps` | `{"candidates": 11, "z_only": 0, "free_toffoli": 0}` |
| exp_05 | `invsqrt_audit.py rare` | `{"tested": 21, "deletable": []}` (3.5 min) |
| exp_02, exp_03 | not kept (one-off probes) | method and numbers above |

`pytest tests/test_invsqrt_audit.py tests/test_stage_invsqrt.py`: 12 passed.

### Final architecture and where the next gain is

Ranked by what this session measured:

1. **Small-x normalisation (new lead).** 47.5 Toffolis/shot serve only x ≤ 4095; q33 does it in 40.0. A dedicated
   rewrite of the `[x < 2^k]` cascade (ops 94-184) and of the small-x branches in the window (ops 9111-11587) is worth
   up to 7.5 Toffolis/shot (+0.05) at parity with q33, and more if done better. Start with
   `invsqrt_audit.py classes` on any rewrite.
2. The carry/uncompute structure (the other ~18 of q33's 25.1) stays a design job (docs/next_gains.md #1b).
3. Killed this session, do not retry: classical-condition strengthening, joint-support slot freeing (30,251 subsets),
   B-adder rescheduling (exactly branch-optimal), phase-only temporaries, single rare-gate deletion, MBU of the
   comparison bit in the uncompute adders, composing the tail CSWAPs.

## Session 2 (Dec 23): the 33.937 public pair

**Question.** Why do lijiancheng123 V30 (LB 33.93702) and Kaliden Aiarys v7 (33.93699) beat our 33.62274, and can
OpenSalt beat them?

**Inputs checked** (outputs downloaded by the owner; hashes checked against the notebooks' own printouts):

| file set | invsqrt (screen, 3.13M shots) | dqi | dfthcsos | projected |
|---|---|---|---|---|
| V30 output (zip 1dbcfa07…) | 064a11bf… 58,597.35; 36 q, 1,388.654 Tof/shot, T 5.50, 33 rot, eps 2.3043e-13 | a245d193… (J5/M15) | npz 0fd9ad9c… 244,109,795.18 | 33.93698 |
| Kaliden v7 output | 6e597114… 58,597.40 (same circuit, Cliffords cancelled) | a245d193… | npz 8d34195e… 244,109,794.94 | 33.93698 |
| archive.zip (unknown notebook) | d7c2b757… 59,153.36, 1,405.25 Tof/shot | a245d193… | 8d34195e… | 33.83033 |
| QCC dataset | 9ac50386… 108,560 (63 qubits) | 569863ae… 4.950e11 (883 q) | 424,162,731 | worse on every task |

**Why they score higher.** All of it is invsqrt: 1,388.65 Toffolis/shot against our 1,433.26 at the same 36 qubits and
33 rotations (−3.1% Toffolis, −2.55% cost). dqi and chemistry are the public J5/M15 files that the 33.805 build
already used. Lineage of the circuit: maoxin123 R24 (e10da383…) + Atakan Aldemir V6's nine-product recovery on a
fourth carry wire → 37aef119… (59,249.1) → V30's patch list (DIV2 product reuse from areebbb v47, the 7-bit threshold
code with its subspace DP, eleven products plus a conditional CCZ, merged conditional additions, LP-fitted angles) →
064a11bf…. Kaliden v7 only removes Cliffords and refits angles (+0.00002).

**Our tools on V30 / J5** (all exact, all legal x):

* invsqrt_optimize (peephole, merge, rot LP): 0 rewrites; 36 → 36 qubits; rot refit +1 margin unit (no gain);
  dropping rotation #16 infeasible.
* audit classes: small-x Toffolis 36.03/shot (ours 47.5, q33 40.0): V30 already beats the old lead.
* audit phase-temps: 0 candidates. audit rare (≤ 4096 inputs): 50 tested, 0 deletable.
* audit conditions, seeds 1 and 2: 9 and 10 hits, 0 stable across seeds (chance matches on 1-3 shots).
* chem_optimize on the J5 set: 0 peephole savings on all 15 loaders, no pool swaps.

**Where the residue is.** About 25 Toffolis/shot (ops 12111-13358) run around the rotation block for small x only; six
of them (ops 12320-12385, 13317-13358) act only for x ∈ {1, 2, 3}. They already use measurement-based uncompute and
reuse one measured bit for both halves (b345). Removing them needs a redesign of the small-x branch: up to 216 cost
units (0.37%, about +0.04) if all six went, which would put a build above 33.937. Not attempted this session.

**Result.** No circuit beats V30. The notebook now reaches parity: it auto-discovers attached notebook outputs, runs
every guarded stage on them and takes the cheapest verified file per task (V30's invsqrt + Kaliden's chemistry + the
J5 dqi; projected 33.93698 with the local default salt, the same formula that gives V30 33.93698).

### Session 2b: how the leaders gain (pattern study)

Cost split along the R24 → V30 line (cost = Q·(Tof + (T + rotT)/4), Q = 36, 33 rotations):

| step | cost | Toffoli part | T part | rotation part |
|---|---|---|---|---|
| R24 (maoxin123) | 59,321.10 | | | |
| 37aef119 (+4th carry wire, V6 recovery) | 59,249.14 | | | |
| d7c2b757 (archive) | 59,153.36 | −67.5 | 0 | −28.3 (margin) |
| 064a11bf V30 | 58,597.44 | −597.4 | +40.5 (T 1 → 5.5) | +1.0 |

Profile (stride-7 exact simulation): static Toffolis ours 1,762 / archive 1,744 / V30 1,543; per shot 1,433.3 / 1,405.3
/ 1,388.7; classically gated Toffolis 466 / 476 / 248. V30 deletes 201 static gates for 16.6 per shot: it removes
whole branches and spends T gates (cheap: 1/4) to do it. Marginal values at V30: 1 Toffoli/shot = +0.0070 score,
one rotation = +0.050, doubling the margin = +0.032.

Pattern in the V24-V30 changelog: each version rewrites one block by its meaning (what the block computes), not by
gate pattern: products shared between lanes, a threshold code found by a DP over GF(2) subspaces of indicator bits,
restorations conditioned on measured bits, a change of basis around a conditional CCZ. Then the 33 angles are LP-refit
and the result is checked symbolically on all 3,133,452 inputs with every HMR outcome as a formal variable. Our
optimizer only matches gate patterns on a frozen circuit and checks with random measurement outcomes, which is the
same set of tools that also found nothing in the public tracker github.com/AustenLynn/kaggle-vqcc.

### Session 2c: the dqi failure lottery (measured)

The dqi score is R(eps_plus) x Q^2 x T, where eps_plus is the Clopper-Pearson bound (delta = 2^-128) on the failed
shots among 102,400 drawn from a seed of SHA-256(file) + salt. R = 1.1913 at 0 failures and grows about 0.45% per
failure (1.1967 at 1, 1.2014 at 2): one failed shot costs about 0.05 points, as much as 7.5 invsqrt Toffolis per shot.
The J5 dqi (a245d193), official verifier:

| salt | failed shots | cost |
|---|---|---|
| default | 0 | 3.046266e11 |
| -alt | 1 | 3.060236e11 |
| x1 | 1 | 3.060232e11 |

Toffolis per shot barely move (315,698.6 to 315,701.1); the failure count decides the score. The default draw is the
lucky one. Our dqi.kmb is byte-identical to V30's, so on the leaderboard it gets the same draw that gave V30
33.93702. Never change the dqi file's bytes without re-checking: any change redraws the test.

### Session 3 (Dec 23): into the notebook

**dqi lottery in the notebook.** Cells 01/10/41/42/62 now rank dqi files by expected leaderboard cost:
`LB_CONFIRMED` pins the J5 dqi a245d193… (its public draw gave V30 33.93702), any other file is the mean over
`SALT + DQI_EXTRA_SALTS` (`-alt`, `x1`), a file failing any salt is rejected, and the extra checks are skipped when
even a 0-failure draw of a file could not beat the confirmed one. The dqi_optimize guard uses the same expected cost.
`RESULTS['dqi']['score']` stays the verifier's own default-salt number; the summary prints the expected one.
4 new tests (tests/test_notebook_framework.py), 81 passed.

**V30's x = 1, 2, 3 Toffolis (ops 12320, 12364, 12385, 13317, 13339, 13358), exact on all 3,133,452 x, 2 seeds.**
Every one writes into a target that is 0 on every shot (a clean AND), and no control implies the other (12320:
a = 1 on 15 shots, b = 1 on 1,568,020, both on 3), so none is a disguised CNOT. Structure: a flag q19 (x in
{1, 2, 3}) is built before the rotation block (12320) and again after it (13317), each time followed by two ANDs with
data bits that tell x = 1, 2, 3 apart. Keeping the flag alive across the block would save the rebuild (1 Toffoli/shot,
+0.007), but the only qubits untouched there (15, 27, 29) hold live data: no clean wire, and a dirty wire cannot
store the flag without losing its own value. Ruled out at this level; a redesign has to change the block itself.

**dqi: mirror the forward instead of the shipped reverse (killed, Dec 23).** Idea: the reverse executes 144.9k
Toffolis against the forward's 126.6k, so replace it by a gate-by-gate inverse of the forward (fresh ANDs erased by
HMR in the mirror, HMR erasures turned back into recomputes) for an expected 0.94x dqi (+0.66 points).
Map of the J5 dqi (a245d193, 211,965,860 KMX lines): classical gauge prep to line ~131.0M; forward 131.0M-147.42M
(126,507 CCX, 19,125 HMR, 0 CCZ, only 243 conditioned CZ); position loop 147.73M-173.60M (4,026 x (10 CCX + 1 CCZ),
classically conditioned SWAPs on q896); post-loop 173.63M-end (2,375 CCZ, 3 more classical phases).
`analyze_f.py` (scratchpad/mirror) priced the mirror: of the forward's 19,125 HMRs only 6,006 erase a value whose
inputs are unchanged at erase time (1 CCX each to recompute); **13,119 erase in-place data whose inputs have moved
on (107,361 CCX of history)**. The forward is cheap because it measures those out and leaves their phase debt to the
reverse. Naive mirror = 231,936 Toffolis against the shipped 144.9k. The asymmetry is by design, not slack.

**invsqrt on 35 qubits (killed for V30 as built, Dec 23).** Exact occupancy on all 3,133,452 x
(`stage_invsqrt.occupancy`): 5,125 ops have all 36 qubits occupied, in **333 separate windows**, mostly 7-17 ops
long, one per adder (Gidney-style ripple carries on q22..q35 peak at the top carry, e.g. ops 2117-2129). In 4,192
of 4,346 sampled full-live ops the 36 values are linearly independent (rank incl. constant), so no free CNOT
compression. Replaying a spilled value's own gates never works (every value is built in place from inputs that
change later). Rebuilding a spilled value as XOR(a_i*b_i) + linear from the qubits present (scratchpad
`q35/quad2.py`) covers 89 of 333 windows at 1 Toffoli each (86 Toffolis) and none of the other 244. Break-even
for one qubit is ~46 Toffolis/shot (36 x 1628 = 35 x (1628 + 46)). A 35-qubit invsqrt needs a different
arithmetic design (narrower registers or fewer carry slots in every adder), not a pass over V30.

**dqi width (open, Dec 23).** One qubit is worth ~0.22% (~700 Toffolis/shot). During the whole position loop
(lines 147.42M-173.63M) 50 qubits are never touched; 48 of them hold data (q48-71 = S4,S5 words, q816-827 = S68,
and q843 844 848 858 859 870 871 875 882 883 890 895), 2 are |0> (q687, q688). So the loop itself needs only 850.
That does not lower Q, which is the maximum over all stages (900 in the forward and the reverse too). A width cut
needs every stage's peak lowered; next step is a full occupancy timeline of the forward and the reverse.

**invsqrt 35-qubit redesign: priced from the leaders' own adder builder (killed, Dec 23).** The pasted R24
"fourth carry wire" notebook shows the knob: each ripple adder holds its carries on a small set of work wires
(`ws = [32, 34, 35, 33]`) and, when it runs out, erases carries early by HMR and rebuilds them in the reverse only
under the measurement flag (about 0.5 Toffoli each). With 4 wires an adder of top t loses t - 4 carries
(plan {5: [2], 6: [2, 4], 7: [1, 3, 5]}); with 3 wires it loses one more, and at t = 7 the losses become
adjacent, so rebuilds chain. Estimated +0.5 to +1.0 Toffoli per adder. Measured anchor: giving 16 adders a
fourth wire (by borrowing q33 and rebuilding it with 9 products) saved a net 2.0 Toffolis/shot (59,321.10 to
59,249.14), i.e. about 0.4 per adder after the rebuild. V30 has about 1,261 HMRs, mostly carries, so on the order
of 150-200 adders; every one peaks at 36. One fewer wire everywhere: about 80-200 Toffolis/shot against the
46 that one qubit pays for. Net effect -0.1 to -0.6 points. The public builders, who trade wires for Toffolis
routinely, all stay at 36 for this reason.

**dqi helper-qubit map (Dec 23).** One bit-packed simulation of the J5 dqi on 64 verifier shots
(scratchpad `rolemap/rolemap.py`, 4 min; every helper ends at |0>). Results (`analyse.py`, `winops.py`):
- Live count reaches 900 in **833 windows** (2.2M lines: 412 in the forward, 421 after the loop; the loop peaks at
  898). Lines at >= 899: 2.3M, >= 895: 4.5M, >= 890: 6.1M, **>= 880: 36.5M**, >= 870: 59.3M (of ~81M quantum lines).
- Windows are short (median 71 lines). 381 contain no Toffoli (CNOT-only shuffles), 127 hold one, and about 280
  are GF multiply blocks (25 to 50+ CCX). The blocks are already temp-free: each product is folded into its
  output bits by CX-CCX-CX on the target word, without a fresh temporary.
- The 60 helpers are five 12-bit words (q840-899). They are not scratch: 350 of their value lifetimes last more than
  1M lines (108 last more than 10M). The decoder's persistent state (remainder and cofactor polynomials, quotient
  and lead words) is about 860-880 qubits through most of the circuit; short-lived values only add the last 20-40.
- So: 900 -> 880 needs a smaller persistent state (an algorithm change). 900 -> about 890 means squeezing
  temporaries in 6.1M lines (~280 multiply blocks plus ~550 shuffle windows), worth at most (890/900)^2 = 0.978x
  (+0.25 points) if it costs under ~7k Toffolis/shot. Every window is covered by some idle data qubit (e.g. S68 is
  untouched across 131.37M-138.69M), but rebuilding a polynomial coefficient is a multiply chain, not a cheap gate.

**dqi squeeze to ~890 qubits (killed, Dec 23).** Two further passes over the J5 dqi:
- Lifetime kinds (64 shots, `rolemap2.py` + `squeeze.py`): short CNOT-only values cannot cover the excess in
  ~1.0M lines even for Q = 899 (1.23M lines for Q = 890); there the excess is held by Toffoli-written values.
- GF(2) rank at crowded moments (2,048 shots, 3,252 snapshots, `rolemap3.py` + `rank.py`, 200 analysed): many
  moments carry 15-20 qubits that are exact XORs of other live qubits (free to zero with CNOTs), but **59 of 200
  sampled crowded moments (21 forward, 38 after the loop) still sit at 899-900 after removing every linear
  dependency**: their 900 values are linearly independent. Freeing even one qubit there needs a nonlinear rebuild
  (>= 1 Toffoli, in practice a multiply chain) at each of several hundred such moments, against a budget of
  ~700 Toffolis per qubit for the whole circuit. Q = 890 would need ten such qubits. Not worth doing.

**GF(2^12) multiply below 42 Toffolis: fast search (stopped, Dec 23).** Budget kept to minutes on 10 cores.
Scratchpad `flip/`: exported the checked rank-42 (GF(8)^4) and rank-45 (GF(16)^3, GF(64)^2) formulas from
`track_dqi_ideas.py`.
- Flip graph (Kauers-Moosbauer: flips, merges, plus transitions; `flip.c`): from the rank-42/45 formulas it barely
  moves (evaluation formulas have almost no shared factors). From the 144-term schoolbook formula, 8 x 90 s reached
  114-127 only.
- Symmetric-rank annealing (`anneal.c`: r masks u with span{u u^T} covering the 12 slice matrices, 2M moves/s):
  calibration on fields with known exact ranks fails badly: GF(2^6) needs 18 against the known 15, GF(2^8) is not
  solved even at 28 against the known 24. A search that is ~20% above optimum on small fields has no chance of
  beating the 42 construction at n = 12.
- Conclusion: a sub-42 formula, if one exists, needs the exhaustive/SAT machinery of Barbulescu et al. and Covanov
  plus CPU-weeks; 42 is also the best published value (Ballet et al. 2020). Not pursued further.

## Session 4 (2026-12-23): Atakan Aldemir V13 folded in; FAST mode (hours -> ~10-20 min)

* V13 (local 33.94354) = V30 inverse 064a11bf (unchanged) + dqi 8cc4841a (maoxin123 M15/M28/M15 recompiled; V12 LB
  33.93825 = its default draw, 0 failures under both its salts) + chemistry = V30's set with angle_k_0/1/7 from
  Lavrentev V22 (-1 CCX each). V30's table is already V22's fitted table (0fd9ad9c), rebuilt here from V13's
  embedded gaps + the V30 npz. Local official verifier on the new chemistry: PASS 243,995,920.30, T 12,856, 7 s.
  Shipped as kaggle_upload/opensalt-inputs/v13_chem (10 MB). The 1 GB decoder comes from attaching V13's output.
* Projected: 33.94355 with the V13 decoder attached, 33.94226 with V30's a245d193 (was 33.93698).
* Runtime: the 145-min Kaggle run spent 42 min screening invsqrt, 18 on invsqrt stages, 20 on the full invsqrt run,
  19 on dqi checks, 20 on CPU GPU-stages, 8 on second salt. FAST (default) trusts files whose full official run is
  public (TRUSTED, keyed on SHA-256, as V13 does), verifies only chemistry (default + second salt), turns stages off and
  defers Tony/Atlas to tasks with no trusted file. VQCC_FAST=0 restores the full pipeline.
* Fixes: every attached notebook output is now scanned (the 'auto' roots used to be ignored once opensalt-inputs was
  attached, so a V13 output would have been missed); NOTICE files up to 16 MB travel with the credits (V13's is 1.4 MB);
  file hashes cached; glue test pinned to the full path and GPU-on-CPU; new FAST dry-run test. 90 passed, 2 skipped.
* Pre-run hardening: trusted reports count only if this session's verifier SHA-256 matches (ddef520d / f14274bc, the
  ones behind V12's reports; ours match); the run plan (roots, trusted files per task, skipped files, chemistry sets)
  prints before any long step; Atlas/Tony are optional in FAST. Local end-to-end FAST run on a Kaggle-shaped input tree
  (opensalt-inputs + a stand-in V13 notebook output): 0.5 min, real chemistry verifier, 18-file zip, 33.94226 with the
  stand-in decoder. 90 passed, 2 skipped.
