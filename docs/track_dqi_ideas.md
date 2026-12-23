# dqi: ideas for a new decoder, with cost models

**Verdict.** No idea we can back with a mechanism reaches **0.85x** of the public dqi cost (3.0463e11).
Every row below 0.90x in our table depends on at least one guessed breakthrough. The two most likely are a
GF(2^12) multiplier below 42 Toffolis, and removing 20 or more of the 60 ancillas.

- **Closest combination: 0.861x.** It needs all three of these at once: a shared-operand pair formula, a
  rank-39 field product, and Q = 880.
- **Best single idea:** an exact bilinear-rank search on the public's own block maps. Each Toffoli saved per
  GF(2^12) product is worth about 2.0% of dqi cost.
- **Negative results:** half-GCD and blocked Euclid, Berlekamp–Massey, Gao / Welch–Berlekamp, out-of-place
  solves and "cheap reverse by re-encoding" are all ruled out under Q², with numbers below.

Code: `src/opensalt/track_dqi_ideas.py`, a pure-Python model that also builds and checks explicit multipliers.
Tests: `tests/test_track_dqi_ideas.py`, 7 pass in 0.1 s. Reproduce the tables with
`python src/opensalt/track_dqi_ideas.py`. No circuit was built and no verifier was run.

**Tags.** Each number carries one of these:
- **[M]** measured: the public census or verifier, from `docs/stage_dqi.md`, `RESEARCH_LOG.md` or the
  self-product census in the Dec 22 scratch.
- **[C]** computed here.
- **[P]** from a paper.
- **[G]** a guess or assumption.

## 1. Score arithmetic and targets

Cost = R · Q² · T, with R = 1.19126 at 0 failures [C], Q₀ = 900 and T₀ = 315,701 [M].
With R fixed, ratio = (Q/900)² · T/315,701.

- One qubit is worth 2/Q = 0.222%, or **701 Toffolis per shot**. One 12-bit word is worth 2.65%, or **8.4k T** [C].
- One failed shot adds about 0.45% to R: R is 1.1967 at 1 failure, 1.2131 at 5 and 1.2290 at 10 [C, verifier
  formula].
- Weight law [C]: mean k = 31.05; P(k ≤ 17) = 7.7e-7; P(k = 35) = 2.77%.

| Q | T budget for 0.85x | T budget for 0.77x (leaders, if all from dqi) |
|---:|---:|---:|
| 900 | 268,349 (−47.4k) | 243,093 |
| 890 | 274,413 | 248,586 |
| 880 | 280,685 | 254,268 |
| 870 | 287,175 | 260,147 |
| 850 | 300,848 | 272,533 |

Q must be at least 840, so width alone can never reach 0.85x: (840/900)² = 0.871.

## 2. What the public circuit already does (a corrected reading)

The earlier own-design models (`docs/track_dqi.md`) priced 33 T per *multiply-accumulate*. The self-product
census (operand-span ranks rL, rR per Toffoli block, Tony Li's build) shows the public's main cost is lower
than that.

**Apply blocks: 42 Toffolis per output point [M, C].** These are blocks of n = 42·N CCX whose left operand
spans 24, 48 or 72 bits (one, two or three quotient words) and whose right operand spans a long polynomial.
- Example: (1470 CCX, rL = 24, rR = 420) is 35 points × 42.
- Example: (1218, rL = 48, rR = 312) is 29 points × 42 = 26 + 3 output coefficients.
- This is a degree-1 or degree-3 quotient multiplied into a polynomial **by evaluation and interpolation over
  GF(4096)**. The linear maps are free CNOTs, and each point costs one GF(2^12) product, 42 T.
- So a degree-1 Euclid shear costs 21 T per multiply-accumulate, not 33 or 42.
- These blocks hold 67k static CCX (22% of the static count). Most of the 70k in mixed "head" blocks look the
  same.

**Field ranks we rebuilt and checked [C].** `tower_rank_table()` constructs each multiplier by evaluating at
rational points of P¹ over a subfield, then checks it against field multiplication on random inputs.

| Field (construction) | Rank |
|---|---:|
| GF(2^12) = GF(8)^4 (7 points × 6) | **42** |
| GF(2^12) = GF(16)^3 | 45 |
| GF(2^12) = GF(64)^2 | 45 |
| GF(2^6) = GF(4)^3 (5 points × 3) | 15 |
| GF(2^24) = GF(16)^6 (11 points × 9) | **99** |

- The public's 42- and 99-blocks match the 42 and 99 constructions.
- Best published μ₂(12) is **42** [P: Ballet et al., arXiv:1906.07456, Table 2]. Nothing better was found
  through 2026 [P: searches, §7].
- Lower bound: μ₂(12) ≥ 31, from the Griesmer bound on binary [N, 12, 12] codes [C]. The headroom is
  therefore 31 to 42.

**Error values [P, M].** The public uses Gu et al.'s E/O trick: Λ = E² + zO², Λ' = O², and
Ψ = B² + zA² from an extended Euclid on degree-17 polynomials. With that it precomputes P = ΩΨ mod Λ, so
the position loop is CNOT-only plus an 11-T zero test. Gu's own version pays 23 T per position instead of 11.

**First-principles floor of this design family [C].** `euclid_point_model`, Λ-only Sugiyama with generic
degree-1 quotients:
- Apply: Σᵢ (2(35−i)+1 + i+1) = **1,890 points** × 42 = 79.4k.
- Quotients: 35 × 336 T (inverse plus 3 products) = 11.8k.
- Forward Λ-solve total: **91.1k**. The public spends about 94k, which is 126.6k minus a 32.7k tail [M].
- E/O Euclid: 459 points (19.3k) + 17 quotients (5.7k).
- **Conclusion: the public forward is at this family's floor at 42 T per point.** The 18.3k reverse surplus is
  not slack: the forward defers 13,119 phase debts to the reverse (`RESEARCH_LOG.md`, Dec 23).

## 3. Ideas, with models

The ratio arithmetic for every row is (Q/900)² · T/315,701. The full table is `ideas()`.

### A2. Exact bilinear-rank search on the public's arithmetic (best expected value)

**Mechanism.** Find lower-rank GF(2)-bilinear formulas for the maps the circuit actually uses, then substitute
them the way D16 replaced PA001 (−14 T per site). The maps are:
- the GF(2^12) product used at every evaluation point (42);
- the GF(2^24) product (99);
- the 70-, 84- and 25-term blocks.

Possible tools: flip graphs (Kauers–Moosbauer; Chen–Kauers 2025 for polynomial multiplication), SAT, or
alternating search. Our tower constructions are valid seeds. The 42 is a 12×12×12 tensor, smaller than the
16×16×16 tensors (4×4 matrix multiplication) on which flip graphs found new ranks over GF(2).

**Model.** About 265k Toffolis per shot sit in product blocks (all but the 41k loop chains) [M]. Each term
saved in the 42-product is worth 265k/42 = **6.3k T, or 2.0%** [C].

| Field-product rank | T | Ratio |
|---|---:|---:|
| 42 → 40 | 303.1k | 0.960 |
| 42 → 39 | 296.8k | 0.940 |
| 42 → 36 | 277.8k | 0.880 |

This assumes every product block scales like the 42 [G].

- **What must be true:** μ₂(12) ≤ 41 (open; best known 42, lower bound 31), or the 99/70/84 maps are
  improvable (also open).
- **Risk:** the search finds nothing. A formula that is found carries no correctness risk: it is checked
  exactly as a tensor identity, and the substitution is local and drop-in, because the bases are free CNOT
  changes.
- **Effort:** 1–2 weeks of engineering plus CPU-days of search. Extracting the exact maps per block already
  works (`stage_dqi.py`).

### A1/A3. Shared-operand products (pair remainder and cofactor at common points)

**Mechanism.** In step i the same q_i(p) multiplies r_{i−1}(p) and u_{i−1}(p). With common evaluation points,
those are **443 pairs per direction** [C]. A formula for c·(a, b) below 2 × 42 = 84 saves 84 − r per pair.
In the E/O Euclid, q multiplies three operands, giving 81 triples per direction [C].

**Model.** If a 70-T pair existed: 2 × 443 × 14 = 12.4k, so T = 303.3k and the ratio is **0.961** [G].
For triples at an assumed 98 T: T = 311.2k, ratio 0.986 [G].

**What must be true:** rank(c·(a, b)) < 84 over GF(2^12). We found evidence against this.
- GF(4): exactly 3L, so no saving (Ja'Ja' pencil theory).
- GF(8): a 300k-step anneal from the naive 12, three seeds, stays at 12. The triple stays at 18 [C, heuristic,
  scratch `pairrank.py`].
- The D16 70-term map is *not* scalar × pair on its wires: its quadratic form has diagonal terms and is not
  bipartite [C, scratch `d16.py`].
- The lower bound is about 43.

**Risk:** high. **Effort:** fold it into A2's search, as one more tensor (12×24×24).

### W. Fewer ancillas

**Model.** Holding T fixed:

| Q | Ratio |
|---:|---:|
| 890 | 0.978 |
| 880 | 0.956 |
| 880, with T +2% | 0.975 |

**Evidence [C].**
- During the position loop the state can be (Λ, P) = 70 words: normalise Λ₀ = 1. Accumulate Λ(β) into a Λ
  register, and the parity ⟨P(β), M′⟩ into a P qubit, both by invertible CNOT maps. That leaves only the
  10-qubit AND chain, so **the loop needs about 850 qubits, not 900**.
- So the peak is the solve stage: 70 words of state plus inverse temporaries (2–3 words for Itoh–Tsujii) plus
  control.
- The public measures 900 live in every stage [M]. Syed's D70 lineage runs at Q = 890, but at 356.7k T
  (1.105x) [M].

**What must be true:** the inverse and quotient work fits in at most 3 spare words. Candidates are an
Itoh–Tsujii chain that reuses parked zero words, and degree counters in classical gauge bits.

**Risk:** every word removed may cost Toffolis. The break-even is 8.4k T per word.

**Effort:** 2–3 days for a role map of the 60 ancillas on `scratch/mirror/j5.kmx` with the existing liveness
tools. After that, weeks of own-generator work for the solve stage.

### R1. Reverse no costlier than the forward

T = 126,609 + 44,275 + 126,609 = 297,493, ratio **0.942** [C]. **Likely illusory.** The forward is cheap
*because* it measures out 13,119 in-place values and leaves their phase debt to the reverse; a naive mirror
costs 232k [M].

**No-free-lunch argument [C].** An in-place map S → (Λ, Ω) and its inverse cost the same as reversible
circuits. Re-encoding S = Ω/Λ mod x⁷⁰ is cheap out of place (about 560 points by Newton, 24k), but that
needs 840 fresh qubits. Erasing (Λ, Ω) afterwards by measurement leaves a fix-up phase linear in dec(S),
which is the original problem again.

### B. Blocked Euclid / half-GCD (ruled out)

**Mechanism.** Do b Euclid steps per block, apply them as one 2×2 polynomial matrix in evaluation form at 4
products per point, and erase the old values for free. They are quadratic in M and the new values, so HMR plus
CZ fix-ups suffice. The apply cost falls from b to 4 products per point.

**Model [C].** Forward Λ-solve as a function of b:

| b | Forward Λ-solve T |
|---:|---:|
| 1 (unblocked) | 91.1k |
| 4 | 99.6k |
| 5 | 83.5k |
| 8 | 71.2k |
| 12 | 58.3k |

But M's four entries hold about 4b words while a block frees only about 2b, so each block needs about 2b extra
words:

| b | Q | T | Ratio |
|---:|---:|---:|---:|
| 5 | 1,020 | | 1.22 |
| 12 | 1,188 | 250.0k | 1.38 |

A recursive half-GCD (C(n) = 2C(n/2) + 7n points) needs 3,017 points at n = 70, against Euclid's 1,890. It
only wins above t ≈ 65 [C]. **Never pays under Q².**

### Other decoders, scaled to m = 4095, n = 70, b = 12

| Decoder | Q | T | Ratio | Notes |
|---|---:|---:|---:|---|
| Khattar et al. reference, synchronised EEA [P: arXiv:2510.10967, 2610.23832] | 1,885 | 5.72M | 79 | 51- or 63-T multiplier, 351 T per-position inverse |
| Gu–Kemeny–Yelin–Lukin BM [P: arXiv:2610.22367] | 1,837 | 440k | 5.8 | locator 140k, Ψ Euclid 88k, scan 93k; a one-entry history stack fails about 1e-4 |
| Out-of-place BM (`track_dqi.md`) | ≈1,734 | | 3.1 | |
| O1: any out-of-place solve with a measurement-only reverse | ≈1,740 | 171k | 2.02 [G] | |
| Khattar "Dialog" implicit Bézout [P] | | | | 2mn + n² = 578k quantum products; worse at m/n = 58 |
| Gao / Welch–Berlekamp / Kötter interpolation | | | | work on length-m received words or polynomials of degree m: about 4,095 words of state |
| Peterson / Newton-identity Hankel solve | | | | about ν³/3 = 14k products, against 1.9k points for Euclid |

### Error values and the weight distribution

- **Horiguchi–Koetter [C].** e ∝ β^{2t}/(u₃₄(β)Λ′(β)) needs 1/u₃₄ mod Λ, which is v₃₅, plus Ψ. That is no
  cheaper than ΩΨ.
- **Gu's phase-only Forney:** +12 T per position = +48k.
- **Failure trade [C].** A cut saving 1% (3.2k T) breaks even at about 2.2 failures, i.e. p ≈ 2e-5 per shot.
  Gu's cutoffs fail at 1.4e-4, which is 14 failures and +4.1%. Non-generic quotient steps occur on about
  35 × 2⁻¹² = 0.85% of shots, so they must stay exact.
- Skipping work by k is impossible without Z-measuring data, which is not allowed.

## 4. Ranking by expected value

1. **A2 rank search** on the 42-product and the 99/70/84 maps: about 2% per term, exact and drop-in.
   - Expected: 0.96–0.98x.
   - Tail: 0.88x at rank 36.
2. **W ancilla role map, then targeted width cuts:** 2.65% per word. The loop already needs only about 850 by
   our count.
   - Expected: 0.96–0.98x if one or two words go.
3. **A1/A3 shared-operand formulas,** in the same search as A2: up to 0.961x if a 70-T pair exists. The
   small-field evidence says it probably does not.
4. R1 reverse parity: 0.942x on paper, likely illusory.
5. B / half-GCD, BM, Gao, Dialog, out-of-place solves: ruled out.

Combined rows [G]:

| Combination | Ratio |
|---|---:|
| C1 = A1 + A2(39), Q 900 | 0.901 |
| **C2 = A1 + A2(39) + Q 880** | **0.861** |
| C3 = A1 + A2(36) + Q 880 | 0.804 |

The leaders' implied 0.77x would need, for example, Q 880 with T ≈ 254k. That is about a 32-T field
product, near the Griesmer bound, or a structurally different solve we could not identify.

## 5. What would unblock the next step

- CPU budget for a flip-graph or SAT search on the 12×12×12 GF(2^12) tensor and on the extracted 99/70/84
  block maps. The seeds are in `track_dqi_ideas.lift_alg`.
- Permission to run the ancilla role map on the J5 dqi KMX (analysis only).

## 6. Sources

- Khattar et al., *Verifiable Quantum Advantage via Optimized DQI Circuits*, arXiv:2510.10967. Table 6: 5,717,729
  T and 1,885 qubits; b = 12 multiplier with 51 PCTOF; Table 5 op counts.
- Khattar, Rubin, Gidney et al., arXiv:2610.23832: Benchmark II reference with 1,893 qubits and 5,725,461 T; the
  Itoh–Tsujii inverse costs 315 T (351 T per position).
- Gu, Kemeny, Yelin, Lukin, arXiv:2610.22367, SI I.1: single-path BM, the E/O Ψ trick, a 23-T scan, T 4.4e5, Q 1,837.
- Ballet, Chaumine, Pieltant, Rambaud, Randriambololona, Rolland, arXiv:1906.07456: μ₂(n) tables, μ₂(12) ≤ 42,
  μ₂(6) = 15.
- Wang, arXiv:2603.07280: automated lower bounds. Polynomial-product ranks only; nothing for GF(2^12).
- Chen and Kauers, arXiv:2502.06264: flip graphs for polynomial multiplication.
- Yosri, Gavinsky, Maslov, arXiv:2511.20618: GF(2^m) multiplication circuits (gate counts, not bilinear rank).
- Public circuits: Tony Li's 32.85306 dqi package (Apache-2.0; D16 formulas); Syed Asad Ali's D70 lane B README
  (Q 890, 356,677 T).
