# First-principles audit scripts (Dec 22)
Paths assume the competition zip is extracted to /tmp/data. No public circuits, tables or words are used.
- rankbound.py: eigen-tail of the verifier's error_2 target (tei + S shift). Minimum number of leaves R*C for a given Frobenius error, for any factorization. 20 mHa needs about 290 leaves.
- chem2.py: verifier cost model (costs_prepare.py) across shapes, with loader Toffolis scaled as sqrt(addresses) from the public-level 6,440. Reports T*Q relative to (9,127,45).
- quant.py: naive rounding of the official starter baseline (12-bit) to 10/8/7/6 bits, scored with the verifier's own metric.
- bm.py: classical Berlekamp-Massey on the verifier's DQI distribution; counts quantum-by-quantum products and inverses per pass.
