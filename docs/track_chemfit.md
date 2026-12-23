# Track 1: rounding-aware 6-bit DF-THC-SOS fit (stopped)

Status: **stopped on the coordinator's instruction after Track 2's loader gate failed**. No 6-bit table came
close to the 20 mHa limits, so the Track 1 gate was **not met**. The planned 7-bit retry on smaller shapes was
**not run**. Nothing in `notebooks/` or `src/` was changed. All code and tables are in the scratchpad
(`/private/tmp/claude-501/s/366890145034/scratchpad/track1/`).

Data used: only the official competition files (FCIDUMP, fixed shifts, the starter `submission.npz` for its
tree and for the vectors in one discarded test init). Nothing from `data/ext/` or any public table was used.

## Results (all from `VF.evaluate_words`, float64)

| shape (R,B,C) | leaves | brot | error_1 mHa | error_2 mHa | lambda_eff | E_gap | Lambda | file |
|---|---|---|---|---|---|---|---|---|
| (9,127,45) continuous fit, 12-bit words | 405 | 12 | 6.94 | 43.67 | 117.84 | 24.60 | 294.55 | `fit_9_127_45_cont_b12.npz` |
| (7,127,45) continuous fit, 12-bit words | 315 | 12 | 10.39 | 68.62 | 131.40 | 30.79 | 295.73 | `fit_7_127_45_cont_b12.npz` |
| (9,127,45) 6-bit: progressive rounding + 4 CD/refit rounds + 40 one-body CD sweeps | 405 | 6 | 129.8 | 205.7 | 105.20 | 19.56 | 292.75 | `fit_9_127_45_b6.npz` |

All files are in the scratchpad `track1/` folder. Each one loads with `VF.load_inputs`, and holds U, W
(lowercase w), H2_I, the fixed H1_I/Hsym_lower, tree_edges (the starter's log-depth tree), angle_words and brot.
J = 5 words per load is assumed throughout. lambda_eff is far from the 46.79 floor because the SOS
(lambda/E_gap) stage, phase B, never ran. These fits optimise error_2 only, with one-signed weights built in.

Loader statistics of the 6-bit table: the mean per-column entropy is 4.55 bits per 6-bit word per rank block
(32.9 of 64 values used). Each rank block has 127 distinct 30-bit values per load among its 127 rows, so there
are no whole-value runs. 18% of the words are 0, 16, 32 or 48.

## What was learned

1. **Fixed structure of the target.** 97.5% of ||T||^2 lies in the Coulomb block (pp|rr). That block is PSD and
   entrywise positive, so the orbitals are strongly localised. K0 = E_upper - ecore + eta*beta_1 = -559.132.
   The lambda floor needs h1' to be negative semidefinite (possum = 0). It also needs one-signed leaves with
   |W| >= s and E_gap just above 3.914898. negsum is free, because ½ΣW² trades against it in E_gap. The
   starter has negsum 11.3 Ha and still reaches E_gap 3.958.
2. **The continuous fit is the bottleneck.** I wrote an exact error_2^2 trainer: packed symmetric coordinates,
   analytic gradients checked against finite differences, and 0.1–0.2 s per evaluation on CPU. With L-BFGS it
   converges slowly at (9,127,45). A random init reached 350 mHa after 4,000 iterations. An init from
   starter-fit vectors reached 85 mHa after 4,000 iterations. The best init was the 76 basis vectors plus
   51 "pair" vectors per rank block, with weights from a symmetric NMF of the Coulomb block: 42 mHa after
   about 7,000 iterations, falling roughly as iterations^-0.45. The Z least-squares bound at fixed vectors is
   only about 20% below the current error, so the vectors are the limit, not the weights. Truncated Newton
   (trust-krylov) and variable rescaling did not help. A free-sign fit is only marginally better than a
   one-signed one, so the one-signed constraint is not what holds the fit back.
3. **6-bit rounding damage is about 5x the continuous error at this fit quality.** Per vector, 1 - overlap^2
   after 6-bit rounding is 4.4e-3 on the log-depth tree, 7.3e-3 on a coupling maximum-spanning tree and
   1.2e-2 on a path tree (7 bits: 1.2e-3). Integer moves of ±1 per angle never improved on naive angle
   rounding of single vectors. Results from the 46.6 mHa continuous checkpoint:
   - Progressive freezing along the Givens chain (5 edges per stage, refitting the free angles, w and W after
     each stage) gave 268 mHa.
   - Adding exact-objective two-body integer CD with weight refits brought that to 236, 221, 213 and then
     206 mHa over four rounds, still falling about 3% per round.
   - Soft quantisation (an annealed lattice penalty on all angles, then hard rounding and a refit) was worse,
     at 353 mHa.
4. **error_1 at 6 bits** came to 130 mHa after 40 one-body CD sweeps. h1' here is not SOS-tuned, with
   eigenvalues from -1.0 to +1.0. A small h1' (the ||h1'||^2 term `h1w` in the objective) would be needed.
   Main's finding also applies: two-body moves change h1', so error_1 has to be inside the CD objective.

## Gate verdict

FAIL / stopped. No shape reached both errors <= 20 mHa at 6 bits. The best 6-bit result was 130 / 206 mHa at
(9,127,45). The continuous fit itself is still at 44 mHa, above the limit before any rounding. The 7-bit
fallback was not attempted. For a restart, these would matter most:
- a much stronger continuous optimiser or more compute, to get the fit below about 8 mHa;
- the SOS phase (`phaseB.py`: kappa·lambda_eff^2 + E_gap floor penalty + h1w);
- CD on error_1 and error_2 together.

## Code (scratchpad `track1/`)

- `core.py`: the problem cache, exact err2/SOS objective (`core_eval`), Givens forward/backward and exact
  inverse, the angle model with freezing and the lattice penalty, and npz export.
- `phaseA.py` / `phaseB.py`: the continuous fits, error_2 only and joint SOS. `mk_basis_init.py` and
  `symnmf.py`: the basis-vector init.
- `prog_round.py`, `soft_q.py`, `cd2.py`: rounding by progressive freezing, soft quantisation, and exact
  integer CD (exact quartic delta, tracked value equal to recomputed) with weight refits.
- `finalize.py`: the E_gap guard, one-body CD rounding, official verification and npz export.

## Credits

Methods only:
- Lee et al., "Even more efficient quantum computations of chemistry through tensor hypercontraction"
  (PRX Quantum 2021): THC and L-BFGS fitting.
- The DF-THC-SOS / spectrum-amplification formulation in the competition's qaggle.tex and verifier
  (Low et al.).
- Rocca et al. and the THC least-squares Z literature: the Z-LS bound.
- Standard quantisation-aware training and progressive rounding.
