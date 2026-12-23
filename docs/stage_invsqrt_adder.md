# invsqrt Step 3: an extra carry slot in the uncompute adders (killed)

Circuit: Atlas 19ac00a3, 36 qubits, 1,433.26 Toffolis/shot, official cost 60,127.79 (model 60,128.01).
Question: can a 4th carry slot, or another cheaper adder schedule, built with our own code at 36 qubits, cut
the cost of the uncompute adders? **Verdict: no. The kill gate tripped about 3 hours in. Nothing was built, no
verifier run was needed, and the circuit and notebook are unchanged.**

## 1. The adders and an exact cost model

Each uncompute adder is an in-place ripple adder `b += a` (carry-in `NOT q29` in the main family). The carries
go into slots, temporary-AND style, and are erased by HMR (measurement-based uncompute). Erasing `c_i` leaves a
phase `(-1)^{c_i}` with probability 1/2. Because `c_i = a·b ⊕ c_{i-1}(a ⊕ b)`, that phase is Clifford (free)
only while `c_i` or `c_{i-1}` is on a wire. With 3 slots, `c_{i-1}` is often already gone. The fix-up must then
recompute the chain from `c_0`, which is where the nested 1/2, 1/4, 1/8 and 1/16 branches come from. The
carry-tracking check (bit-sliced simulation, every slot compared with the true carries `MAJ(a_i, b_i, c_i)`)
confirms this reading: for example, block 14077 holds c1→q22, c2→q34, c3→q22, c4→q27, c5→q22, then branches on
the HMR outcome of c2.

As an MDP, the adder becomes a pebble game. The state is (carries on wires, phases owed, forward progress),
compute costs 1 Toffoli times the branch probability, and erasure is free but random. Exact value iteration
(`tools/invsqrt_adder_dp.py`) gives:

| N carries | 3 clean slots | 4 clean | 5 clean | unlimited | 3 + dirty borrowed slot | 3 + 4th at C=0.5 / 1 / 2 per acquisition |
|---|---|---|---|---|---|---|
| 3 | 4.000 | 4.000 | 4.000 | 4.000 | 4.000 | 4.0 / 4.0 / 4.0 |
| 4 | 5.500 | 5.000 | 5.000 | 5.000 | 5.500 | 5.5 / 5.5 / 5.5 |
| 5 | 7.000 | 6.500 | 6.000 | 6.000 | 7.000 | 7.0 / 7.0 / 7.0 |
| 6 | 8.500 | 8.000 | 7.500 | 7.000 | 8.500 | 8.5 / 8.5 / 8.5 |
| 7 | **10.250** | **9.500** | 9.000 | 8.000 | 10.250 | 10.0 / 10.25 / 10.25 |
| 8 | 12.000 | 11.000 | 10.500 | 9.000 | 12.000 | 11.5 / 12.0 / 12.0 |

For the 3-slot column, the model matches the measured per-adder cost of our circuit exactly (exhaustive per-op
profile over all x). **So our 3-slot schedule is already optimal.** No rescheduling with 3 slots helps.
Adding slot-free payment (two CCZ with `c_{i-2}` present) also leaves 10.25 unchanged.

## 2. Inventory (executed Toffolis/shot, all x)

| adder | ops | N | measured | 4 free slots | saving |
|---|---|---|---|---|---|
| A1 | 12230–12330 | 4 | 5.50 | 5.0 | 0.50 |
| A2 | 12355–12490 | 5 | 7.00 | 6.5 | 0.50 |
| A3 | 12510–12690 | 6 | 8.50 | 8.0 | 0.50 |
| A4 | 12710–12940 | 6 | 8.50 | 8.0 | 0.50 |
| A5–A18 (14×, period 587) | 12940–21110 | 7 | 10.25 each (143.5) | 9.5 each | 10.50 |
| B1 (both branches) | 21300–22150 | 6 | 8.874 | 8.0 | 0.87 |
| B2 | 22400–22880 | 5 | 7.251 | 6.5 | 0.75 |
| B3 | 22880–23380 | 4 | 5.75 | 5.0 | 0.75 |
| B4 | 23460–23690 | 3 | 4.25 | 4.0 | 0.25 |
| **total** | | | **199.1** | | **≈15.1** |

- A adders use slots q22/q34/q27, operands a = q15.., b = q24/q25/q29/q31/q0.. (shifted per step), and a sign
  complement cascade on q5..q8.
- B adders use q22/q27/q35 (and q34/q30).
- Ceiling: a clean 4th slot, free at every adder, saves at most ≈ 15.1 Toffolis/shot (−0.9%, ≈ +0.10 score).
  That is not the public ~25.
- A 5th slot would be needed to cut a further 0.5 per N=7 adder. The public profile, with almost no 1/8-level
  Toffolis in the uncompute, looks like ≥ 5 slots or a different design. That is an inference only.

## 3. Price of the slot (inside the adders every other qubit is non-zero; only q22/q27/q34 are ever all-zero)

1. **Dirty borrowed slot** (Häner–Roetteler–Svore toggling; many qubits are untouched for long stretches,
   e.g. q28/q32/q33 over 11,689–34,699). It cannot be erased by HMR, so each use costs +1 Toffoli. The DP gives
   **0 saving** for every N, even with a free toggle. Dead.
2. **Erase a held value and rebuild it.**
   - Per adder: with acquisition cost C ≥ 1 Toffoli (C = 1 is the cheapest non-linear case: MBU erase of an AND
     plus a 1-Toffoli rebuild), the saving is 0 for N ≤ 8. The earlier map found no linear or quadratic
     rebuildable qubit in 414 of 415 36-wide windows.
   - Over a span of adders, the long-idle qubits are:
     - q28/q32/q33 hold the 3-bit normalisation shift: all 8 values occur, and none is a function of the other
       35 qubits. They cannot be freed or compressed.
     - q23/q24/q30/q31/q35 are functions of the others, but greedy search over all x shows ≥ 14 other qubits
       still leave ~98% of x undetermined. They are wide arithmetic functions: rebuild ≫ 10 Toffolis plus
       ancillas, against a ≤ 9.75 ceiling (q35's span 12,109–20,536 covers 13 N=7 adders).
   - Dead.
3. **Slot-free carry scheme**: covered by §1 (3 slots already optimal; CCZ payment does not help). Dead.

## Result

- Net saving at 36 qubits: ≤ 0 for every design found. Upper bound with a magically free slot: 15.1 Toffolis/shot.
- Rotations: untouched (no phase change), so no refit.
- Projected local score change: 0 (33.62274 unchanged).

Files: `tools/invsqrt_adder_dp.py` (the model, runs in ~5 s), this note. Scratch analysis is in
`/private/tmp/claude-501/s/366890145034/scratchpad/adder/` (carry tracking `t2.py`, zero-qubit scan `zeros.py`,
idle gaps `untouched.py`/`hist.py`, shift-count check `combos.py`).

Credits: Gidney, *Halving the cost of quantum addition* (arXiv:1709.06648; temporary AND / MBU); Häner,
Roetteler, Svore (arXiv:1611.07995; dirty ancillas); Cuccaro et al. (quant-ph/0410184). Circuit analysed:
Syed Asad Ali → Moran Zavdi → Atakan Aldemir lineage (Atlas 19ac00a3, Apache-2.0). No public circuit was used.
