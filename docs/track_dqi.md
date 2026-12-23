# Track A (dqi): a new key-equation solve — kill gate FAILED

**Verdict: STOP.** None of the complete designs we can specify models at or below 0.90x of the public dqi cost
(3.0504e11; the gate is 2.745e11 at Q ≤ 900). The best of them models at **2.05x**. The only rows under 0.90x are
a lower bound that gets error values for free, and a hypothetical edit of the public circuit (not our own).
Neither is a design. No circuit was built and the official verifier was not run. The notebook should keep its
current dqi winner (Tony Li's build, 3.0504e11).

Code: `src/openpeach/track_dqi.py` (model only, pure Python). Tests: `tests/test_track_dqi.py` (9 pass, 0.03 s).
Reproduce: `python src/openpeach/track_dqi.py` prints the table below.

## 1. The problem (from `verify_submission_dqi.py`)

- RS code over GF(2^12): m = 4095 positions, n = 70 syndromes (S_i = Σ_j e_j α^((i+1)j)), t = 35.
  The registers are S0..S69 (840 qubits) and E0..E4094 (classical M_j).
- Output: the phase (−1)^Σ popcount(e_j & M_j). S must be restored and every ancilla returned to 0.
- Cost: R(ε+) · Q² · T, where T is the mean executed Toffoli-like count. R = 1.191 at 0 failures.
  Error weight k is drawn ∝ w_k²: mean 31, and P(k ≤ 17) = 7.7e−7.

## 2. What the public circuit does, with numbers

Tony Li's build is recovered native KMX, not a generator. The numbers below are executed Toffolis per shot from
`docs/stage_dqi.md` (64 shots), plus a CCX-block census of each stage taken from the assembled KMX. Blocks are runs
of CCX between HMR/R/CCZ.

| Phase | Toffolis/shot | Structure seen in the census |
|---|---:|---|
| Forward key equation (`quantum_decoder_to_field_1` 90,687 + field 1→2 and D16 sites ~3,250 + the solve's tail inside `field_2_to_root_1330` ~32,672) | **126,609** | 122 × 99-blocks, 109 × 70-blocks, 73 × 25-blocks, one 9,142-block (fixed-schedule head), and control ladders |
| Position loop (Chien + phase) | **44,275** | 4,025 × (10 CCX + 1 CCZ). 70 positions are skipped by the gauge |
| Reverse (uncompute) | **144,882** | 136 × 99, 109 × 70, 112 × 42, 111 × 25, one 9,141-block |
| **Total** | **315,766** | Q = 900 (840 + 60), and all 900 are live at every stage |

The algorithm is a synchronised in-place Euclid (Sugiyama) solve in the style of Khattar et al. /
Proos–Zalka, with about 2t = 70 leading-term eliminations in the generic case. Multiply-accumulates are custom
bilinear blocks. The 99-block is a 24×24→24 bilinear map, consistent with 2×2 Karatsuba on a degree-1 quotient,
i.e. 3 GF(2^12) products at about 33 Toffolis each. The 70-block is a 12×24→24 map: one quotient times two
coefficients. The error values feed a position loop that is CNOT-only apart from the 11-Toffoli zero test.

The reverse is 18.3k (14%) above the forward. Per `stage_dqi.md`, it does 100.4k accumulating CCX against the
forward's 87.3k, plus 7.0k fresh CCX against 3.3k.

## 3. Our model of a new solve

`track_dqi.euclid_trace` runs Sugiyama's Euclid at full size (GF(2^12), t = 35, worst case ν = 35, generic
schedule) and records every GF operation in SSA form. `prune` then keeps only the operations that feed the outputs.

| Op count (worst case ν = 35) | divisions | remainder MACs | auxiliary MACs |
|---|---:|---:|---:|
| Full Euclid | 70 | 3,640 | 1,260 |
| Pruned to Λ only | 70 | **2,414** | 1,260 |
| Pruned to Λ and Ω | 70 | 3,639 | 1,260 |
| Berlekamp–Massey (out of place) | 70 | 1,260 (discrepancies) | 1,260 |
| Forney by remainder: Ψ = (Λ')⁻¹ mod Λ, then P = ΩΨ mod Λ | 35 | 1,838 + 1,225 + 1,190 | |

The model's assumptions all favour us:
- One division = Itoh–Tsujii inverse (5 multiplies), computed and uncomputed, plus 1 multiply: 11 multiply-equivalents.
- Control costs 21 Toffolis per elimination (lead zero test plus degree counter). Swaps are taken as free relabels.
- **The reverse costs exactly the forward.** This is best case: the forward and reverse are designed together,
  and fresh GF products are erased by HMR plus CZ fix-ups. The fix-up phase of a bilinear product is CZ-only,
  so it is free.
- The position loop stays at the public floor of 44,275 (11 per position).
- The arithmetic rate is 33 T per multiply, matching the public's best blocks, or 45 for a composite-field
  GF((2^6)²) Karatsuba with μ(GF(2^6)) = 15. A variant also applies a ×0.75 Karatsuba factor on degree-1 quotients.

| Design | Forward | Loop | Reverse | T | Q | Cost | Ratio |
|---|---:|---:|---:|---:|---:|---:|---:|
| P0 public (measured) | 126,609 | 44,275 | 144,882 | 315,766 | 900 | 3.050e11 | 1.000 |
| P1 public forward + reverse parity *(not ours)* | 126,609 | 44,275 | 126,609 | 297,493 | 900 | 2.870e11 | 0.941 |
| P2 = P1 at Q = 880 *(hypothetical; width is 900 at every stage)* | 126,609 | 44,275 | 126,609 | 297,493 | 880 | 2.744e11 | 0.899 |
| E33 own in-place Euclid (Λ+Ω) + Forney by remainder | 341,601 | 44,275 | 341,601 | 727,477 | 900 | 7.018e11 | 2.301 |
| E33k, same with Karatsuba on quotients | 301,184 | 44,275 | 301,184 | 646,644 | 900 | 6.238e11 | **2.045** |
| E45 | 465,285 | 44,275 | 465,285 | 974,845 | 900 | 9.404e11 | 3.083 |
| E45k | 410,171 | 44,275 | 410,171 | 864,618 | 900 | 8.341e11 | 2.734 |
| L33k own Euclid, Λ only, **error values at 0 cost** (lower bound) | 117,812 | 44,275 | 117,812 | 279,898 | 900 | 2.700e11 | 0.885 |
| B33 Berlekamp–Massey (values free; out of place) | 110,040 | 44,275 | 110,040 | 264,355 | 1734 | 9.467e11 | 3.103 |

## 4. Kill gate

With Q = 900 and reverse parity, the gate needs 2F + 44,275 ≤ 0.90 · T_public. That is a forward budget of
**F ≤ 120,152 Toffolis, everything included.**
- The Λ-only Euclid lower bound already uses 117,812 of it, at public-grade arithmetic with Karatsuba.
  That leaves **2,340 Toffolis** for error values and anything else.
- The only error-value method we can specify, Forney by remainder, costs about 5,300 multiply-equivalents,
  or about 170k Toffolis. Evaluating Ω/Λ' at each position instead would cost a GF division per position
  (about 200 T × 4,025).
- For E33k to pass, a multiply would have to cost about 13 Toffolis. GF(2^12) bilinear rank is at least
  2·12 − 1 = 23.
- BM saves multiplies but must keep all 70 syndromes plus Λ and B live: Q ≈ 1,734, which makes the cost 3.1x.
- Width: `stage_dqi.md` found 900 live qubits at every stage, so P2's Q = 880 has no basis.

What this means: the public forward (126.6k) is within 7.5% of our own Λ-only lower bound (117.8k). So the
public spends at most about 9k Toffolis on error values and control. It is already at the floor of a
Euclid-class solve at roughly 33 T per multiply. A 0.90x circuit of our own would need **all** of these:
- (a) an error-value method costing ≤ about 2k Toffolis;
- (b) a reverse no costlier than the forward;
- (c) public-grade bilinear blocks of about 33 T per GF(2^12) multiply, which no one has published.

We have a construction for none of (a) to (c). The leaders' implied 0.61x is therefore not a better Euclid. It
needs either (i) a GF(2^12) multiply well under 33 Toffolis, or (ii) a solve with asymptotically fewer
quantum×quantum products than about 2t² while staying in place. We found neither.

## 5. Tests

`tests/test_track_dqi.py`, 9 passed in 0.03 s:
- The traced Euclid plus Chien/Forney decodes exactly on GF(2^4) t=3, GF(2^5) t=4, GF(2^6) t=6 and GF(2^8) t=10.
  Each case runs 40 random error patterns of weight 1..t.
- The pruning is sound: replaying only the kept ops reproduces Λ exactly (GF(2^5), GF(2^6), GF(2^8)).
- The full-size counts are pinned (70 eliminations, 35 rounds, 3,640/2,414/1,260 MACs), and `kill_gate()` returns
  `proceed=False`.

No kickmix toy circuit was built. The task allowed one only after the gate passed. The official verifier was not run.

## 6. Notebook entry point

There is nothing to generate. For the record, `track_dqi.cmd_track_dqi_model({})` returns the table and
`{'proceed': False, ...}`. The notebook should keep the current dqi (expected cost 3.0504e11, score delta 0).

## Credits

Measured public numbers: Tony Li, "Quantum AI 32.85306 Task Generators" (Apache-2.0), dqi generator, which builds
on Youich Wada's two-window and coset work. Decoder structure: the competition reference circuit (Khattar et al.,
arXiv:2510.10967; Proos–Zalka-style synchronised Euclid). No public circuit, table or word set is used in this track.
