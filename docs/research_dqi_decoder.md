# Research: a new dqi decoder (Dec 25, 2026)

Question: what would a dqi decoder about 0.77x the cost of today's best public one (e00da566, 3.043e11) need, and is
there a public route to it? The leaderboard top is 36.97; if the other two tasks are equal, that score needs ~0.77x dqi.

## 1. Where the public state of the art is

| Source | Toffolis | Qubits | Cost R·Q²·T | Note |
|---|---:|---:|---:|---|
| Khattar et al., arXiv:2510.10967 (the reference) | 5.13M | 1,938 | — | in-place Euclid, 2nb + O(log n) qubits |
| Gu, Kemeny, Yelin, Lukin, arXiv:2610.22367 (github.com/andigu/uncompute, Apache-2.0) | 442,397 | 1,837 | — | LLM-discovered Berlekamp–Massey, 7 wrong signs in 1e5 |
| jday96314 archive (Oct 25) | 534,575 | 892 | 5.16e11 | continued-fraction "destructive quotient" |
| e9f54be3, public frontier mid-Nov | 395,586 | 892 | 3.75e11 | in-place Schur extraction over GF(2^24) |
| leejianrong own `fixed` (Nov) | 391,326 | 890 | 3.68e11 | vendored Syed kernels |
| **Syed Asad Ali D70 Lane B v2 generator (we have the source)** | 356,677 | 890 | **3.366e11** | `data/ext/syed/dqi_generator`, Apache-2.0, 92k lines of Python |
| **e00da566, Lavrentev V23 (our current dqi)** | 315,398 | 900 | **3.043e11** | J5/M15 lineage, recovered circuit only |
| leaders (inferred from 36.97) | ~245k at 900, or ~270k at ~850 | | ~2.35e11 | not public |

The literature is far behind the competition: the best published circuit is 8x more expensive than e00da566 in Q²·T.
No public write-up, repo or forum post found explains a decoder below 3.04e11.

## 2. How the frontier decoder works (from leejianrong's docs/experiments/dqi-stage2.md and our Dec 22-25 measurements)

The decoder is an in-place bijection of the 70 syndrome words to (locator Λ, amplitude polynomial C), 35 + 35 words,
with 52 to 60 qubits of scratch. Then a scan of 11 Toffolis per position, then the inverse map.

- **extract** (Schur / continued fraction over GF(2^24)): pivoting on GF(2^24) elements (via a Cayley map) makes
  degenerate pivots ~2^-24 per step, which is why the frontier has no failures (R = 1.19). 595 = 35·34/2 node-pair
  GF(2^24) products at 99 Toffolis each, in each direction: ~30% of T.
- **synthesis**: rebuilds polynomials from the quotients.
- **convert**: from the continued-fraction form to (Λ, C), C = Ω·Ψ mod Λ with Ψ = 1/Λ' mod Λ. 49 GF(2^12) inversions.
  Convert + unconvert were 110k of 395k in November (~28%).
- **scan**: 4,025 positions × (10-CCX zero test + 1 CCZ); the phase Tr(μ_x C(x)) is linear in C and costs no
  Toffoli. 44.3k. The gauge skips 70 positions.
- **reverse**: the mirror, ~14% dearer, because the forward measures out in-place data and leaves the phase debt to
  the reverse (Dec 23 and Dec 25 checks).

In e00da566 the split is forward 126.3k, scan 44.8k, reverse 144.3k.

## 3. What a 0.77x decoder would need (first-principles budget)

- The forward does ~3,000 GF(2^12)-product equivalents (126k / 42). Berlekamp–Massey for 70 syndromes needs
  ~2,450 products for Λ plus ~600 for Ω, so the forward is already at the textbook count; the GF(2^24) packing makes each
  cost ~33 rather than 42.
- Half-GCD style recursions do not win at n = 35 to 70 (O(n log n) with constants ~6 lands near 2,500 products).
- One qubit = 0.22% (~700 Toffolis). 900 → 870 is −6.6%; the other frontier lines run at 889–892.
- So 0.77x needs either a much cheaper convert/unconvert (the largest non-core stage), a cheaper GF(2^24) product
  (99 → 90 is −3.4%), width, or a different representation the scan can use with less conversion. None of these has a
  derived mechanism yet.

## 4. Route open to us

Syed's D70 generator is the only editable frontier-class source we have. It is 10.6% behind e00da566
(41k more Toffolis, 10 fewer qubits). A new decoder built on it would first have to recover that 10.6%, which the J5/M15/V23
lineage found but did not publish as source. Syed's licence requires that he be credited first in derived work.

## Sources

- arXiv:2610.22367, https://arxiv.org/abs/2610.22367; github.com/andigu/uncompute (`tasks/dqi-reed-solomon`)
- arXiv:2510.10967, https://arxiv.org/abs/2510.10967
- arXiv:2610.23832, https://arxiv.org/abs/2610.23832
- github.com/leejianrong/quantum-circuit-compilation (docs/research/dqi.md, docs/experiments/dqi-stage2.md, dqi-gap-survey.md)
- github.com/jday96314/QuantumAI-archive (docs/optimization_iteration_6.md)
- Syed Asad Ali, `vqcc-own-circuit-portfolio` (Kaggle dataset, Apache-2.0), `dqi_generator/README.md`
