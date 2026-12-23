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
