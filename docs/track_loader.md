# Track 2: our own loader synthesizer (Dec 22): kill gate FAILED

**Verdict: stop Track 2.** We needed about 215 Toffolis per load, with a stop line of 236, at 6-bit rows
(J = 5, 30 bits per row, 1,219 rows). Our best exact loader costs **320 per load**, and **305** with one more
trick that was costed but not built. The two counting floors make it worse:

- Any construction that builds each output bit on its own (per-output MC) has a floor of **287**.
- Even a perfect joint (output-sharing) MC circuit has a floor of **235**. Getting near it would mean solving
  random GF(2) tensor decompositions close to their generic rank, and nobody knows how to do that.

So a 6-bit fit alone cannot win with loaders we can build. No `src/openpeach/loader_synth.py` or test was
added, because the gate came first. Notebook, cells and build tool are untouched.

Scripts (scratchpad, not in the repo): `/private/tmp/claude-501/s/366890145034/scratchpad/trackL/`
(`grid.py` prices a table, `build_grid.py` builds the circuit and checks it in kickmix, `floors.py`,
`starter.py`, `perm.py`, `recode.py`, `more.py`, `unary.py`).

## 1. Contract facts that decide the design

These come from `verifiers/dfthcsos/scoreinfra/circuits.py` and `verify.py`.

- **The reverse pass runs the same circuit, not its inverse.** `sim.do(circuits[k])` is applied with
  z = batch k, and it must give batch k−1. So a loader must swap the two points w0 = batch_{k−1}[a] and
  f = batch_k[a].
- **Reading the word registers does not help on random tables.** At any moment of the circuit, the word
  register holds w0 + P (forward) or w0 + δ + P (reverse). Here P is the same partial sum in both passes, up
  to the same in-place linear map. So every word form read as a Toffoli control differs between the two passes
  by u·δ(a), and the product's effect changes.
  - The only exact ways around this (Feistel or palindrome P·Q·P structures, or copying a word into an
    ancilla before and after it is written) give either nothing beyond an address-only XOR oracle with
    ancillas, or fewer bits per Toffoli.
  - So on random tables the loader is an XOR oracle over the address and at most
    128 − 11 − 30 = **87 ancillas** (82 at 7 bits, 88 at 965 rows).
  - The public ~215 at 35 bits sits below our XOR-oracle joint floor (259, §3). That only fits if they read
    words on real data, where batch k is partly predictable from batch k−1 (Track B measured 5.97 bits per
    word of δ). Random benchmarks cannot show this.
- **Measurement-based uncompute (MBU) is free for any quadratic function.** HMR, then a conditioned CZ on
  the two factor wires. So AND ancillas cost 1 Toffoli to compute and 0 to uncompute. In-place CNOT linear
  forms are free. CSWAP counts as one Toffoli and is no better than Toffoli plus fan-out.
- **No state survives between the 15 circuits.** The workspace must be |0> after each one. "Sharing
  sub-table selection across loads" is therefore impossible: every load rebuilds its own monomials.

## 2. Constructions and Toffolis per load (random tables, J = 5)

All counts are Toffolis per load (one pass); the verifier charges them twice, once per pass.

| Construction | 1,219 × 30 | 1,219 × 35 | 965 × 30 | 965 × 35 | Qubits (1,219 / 965, 30-bit) | Status |
|---|---|---|---|---|---|---|
| Unary-iteration QROM (reference builder, Babbush et al.) | 1,217 | 1,217 | 963 | 963 | 51 / 49 | measured (static count) |
| SELECT-SWAP / QROAM + MBU, λ = 2 (λ = 3 needs ≥ 90 ancillas) | 640 | 645 | 513 | 518 | ~71 | formula ⌈N/λ⌉ + m(λ−1) |
| Grid split, one Toffoli per rank-one term (Nechiporuk/Lupanov style) | 530 | 605 | 488 | 558 | 121 / 108 | priced |
| **Paired grid MC loader (this track)** | **320** | **360** | **278** | **313** | **121 / 108** (126 / 113 at 35-bit) | **built, exact in kickmix** |
| Paired grid + pairing the odd leftover term across 2 outputs | ~305 | ~343 | 278 | 313 | same | designed (dimension count), not built |
| Same grid with the monomial layer free (only possible if loads could share state) | 240 | 280 | 210 | 245 | | lower bound for this family |
| Per-output MC floor: Dickson rank count, best layer-1 size | 287 | 322 | 232 | 257 | ≤ 128 | counting floor |
| Joint two-layer MC counting floor (XOR oracle) | 235 | 259 | 202 | 220 | ≤ 128 | counting floor |

At 1,076 rows (shape (10,100,·)), the paired grid gives 311 (30-bit) and 351 (35-bit). The floors at 30
bits are 257 (per-output) and 216 (joint).

**Break-even per load** (verifier cost model, λ_eff 46.86):
- brot 6: (9,127,45) **230**; (7,127,45) **258**; (9,127,35) 257; (10,100,32) 268.
- brot 7: (9,127,45) 215; (7,127,45) 243.
- The paired grid misses every one of them on random tables: 320 vs 230, 278 vs 258, 311 vs 268.

### The paired grid loader (best construction)

The address bits are split into lo bits (4 bits) and hi bits.

- **Monomial layer.** We compute a downward-closed set of AND monomials. They span every function of the
  observed hi patterns (77 at 1,219 rows; 69 ANDs) and of the lo patterns (16; 11 ANDs). Each AND is one
  Toffoli into a fresh ancilla, MBU-uncomputed at the end. This is 80 Toffolis per load.
- **What each output bit needs.** Every output bit is an H × L grid matrix G. Modulo the functions of hi
  alone and of lo alone (free CNOTs), it needs exactly r = rank([G_l ⊕ G_0 | 1]) − 1 rank-one terms α ⊗ ε.
  For a generic table that is L − 1 = 15. We proved this minimum is exact; partly observed rows are solved
  separately.
- **Pairing.** One Toffoli with controls (α₁ ⊕ ε₂) and (α₂ ⊕ ε₁) gives α₁⊗ε₁ ⊕ α₂⊗ε₂. The leftover
  terms α₁α₂ and ε₁ε₂ are free linear forms. So an output costs ⌈r/2⌉ = 8 Toffolis.
- **Remainder.** What is left is cleared with CNOTs from the address and monomial wires.
- **965 rows.** Using the top 4 bits as lo leaves 15 full columns and one 5-row column, so r = 14, i.e. 7 per
  output.

For each output bit this is the best possible in this family: the grid already reaches the per-output
counting rate of about 2d bits per Toffoli. The ancilla cap fixes H ≤ ~77, so L = 16 and r = 15.

**Exactness.** `build_grid.py` builds the kickmix circuit and simulates it on every address with 64 shots
each, forward (prev → cur) and reverse (cur → prev). Every shot is checked for correct words, an unchanged
selection register, clean workspace and no phase flip.
- Results: 1,219×30 OK at 320.00 measured Toffolis per pass; 965×30 OK at 278.00; 1,219×35 OK at 360.00;
  965×35 OK at 313.00.
- No R gates are used. All uncompute is HMR plus a conditioned CZ.

### Why sharing across outputs can't close the gap

To pass 236 at 1,219 × 30, at most 156 product Toffolis can serve 30 outputs, which is 3 rank units per
Toffoli. In-output pairing gives 2.

- **Pairs of outputs.** Two outputs can share a product (codimension ~65 per output, in a ~186-dimensional
  space). That only fixes odd leftovers, which gives the ~305 above.
- **3 or more units per product.** A product that drops rank in 3 outputs, or by 2 + 1, is over-determined
  (codimension ≥ 191 > 186).
- **Only a global decomposition could get there.** The generic GF(2) tensor rank of the 77 × 16 × 30 tensor
  is about 305 terms, which is about 152 Toffolis. Reaching it needs a near-generic-rank tensor decomposition
  of a random tensor, and no practical algorithm is known.
- **The other directions don't help:**
  - QROAM block sizes are capped at λ = 2.
  - Gray codes and address orderings can't change random data, and the address map is fixed.
  - 6-bit vs 7-bit rows: cost scales ~linearly in bits (320 vs 360).

## 3. Starter fit at 6 bits (proxy for Track 1 words; coordinator's run-length / entropy question)

The proxy is the official starter `angle_words` rounded naively to 6 bits, taking the first rows (76
one-body rows + 60-row rank blocks).

| Proxy | Grid Toffolis per load (mean over 15 loads) | Per load |
|---|---|---|
| 1,216 rows | 297.3 | loads 0–5: 249–274; loads 6–14: 309–319 |
| 965 rows | 258.5 | loads 0–5: 221–237; loads 6–14: 271–278 |
| 965 rows, best in-block row permutation (bit-entropy lexsort) | 257.8 | |
| 965 rows, per-word linear recoding (δ' = Aδ, min-rank basis) | 258.3 | |

- **Where the structure is.** It sits in loads 0–5 (words 0–29). There the top bit of each word is constant
  and bit 4 is low-rank, because those angles stay in [−π/2, π/2].
  - The δ entropy is 3.4–4.2 bits per word in loads 0–5, but 5.3–5.98 bits per word in loads 6–14, which is
    random-like.
  - The "22 distinct values per word per block" statistic comes from those early words and from biased value
    distributions. It is not GF(2) low-rank structure, so an MC loader cannot use it without a nonlinear
    per-word decoder, and that costs Toffolis on every load in both directions.
- **Row permutations inside rank blocks, and linear recodings, save 0.3% or less.** Counting gives the same
  answer: one permutation shared by all 15 loads carries about 19 × log2(60!) ≈ 5 kbit. The table holds
  about 1,216 × 30 × 15 ≈ 550 kbit.
- **Run-length loading is dead.** The coordinator's row-order check showed ~1 run per row, and nothing here
  changes that.
- **Read with care at 965 rows.** On this proxy the grid lands exactly at the (7,127,45) break-even, 258.
  Only the low-entropy early loads get it there, the proxy has a different block structure, and break-even
  means no gain.

## 4. What would reopen this track

- **Tables where batch k is cheaply predictable from batch k−1.** For example, a fit that keeps whole words
  equal or linearly related across the stride-J pairs, so a loader can legitimately read words. This is
  Track 1's lever; random benchmarks can't show it. One option to test: the palindrome C = P·Q·P is a
  global involution if P and Q are, so Q may read the words that P leaves fixed.
- **Fits that make many δ bits GF(2)-low-rank on the address grid.** Examples: constant top bits, or angles
  confined to half-ranges in more tree positions. Each constant bit removes 8 Toffolis per load.
- **A practical GF(2) tensor-decomposition solver** that reaches ~3 rank units per Toffoli on random
  77 × 16 × 30 tensors. Demonstrate it first on toy grids against exact SAT.

## Credits

Published methods only; no public circuit, loader, table or word set was used as data or template.
- Unary iteration / QROM: Babbush et al. 2018.
- SELECT-SWAP / QROAM: Low, Kliuchnikov & Schaeffer 2018; Berry et al. 2019.
- Measurement-based uncompute: Gidney 2018; Berry et al. 2019.
- Multiplicative complexity: Boyar, Peralta & Pochuev 2000.
- Split constructions: Nechiporuk 1962; Lupanov.
- Rank of quadratic forms over GF(2): Dickson.
- The starter fit is official competition sample data.
