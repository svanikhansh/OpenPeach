# Chemistry stage (dfthcsos): `src/openpeach/stage_chem.py`

**Bottom line.** On the notebook's current chemistry winner (the Atlas frontier set from the 33.62344
notebook: cost 244,296,642, T = 12,872, Q = 405, λ_eff = 46.8615), none of the knobs below found a gain
that keeps the words. The stage is a guarded optimiser: on that set it returns `changed: False` and copies
the input unchanged. It does give real gains on weaker inputs. On Tony Li's 32.85 build, it cuts the cost
from 255,214,794 to 253,352,467 (−0.73%, official verifier PASS) by swapping in cheaper Atlas loaders that
load the same words. If the baseline-parity stage brings in the 33.68 build's loaders, passing them in as a
pool is the way to pick up its 5 Toffolis per pass without changing any words.

**Expected gain on the chemistry cost from this stage alone, on the frontier input: 0** (high confidence).
With the 33.68 loaders added as a pool: up to −10 T out of 12,872 (−0.08%), but only if their words
match the frontier words batch for batch (medium confidence; the swap is exact or it does nothing).

## Cost structure (why only the loaders matter)

`cost = λ_eff · T · Q`. The table is (R, B, C) = (9, 127, 45), brot = 7 and J = 5. The verifier's
heuristic part is fixed at 6,422 Toffolis, made up of outer prep 335, inner prep 4,137 and Givens 1,950.
Q = 83 (persistent) + J·brot (35) + max(287 heuristic temp, 82 loader temp) = 405. The loaders' qubit
count (128, at the cap) never sets Q. So with the table and words fixed, the only lever is the loaders'
*executed* Toffolis: 6,450, which is 3,225 per pass, forward plus reverse.

## What the stage does

Entry point: `cmd_chem_optimize(a)`. It runs the **official verifier** on the input to get the baseline,
writes a full candidate directory to `a['out']` (all 15 `.kmb` files plus `submission.npz`, starting as a
copy of the input), and applies the following knobs:

1. **`peephole`** (exact; words unchanged). A symbolic classical simulation of every loader runs over the
   exact 2·NV shots the verifier simulates:
   - NV forward shots: the word registers start at batch k−1 and must end at batch k.
   - NV reverse shots: they start at batch k and must end at batch k−1.

   Each qubit's value is stored as a 2,438-bit mask. This matters because the public loaders read the
   word registers (batch k−1) as Toffoli controls, so the simulation is seeded with the recovered words.
   For each CCX:
   - If its product lies in the GF(2) span of the other qubits' current values plus the constant 1, the
     CCX is replaced by CX/X gates (or deleted if the product is 0).
   - If the CCX is an uncompute (its target already holds the product), it becomes `HMR t b0;
     CZ a b if b0`, which is measurement-based uncompute with an exact phase fix-up. No `R` is used.

   Rewritten loaders are re-checked symbolically. The final candidate must also pass the official
   verifier.
2. **`pool_swap`** (exact; words unchanged). For each k, loader files from `a['pools']` with fewer static
   Toffolis are tested against this family's (batch k−1, batch k) by the same simulation. Their
   `selection` and `word_j` qubits must be identical. The cheapest valid loader is swapped in.
   - For Atlas pools, the `circuits.csv` at the dataset root is used to pre-filter, so the 1 GB of KMX is
     not parsed. `angle_k` is taken from that CSV or from an `angle_k_<k>` file name.
   - `pool_same_k=False` also tries loaders recorded for other positions.
3. **`probe_brot`** (report only): the words re-quantised to brot − 1, at the family's W/H2_I.
4. **`shape_table`** (report only): heuristic T and Q for J ∈ {3, 4, 5, 6} and brot ∈ {6, 7}, and the
   loader Toffoli budget per pass at which each shape would break even.

**Guard.** The candidate is kept only if the official verifier returns PASS and `score < baseline`.
Otherwise the input's loaders are written back to `out` and the result says `changed: False`. The input
directory is never written to. Its `submission.npz` (W, H2_I) is copied byte for byte, so orecord's
fixed-word refit (`cmd_chem_refine`) can still run afterwards as before.

## Measured results (local runs, macOS kickmix 1.0.0 wheel, official verifier)

| Knob | Input | Result |
|---|---|---|
| baseline | Atlas frontier | PASS 244,296,642.568 (matches the receipt), 7.5 s per verify |
| peephole | Atlas frontier | **0 / 3,225** Toffolis removable. 0 in-span products, 0 Toffoli uncomputes (all 1,543 compute-into-zero ANDs are cleared by HMR+CZ already), 0 duplicate products, 0 dead ancillas |
| peephole | Tony 32.85 | 0 |
| peephole | Syed portfolio | 0 |
| pool_swap (Atlas 1,865 loaders, same k) | Tony 32.85 | 6 loaders swapped (k = 0, 1, 2, 6, 8, 11): 3,465 → 3,416 per pass, **255,214,794 → 253,352,467**, official PASS, 30 s |
| pool_swap (Atlas + Tony + Syed, all k, 1,393 candidates tested) | Atlas frontier | 0. The frontier already uses the per-k minimum loader in the Atlas (it matches `circuits.csv` at every k). 56 s |
| probe_brot 7 → 6 | Atlas frontier | error_1 = 4.31 Ha, error_2 = 0.839 Ha (round); 4.27 / 0.843 (floor). The limit is 0.020: **fails by about 200×** |
| probe_brot 7 → 6 | Tony 32.85 | error_1 = 4.01 Ha, error_2 = 0.859 Ha: fails |

**Shape table** (frontier, same λ_eff; break-even = loader Toffolis per pass at which λ·T·Q is unchanged):

| brot | J | loaders | Q | heuristic T | loader budget per pass (now 3,225) |
|---|---|---|---|---|---|
| 7 | 3 | 25 | 391 | 6,422 | 3,455 |
| 7 | 4 | 19 | 398 | 6,422 | 3,338 |
| 7 | 5 | 15 | 405 | 6,422 | 3,225 (current) |
| 7 | 6 | 13 | 412 | 6,422 | 3,116 |
| 6 | 5 | 15 | 400 | 6,122 | 3,455 (moot: accuracy fails) |

The frontier loaders split into two parts:
- about 82 to 147 "address/word monomial" ANDs per loader. These are recomputed in every loader,
  because the workspace must be clean after each circuit, so they cannot be shared across loaders.
- about 118 output Toffolis for 35 output bits.

A J = 4 regrouping would therefore cost about 82 + 118·4/5 ≈ 176 × 19 ≈ 3,350 to 3,400 per pass,
against a budget of 3,338. That is break-even at best. J = 3 would cost about 25 × 153 ≈ 3,850 against a
budget of 3,455, which is a clear loss. Either regrouping would also need a new multiplicative-complexity
loader compiler, which none of the attached datasets ship. **Verdict: no gain (medium-high confidence).**

## Joint word + weight refit: why it is not run

The task asked for it, so here are the numbers.
- λ_eff can fall at most to its floor of about 46.79, which is ≤ 0.153% below today's 46.8615.
  Weight-only refits are already saturated at error_1 = error_2 = 20.000 mHa.
- Any word change means changing a loader. The cheapest exact single-address patch needs an 11-bit
  address-equality AND. Even reusing existing monomials, that is at least 1 Toffoli per pass, which is
  2 in T (0.0155% of T). A fresh 10-AND gadget is 20 in T (0.155%), which is the *entire* λ headroom.
- "Free" CX edits, which XOR an existing intermediate value into an output bit, flip words on that
  value's whole support. Because loaders k+1 and later read batch k as controls, such an edit also
  cascades into the later loaders' inputs, and it breaks their reverse pass unless they are re-synthesised.
- To pay off, each edit would have to capture ≥ 10% of all remaining λ headroom.

**Verdict: not worth implementing.** The stage leaves the words alone and keeps orecord's fixed-word
W/H2_I refit as the λ lever. GPU was not used: everything here is bit-mask simulation or one 0.5 s
float64 metric call, and no GPU is available locally.

## Calling it from the notebook

In the kickmix subprocess, run `python stage_chem.py chem_optimize '<json>'`. It prints one JSON line.
You can also import the module and call `cmd_chem_optimize(dict)`. `VQCC_COMP` must point to the
competition root.

```python
r = lib_stage('chem_optimize', dir=str(CHEM_FINAL), out=str(BUILD / 'chem_stage'),
              budget_s=900, salt=SALT,
              pools=[str(ATLAS / 'kmx/chemistry/loaders'),        # circuits.csv at the ATLAS root is used
                     str(TONY / 'chemistry/loaders_kmx'),
                     # + the 33.68 build's dfthcsos dir if the baseline-parity stage produced it
                    ],
              pool_same_k=True, peephole=True, probe_brot=False, shape_table=True)
# r['changed'] -> True: use BUILD/'chem_stage' (already officially verified, r['after']); then run cmd_chem_refine on it
```

Other helpers:
- `cmd_chem_peephole({'dir'})`: per-loader report only.
- `cmd_chem_probe_brot({'dir'})`
- `cmd_chem_shape_table({'dir'})`

**Runtime.** Local times are 25 to 60 s: two official verifies at about 7.5 s each, the pool scan and
the symbolic simulation. On Kaggle CPUs, expect about 2 to 3 times that. `budget_s` bounds the search
phases; the final official verify always runs.

**Tests.** `tests/test_stage_chem.py` (5 tests, about 50 s; `venv/bin/python -m pytest tests/test_stage_chem.py -q`)
checks that:
- the symbolic simulation equals the officially recovered words on every loader;
- the cost reconstruction equals the official score (244,296,642.568);
- the peephole finds nothing on the frontier;
- injected redundant Toffolis are removed and the family still loads identical words on all 1,219
  addresses, with the phase verified at 64 shots;
- the optimiser leaves the frontier byte-identical, and on a corrupted family it writes a candidate
  that passes the official verifier under a different salt.

Credits: the loaders are ThemBones / Almond Labs / the Atlas frontier lineage (via Tony Li's Apache-2.0
package and the QCC Circuit Atlas). The fixed-word refit is orecord's.
