# Track B: our own chemistry loader synthesizer: kill gate FAILED (Dec 22)

**Verdict: stop.** No loader synthesizer that we can build gets below the public's ~215 Toffolis per load
at J = 5. Changing J or Q does not help either. Nothing was implemented: `src/openpeach/track_chem.py` and
`tests/test_track_chem.py` were not written, because the kill gate came first. The notebook should keep its
current chemistry path. There is no new entry point.

## 1. The loader problem (from the official verifier)

The facts below come from `verifiers/dfthcsos/scoreinfra/circuits.py` and `verify.py`.

**Registers.**
- `selection`: 11 qubits, for 1,219 addresses (76 one-body rows plus 9 × 127 two-body rows).
- `word_0..word_{J-1}`: `brot` = 7 qubits each.
- Every other qubit is workspace. It must end in |0> with no phase left behind.
- Each loader may use at most 128 qubits. At J = 5 that leaves 128 − 11 − 35 = **82 ancillas**.

**What loader k computes.** It is the XOR oracle `z ^= f_k(a)`, where
`f_k = batch_{k-1} XOR batch_k`. The verifier runs the *same* circuit forward (z = batch k−1 → batch k)
and then backward (batch k → batch k−1). So the circuit only has to be an involution on those two
points. This is why public loaders can read the word registers.

**How the verifier counts cost.**
- T counts the *executed* CCX/CCZ/CSWAP gates per shot, averaged over the forward and reverse pass.
  A gate under a classical condition counts only when its condition bit is set.
- HMR + conditional CZ uncompute costs 0 Toffolis.
- Only addresses 0..1218 are simulated, so addresses 1,219 to 2,047 are don't-cares.

**Score contribution.** `Q = 83 + 7J + max(287, ancilla temp)`. At J = 5 that is 405, and the loaders never
set Q. Loader Toffolis enter T twice, once per pass. At J = 5, equal λ and Q = 405, cost = 244.30M needs
**≤ 3,225 loader Toffolis per pass, which is 215.0 per load**.

**Why the public loaders cost ~215.** We parsed Tony's (ThemBones/Almond) loaders, for example
`angle_k_3`: 221 CCX, 74 HMR + 74 CZ, and 29k CX. They have two layers:
- About 74 ancilla ANDs: monomials of in-place linear transforms of the address, many of them
  `address × ancilla`. All of them are alive at once, up to 79 of the 82 ancillas.
- About 147 output Toffolis that target the word qubits directly. Their controls are linear forms over
  {address, ancillas, word bits}, and the word registers are linearly mixed in place.

This is a *multiplicative-complexity* (MC) circuit. Every output bit is a GF(2) linear combination of
products of linear forms.

## 2. Techniques surveyed, and what each costs here

| Technique | Toffolis per load (J = 5, 35 bits, 1,219 rows, ≤ 82 ancillas) | Comment |
|---|---|---|
| Unary-iteration QROM (Babbush et al. 2018) | ≈ L − 1 ≈ 1,218 | Cost grows linearly in L. Wide outputs do not help |
| SELECT-SWAP / QROAM with MBU (Low–Kliuchnikov–Schaeffer; Berry et al. 2019) | ⌈L/λ⌉ + 35(λ−1). The optimum λ ≈ 6 gives ≈ 378, but needs 175 ancillas. Under the cap λ = 2, which gives ≈ 645 | The 82-ancilla cap kills it |
| Nechiporuk/Lupanov split (all u-monomials in ancilla, v-monomials × rank_T products), measured on Tony's real f_k | s = 4: 2,364. s = 5: 1,872. s = 6 (57 monomial ancillas): **993** | `/private/tmp/claude-501/s/366890145034/scratchpad/trackB/constructive.py` |
| Our earlier audit construction (random tables, J = 5) | 777 | research_brief, audit check 1 |
| ESOP / two-level minimisation per bit | ≥ the split numbers above. A random 11-input function needs hundreds of cubes per bit | Outputs share almost no cubes on random data |
| Shared-prefix trees, repeated words, sparse bits | Little to exploit: all 1,219 output rows are distinct in every loader, and the ones-fraction is 0.50 on every bit | Measured |
| Public MC loaders (ThemBones / Almond / Atlas frontier) | **215** (frontier), 216 to 263 (Tony) | 1.04·√(35·1219) |

## 3. Analytic model: the counting (information) lower bound for any MBU circuit

A circuit with t ANDs is fixed by:
- for each AND i, two affine forms over the 11 + (i − 1) earlier wires, which is 2(11 + i) − 1 bits once the
  order of the two inputs is ignored;
- 35 output affine forms over the 12 + t wires;
- minus log2(t!) for the order of the ANDs.

The bound ignores the 82-ancilla cap, which only raises it. It must cover the data's entropy. We measured
the per-word entropy of `f_k`, with the Miller–Madow correction. At J = 5 it is **5.97 bits per word**, not
7, because columns c and c + 5 of the table are strongly correlated. At other J it is about 6.8 bits per
word. The table was laid out for stride-5 XOR loading. Script: `/private/tmp/claude-501/s/366890145034/scratchpad/trackB/bound.py`.

| J | loaders | Q | lower bound t (random) | lower bound t (measured entropy) | break-even per load (cost = 244.30M) | public √ law 1.04√(7J·1219) |
|---|---|---|---|---|---|---|
| 3 | 25 | 391 | 142 | 140 | 138.2 | 166 |
| 4 | 19 | 398 | 164 | 161 | 175.7 | 192 |
| **5** | **15** | **405** | 182 | **166** | **215.0** | 215 |
| 6 | 13 | 412 | 199 | 195 | 239.7 | 235 |
| 7 | 11 | 419 | 213 | 210 | 273.6 | 254 |
| 8 | 10 | 426 | 227 | 223 | 290.8 | 272 |

What the table says:
- **The public is already within 1.18× to 1.30× of the information-theoretic floor** at J = 5. Even a
  perfect synthesizer (166 to 182 per load) would only reach T = 11,402 to 11,882 and a cost of **216.4M to
  225.5M**. This is a floor: no known algorithm reaches it.
- **What we can build.** The best constructive model, the s = 6 split, measured on the real data, costs
  993 per load. That gives T = 6,422 + 2 × 15 × 993 ≈ 36,200 and a cost of about **687M**. The audit
  construction (777 per load) gives about **564M**.
  - Against the Atlas frontier (244.30M, 215 per load), that is **2.3× to 2.8× worse**.
  - Against Tony Li's own-code baseline (255.2M raw, 234 per load; 253.35M after pool swap), it is
    **2.2× to 2.7× worse**.
- **Q lever.** The loaders never set Q, because 82 is less than the 287 heuristic temp. The only Q lever is
  J < 5:
  - J = 4 needs ≤ 176 per load, against a public-law 192 and a floor of 161.
  - J = 3 needs ≤ 138 per load, *below* its floor of 140, so it is impossible.
- **Larger J.** At J = 8 the public √ law (272) sits under the break-even (291), which would be −3% if
  someone matched the public constant at J = 8 with only 61 ancillas. We have no synthesizer near that
  constant, and the audit measured J^−0.2 scaling under the cap. As the task says, no gain is assumed.

**Kill gate:**
- Fewer than 215 Toffolis per load: **FAIL**. Our model gives 777 to 993, the floor is 166 to 182, and the
  public is already near the floor.
- A Q reduction that beats it: **FAIL**.

**Words.** Tony's generator words load fine; the loader is the bottleneck, not the words. A refit would
also have to keep the stride-5 correlation, or the loading entropy rises from 5.97 to about 6.8 bits per
word, which is about +12% in the floor.

## 4. Implementation and tests

None, because of the kill gate. No circuit was built and the verifier was not run for this track. The
existing chemistry verify numbers in `docs/stage_chem.md` still stand.

## 5. What would reopen this track

- A research-grade MC synthesizer (SAT/ILP or a tensor-decomposition search over GF(2)) that reaches at
  most 1.15× the counting floor on random 35-output, 11-input functions with ≤ 82 ancillas. It would need to
  be demonstrated on toy sizes first: 8 inputs, 16 outputs, compared against the exact floor.
- Or a fit (Track 1) that lowers the words' loading entropy, for example by stronger batch-slot
  correlation or per-bit precision masks, *and* a synthesizer that turns entropy into Toffolis. The public
  loaders seem to do this already: the counting check on their two-layer architecture only closes if they
  exploit the 5.97-bit entropy or the word-register reads.

## Credits

The loader structure was studied (not copied) from Tony Li's 32.85 package (Apache-2.0). That package's
loaders come from ThemBones' (Danish Ali) milestone generators and Almond Labs' replacements. The frontier
loader numbers come from the QCC Circuit Atlas (Asterios Panoras) and goodpjw2008's 33.62344 set. Technique
references:
- Babbush et al. 2018: unary iteration.
- Low, Kliuchnikov & Schaeffer 2018: SELECT-SWAP.
- Berry et al. 2019: QROAM with measurement-based uncompute.
- Nechiporuk and Lupanov: multiplicative-complexity upper bounds.
- Boyar, Peralta & Pochuev 2000: multiplicative complexity of Boolean functions.
