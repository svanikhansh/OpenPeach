# invsqrt stage (`src/openpeach/stage_invsqrt.py`)

The invsqrt stage is a guarded optimiser that works on any invsqrt circuit (`.kmx` or `.kmb`). Each pass is kept only when two things hold. First, an exhaustive model check over every legal x passes and the modelled cost drops by at least `min_gain` (default 1.0 cost unit). Second, the official verifier screen passes (`verify_submission_invsqrt.verify` at 1 shot per x, 3,133,452 shots) and its score is strictly below the current winner's screen score. If no pass is kept, `out` holds the input unchanged. A `.kmx` input is re-encoded to `.kmb`; this is byte-identical for Atlas 19ac00a3 (SHA-256 `19ac00a3612d…`). The stage never modifies its input.

## Notebook call

```python
from openpeach.stage_invsqrt import cmd_invsqrt_optimize
r = cmd_invsqrt_optimize({'path': WINNER_INVSQRT,          # .kmb or .kmx; never modified
                          'out': '/kaggle/working/cand/invsqrt_stage.kmb',
                          'budget_s': 900, 'workers': 4,
                          # optional knobs
                          'passes': ['peephole', 'merge', 'rot'], 'screen': True,
                          'min_gain': 1.0, 'rot_drop_all': False})
# r: changed, before/after (modelled), screen_before/screen_after (official screen, when a pass was screened),
#    passes [per-pass entries with modelled_before/after, accepted, reason], log, wall_seconds
```

The stage needs the environment variable `VQCC_COMP`, set to the competition root. It adds `COMP/verifiers` to `sys.path`, and adds `COMP/kickmix` only on Linux. A CLI form also exists: `python stage_invsqrt.py '{"path": ..., "out": ...}'` prints one JSON line.

Runtime on a 10-core Mac: 60 s and 2.5 GB RSS on 19ac00a3, 29 s on Tony Li's build. Each pass that reaches the official screen adds about 14 s on 10 cores (roughly 40 s on 4 Kaggle cores).

## The model

The stage includes a packed classical simulator: 64 shots per uint64 word, every x from 1 to 3,133,452 in one batch, about 3.5 s per run. Its semantics follow the kickmix semantics documented in the QCC Circuit Atlas `kmsim` (asteriospanoras, Apache-2.0). On 19ac00a3 it reproduces the official 200M-shot receipt exactly:

| | official receipt | model |
|---|---|---|
| rotation eps | 3.0347127157720326e-13 | 3.0347127157720326e-13 |
| worst error / tol | 0.9988234118645649 | 0.998823411844556 |
| mean Toffolis | 1433.2505 | 1433.2569 (HMR sampling) |
| cost | 60,127.79 | 60,128.01 |

The min margin, min(tol − |err|), is 58,803,256 units of 2^-64 turns. It is identical in the model, the screen and the full verify. This is because the phase is deterministic per x: it is the same for two measurement seeds, and this is checked.

## Passes

1. **peephole** removes Toffolis using facts that hold over every legal x and every simulated measurement branch:
   - A CCX whose target already holds `a AND b` (an uncompute) becomes `HMR t -> m; CZ a b if m`. This is measurement-based uncompute: 0 Toffolis, with the exact phase fixup. The stage never emits `R`.
   - A Toffoli-like gate whose product is always 0 is deleted. One with a constant-1 control, or a control that implies the other, becomes a CX, CZ or SWAP. One whose product equals an existing wire (or its complement) becomes a CX or CZ from that wire.
   - A conditioned op keeps its condition by being wrapped in PUSH/POP.

   The pass iterates up to 4 rounds.
2. **merge** does register allocation. The occupancy of a qubit at op k means it is non-zero in some shot before or after op k, or op k touches it. The pass greedily colours scratch qubits whose occupancies are disjoint, then compacts the indices. The x register keeps its indices.
3. **rot** refits the rotations. The phase is `D(x) + Σ_i a_i·b_i(x)`, where `b_i(x)` is the (deterministic) value of the rotated qubit. So maximising the verifier's min margin over the rotation angles is a linear program. The pass solves it with HiGHS using cutting planes. It starts from the 20k tightest rows on each side, 60k random rows and one row per distinct bit pattern, then adds violated rows until the exact integer margin matches the LP. It then tries dropping rotations greedily (smallest angle first), re-solving the LP each time, and keeps a drop only if the verifier's formula `Q·(T + (t + n_rot·(0.56·log2(1/eps)+5.3))/4)` falls. Refitted angles are written as exact dyadic decimals (multiples of 2^-63 half-turns). A test checks that kickmix reads them back bit-exactly.

## Measured results

| input | modelled before | peephole | merge | rot refit | rot drop | after |
|---|---|---|---|---|---|---|
| Atlas 19ac00a3 (36q, Syed → Moran Zavdi → Atakan Aldemir lineage) | 60,128.01 | 0 rewrites | 36 → 36 | margin 58,803,256 → 58,803,290 (−0.0001) | every one of 33 infeasible | **unchanged** |
| Tony Li 68eb8c13 (39q; Geremie Yeo divider, jackvd carry) | 61,696.16 | 0 | 39 → 39 | already optimal | infeasible | **unchanged** |
| 12 more Atlas circuits (36–39q) | — | 0 | no merge | — | — | — |

**Result: no gain on any public circuit tested (high confidence).**

- **Rotations.** No spare precision is left. The authors already balanced the angles: many inputs (x = 1395, 1,274,250, 3401, …) sit at the same margin to within 20 units. The LP confirms the angles are optimal. Dropping even the smallest rotation (2^-36 turns) leaves a margin of −38,987,484, and every larger rotation is worse; all 33 were tried. Doubling the margin would only be worth about 4.6 Toffoli-equivalents anyway. The "2^-28.6 spare" figure does not apply to these circuits.
- **Qubits.** 19ac00a3 is at 36 live qubits over 7,322 ops, in 425 separate peak segments. Every scratch qubit is busy at every peak, so no renaming lowers Q. Lowering Q needs op reordering or arithmetic redesign.
- **Toffolis.** No Toffoli in any of these circuits is an uncompute that is not already measurement-based, has a constant or implied control, or has a product already on a wire.
- **Parity with 59,875.75 (−7 Toffolis).** Not reproduced. Tony Li's `carry.py`, `lend29.py` and `build.py` anchor on exact v90 gate windows (`locate` raises on 19ac00a3), so they do not port as-is. I probed generic "delayed phase correction" on 19ac00a3: moving each measurement-conditioned fixup (82 condition bits, roughly 17 Toffolis at 0.5) to a later point where its phase function is a wire or a product of two wires. No such later point was found in the sampled search. The fixups in the uncompute sweep need carries that are being destroyed. The 7-Toffoli saving in the "Borrowed Carry and Delayed Phase Correction" build therefore needs that build's hand transplant, or its file, as a candidate (stage 1, baseline parity).

The passes are still worth running in the notebook. Because they are generic, they will catch redundancies in any new or spliced candidate (for example orecord's generator, or a future transplant), at a cost of about 1 minute.

## Tests

`tests/test_stage_invsqrt.py` has 9 tests and runs in about 28 s:

- The packed simulator matches the kickmix phase.
- MBU and constant-control rewrites preserve the action under 3 measurement seeds, lower the Toffoli count and emit no `R`.
- Conditioned rewrites keep their condition.
- A merge lowers Q from 26 to 24 and preserves the action.
- Live ranges never merge.
- The LP margin is exact and improves.
- The cost formula matches the verifier.
- On 19ac00a3, the model matches the official receipt, and refitted angles round-trip through kickmix bit-exactly on the 64 tightest inputs.

Run them with `VQCC_COMP=data/competition python -m pytest -q tests/test_stage_invsqrt.py`.

## Credits

Circuits analysed:

- the Syed Asad Ali → Moran Zavdi → Atakan Aldemir lineage (Atlas 19ac00a3)
- Tony Li's build, with Geremie Yeo's divider and jackvd's carry transplant
- orecord's generator and notebook helpers

The simulator semantics follow asteriospanoras' QCC Circuit Atlas `kmsim`. All of these are Apache-2.0.

## Dec 22: certified rotation refit and the 35-qubit test (19ac00a3)

**Rotation refit: proved optimal, 0 gain.**
- **Setup.** With the 33 rotated bits fixed, the margin is a linear program over 6.27 M constraints (both sides for all 3,133,452 x). Every x has its own rotated-bit pattern, so no row reduction is possible.
- **Method.** Cutting planes with exact int64 re-checks of every candidate, and no box on the angle changes. The bound comes from an exact rational dual certificate (Fractions, 28 constraints): weights y ≥ 0 with Σy = 1 and Σ y± B = 0 bound the margin for every real or integer angle change.
- **Result.** The certified upper bound is 58,803,291.8 units. The current margin is 58,803,256, and the best integer refit gets 58,803,289. The headroom is 36 units out of 5.9e7, about 3e-6 Toffoli-eq.
- **Ceiling.** For comparison, err = 0 everywhere would give min tol = 621,138,291 (10.6x, about 15.7 Toffoli-eq). The rotated bits we have cannot reach it.
- **Why the old fit "failed".** On the 80k starting rows the LP margin was +58.8 M while the true integer margin was −10.1e9. The cause was a missing active set, not scaling or rounding. Per-row norm scaling changed nothing. The loop converges in 3–4 rounds of adding violated rows.
- **Drops.** All 33 single-rotation drops are certified infeasible. The smallest (2^-36 turn) has a margin upper bound of −38,987,482.
- **Extra rotation.** Column generation over every unconditioned (op, qubit) value found 8,803 columns that raise the LP. The best 12 tested as a 34th rotation give at most 1.37x the margin, at a cost of 60,315 against 60,128. Paying for an extra rotation needs at least 2.9x.
- **Scripts:** scratchpad `rotfit/` (reduce.py, cert.py, drops.py, colgen.py, add34.py).

**35 qubits: killed.**
- **Live map.** Live count reaches 36 in 415 windows (6,979 ops, ops 6,526–33,669). Only 1 window has an idle qubit that can be rebuilt with CNOTs alone.
- **Information-bound windows.** In 10 windows no idle qubit is a function of the other 35 (checked exactly over all x).
- **Cost of evicting.** Covering the rest takes at least 42 evict-and-rebuild steps, each a degree > 2 function, so at least 168 Toffolis/shot against 48 per qubit. Borrowing an x qubit dirty costs at least 311.
- **q28.** The normalization flag (x < 2^14, later 64 ≤ x < 2^14) is held from op 118 to the end and is never recoverable from the other qubits.
- **Scripts:** scratchpad `inv35/`.
