# Track C: a different invsqrt family (verdict: killed at the model gate)

Goal: an OpenPeach-generated invsqrt circuit from a different function-approximation family, at 36 qubits or fewer, cheaper than the public circuit.

Kill gate: a modelled cost of 58,300 or less, about 3% under the fallback (Atlas 19ac00a3, 36 qubits, cost 60,127.79). Any Q/Toffoli trade that beats 58,300 also counts.

**Verdict: no family passes, and none comes close. No generator was built. `src/openpeach/track_invsqrt.py` and `tests/test_track_invsqrt.py` were not created. The notebook should keep the current invsqrt path (Atlas 19ac00a3 plus `stage_invsqrt`).**

## What the verifier asks for

From `data/competition/verifiers/invsqrt/verify_submission_invsqrt.py`:

- **Registers.** The `x` register is 22 qubits; legal x runs from 1 to 3,133,452. x must be restored, and every other qubit is scratch that must end in |0>.
- **Accuracy.** The phase in turns must be within `tol(x) = 2^-24 / sqrt(x)` of `1/sqrt(x) mod 1`. This is a relative error of 2^-24, checked in 2^-64-turn fixed point.
- **Cost.** Cost = Q × (mean executed Toffoli-like gates + T/4).
  - Each non-T Z_POW costs `0.56 log2(1/eps) + 5.3` T.
  - `eps = pi × min_margin / 2^64 / n_rot`.
- **Toffoli budget.** At Q = 36 the gate allows C ≤ 1,619 Toffoli-equivalents, against 1,669 for the public circuit. That is about 50 fewer.

## How the public 36-qubit circuit spends its cost

I ran a per-op profile with the packed simulator from `stage_invsqrt.py`, over every 31st x. The script is `/private/tmp/claude-501/s/366890145034/scratchpad/trackC/profile.py`.

| segment | mean Toffolis | live scratch qubits |
|---|---|---|
| forward compute (ops 0 to about 10,570): pair-wise normalisation, then the 12-bit root and the numerator/denominator set-up | about 645 | climbs to 14 |
| phase window (ops 10,577 to 11,619): all 33 rotations, driven by divider bits | about 65 | 14 |
| reverse / uncompute | about 723 | 14, falling to 0 |
| 33 rotations at eps 3.03e-13: 33 × 7.15 Toffoli-equivalents | 236 | — |
| **C** | **1,669** | **36 qubits in total (22 x + 14 scratch)** |

Family: the Syed Asad Ali → Moran Zavdi → Atakan Aldemir lineage, with Geremie Yeo's divider and jackvd's carry. It works in three steps:

1. Normalise x by bit pairs.
2. Take a 12-bit root.
3. Run a streaming division. Each quotient bit is recovered from the parity of the even remainder: if D is odd, then 2r = r' + qD, so q = r' mod 2. Because of this the quotient bits are never stored. Each bit is rotated as it appears.

This trick is why the circuit fits in 14 scratch qubits: no output register and no phase-gradient register are ever held. The cost is roughly 2 × forward + window + rotations, so every family has to pay its forward arithmetic twice.

## Bounds that apply to every family

- **Rotations.** The rotated bits form an additive grid, so its step near the smallest target value must be at most `2 tol(max_x) = 2^-33.8` turns. With binary weights, after the Clifford and T weights 1/2, 1/4 and 1/8 are taken out, that leaves at least 31 rotations, and realistically 32 once the arithmetic error is allowed for. The public circuit uses 33.
  - So at most 1 to 2 rotations could be saved, about 7 to 14 Toffoli-equivalents (0.4 to 0.9%).
  - Stage 3 already showed that dropping any rotation of 19ac00a3 makes the LP infeasible.
  - An information count gives about 2^25.8 phase codes, which is at least 26 free-angle terms. A subset-sum grid cannot be logarithmic, so that floor cannot be reached.
- **Width.** 36 − 22 = 14 scratch qubits. Any family that stores the output value y (about 26 bits for 2^-25 relative accuracy) needs at least 48 qubits before it holds any temporary. Only a family that streams its output bits can work at 36 qubits.
- **Uncompute.** Erasing a register that holds a nonlinear function of x by measurement leaves a phase fix-up that needs the same function again. Forward arithmetic is therefore paid about twice in every family. Measurement-based uncompute only saves on AND gates, carries and QROM unloads, and the public circuit already uses it (1,606 HMR).

## Families considered and their models

The models are optimistic lower bounds: Gidney adders with measurement-uncomputed carries, truncated multiplies, unary-iteration QROM at 1 Toffoli per entry, measurement-based unload at 2√L, and the public rotation cost of 236. The script is `/private/tmp/claude-501/s/366890145034/scratchpad/trackC/families.py`. Its output is in `families.out` next to it.

Interval counts were checked numerically. I fitted Chebyshev polynomials on uniform intervals of m in [1, 4), densely sampled, with target relative error 2^-25 (half the tolerance):

- linear: 3,762 intervals
- quadratic: 206 intervals
- cubic: 48 intervals

The brief's figure of "160 per octave" is consistent with this.

| family | Q (lower bound) | C (lower bound) | cost (lower bound) | arithmetic allowed by the gate at that Q | verdict |
|---|---|---|---|---|---|
| A. Normalise + 206-interval quadratic (QROM) + Horner + unshift + rotate (brief's OpenPeach-Inv) | 78 | 1,329 | 103,600 | ≤ 512 | FAIL (1.7x) |
| A′. Same with a 48-interval cubic | 84 | 1,290 | 108,300 | ≤ 458 | FAIL |
| A at 36 qubits | — | — | — | — | impossible: x (22) + y (26) = 48 > 36 |
| B. Newton-Raphson on a cubic seed: the official reference, built and measured (7,735 Toffolis, 260 qubits) | 260 | 7,971 | 2,072,000 | — | FAIL (34x) |
| B′. Newton-Raphson, optimistic: 3 truncated 26-bit multiplies per direction | 106 | 2,680 | 284,000 | ≤ 314 | FAIL |
| C. Digit-recurrence square root + reciprocal (brief audit) | 110 | 6,336 | 697,000 | ≤ 294 | FAIL |
| D. Piecewise-linear: 3,762-entry QROM with measurement-based unload | 66 | 4,779 | 315,000 | ≤ 647 | FAIL (QROM alone exceeds the budget) |
| E. Shift-add (CORDIC-like) multiplicative normalisation, 26 iterations | 86 | 3,356 | 289,000 | ≤ 442 | FAIL |
| F. Compute y, then add it into a phase-gradient register (36 qubits) instead of using 33 rotations | 100 | 1,309 | 131,000 | ≤ 326 | FAIL (gradient preparation still needs about 36 rotations) |
| G. Normalised root s, then a phase table over s (2,048 entries) plus a linear correction | 35 | 2,884 | 101,000 | ≤ 1,430 | FAIL (a phase lookup costs about 1 Toffoli per entry) |
| H. Normalised root + rational form + parity-quotient streaming division | 36 | 1,669 | 60,128 | — | the public family itself. Stage 3 found it locally optimal, and it is not a "different family" |
| Rotation-side: non-binary weights or fewer rotations | 36 | ≥ 1,655 | ≥ 59,600 | — | FAIL (at most −0.9%; the LP says even that is infeasible on the public bits) |

Why the families fail, in short:

- Every family that does not stream its output (A, B, D, E, F) needs at least 66 qubits. At that width the gate leaves at most about 650 Toffolis for all arithmetic, forward and reverse. The tables or multiplies alone cost more than that.
- The families that fit in about 36 qubits (G, H) either need a phase lookup with thousands of entries (G), or are the public design itself (H).
- Each scratch qubit is about 2.8% of the cost. The public circuit is the only known construction that keeps scratch at 14 with streamed output.

Other ideas I rejected:

- Gating work on measurement outcomes: HMR outcomes are random coins, so they cannot branch on x.
- Branching on a Z-basis measurement of data: this collapses the state. It is the same verifier blind spot as `R`, and it is not allowed.

## Tests, screen and verify

Not run, because the gate failed. Per the task: no circuit, toy test, screen or full verify. The only things run were:

- the classical profile of 19ac00a3: 1,433.26 mean Toffolis, at most 14 live scratch qubits, matching the receipt
- the numeric interval checks
- a build of the official NR reference, with its model error of 2^-25.07: 7,735 Toffolis and 260 qubits

## What would be needed to beat 58,300

Within the rules, the only lever left is a cheaper forward computation inside family H: the root, or the numerator and denominator, at 14 scratch qubits. Each Toffoli saved forward also saves about one in reverse, so about 25 forward Toffolis must go. Taken alone, that is tweaking the public circuit, which stage 3 found exhausted at the gate level. A rewrite of family H's arithmetic from the papers would be an own-code reimplementation of the same family, at months-of-tuning parity risk (see the brief's audit). I do not recommend it before the dqi and chemistry tracks.

## Credits

- **Circuits analysed:** the Syed Asad Ali → Moran Zavdi → Atakan Aldemir lineage (Atlas 19ac00a3); Tony Li's build, with Geremie Yeo's divider and jackvd's carry.
- **Reference circuit:** the official NR reference circuit (`nr_reference_circuit.py`), Google Quantum AI.
- **Simulator semantics:** asteriospanoras' QCC Circuit Atlas `kmsim`.

All of these are Apache-2.0. No public circuit, table or code was copied into OpenPeach.
