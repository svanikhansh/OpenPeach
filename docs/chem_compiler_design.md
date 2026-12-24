# OpenSalt chemistry compiler (dfthcsos): design

Credits: Syed Asad Ali is the original builder of the chemistry loader compiler lineage (Apache-2.0,
`data/ext/syed/dfthcsos_generator`); later public loaders by Vladislav Lavrentev (V22), maoxin123, goodpjw2008 and
others. Our code is a clean implementation that is benchmarked against theirs.

## Why

Chemistry cost = lambda_eff * T * Q. T = 6,422 (state prep and Givens, fixed by shape (9,127,45), brot 7, J 5) +
the ANGLES part: the mean executed Toffolis of the 15 loaders, forward plus reverse = 6,434 today (V13). The loaders
are half of T. 1 static loader Toffoli = 2 T = +0.0018 score; 1% of loader Toffolis = about +0.017.
lambda_eff has a hard floor of 46.7862 (we are at 46.862); fixed-word refits are already optimal; C = 44 at fixed
words is infeasible (error_2 floor 20.55 mHa > 20). So the levers are (A) fewer loader Toffolis for the same words
and (B) new words that a cheap circuit can load, with a table that passes accuracy.

## What a loader is (measured on V13)

* Registers (verifier contract, `scoreinfra/circuits.py` `register_layout`): `selection` (11 qubits, address
  a in [0, NV), NV = 1219), `word_0`..`word_4` (7 qubits each, little-endian), plus workspace. At most 128 qubits per
  circuit (verifier QUBIT_CAP). Workspace must end |0>, no uncorrected phase (kickback is checked), selection unchanged.
* The verifier runs every loader k forward (words hold batch k-1, must end at batch k; batch -1 = 0) and then the
  SAME circuit again in reverse order (words hold batch k, must end at batch k-1). Toffoli cost = executed
  Toffoli-like gates per shot over both passes. So a loader must compute words ^= g_k(a) with
  g_k = batch(k-1) XOR batch(k), as a function of the address only (word-bit controls are only safe if invariant).
* V13 structure: about 148 products of affine forms of address bits (and of earlier products) into clean ancillas,
  about 95 products straight into word bits, CX fanout, then every ancilla is uncomputed by measurement
  (`HMR q b; CZ ... if b; Z ... if b` with exact phase fixups). Toffolis per loader: 243, 238, 205, 200, 205, 239, 205,
  238, 205, 199, 199, 238, 205, 199, 199 (total 3,217 static, 6,434 T).
* Freedom we may use: addresses >= NV do not exist (11-bit inputs 1219..2047 are don't-cares); at 2,315
  (address, angle) pairs the angle has no effect on the decoded vector (zero amplitude on the parent node), and angle
  0's MSB is a global sign (free). A change in loader k's word slot j at address a propagates to every later batch in
  slot j unless the next loader absorbs it.

## Interfaces (both workstreams use these)

`src/opensalt/chem_compiler/` (package; Python 3.13+, numpy, kickmix; no torch dependency):

* `spec.py`
  * `load_family(dir) -> Family`: angle_words (NV, 75), tree_edges, J, brot, NV, loader texts, static Toffolis.
  * `loader_targets(words, k, J=5, brot=7) -> (prev, cur)`: (NV, J) int arrays.
  * `dont_cares(words, tree_edges, brot=7) -> bool (NV, 75)`: angle positions with no effect on the vectors.
* `check.py`
  * `check_loader(text, prev, cur) -> dict(ok, toffoli_static, toffoli_mean, qubits, errors)`: exact symbolic check
    on all 2*NV shots (forward and reverse), including workspace-clean and a phase check (every HMR's fixup must equal
    its measured value as a function of the inputs). Must agree with the official verifier.
* `synth.py`
  * `compile_loader(prev, cur, care=None, budget_s=60, seed=0) -> str`: kickmix text for one loader, register
    layout identical to the public loaders (selection q0..q10, word_j q(11+7j)..q(17+7j), workspace above), <= 128
    qubits. `care` is an optional (NV, J*brot) bool mask (False = any value accepted; the emitted words then define
    the new batch, and the caller must propagate).
* `cli.py`: `python -m opensalt.chem_compiler compile <family_dir> <out_dir> [--budget S] [--workers N]` compiles all
  15 loaders for the family's words, keeps per loader the cheaper of (ours, input), checks each exactly, writes
  angle_k_*.kmb + submission.npz (unchanged), prints a JSON report.

`src/opensalt/chem_codesign/` (package; may use torch, GPU optional, must run on CPU):

* `fit.py`: torch implementation of the official metrics (error_1, error_2, Lambda, E_gap, lambda_eff), float32 for
  screening and float64 for gating, plus `pure_error2_floor(words, C)` (alternating per-group eigen fit, as in Syed
  Asad Ali's `safe_arm/numerics.py`) and a constrained refit at fixed words. Final gate always = the verifier's own
  numpy `evaluate_dfthc_angle_words` + `passes_accuracy`.
* `search.py`: word co-design: propose word changes that a cheap circuit can realise (edits of V13 loaders: product
  fanout, affine terms, dropped products, changes confined to don't-cares), screen accuracy first (error_2 floor),
  then refit, then price with the official cost formula; keep a candidate only if the official verifier passes and
  cost < the incumbent.
* `cli.py`: `python -m opensalt.chem_codesign search <family_dir> <out_dir> --minutes M [--device cuda]`.

## Rules

* Every shipped file must pass the official verifier (`data/competition/verifiers`, `dfthcsos.verify`) with the default
  salt and a second salt, and cost strictly less than the incumbent (243,995,920.2960325).
* No R resets of garbage, no Z-basis measurement of data to branch on it; HMR only on ancillas holding a known value,
  with exact phase fixups.
* Tests in `tests/test_chem_compiler.py` and `tests/test_chem_codesign.py`; fast (< 60 s each file).
* Notebook integration (a guarded `chem_compile` stage in `notebooks/cells`) is done after both packages exist.
