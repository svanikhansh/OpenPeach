# Next gains: where the public 33.805 build beats us, and what each mechanism is worth

Baseline: `notebooks/openpeach_vqcc_pipeline.ipynb`, expected **33.62274**. The public build reports **33.80525** by the same
formula. All costs below are measured locally with the official cost formula on all 3,133,452 invsqrt inputs (our
packed simulator in `src/openpeach/stage_invsqrt.py`; it matches the verifier's screen to ~1e-4).

Score arithmetic: a cost ratio r on one task moves the total by r^(1/3). At our baseline, **1% on any one task ≈ +0.113**.
Unit values: 1 invsqrt Toffoli/shot = 36 cost units = **+0.0067**; 1 dqi qubit (Q² term) = **+0.025**;
1 chemistry Toffoli (T) = **+0.0009**.

## 1. The gap, per task

| Task | Ours | Public 33.805 | Gap | Points |
|---|---|---|---|---|
| invsqrt | 60,127.79 | 59,285.14 | 1.421% | **+0.1585** |
| dqi | 3.050416e11 | 3.046266e11 | 0.136% | +0.0153 |
| dfthcsos | 244,296,642.6 | 244,109,794.9 | 0.077% | +0.0086 |
| **Total** | **33.6227** | **33.8052** | | +0.1825 |

## 2. invsqrt: the 842.7-unit gap, per mechanism

The public q33 circuit was decoded from the pasted notebook and studied as a **design reference only** (sha
`f8f7ed59…`, kept in the scratchpad, never shipped). Both circuits were profiled per op.

| | Ours (19ac00a3) | Public q33 | Cost effect |
|---|---|---|---|
| Mean Toffolis | 1,433.257 | 1,408.130 | **−904.6** |
| T-like gates (non-rotation) | 4.499 | 1.000 | −31.5 |
| Rotation margin (2^-64 turns) | 58,803,256 | 39,846,209 | **+93.4** (public pays more) |
| **Cost** | 60,128.01 | 59,285.32 | **−842.7** |

Where the 25.13 Toffolis go (difflib alignment of the two Toffoli-op sequences): the rotation window is identical (64.0
each). The forward pass gives 645.5 → 639.0 (**−6.5**) and the uncompute gives 723.76 → 705.13 (**−18.6**). Our first
uncompute block (442 Toffoli ops, 192.6 expected) is restructured into several blocks totalling about 174 expected.

The pasted notebook's own mechanisms, measured against its parent (J5 V7 at 59,357):

| Mechanism | Toffolis/shot | Cost | Points | Notes |
|---|---|---|---|---|
| (b) borrow idle q33, measure early, rebuild later with sign fixes | −2 (11 saved, 9 to rebuild) | −72 | +0.013 | its notebook's own number |
| (c) free-instruction cancellation (X/CX/CZ only) | 0 | **0** | **0** | Clifford gates are free; it only shrinks the file |
| (d) the earlier "V7 compiler" restructuring of carries and uncompute | ≈ −23 | ≈ −830 | ≈ +0.155 | most of the gap |
| (d) its 7 conditional T fix-ups replaced (ours: `if b2124` on q3/q34) | −3.5 T | −31.5 | +0.006 | not absorbable by the LP (random measurement bit) |
| (a) rotation margin and angles | — | **+93.4 against them** | — | the public build *loses* margin; ours is already LP-optimal |

### Rotation-margin LP (handoff task)

The handoff files (`openpeach/invsqrt_handoff/NOTES.md`, `probe.py`, `lp.py`) were not on this machine, so they could not
be debugged. The same job is already done in our own code: `stage_invsqrt.RotModel.solve` is a cutting-plane HiGHS LP that
checks the margin in exact int64 units, adds violated rows in batches, and stops only when the exact integer margin equals
the LP margin. It converges on our circuit:

- the angles are already optimal: 58,803,256 → 58,803,290 units, a gain of 0.0001 cost;
- every one of the 33 single rotation drops is infeasible (the smallest, 2^-36 turns, leaves a margin of −38,987,484);
- an independent public tracker (AustenLynn/kaggle-vqcc) reports the same optimum, 3.19e-12 turns, and the same infeasible drops.

Why a better fit is not available: the margin is set by the arithmetic's rounding error, balanced across many x (1395,
1,274,250, 3401, … sit within 20 units of each other). Wider angle grids or other objectives cannot move that floor.
**Doubling the margin is worth only 4.6 Toffoli-equivalents** (166 cost units). The only lever is the
Toffoli/precision trade the public build made in the other direction.

### What our own passes found on 19ac00a3 (`src/openpeach/stage_invsqrt_carry.py`, `docs/stage_invsqrt_carry.md`)

**Saving 0.** The passes run and the guard works: a planted redundant CCZ pair is found, removed and accepted by the
official screen (60,199.77 → 60,127.72). But nothing is removable on our circuit:

- **The ~19.75-Toffoli uncompute gap** comes from rarely-run Toffolis (probability 1/8 and 1/16). Our uncompute adders cycle
  only 3 carry slots, so early-erased carries force nested phase fix-ups. q33 uses a wider carry window. In ours, all
  36 qubits are live there, and no scratch qubit is idle for 300+ ops in ops 12k–22k. Freeing one q33-style and
  regenerating the 16 adders with 4 carry slots is a *design* job, est. net 5–10 Toffolis (+0.03–0.07). Not built.
- **Delayed or early phase payment:** for none of the 1,606 measured values is the fix-up a quadratic function of the wires at a
  later op (checked on all x), so there is nothing to pay with Cliffords.
- **The 7 conditional T fix-ups** pay the overflow of a 2-bit counter. That overflow is neither quadratic nor
  quadratic-plus-one-cubic at any op where it could be paid, so it has no Clifford or single-CCZ form.
- **Forward −6.5** (normalisation and the fix-up at ops 9443–9641): there is no Clifford form where it sits; it would need a design-level rewrite.

## 3. dqi

- The public M15 decoder is 0.136% cheaper (≈ 430 Toffolis at Q = 900, or a smaller R). We don't have its source.
- Per Stage 4: peak live is 900 qubits in every stage, there are 0 exact AND-uncomputes, and all 12,140 temporaries are
  already erased by measurement.
- **Liveness profile** (`docs/dqi_liveness.png`, `docs/dqi_liveness.json`). We simulated the assembled Tony build
  bit by bit over 512 official-sampler shots; mean Toffolis match the verifier (316,095). Every Toffoli-bearing stage
  reaches 900 live qubits: 4,437 peak windows totalling 4.32M lines, the longest 1.12M. The reverse pass costs 17.8% more
  than the forward key-equation pass (106.8k vs 90.7k Toffolis/shot).

  | Stage | Toffolis/shot | Peak live | Peak live minus idle ≥20k ops |
  |---|---:|---:|---:|
  | key equation forward | 90,686.5 | 900 | 900 |
  | field 1→2 + D16 | 3,339.0 | 900 | 839 |
  | position loop | 76,945.8 | 900 | 840 |
  | root_1330 → field 3 | 23,843.9 | 900 | 850 |
  | field 3→4 + D16 | 14,431.0 | 900 | 691 |
  | decoder return (reverse) | 106,849.2 | 900 | 899 |

- **Borrowing an idle qubit (the q33 idea) fails the 0.1% gate.** An idle qubit exists in every peak window, and 61 idle
  stretches cover them all. But a qubit is saved only if every window gets one, and:
  - a free linear rebuild (HMR, Z fix-ups, CNOT rebuild) works in only 2,013 of 4,562 windows, covering 0.6% of peak lines;
  - the other windows need at least 63 nonlinear rebuilds at ≤ 6.1 Toffolis each (break-even is 11.1, since one qubit
    is worth 0.222% ≈ 702 Toffoli-equivalents);
  - the borrowed values are dense (~50% ones), never a copy, XOR or AND of live qubits, and 56–44.6k Toffolis act
    between borrow and rebuild.
- **More measurement-based uncompute fails too:** only 13–24 Toffolis/shot sit on write-only tails (0.004–0.008%).
  Tony's build already erases most Toffoli targets by HMR: 75.1k of 104.8k in the reverse pass. The other 29.0k land on
  values that are read before they are cleared, so measurement can't remove them.
- Narrowing dqi below 900 qubits would take an algorithm-level change (cheap nonlinear rebuild of register data), not a
  compiler pass.
- **Second-salt risk.** A dqi failure costs about 0.5% of dqi (−0.06 points). Run locally on the Tony build with salt
  `openpeach-second-salt`: **PASS, 0 failures in 102,400 shots**, cost 3.050420e11 (+0.0001% vs the default salt), peak memory
  about 9.3 GB for 87 s. `SECOND_SALT` is now on by default for dqi and chemistry: about 3 extra minutes on Kaggle, printing
  the failure count and the cost against the default salt.

### dqi Phase 1: the field multiply (Dec 22, our own block analysis of Tony's decoder stages)

Method: we tracked GF(2)-linear forms through `quantum_decoder_to_field_1` (forward, 90,670 CCX) and `decoder_return`
(reverse, 107,045 CCX), split them into Toffoli blocks at measurements and conditions, and recovered each block's exact
quadratic form by simulation (scripts in the scratchpad's `dqiP/`).

| Block | Count fwd / rev | What it is (verified) | Toffolis per GF(2^12) product |
|---|---|---|---|
| 42 CCX groups (standalone, and in runs of k×42 up to 35×42) | hundreds | nonsingular 12×12→12 bilinear map: 12-dim output span, 24-dim input space, polarization rank 12 for every nonzero input, i.e. **GF(2^12) multiplication** | **42** |
| 99 CCX | 122 / 124 | nonsingular 24×24→24 bilinear map, i.e. multiplication in GF(2^24) = GF(2^12)[z]/(quadratic), 3 Karatsuba products | **33** |
| 198 CCX | 13 / — | two chained 99-blocks | 33 |
| D16 70-term formula | 4 sites | 36 inputs → 24 outputs (one value times two) | 35 |

- **Kill gate: tripped.** The decoder already multiplies at 42 Toffolis, the tower construction's count, and at 33 per
  product inside its GF(2^24) blocks. The 63 kickmix figure is not what this decoder uses. A 42-Toffoli multiply gains 0;
  replacing a 99-block by three 42-multiplies would *add* 27.
- **Inverses:** none found. No block computes a 12-bit→12-bit bijection. The non-quadratic blocks (69, half of the 70s, 84,
  57, 198) read 36 to 843 input bits; they are chained products, not inversions. The solve appears division-free, so the
  78-Toffoli inverse has nothing to replace.
- **The lower-bound model** in `docs/track_dqi.md` was already computed at 33 Toffolis per multiply (best case) and 45, not 63.
  At 42 the bound *rises*, so "within 7.5% of bound" does not loosen.
- **One open lead (idea 4):** the forward pass ends with a triangle of runs 126, 201, 252, 294, …, 1,470, 1,470, 1,173
  (products growing by one per step, ≈ 28.8k Toffolis, 32% of forward), mirrored in the reverse pass. If that builds the
  error evaluator Ω, a Horiguchi–Koetter rewrite could remove it in both passes. If it is the Euclid Bézout update, it
  can't. Unverified; it needs the decoder's semantics.

### dqi: what the growing runs at the end of the forward pass are (Dec 22)

Runs of 126, 201, 252, 294, …, 1,428, 1,470, 1,470, 1,173 CCX in `quantum_decoder_to_field_1`: 686 products in 35 steps.
Method: we simulated the assembled circuit to the end of the forward stage, snapshotting all 900 qubits at every run
boundary, on 2,048 shots with known error patterns (`scratchpad/dqiP/probe_*.py`, `tri_*.py`, `bigspan.py`).

- **Step structure.** Step k does k independent GF(2^12) products, a_i·b_i, into k *different* registers, with no
  shared operand. Product 0 of each step multiplies the previous step's product-0 result, a running product. Its final
  value is exactly Λ_k = ∏X_j (span-checked on k = 29, 31 and 33). This is an update of a whole polynomial per step,
  not an inner product, and Ω_i = Σ Λ_j S_{i−j} would be an inner product.
- **The locator does not exist before the runs.** Paired shots with the same error positions and different error values show
  this. Before the runs, 1 qubit of 900 is position-only. After the 1,173 block, 420 qubits are (35 registers),
  and the runs themselves wrote 416 of those 420. The other 420 qubits (35 registers) depend on the values: the remainder.
  So the runs *finish* Λ. They cannot be building Ω from a finished Λ.
- **Ω is never built separately.** In 155 snapshots across the forward stage, no qubit is a linear image of Ω, of
  Ω/Λ_k or of Ω/lead(Ω), nor a linear function of Ω's coefficients, the syndromes or Λ's coefficients (apart from the
  Λ_1 and Λ_k registers). This holds with the classical MBUC input fixed too, so the gauge selector is not the cause. This matches the in-place
  extended Euclid of Khattar et al. (arXiv:2510.10967, Sec. II.4), where Ω is the final remainder and costs nothing extra.
- **Skipping steps:** none possible. None of the 686 products has a zero operand on every valid shot; the least-used
  one is active on 17.9% of shots (the high-degree coefficients, needed when k is 34 or 35).
- **Horiguchi–Koetter would still need B(x)** kept and evaluated in place of Ω. This decoder doesn't run
  a per-position Forney step anyway: the position loop is ≈ 18 Toffolis per position. So there is no Ω build and no division to remove.
  **Kill gate: tripped** (priced saving 0, which is under 5%).

## 4. Chemistry

The public chemistry is **T = 12,862** at Q = 405 with λ_eff = 46.86203. Ours is T = 12,872 with λ_eff = 46.86153: our λ is
already better. **The whole gap is 10 loader Toffolis (5 per pass).** A W/H2_I refit cannot reach it: our refit
(`chem_refine`) stops at the active 20 mHa limits (error_1 = error_2 = 0.0200000), and Stage 2's same-word loader pool
and peephole found no cheaper loader. Without the public loaders' source this stays open; it is worth +0.0087.

## 5. Ranking by expected points per hour

| # | Mechanism | Task | Expected points | Confidence | Effort | Status |
|---|---|---|---|---|---|---|
| 1 | Carry/uncompute restructuring as compiler passes (d) | invsqrt | up to +0.155 | — | — | **0 found** (needs a design rewrite) |
| 1b | Free a qubit q33-style + regenerate 16 uncompute adders with 4 carry slots | invsqrt | +0.03–0.07 | low-medium | high (design) | not started |
| 2 | Replace the 7 conditional T fix-ups (d) | invsqrt | +0.006 | — | — | **killed** (no Clifford/CCZ form) |
| 3 | Idle-qubit borrow (b) as a rewrite | invsqrt | +0.013 | — | — | **killed** (no idle qubit) |
| 4 | Keep our wider margin while cutting Toffolis | invsqrt | +0.017 beyond public | high once 1 lands | free | follows from the LP |
| 5 | Second salt on by default | dqi risk | protects ~0.06 | high | done | **done** |
| 6 | dqi idle-qubit borrow / reverse-pass MBU | dqi | +0.025 per qubit | — | — | **killed** (no cheap rebuild; MBU ≤0.008%) |
| 7 | Chemistry 10 loader Toffolis | dfthcsos | +0.0087 | low | high | open |
| 8 | Free-instruction cancellation | any | 0 | certain | — | not worth building |
| 9 | Rotation LP refit / drops | invsqrt | 0 | certain | — | already optimal |
| 10 | 42-Toffoli GF(2^12) multiply / 78-Toffoli inverse | dqi | 0 | high | — | **killed** (decoder already 42 / 33, no inverses) |
| 11 | Horiguchi–Koetter (drop the Ω build) | dqi | 0 | high | — | **killed**: the growing runs are the last key-equation iterations, not an Ω build (see below) |
| 12 | invsqrt at 35 qubits | invsqrt | 0 | — | — | **killed**: 415 windows with 36 live; dropping a qubit costs ≥168 Toffolis/shot against 48 (stage_invsqrt.md, Dec 22) |
| 13 | invsqrt rotation refit (certified LP), drops, 34th rotation | invsqrt | 0 | — | — | **killed**: proved optimal (+36 units of 5.9e7); every drop infeasible; best extra rotation 1.37x margin < 2.9x needed |
| 14 | dqi stages 1–3 (reverse pass, scan loop, failure budget) | dqi | 0 | — | — | **killed**: no inverses; scan loop at its 11/position floor; no provable cuts (stage_dqi.md, Dec 22) |
| 15 | invsqrt 4th carry slot in the uncompute adders | invsqrt | 0 | — | — | **killed**: the 3-slot schedule is already optimal (exact DP); a free 4th slot would save at most 15.1/shot, and every way to get the slot costs ≥ 1 Toffoli per use (stage_invsqrt_adder.md) |

Arithmetic for the target: matching the public invsqrt Toffolis while keeping our margin gives invsqrt ≈ 59,223, about
+0.170. Chemistry and dqi still trail by 0.024, so the total would be ≈ 33.793. **Beating 33.805 needs invsqrt below 59,159
(26.9 Toffolis/shot under ours at our margin), or a dqi gain on top.**
