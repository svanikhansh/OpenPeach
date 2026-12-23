## Stage 2. invsqrt

Candidates: Tony's build, orecord's own generator, and the Atlas invsqrt sources at or below `INV_MAX_QUBITS` qubits.
Cost is `Q x (mean Toffolis + T/4 of the rotations)`. The screen runs every legal input once through the official
verifier (3.13 M shots, about 20 s each); it uses the same formula as the full check and lands within about 1e-4 of it.