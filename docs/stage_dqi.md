# dqi stage: what was tried, what was measured

Base circuit: Tony Li's 32.85306 dqi package (Apache-2.0), built from source with his own `build.py`
functions (the D16 variant; it reuses Youich Wada's two-window and coset work). Assembling it reproduces
his release SHA-256 `4b572141…e77d52` with the macOS kickmix 1.0.0 wheel as well:
69,836,333 KMX lines, 900 qubits, 318,972 static Toffoli-like gates (CCX 312,254 + CCZ 6,718),
**316,059 mean executed Toffolis** on our 64-shot simulation, which matches the public figure. Its cost is about 3.05e11.

Code: `src/openpeach/stage_dqi.py`. Tests: `tests/test_stage_dqi.py` (12 tests, about 6 s).

**Summary: none of (a), (b) or (c) gives a sound saving on Tony's decoder. `cmd_dqi_optimize` returns
`{'changed': False}`, and the notebook should keep Tony's dqi.** The passes do work on circuits that
have slack. On the toy reference decoder (m=31, n=6, b=5), the MBU pass removes 225 Toffolis per shot
and the result passes the official verifier. The width pass shrinks a deliberately widened toy
decoder back to 160 qubits, and that also passes the verifier.

How we measured: we did not run the official verifier at full size, because no changed full-size
candidate existed. We used:
* chunked kickmix simulation of the assembled KMX, reading all 900 qubits every 1,000 lines on 64
  shots drawn from the verifier's distribution (`DV.sample_shots`);
* instrumented copies of the circuit, where a fresh flag qubit records a value at a chosen point
  (before every R, before or after every CCX);
* a symbolic GF(2) model, in which values are XOR-homomorphic 96-bit hashes and every distinct product
  gets a fresh symbol.

The analysis scripts are in `/private/tmp/claude-501/s/366890145034/scratchpad/dqi/work/`
(scratch; not part of the repo).

## R usage (the disqualification question)

* Tony's build has 40,741 `R` ops: 12,566 at top level and 28,175 inside `PUSH_CONDITION` blocks.
* We put a flag qubit on every R (`CX q flag` just before it) and checked the qubit's value when the R
  ran: **0 of 40,741 R ops acted on a non-|0> qubit**, on 64 and then 256 verifier-distributed shots.
  Tony's build uses R only to reset qubits that are already clean. It does not use R to throw away
  garbage.
* Nothing in this stage adds an R. The width pass treats a qubit as |0> only at the start of the
  circuit or straight after an unconditional R/HMR, so it relies on the existing Rs only where they
  are already proven clean resets.

## (a) Width: reduce 900 qubits toward 860–875

What we tried: live-range analysis of every qubit over the whole decoder, then optimal interval
colouring and renaming. That is `scan_segments`, `colour_segments` and `rewrite_qubits`, wrapped as
`cmd_dqi_compact_qubits` for any dqi .kmb or .kmx file.

* Layout: 840 syndrome qubits (S0..S69) plus 60 ancillas.
* **Sound static peak live count, where only R/HMR or the circuit start count as proven |0>: 900.**
  Every decoder stage reaches it. Peak by stage:
  * key equation: 900
  * field 1→2: 900
  * field-2 D16 site: 895
  * position loop / root-1330 phase: 900
  * root→field 3: 900
  * field 3→4: 900
  * field-4 D16 site: 899
  * decoder return: 900
* **Empirical floor:** the number of qubits holding a nonzero value in at least one of 64 shots, sampled
  every 1,000 lines, reaches 900.

  | Qubits busy (nonzero, or touched within 1,000 lines) | Decoder lines (of ~49.8M) |
  |---|---:|
  | All 900 | 4.36M |
  | ≥ 899 | 4.85M |
  | ≥ 890 | 12.6M |
  | ≥ 880 | 20.8M |
  | ≥ 870 | 31.1M |

  Mean busy count by stage:
  * key equation: 869
  * field 2 → root-1330: 884
  * root-1330 → field 3: 867
  * field 3 → 4: 881
  * decoder return: 875
* Conclusion: **renaming cannot remove a single qubit.** Getting to 875 means freeing 25 qubits over
  about 21M lines, across every stage. That needs algorithmic changes, such as measuring out a register
  and recomputing it later.
  * Break-even: 10 qubits are worth about 2.2%, or about 7,000 Toffolis per shot.
  * Recovered native assembly offers no clean place to make such a change.
  * This agrees with the earlier audit ("60 spare qubits, busy during the loop").
* Implemented: the generic, sound width pass. It is a no-op on Tony's build; the toy tests show it
  works on slack circuits, and it can be pointed at any other dqi candidate.
* Expected gain on Tony: **0**. Confidence: high.

## (b) Reverse (uncompute) pass no costlier than the forward pass

Executed Toffolis per shot by stage (64-shot simulation; chunk edges blur the stage boundaries by a
few gates):

| Stage | Toffolis per shot |
|---|---:|
| quantum_decoder_to_field_1 (forward key equation) | 90,687 |
| field_1_to_field_2 + D16 site | ~3,250 |
| field_2_to_root_1330_phase (position loop) | 76,947 |
| root_1330_phase_to_field_3 | 23,826 |
| field_3_to_field_4 + D16 sites | ~14,300 |
| decoder_return (reverse) | 106,756 |
| **Total** | **316,003** |

What we tried:
1. **Exact MBU uncompute.** `find_exact_uncomputes` searches for a CCX whose target holds exactly
   AND(controls), conditions included, which is the case where HMR plus a conditioned CZ could erase
   it with 0 Toffolis. It finds **0** in Tony's build. In the toy reference decoder it finds 225, and
   `apply_mbu` then passes the official verifier with 225 fewer Toffolis per shot.
2. **Why there are none.** The symbolic model sorts every CCX by what its target holds:

   | Pass | Target fresh (\|0>) | Target accumulates (already holds data) |
   |---|---:|---:|
   | Forward key equation | 3,343 | 87,327 |
   | Decoder return | 7,016 | 100,406 |

   All 12,140 fresh temporaries in the circuit are already erased by HMR, so Tony's build already
   applies MBU wherever it can. The reverse is more expensive because of in-place multiply-accumulates
   (`z ^= x·y` into registers that hold other data). Measurement cannot erase those, which confirms
   the audit ("uncompute by measurement impossible for the in-place reverse as a whole").
3. **Mirror pairs.** We searched for identical CCX triples with no write to any of the three qubits in
   between. There are only 10, all phase-fixup gates on data targets (conditioned on b49140). None can
   be erased.
4. **Empirical zero-after (rejected as unsound).**
   * 13,403 CCX leave their target |0> on 64 shots. Only 2,374 still do on 256 new shots, worth
     1,062 executed Toffolis per shot.
   * These are the deeper links of the 12-bit "register == 0" AND chains (`X; CCX; X` ladders ending
     in a CCZ, then HMR). Link k is 1 with probability about 2^-k, so replacing it breaks rare
     branches.
   * At 102,400 shots that would mean failures at +0.5% each, against a gain of at most 0.34%. Not
     implemented.

Expected gain: **0**. Confidence: high for local rewrites. Pairing reverse blocks with forward blocks
would need the decoder rewritten at the algorithm level, and the recovered KMX does not expose its
loop structure.

## (c) Cheaper GF multiply formulas at sites not yet optimised

`toffoli_blocks` takes a census of CCX blocks between measurements. Blocks of at least 20 Toffolis hold
266,938 of the 318,972 static Toffolis.

| Block size | Count | Toffolis |
|---:|---:|---:|
| 99 | 331 | 32,769 |
| 70 | 259 | 18,130 |
| 42 | 158 | 6,636 |
| 25 | 227 | 5,675 |
| 69 | 72 | 4,968 |
| 84 | 37 | 3,108 |

We extracted the exact quadratic map of single blocks by simulating them on every input of weight
0, 1 and 2, and checked that the map has degree ≤ 2 on 256 random inputs:

* **99-block (lines 20,203,133–20,205,069):** a bilinear map from 24 + 24 input bits to 24 outputs,
  with flattening ranks 24/24/24 and every nonzero slice of rank 24.
  * This is consistent with a GF(2^24) multiply-accumulate, i.e. GF(2^12)[x] modulo an irreducible
    quadratic, the extension the decoder uses.
  * 99 = 3 × 33 suggests a Karatsuba-over-subfield construction (inferred, not proven).
* **70-block (lines 20,058,632…):** 12 + 24 inputs to 24 outputs. This is the same shape as D16's
  70-term formula; D16 already covers the four field sites.
* PA001 → D16 saved 14 Toffolis per site (210 → 196).

Whether a GF(2^24) formula with fewer than 99 multiplications exists is an open bilinear-rank search.
The upstream optimiser that chose D16 was not recovered, and we did not attempt the search.

Value if one existed: each Toffoli saved per 99-block is worth 331 Toffolis per shot, about 0.10% of
dqi cost. Reaching 90 terms would give about 0.9%.

Implemented: census only (`gf_mul` pass, analysis). Expected gain: **0** now. Confidence that
a cheaper formula exists: unknown (research).

## The Atlas frontier dqi (qcc_33_62344_submission/dqi.kmb)

We ran the same width and MBU analysis on the Atlas frontier dqi. It belongs to the same decoder
family as Tony's build:

| Measure | Atlas frontier | Tony's build |
|---|---:|---:|
| Static Toffoli-like gates | 318,962 | 318,972 |
| CCX | 312,246 | 312,254 |
| R ops | 40,741 | 40,741 |
| HMR ops | 80,632 | 80,632 |
| Peak live qubits | 900 | 900 |
| Exact uncomputes | 0 | 0 |

The result is the same: nothing to gain. Its .kmb is 1 GB (132M KMX lines), and the analysis took
about 4 minutes.

## Interface for the notebook (run in the kickmix subprocess)

```python
import stage_dqi as D          # copy src/openpeach/stage_dqi.py next to vqcc_lib.py; reads VQCC_COMP
r = D.cmd_dqi_optimize({'tony_dir': TONY_DQI, 'out': WORK + '/dqi_opt.kmb', 'budget_s': 900,
                        'width': True, 'reverse': True, 'gf_mul': False})
# r['changed'] is False for Tony's build -> keep the current winner. If True: verify r['out'] with the official
# verifier (0 failures) and keep only if cost strictly drops.
r = D.cmd_dqi_compact_qubits({'src': ANY_DQI_KMB, 'out': WORK + '/dqi_compact.kmb'})  # generic width pass
```

On this Mac (single-threaded), `cmd_dqi_optimize` takes **148 s** with a peak RSS of **1.06 GB**:
* assembly and scan: 74 s;
* symbolic MBU search: 62 s;
* census: 12 s.

It also needs about 1 GB of scratch disk for the KMX (`work_dir`, deleted afterwards unless
`keep_work`). Kaggle CPUs should take roughly 2–3×. Because it makes no change, the notebook can skip
it, or run it with `budget_s` as a guard.

## Dec 22: three guarded-stage attempts on Tony's decoder (reverse pass, scan, failure budget)

**Summary: all three stages give 0 Toffolis. No candidate circuit was built, so the official verifier and the
second salt were not run, and the notebook keeps Tony's dqi (3.0504e11).** Two of the premises do not hold for
this decoder. Stage 1(a) assumes there is an inverse to replace; there isn't one. Stage 2 assumes the loop costs
about 18 Toffolis per position; it costs 11. The third stage finds no gate that can be cut with a proven failure
rate below 1e-6.

Code (analysis only, nothing rewrites the circuit), in `src/openpeach/stage_dqi.py`:
* `block_operand_spans`, `single_word_blocks`: operand-span census of each Toffoli block;
* `ccx_between_ccz`: structure of the position loop;
* `gate_activity`, `activity_summary`: per-gate executed and active shot counts on verifier-distributed or
  weight-stratified inputs.

Tests: `tests/test_stage_dqi.py` now has 12 tests, about 6 s. Scratch scripts (`act_sim.py`, `selfprod2.py`,
`region2.py`, `lin_ana.py`, `symzero.py`) and their pickles are in
`/private/tmp/claude-501/s/366890145034/scratchpad/dqiS/`.

Sources: Gu, Kemeny, Yelin, Lukin, arXiv:2610.22367, SI I.1 (single-path Berlekamp–Massey, Eq. 33–34
σ0·δ = 1, per-round coefficient cutoffs, the Ψ·σ' ≡ 1 mod σ phase trick). Khattar et al., arXiv:2510.10967
(in-place EEA, Forney, Table 6 inverse counts).

### Stage 1: reverse pass (0 Toffolis)

**(a) Gu's σ0·δ = 1 trick: nothing to replace.**
* What the trick does: in BM, the stored previous discrepancy δ satisfies δ = 1/σ0. So the update multiplier
  Δ/δ becomes the product Δ·σ0, and no inverse of δ is needed.
* Tony's decoder is a synchronised in-place Euclid, not BM. It has no discrepancy register, so the invariant
  has nothing to act on.
* Its blocks are all products. We took the operand-span census of all 6,358 Toffoli blocks with 5 or more CCX,
  in every stage. Each block's left and right control forms are written as linear forms in the qubit values at
  the block start. Every block is one of the following:
  * 12×12 (42 CCX);
  * 24×24 (99);
  * 12×24 (70, D16-style);
  * a 12-bit word times a 6-bit value (25 CCX on an 18-dimensional span: deterministic, 4,093 distinct outputs);
  * a 6×6 product (15 CCX);
  * 6→4 quadratic control maps (5 CCX; 166 forward, 164 reverse);
  * the 10-CCX zero-test chains of the loop.
* An Itoh–Tsujii inverse (x^(2^i)·x^(2^j)), or a tower-field norm inverse, needs blocks that act on one 12-bit
  or 6-bit word with overlapping operand spans. **There are 0 such blocks with 10 or more Toffolis in any
  stage.** The only blocks with ≥10 Toffolis on a single 12-bit span are 15 GF(2^6)-sized 6×6 products with
  disjoint operands (12 in field 3→4, 2 in the reverse pass, 1 in root→field 3).
* This agrees with the earlier finding that no block computes a 12-bit bijection.
* Caveat: an inverse fused into a multi-word block would not show up in this census. The reference toy
  decoder hides its per-position inverse inside 34-CCX blocks over three words (exact degree 4 = n − 1), and
  the census misses it there too.
* Even so, the trick needs BM's stored δ and σ0, and this decoder has neither. Moving to BM would mean replacing
  the whole solve. Track A priced an out-of-place BM at Q ≈ 1,734, which is 3.1× the current cost.

**(b) Read-before-cleared values that are linear in other live values: 1 of 3,453.**
* Sample: 150 random reverse-pass Toffoli blocks (18,154 CCX, 18% of the pass), simulated on 1,024
  verifier-distributed shots.
* Test: is each block target, at the end of the block, in the GF(2) span of the qubits the block does not
  write (plus the constant)? The rank of those qubits is 500–880 out of 1,024 shots, so a chance hit is
  impossible.
* Why it matters: a block whose every target ended up linear in untouched qubits could be replaced by
  CX + HMR/CZ + CX, with 0 Toffolis.
* Result: **1 of 3,453 targets is in the span, and 0 blocks are fully in the span.** No target ends at zero.

**(c) Products whose factors are still live (MBU or pairing): 0.**
* Measurement can erase a register only if it holds exactly the product. The symbolic model finds 0 such CCX
  (unchanged since December 21).
* At word level, no sampled reverse block leaves its targets at 0 or linear (see (b)).
* Pairing a reverse product with its forward twin would keep the forward result alive across the loop. All 900
  qubits are live in 4,437 peak windows, so there is no qubit to hold it.

Where the reverse pass's extra 16.2k Toffolis sit (CCX by block class, forward → reverse):

| Block class | Forward | Reverse |
|---|---:|---:|
| Single CCX and blocks ≤ 12 | 1,475 | 4,998 |
| 42-blocks | 1,176 | 5,166 |
| 25-blocks | 1,825 | 2,775 |
| 69-blocks | 1,311 | 2,277 |
| k×42 runs + other large blocks | 59,476 | 70,299 |
| 99-blocks | 12,078 | 12,276 |
| 70-blocks | 7,630 | 7,630 |

The reverse undoes the solve one iteration at a time: a big polynomial-update block, then 126/141, 27, 3, 1, 25,
42, 42, 6, 3. The forward does the same work in a different grouping, and it finishes Λ in one triangle of 35
steps. Rewriting the reverse to mirror the forward would need the decoder's iteration semantics. A peephole
pass cannot do it.

### Stage 2: scan stage (0 Toffolis; the premise is false)

`field_2_to_root_1330_phase` has 73,010 CCX and 4,026 CCZ. That is "18 per position" only if the whole stage is
divided by 4,025.
* The stage opens with a **32,760-CCX pre-loop block** (32,750 executed per shot). Its block mix (99, 70, 25 and
  large k×42-type blocks) is that of the key-equation solve, so it is the solve's tail, not per-position work.
  This is consistent with computing Gu's P = Ω·Ψ mod Λ, which makes each position's error value linear.
* `ccx_between_ccz` shows the loop is exactly **4,024 × (10 CCX + 1 CCZ)**. Executed: 44,196 per shot, which is
  **10.98 per position**; on average 6.3 positions are skipped by the classical gauge (b49158).
* Each position does three things:
  1. CNOT-only Chien update;
  2. a classically masked CX parity ⟨P(x_j), M'_j⟩ into one qubit;
  3. the phase (−1)^([Λ(x_j)=0]·parity) as a 13-input AND: a 10-CCX chain on 11 inverted bits, then CCZ(chain,
     12th bit, parity).
* Why 11 is the floor. A degree-13 phase from CCX/CCZ needs at least (d1 − 1) + (d2 − 1) + (d3 − 1) = 10 CCX
  plus the final CCZ. Positions cannot share partial ANDs: [v = 0] is invariant under any invertible change of
  basis of v, but the form spaces V_j = {Tr(c·Λ(α^j))} of two positions intersect only in 0. Λ0 = 1, and
  Λ1, Λ2 force α^j = α^j'.
* Gu's own scan is 23 per position (11 + 12 products). Tony's precomputed P already removes those 12.
* Skipping more positions would need a gauge with more zeros. The 71 free gauge symbols are already spent: 71
  positions are fixed at zero, plus the λ mode. Finding a degree-70 polynomial that agrees with M at more
  points is list decoding far below the Johnson radius, so there is no efficient way to do it, even though
  classical work is free.

### Stage 3: failure budget (0 Toffolis; no cut is provable)

Gate-activity census, `gate_activity` on the assembled KMX. Each sample takes 2.5 min:

| Sample | Executed / shot | Active / shot | Never-active gates | Their executed / shot |
|---|---:|---:|---:|---:|
| 2,048 verifier-distributed shots (k = 20..35) | 316,125 | 68,395 | 662 | 630 |
| 2,048 stratified shots, k = 1..35 uniform | 316,125 | 56,040 | 328 | 325 |
| never active in either sample | | | 249 | 247 |

* **Not structural.** A symbolic XOR-hash pass proves **0** Toffolis identically inactive, even with a factor
  0 or a pair x·(x ⊕ 1).
* The 413 gates inactive in the verifier sample but active in the stratified one come in groups of 12–77
  CCX. Each group is active either on every shot of one specific weight (k = 22: 6 forward groups × 12 CCX,
  and their reverse twins; k = 20, 23), or on single rare shots (k = 3, 7, 20, 30, 35). Under the verifier's
  distribution, P(k ≤ 20) = 5.5e-5 and P(k ≤ 22) = 6.2e-4, which is 6–63 failures per 102,400 shots.
* **Trade.** All never-active gates together are worth at most 630 Toffolis per shot, about 0.2% of dqi. One
  failure costs 0.55%. So the whole set breaks even only at a failure rate of 3.5e-6 per shot.
* Simulation can't prove that. Zero activity in 4,096 shots bounds the rate only at about 7e-4 (95%). Proving
  1e-6 needs about 3 million clean shots per group, which is out of reach at 2.5 min per 2,048 shots. The groups
  tied to particular weights fail outright.
* Gu's per-round cutoffs fail at about 4e-5 per shot in their paper. That is about 4 failures, or 2.2%, here.
* Nothing in the final locator iterations qualifies either: the least active product there is active on
  17.9% of shots.
* **Rejected: no cut is clearly net-positive.**

### Result

| Stage | Toffolis saved | dqi % | Verified | Second salt |
|---|---:|---:|---|---|
| 1 reverse pass (a: no inverse; b: 1/3,453 linear; c: 0 MBU) | 0 | 0 | not run (no candidate) | not run |
| 2 scan (loop is 10.98/position, at the 11 floor) | 0 | 0 | not run | not run |
| 3 failure budget (≤ 630/shot of candidates, none provable) | 0 | 0 | not run | not run |

The combined dqi cost is unchanged at 3.0504e11, and there is no notebook call to add.
