# invsqrt carry / fix-up stage (`src/openpeach/stage_invsqrt_carry.py`)

Goal: cut expected Toffolis on our invsqrt circuit (Atlas 19ac00a3, 36 qubits, modelled cost 60,128.01,
receipt 60,127.79) with compiler passes in our own code, guarded by the official verifier. The public
"q33" build (cost 59,285.32) was used **as a design reference only**: its ops, blocks, angles and tables were
never copied or transplanted. It was read to classify what changed.

**Result: no pass lowers the cost of 19ac00a3 (high confidence). The stage is kept as a generic, guarded
pass for new or spliced candidates. About 20 of the 25.1-Toffoli gap come from one design change: a wider
carry window in the uncompute adders. No local rewrite of our circuit can reproduce it, because every qubit is
busy there. It needs a regenerated adder schedule plus a freed qubit (see "What remains").**

## Where the 842.7-unit gap comes from

The per-op expected-Toffoli profiles cover every x (`ref/ours.npz`, `ref/q33.npz`, made with `perop.py`).
Each Toffoli's execution probability shows how deeply it is nested under measurement outcomes:

| segment | probability level | ours (ops, Toffolis) | q33 reference | Δ Toffolis |
|---|---|---|---|---|
| forward (before the 1st rotation) | 1 | 645, 645.0 | 639, 639.0 | −6.0 |
| forward | 1/2 | 1, 0.5 | 0 | −0.5 |
| rotation window | all | 64.0 | 64.0 | 0 |
| uncompute | 1 | 588, 588.0 | 589, 589.0 | +1.0 |
| uncompute | 1/2 (incl. 3/4) | 208, 105.13 | 213, 106.50 | +1.37 |
| uncompute | 1/4 | 43, 10.75 | 38, 9.50 | −1.25 |
| uncompute | **1/8** | **154, 19.25** | **1, 0.125** | **−19.13** |
| uncompute | **1/16** | **10, 0.62** | 0 | **−0.62** |
| **total** | | **1433.26** | **1408.13** | **−25.13** |

In cost units: −904.6 from Toffolis, −31.5 from T-like gates (our 7 conditional T, see M4), and +93.4 from
q33's smaller margin (39,846,209 vs 58,803,256 units, which makes its rotations dearer). Net: −842.7.

## Mechanisms, with measured savings on our circuit

All "modelled" numbers are exhaustive over every legal x (3,133,452) with two measurement seeds, using the
packed simulator. A pass result is taken to the verifier only if the modelled cost drops. None did, so no
screen or full verify was run (the input is unchanged).

| # | mechanism (phrases from the reference lineage) | gap share in q33 | generic pass here | modelled saving on 19ac00a3 | verified |
|---|---|---|---|---|---|
| M1 | **Wider carry window in the uncompute adders** ("borrowed carry", "carry schedule", q33 borrow). Our adders keep only 3 carry slots (q22/q27/q34, cycled). A carry erased mid-chain by HMR needs a fix-up that recomputes the chain, and that recompute must erase further carries. This gives the nested 1/8 and 1/16 Toffolis (e.g. ops 15429–15559, 15672–15715, 13110–13240). | −19.75 (1/8 + 1/16 levels) | none possible as a local rewrite (see below) | 0 | — |
| M2 | **Delayed / early phase payment**: pay a fix-up phase with Clifford gates (Z/CZ conditioned on the same bits) at another op where it is a quadratic form of the live wires. | part of M1 | `region` pass (in place and ±400 ops) and an HMR scan | 0 (in place: 6 sample fits, all rejected on every x; delayed: 0 of 1,606 unconditioned and 0 of 102 conditioned erased values become quadratic later) | — |
| M3 | **Forward restructure**: normalisation chain near op 251 (12 → 10) and the forward fix-up block 9433–9642 (one conditional CCX at 1/2) | −6.5 | `region` pass | 0 (the 9443–9641 fix-up phase is not quadratic at the region) | — |
| M4 | **T-gate counter fix-up** (coordinator finding): after `HMR q24 b2124` @24539, the erased value v is paid as `4v ≡ 7·q3 + 6·q4 + Σ₅ q34(tᵢ) + 2·q4' + q3'` (mod 8), checked exactly on samples. That is 7 T at P=1/2 = 3.5 T/shot = 0.875 Toffoli-eq = **31.5 cost units**. | −31.5 units (q33 has t_base 1.0) | `tgroup` pass | 0: v is not a quadratic form at any op from 24540 to the end, and not quadratic plus one cubic term at any of the 1,183 ops from 24540 to 26840 (so no conditioned CCZ at 0.5). One CCZ per increment would cost 2.5 > 0.875. | — |
| M5 | Free-instruction cancellation (X/CX/CZ) | 0 | not needed: these gates cost nothing | 0 | — |
| M6 | Margin traded for cheaper arithmetic | +93.4 units (a cost) | analysis only, see below | n/a | — |

### Why M1 is not a local rewrite on our circuit

- **Qubits.** From a qubit occupancy map (a qubit counts as busy if it is non-zero in some shot or touched by an op), 101 of the 154 1/8-level Toffolis run with all 36 qubits live, 49 with 35 live and 4 with 34. No scratch qubit is idle across a whole adder: for example, none is free over ops 15400–15720, and the live count there is 35–36. No qubit is idle for 300 or more ops anywhere in 12,000–22,000. A 4th carry slot therefore needs a qubit freed q33-style: erase a long-lived value, then rebuild it later. The public text puts the rebuild at 9 Toffolis.
- **Fix-ups.** None of the costly fix-ups can be paid more cheaply (exhaustive negatives; a negative on a sample is also a negative on every x):
  - 0 of the 1,606 HMR-erased values becomes a GF(2) quadratic form of the wires at any later op (sample of 1,280 x). The 5 apparent hits near op 35,321 were rare-x false positives: they mismatch on 3–2,047 of all x.
  - For the 102 conditioned HMRs whose fix-ups cost ≥ 0.24 Toffolis, the same test ran on the active shots only (1,000 rows each, from a sample of 8,192 x), over a 3,000-op window: 0 of 102.
  - The `region` pass tests 565 wire-identity Toffoli regions (215 overlapping Toffoli-eq/shot) and found no Clifford form at the region itself.
- **37 qubits.** At 37 qubits, C must fall below 60,128/37 = 1,625.1 Toffoli-eq, a drop of 45. M1 offers at most 19.75. Dead.

Estimated value of a full M1 implementation (regenerate the 16 uncompute adders with 4 carry slots, plus a
freed and rebuilt qubit): at most 19.75 − ~9 (rebuild) − residual fix-ups ≈ 5–10 Toffolis. That is 180–360
cost units, about +0.03 to +0.07 score. It means writing our own measurement-branching adder generator for
this family. It is not a compiler pass.

### M6: what precision is there to trade?

- The binding input is small x: ours at x = 1,395 (tol 2.94e10 units, |err| = 99.80% of tol), q33's at x = 957. Both circuits have a median |err|/tol of 0.164, so large x has about 84% slack. Small x already uses the whole tolerance.
- The rotations cost 33 × 0.56/4 = 4.62 Toffoli-eq (166.3 cost units) per halving of the margin. q33's 0.678× margin costs 93.4 units, and it bought 25 Toffolis (905 units).
- For us, a precision cut pays only if it saves more than 4.62 × log2(1/f) Toffolis while keeping the small-x error at or below tol − f·58.8M. The rotation LP already proves our angles optimal (stage_invsqrt rot), and dropping any rotation is infeasible.
- A cut inside the arithmetic changes the small-x error first, because that is where the arithmetic error is binding. A compute/uncompute pair deletion breaks clean uncompute unless the whole dependency chain is mirrored. No generic cut was found.

## The passes

- **region**:
  1. Hash the wire state per op on a 6,144-x sample. Regions `[a, b)` with equal state at both ends, a balanced condition stack, Toffolis inside and no T or rotation are wire-identity pieces. Bits the region writes must not be read after it.
  2. The piece's phase F(x, bits) must be ±1. It is fitted over GF(2) as guard bits × (constant + wires + wire pairs) × (1 + up to 3 other bits read), at the region start or at any stack-free op within `delay` ops, provided the guard and read bits are not rewritten in between.
  3. A fit replaces the piece with Z/CZ (or NEG) under PUSH of the guards.
  4. A sample fit is then re-checked exhaustively on every x with two seeds; the final phase must be bit-identical. Pieces that fail alone are dropped.
- **tgroup**: non-rotation Z_POW fix-ups conditioned on one bit version, with at least one T. The summed phase must be ±1. It is fitted and replaced the same way.
- **Guard**: a candidate is kept only if (1) the exhaustive model is ok, with an identical final phase on every x (so the margin and rotation bits are unchanged, and the LP refit is a no-op), (2) the modelled cost drops by at least `min_gain`, (3) the official screen passes with a strictly lower score, and (4) with `verify: True`, the 200M-shot verify passes with a strictly lower cost. No R is ever emitted. Measurement-based erasure only.

The toy tests show the passes do find what they target:
- a Toffoli fix-up with a quadratic phase is replaced in place;
- a cubic CCZ fix-up is paid later, where x0·x1 sits on a wire;
- a whole compute–measure–fix-up block with zero net phase is deleted;
- a 7-T fix-up becomes one conditioned Z.

## Runs on 19ac00a3

| run | args | result | wall | peak RSS |
|---|---|---|---|---|
| 0 | `delay 0`, passes region + tgroup | region: 565 pieces, 6 sample fits, 0 pass on every x. tgroup: 1 group (7 T), no fit. **unchanged** | 92 s | 0.79 GB |
| 1 | `delay 400`, region | Stopped after about 60 min of CPU, before it finished (fitting at about 250 payment points per piece is slow). Nothing to report. The exhaustive HMR scans above already cover delayed payment of every costly fix-up. | — | 0.3 GB |
| guard check | 19ac00a3 with a redundant `CCZ q0 q1 q2` pair injected at op 13,000 (+2 Toffolis), run through `vqcc_lib.py invsqrt_carry` | The pair was found (zero phase, so deleted). Exhaustive model 60,200.01 → 60,128.01. Official screen PASS, 60,199.77 → 60,127.72, so **accepted**. This shows the accept path works end to end. | 182 s | — |

## Notebook call

This follows the pattern of `notebooks/cells/32_invsqrt_optimize.py`, as a new guarded stage after stage 3:

```python
def propose_invsqrt_carry(budget_s):
    out = INV_DIR / 'openpeach_carry.kmb'
    r = lib('invsqrt_carry', path=INV_WIN['target'], out=str(out), budget_s=budget_s, workers=WORKERS,
            passes=['region', 'tgroup'], delay=0, screen=True, verify=False, min_gain=1.0)
    save_json('invsqrt_carry.json', r)
    return dict(target=str(out), info=f"model {r['before']['cost']} -> {r['after']['cost']}") if r.get('changed') else None

INV_WIN = guarded('invsqrt_carry', 'invsqrt', INV_WIN, propose_invsqrt_carry,
                  lambda t: lib('screen_invsqrt', path=t, workers=WORKERS, salt=SALT))
# CLI form: python vqcc_lib.py invsqrt_carry '{"path": ..., "out": ..., "budget_s": 600, "workers": 4, "delay": 0}'
# r: changed, before/after (exhaustive model), passes [{name, toffoli_before, toffoli_after, accepted, reason,
#    pieces, fitted, chosen, ...}], screen_before/screen_after, verify (if asked), log, wall_seconds
```

To use it, add `'invsqrt_carry': dict(on=True, minutes=10)` to `STAGES` in `01_config.py`.

For the module to be embedded, `tools/build_notebook.py` needs `'stage_invsqrt_carry'` in `MODULES`, after
`stage_invsqrt`, which it imports. `vqcc_lib.STAGE_MODULES` already lists it. On 19ac00a3 the stage returns
`changed: False` in about 1.5 min with `delay: 0`, so in the notebook it is a cheap guard for future candidates.

## Tests

`tests/test_stage_invsqrt_carry.py` has 8 tests and runs in about 11 s:
- GF(2) solver;
- simulator against `stage_invsqrt.simulate`;
- in-place region fix-up;
- delayed payment, and dead-block deletion;
- T-group to Clifford;
- a non-Clifford piece is kept;
- bit safety;
- the 19ac00a3 T fix-up has no Clifford form.

Every toy rewrite is checked with kickmix on 512 x and 3 measurement seeds: identical phase, x restored, clean
scratch, fewer Toffolis, no R.

## Credits

- **Circuit analysed:** the Syed Asad Ali → Moran Zavdi → Atakan Aldemir lineage (Atlas 19ac00a3).
- **Design reference only, not copied:** the public q33 build in the same lineage.
- **Simulator semantics:** asteriospanoras' QCC Circuit Atlas `kmsim`.

All of these are Apache-2.0.
