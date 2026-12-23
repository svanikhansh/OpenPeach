# OpenPeach: Google Quantum AI Kaggle competition research brief

Dec 21, 2026 · @Jagan. Saved from the brief pasted into the Claude Code session on Dec 21. Most sections are
verbatim. Some of the later plan, fallback and task-detail sections are condensed, with every number kept. Tables are
kept as tab-separated text. Labels: [verified] = read from verifier source or reproduced locally; [inferred] = arithmetic,
papers or public writeups.

## Summary
Goal: reach 35.0 or better, up from the 33.68 public build. That needs the product of the three task cost ratios to fall to 0.891x. Every number in this brief is labelled [verified] (read from verifier source, or reproduced by running the circuits and verifiers locally) or [inferred] (arithmetic, papers or public writeups, not checked locally).

State of play:
- The public build is close to its ceiling on all three tasks.
  - dqi already decodes in place in 60 spare qubits and skips 70 positions using classical pre-work. It only handles error weights 18 to 35, the ones the tests actually draw. [verified]
  - Chemistry sits exactly at both 20 mHa error limits and at the E_gap floor. [verified]
  - invsqrt rotations and workspace are already tight. [inferred, AustenLynn tracker]
- Nobody in public has changed the chemistry angle words or loaders, so the chemistry shape (9 ranks, 127 bases, 45 columns) has never been re-opened. [verified for the top notebook, inferred for the rest]

The plan in one line: OpenPeach builds its own method for each task from the verifier rules and the papers, not from public circuits or tables (see OpenPeach architecture below). For any task where our circuit is not yet ahead, the incremental plan further down is the fallback.

Honest odds: no single bet is better than a coin flip. 35 is reachable if chemistry reaches about 0.88x, or if chemistry reaches 0.9x and invsqrt 0.93x. The current leaderboard top (36.97) most likely comes from a different dqi decoder. Matching it would need roughly 0.76x on dqi, which this plan does not count on.

## OpenPeach architecture: our own method
Ground rules:
- Nothing is copied from public circuits or tables. The only inputs are the verifier source, the reference FCIDUMP and starter baseline, kickmix, and the papers.
- Public results are used only as the bar to beat.
- Each task gets one architecture that is new relative to the public lineage, with a build order, a first test, and an honest first-version estimate.

Sequence: 1. Chemistry first (most open; our verified findings point straight at it). 2. invsqrt second. 3. dqi last.

Summary of the three designs:
```
Task	OpenPeach design	What is new vs the public lineage	First-version estimate vs public	Where it could end up
Chemistry	Score-native factorization with co-designed loaders	Trains for the score, not for accuracy; per-bit precision allocation; free choice of words per loader; our own loader synthesizer	0.95 to 1.3x (depends on synthesizer quality)	0.75 to 0.95x
invsqrt	Normalise, interpolate, rotate (no Newton step)	Floating-point normalisation plus a parity-folded quadratic table, no Newton multiplications	1.5 to 2.5x worse (width is the problem)	0.9 to 1.2x
dqi	Window-specialised in-place decoder	Our own key-equation schedule, built for the tested weight range 18 to 35, with the reverse pass designed together with the forward one	1.5 to 3x worse	0.85 to 1.1x
```

### Chemistry: score-native factorization (OpenPeach-Chem)
Concept: the public tables were fitted for accuracy, and loaders were then built for whatever words came out. We do it the other way round and train the factorization directly for the score.

We can do this because we know the score's structure exactly. [verified]
- λ_eff is pinned near its 46.79 floor whenever E_gap sits at its floor.
- T and Q are closed-form in the shape, the bit-width and J, plus the loader Toffolis.
- Loader Toffolis follow roughly √(active output bits x addresses).

So the problem reduces to this: minimise T x Q such that error_1 and error_2 are at most 19 mHa and E_gap is above the floor.

Four things that are new:
1. Train from the starter baseline and FCIDUMP, not the public tables, with the cost model inside the objective.
2. Per-bit precision allocation.
   - Each word register is 7 qubits, but a low bit that is held at 0 for every address costs no Toffolis, since it is a constant output.
   - The fit learns which (column, bit) pairs the 20 mHa budget really needs, and the loaders then load fewer active bits.
   - Every public table uses all 7 bits of all 75 columns. [verified: bit ones-fraction 0.47 to 0.49 on every bit]
3. Free J: choose words per loader jointly with the precision mask (Missing idea 1).
4. Our own loader synthesizer:
   - It builds multiplicative-complexity circuits for multi-output functions on 11 address bits.
   - It treats addresses 1,219 to 2,047 as don't-cares and erases by measurement.
   - It targets within 1.2x of public per-bit efficiency first.

Build order and tests:
1. Fit harness on the starter baseline (Dec 22 to 23): reproduce the verifier metrics for the shipped (65, 60, 60) example.
2. Synthesizer v0 (Dec 22 to 26):
   - Test 1: on random 35-bit tables over 1,219 addresses, reach at most 300 Toffolis (public is about 200).
   - Test 2: measure how cost scales as we vary the output bits, which settles the √ law.
3. Score-native fit (Dec 24 to 30): shape scan near (9, 127, 45) and smaller, with a precision mask and J in the loop. Gate: modelled T x Q at or below 0.95x of public, with both errors at or below 19 mHa.
4. Full build and verify (Dec 31 to Jan 3).

Risks:
- The synthesizer is the hard part. At 1.5x public per-bit cost, chemistry ends about 1.2x worse, unless precision and J make up the difference.
- The 20 mHa budget may leave few bits to drop, because the public fit is at the limit.

### invsqrt: normalise, interpolate, rotate (OpenPeach-Inv)
Concept: the public circuits and the reference all use a polynomial first guess plus a Newton step, whose three multiplications drive the cost. OpenPeach-Inv drops Newton entirely:
1. Normalise: write x = 2^e x m with m in [1, 2). This needs a priority encoder for e and a CSWAP barrel shift.
2. Interpolate: look up a quadratic g(m) = m^-1/2 on about 160 intervals per octave. The table doubles to about 320 entries, with e's parity folded in, so the √2 for odd e is free. It is erased by measurement.
3. Evaluate: Horner-evaluate g at reduced width.
4. Scale and rotate: apply 2^(-⌊e/2⌋) by un-shifting, then the 33 rotations.

Interval sizing [verified arithmetic]:
- Relative error 2^-25 needs 1,774 linear intervals per octave, 160 quadratic or 28 cubic.
- Quadratic is the sweet spot: two narrow multiplies instead of Newton's three wide ones.

Estimate:
- About 1,300 to 1,700 Toffolis, similar to public.
- Width is the weak point: about 60 to 75 qubits on a first build, against the public 36. Cost is Q x Toffolis, so v1 is likely 1.5 to 2.5x worse.
- Closing the gap means in-place tricks: reusing the input register for the mantissa, and erasing coefficients by measurement as soon as they are used.

Gate (Dec 30): a cost model at or below 1.1x public before we build. If not, invsqrt stays on the fallback.

### dqi: window-specialised in-place decoder (OpenPeach-DQI)
Concept: write our own in-place key-equation solver and reverse pass, designed together.

Three things that are new:
1. A schedule fitted to the tested weight range. Weights 18 to 35 carry all but 10^-6 of shots [verified], so the steps that only matter for low weights can be cut.
2. A reverse pass designed with the forward solve. Temporaries the reverse needs are kept in register padding the solve frees up, rather than deleted and recomputed. That recomputation is the public build's 16% overspend [verified].
3. A position loop with Toffoli-free syndrome bookkeeping. Each error's syndrome contribution is linear with classical coefficients, so it is CNOT-only.

Estimate: the public decoder took many contributors months to reach 316,059 Toffolis at 900 qubits. Our first version is likely 1.5 to 3x worse. It is the largest build, so it starts only after chemistry ships.

Gate (Jan 6): a small-n prototype (n = 10 to 20) whose projected cost at n = 70 is at or below 1.0x public.

### Honest comparison with the incremental plan
- All three new designs on day one: the score most likely drops below 33.68 for the first one to two weeks, mainly through invsqrt width and dqi. That is because the score multiplies the three tasks, so one weak task costs more than one strong task gains.
- Per task, submit whichever circuit is better, ours or the fallback: every OpenPeach design can only add to the score. Chemistry is the most likely to be ours first, then invsqrt.
- Time: about 30 days remain. All three original builds plus verification is roughly 25 working days for one person-plus-Claude team, so there is little slack.

Decision (Dec 21, Svanik): submit OpenPeach circuits only. No public circuit or table is used in any submission, and we accept that the score may sit below 33.68 until our invsqrt and dqi catch up. The incremental plan stays in this brief for reference, not for submission.

## Fast path from public (Dec 22)
Headline: starting from the public 33.68 build, the likely result by about Jan 3 is 34.5 to 35.0. 36 is possible but not likely: we'd need about 18% off the product of the three cost ratios, for example 6 to 7% off every task. I put the odds of 36 by early January at about 1 in 5. Matching the top 36.97 needs about 24% off, and the leaders almost certainly have a dqi idea we haven't found (dren712's audit implied about 0.61x of public dqi). Starting from public lifts our first score by about 7 points over the own-circuits first build (about 27.6). The OpenPeach own-circuits track continues in parallel as the long track.

Score is 33.68 divided by the cube root of the product of cost ratios.
```
Scenario	Chemistry	invsqrt	dqi	Product	Score
Likely by Jan 3	0.97x	0.97x	0.98x	0.922	34.6
Chemistry refit only lands (5%)	0.95x	1.00x	1.00x	0.950	34.3
Every task 5% cheaper	0.95x	0.95x	0.95x	0.857	35.5
Good case	0.93x	0.93x	0.95x	0.822	36.0
Best case without a new dqi idea	0.88x	0.88x	0.93x	0.720	37.6
Needed for 36				0.819	36.0
Needed for the top (36.97)				0.756	37.0
```

### Upload checklist (Dec 22)
Update, Dec 22: all links verified and the datasets downloaded directly once kaggle.com was allowed. Public Kaggle datasets download without a login. Nothing needs uploading except the submission limit. Local copies are in /home/user/ext/ (syed, tony, starter).
```
#	Item	Link	What it actually holds	Status
1	Tony Li, "Quantum AI 32.85306 Task Generators"	https://www.kaggle.com/datasets/tonylica/quantum-ai-32-85306-task-generators	Build scripts for all three tasks of a 32.85 package. invsqrt (39 qubits) is editable KMX recovered from v90 plus Python ports of the divider and carry rewrites. dqi is recovered native KMX stages plus a synthesized GF product block. Chemistry is 15 loader KMX files plus fitted parameters. No loader synthesizer is included	Downloaded, 101 MB
2	Syed Asad Ali, "VQCC Own-Circuit Portfolio" (now v17)	https://www.kaggle.com/datasets/syed3000/vqcc-own-circuit-portfolio	His own generators at 28.71 overall (invsqrt 72,440; dqi 3.37e11 at 890 qubits; chemistry 2.95e8). Includes the chemistry loader plans and table chain, the dqi generator and invsqrt search code. Apache-2.0, with a strict credit clause naming him first in any derived work	Downloaded, 1.1 GB
3	Kaggle staff (sohier), "Verifiable Circuit Compilation Starter Kit" (this is the dfthc-sos starter kit)	https://www.kaggle.com/datasets/sohier/verifiable-circuit-compilation-starter-kit	Official DF-THC trainer (train_df_thc_sga.py), angle-circuit builder, baselines, and the verifier	Downloaded, 444 MB
4	orecord, "Quantum circuit compilation pipeline" notebook	https://www.kaggle.com/code/orecord/quantum-circuit-compilation-pipeline	Pipeline around item 1	Link verified; not downloaded
5	Asterios Panoras, "QCC Circuit Atlas + Verified Refit Toolkit"	https://www.kaggle.com/datasets/asteriospanoras/qcc-circuit-atlas	Every public circuit plus refit tools	Link verified; 1.2 GB, fetch only if needed
6	Svanik's daily submission limit			Still needed
```
Other sources cited by item 1: ThemBones milestone generators v2 (danishlynxthembones), the Almond Labs 31.69 notebook, Geremie Yeo's checkpoints v50, jackvd's quantum-ai-bests v220, and tonylica/quantumai-latest v90.

Useful without an upload (public GitHub, Apache-2.0 where stated): dren712/kaggle-vqcc (pipeline and generators, including a reproducible dqi generator PR), AustenLynn/kaggle-vqcc (frontier tracker), manwithacat/vqcc-quantum-voodoo (vendors Syed's v12). Claude's environment can't download from GitHub without a linked account, so uploads are the faster route.

What this changes in the plan:
- The public 33.68 circuits are not exactly any one generator's output. Tony's package rebuilds a 32.85 lineage, and the public best has later tweaks on top. Step one (Dec 22 to 23) is to rebuild Tony's three tasks locally and map each onto the public-best circuit, so that every tweak starts from source we can regenerate.
- invsqrt (rank 2) is unblocked: the editable KMX and the divider and carry code are what we need.
- dqi (rank 3) is harder than hoped. The decoder is recovered assembly, not a generator, so the reverse-pass rewrite means editing KMX stages directly. Effort stays 7 to 10 days, confidence low.
- Chemistry (rank 1): neither package includes a loader synthesizer. Tony ships loader KMX; Syed ships "certified loader plans" that rebuild his loaders. A refit with new words needs our own loader compiler, starting from Syed's plans. That is the same bottleneck the audit found.
- The Dec 28 first submission holds. A Syed-derived circuit must carry his NOTICE and credit him first.

### Tweaks ranked by gain and effort
```
Rank	Task	Tweak on the public build	Gain on its task	Effort	Confidence	Needs
1	Chemistry	Joint refit of U, W and H2_I at a smaller shape, keeping the public loader method (Track 1, Gate A)	0 to 10%, likely 3 to 5%	3 to 4 days	Low to medium	Fit harness (ours). New words need new loaders, so this also needs the public loader generator
2	invsqrt	Many-interval linear first stage with a lookup erased by measurement, fewer workspace qubits (Track 2, Gate D). Each qubit saved is about 2.8%	0 to 20%, likely 3 to 7%	4 to 5 days	Low to medium	Public invsqrt generator code (Syed Asad Ali's builder dataset)
3	dqi	Reverse pass no costlier than the forward solve (keep temporaries in free padding)	0 to 7%	7 to 10 days	Low	Public dqi generator source (Tony Li's notebook), since editing the .kmb alone is impractical
4	Chemistry	More words per loader (J)	Withdrawn for now	High	Low	The audit showed the gain depends on beating the public's loader synthesis first
5	Chemistry	Per-bit precision masks on the angle words	1 to 3%	2 days	Medium	Same as rank 1
```
Already exhausted on the public build: weight-only chemistry refits, column pruning at frozen words, dqi per-position cuts, dqi width, and the dqi failure budget (see Ruled out).

### Rules for building on public notebooks
Kaggle competitions normally allow public notebooks and their outputs on the leaderboard, provided the code was shared publicly on Kaggle under an open licence (Apache 2.0 by default for notebooks). Winners must hand over reproducible source code. The host's milestone rule asks that a milestone notebook contain the logic that generates its circuits. So a tweaked public build counts on the leaderboard, credits its authors, and our notebook must regenerate every circuit rather than load a .kmb. [inferred: Svanik should confirm in the competition's Rules tab, especially for milestone prizes]

### Day-by-day schedule
```
Day	Who	Work	Gate
Dec 22	Svanik	Download and upload the public generator sources: Syed Asad Ali's builder dataset (invsqrt and loaders), Tony Li's dqi generator notebook, the dfthc-sos starter kit. Report the daily submission limit	These unblock ranks 1 to 3
Dec 22 to 24	Claude	Chemistry fit harness, then joint refits at stepped shapes	Gate A (Dec 24): both errors at 18 mHa or below at a shape at least 5% cheaper
Dec 23 to 26	Claude	invsqrt cost model on top of the public generator	Gate D (Dec 26): modelled 0.93x or better
Dec 25 to 27	Claude	Rounding and loader recompile for the chemistry refit; build invsqrt if Gate D passed	Gate C: chemistry 0.95x or better locally
Dec 28	Claude, then Svanik	Assemble, verify all three locally with two seeds; Svanik submits	First fast-path score, expected 34.3 to 35.0
Dec 29 to Jan 2	Claude	dqi reverse-pass work on the public generator; second chemistry iteration	Gate B (Jan 2): prototype at or below the public's cost per key-equation step
Jan 3	Claude, then Svanik	Second submission with whatever passed	35 to 36 if two or three tweaks land
From Jan 3	Claude	OpenPeach own-circuits track continues, now able to reuse lessons from the public generators	Own-only build at 31 or more around Jan 12 to 15
```
Decision (Dec 22): run both tracks. Svanik chose to run the fast path from public for the leaderboard, with the OpenPeach own-circuits track continuing in parallel. The "OpenPeach circuits only" rule now applies to the OpenPeach track, not to leaderboard submissions.

## dqi deep dive (Dec 22)
Headline: three realistic levers together could bring dqi to about 0.82x of public (score about 36.0 with the other tasks at public). The biggest is width, because cost goes with Q². Expect about 0.90x by mid-January (score about 34.9). The leaders' implied 0.61x needs a further structural cut in the key-equation solve that we have not identified; it is listed as an open problem, not a plan.

What the task actually asks (from the verifier):
- Input: 70 quantum syndrome registers of 12 bits (840 qubits), plus 4,095 classical 12-bit words M_j. Output: only a phase, (−1)^Σ popcount(e_j & M_j). S must be restored and every other qubit returned to 0.
- Cost: R(ε+) × Q² × T. With 840 qubits fixed by the input, every 10 workspace qubits removed cuts cost about 2.2%.
- Error weights k: mean 31, mode 32. P(k ≤ 17) = 7.7e−7 (0.08 expected shots), P(k ≤ 20) = 5.5e−5 (5.6 shots), P(k ≤ 22) = 6.2e−4 (63 shots), P(k ≤ 25) = 1.3% (1,320 shots). [computed from the verifier's DQI matrix]

Where the public decoder's Toffolis go (from Tony Li's recovered assembly):
```
Stage (recovered KMX)	Toffoli-like (static)	Role
Classical entry and selector	0	Classical gauge choice from the M bits (sorting network over 4,024 residuals); skips 70 positions
quantum_decoder_to_field_1	90,766	Forward key-equation solve, first part
field 1 to field 2, plus product sites	about 3,200	Forward, rest
field_2_to_root_1330_phase	77,036	End of forward solve and position loop (4,026 CCZ, 43,745 HMR)
root_1330_phase_to_field_3	23,844	Start of reverse
field 3 to field 4, plus product sites	about 14,200	Reverse
decoder_return	109,515	Reverse, rest
Total	about 319,000 static (316,059 mean)
```
What the assembly shows:
- Multiplications are already custom bilinear formulas: ANDs of XOR-combined linear forms, with repeating Toffoli blocks of 70, 99, 42 and 25 between measurements, not kickmix's generic 63-Toffoli multiply.
- Freed syndrome qubits are reused as scratch throughout.
- Temporaries are erased by measurement wherever possible: 12,016 HMR in the first forward stage and 19,645 in the return.
- A textbook in-place Euclid or Berlekamp-Massey for 35 errors needs about 3,700 to 4,900 GF multiplies, or 200,000 to 250,000 Toffolis for the forward solve alone. The public forward is about 127,000, so it is already about 2x better than textbook.

Ranked ideas:
```
Rank	Idea	Logic	Saving on dqi	What must hold	Cheap test	Confidence
1	Width cut, 900 to 860 to 875 qubits	Cost goes with Q², and 840 qubits are fixed by the input. Khattar et al. show in-place Euclid state fits in 2nb + O(log n), which is 840 plus a few here. The 60 workspace qubits are likely only needed at peaks (the position loop's zero test and value)	5.5 to 8.7%	Peak workspace can be rescheduled into 20 to 35 qubits without adding Toffolis, for example by running the position loop's zero test on freed syndrome padding	Live-qubit profile per stage of the public decoder: peak against typical use (1 day)	Medium
2	Reverse pass no costlier than the forward	The reverse (about 147,700) recomputes products the forward erased for free by measurement. Erasures whose fixup is a product of live registers are free in either direction	Up to 6.6%	Each recomputed product in the reverse can also be cleared by measurement plus a CZ fixup, with its factors still live	Pair each reverse block with its forward block and count products whose factors are live when cleared (2 days)	Low to medium
3	Optimise the bilinear formulas at every product site	The public applied optimised formulas at only 4 sites (the D16 substitutions). Known bounds: 6-term polynomial products need 15 to 17 ANDs, so 12-term needs at most 51 by Karatsuba. Fused sites (a·b + c·d, shared operands) can share linear forms	2 to 6%	The remaining sites are not already at their bilinear rank	Run a flip-graph or SAT rank search on 3 recurring blocks (70, 99, 42 Toffolis) and see if any drops (2 days)	Low to medium
4	Widen the failure window from k ≤ 17 to k ≤ 20	More of the early steps get a fixed degree schedule, which saves branch control	About ±1%: about 5.6 extra failures raise R by about 2.5%, which offsets the saving		Already computed	Rejected
5	Phase-only shortcut: skip decoding for the part of the phase that is linear in S	The phase is Tr(Σ μ(X_i)Y_i). It is free only if μ is a polynomial of degree 70 or less, but μ comes from random M and needs degree up to 4,094	None		Algebra	Rejected
6	Undo the decoder by deflating Λ root by root during the position sweep (no reverse Euclid)	Dividing by (1 − xz) for a known x is CNOT-only, but it must be controlled on "x is a root", which costs about 400 Toffolis per position over 4,025 positions	Negative		Algebra	Rejected
7	Out-of-place decoder with every temporary erased by measurement	Reverse would cost about one forward, but Λ and Ω need about 420 to 840 more qubits, about 1.6 to 2.1x on Q²	Negative		Arithmetic	Rejected
8	Berlekamp-Massey or half-GCD instead of Euclid	Same multiply count at n = 70; half-GCD only wins at large n	None		Earlier analysis	Rejected
```
Combined: ranks 1 to 3 at their upper ends give 0.91 × 0.934 × 0.95 = 0.81x; at their midpoints about 0.90x. Score effect with the other tasks at public: 0.90x gives 34.9 and 0.82x gives 36.0.

Open problem: the leaders' second 2x. The leaders' implied 0.61x, with width at most about 0.87x (Q = 840), needs T near 0.70x: about 95,000 fewer Toffolis. That is roughly the cost of the whole forward solve, so it must come from the key equation itself, not from tweaks. Plausible directions, none tested:
- (a) Move more of the solve onto classically known data. The gauge selector already turns M into classical constants, and multiplying by a classical constant is CNOT-only (verified: 61 CNOTs, no Toffolis).
- (b) Fewer quantum-by-quantum products per step, for example by representing Λ in a basis where updates become multiplies by constants.
- (c) A reverse pass that clears most temporaries by measurement.
I would only start on these after ranks 1 to 3 are measured.

Plan for the dqi track:
1. Dec 23: live-qubit profile (rank 1 test) and the reverse/forward pairing (rank 2 test), both on the recovered assembly.
2. Dec 24 to 26: rank-search on the three recurring product blocks (rank 3 test).
3. From Dec 27: implement whichever tests pass, as KMX edits to Tony's stages, verifying with the toy-size verifier (--m --n --degree) before the full 102,400-shot run.

Gate: no dqi edit ships unless the full verify shows 0 new failures and a lower R × Q² × T.

## Breakthrough analysis (Dec 22)
Bottom line (revised after the Dec 22 audit): with OpenPeach circuits only, a first submission at or above the public level (33.7) is not realistic before mid-January. The audit lowered our chemistry estimate, because our own loaders are not yet near the public's. Expected first own-only archive (about Jan 8): chemistry 1.0x, invsqrt 1.3x, dqi 1.4x, product 1.82, score about 27.6 (range 26 to 29). The 31 gate stays and is now likely to be met around Jan 12 to 15, not Jan 8.

After the audit, no task has a design proven to beat the public outright. Chemistry's gain now depends on our loader synthesizer first matching the public's, which our simple construction misses by 3.6x. For dqi and invsqrt, our designs aim at the public's own floors. The 31 gate stays.

Fresh research, Dec 22:
- Longoni (arXiv:2612.20052, Dec 12) ran agentic AI search on this exact invsqrt benchmark and reached only 6.5% below the reference. The public build is 34.7x below the reference. This shows how far the public invsqrt has been engineered.
- No new dqi decoder paper since Gu et al. (arXiv:2610.22367) and Khattar et al. (arXiv:2510.10967).
- GF(2^m) multipliers are near their floor (arXiv:2511.20618).

Ranked breakthrough candidates (OpenPeach circuits only):
```
Rank	Task	Candidate	Kind	Effect vs public if proven	Confidence	What proves it, and by when
1	Chemistry	Score-native fit and per-bit precision masks	Gain	Small T cut on the 6,422 non-loader Toffolis, size not yet measured	Medium	Fit harness at 20 mHa (Dec 26 to 31)
1b	Chemistry	Our own loader synthesizer, then more words per loader (J)	Parity first, then possible gain	Our simple loader is 3.6x the public per load today (audit check 1). J helps only after we match the public	Low	Synthesizer within 1.2x of public at J = 5, then a J = 6 to 8 point (Dec 31)
2	dqi	Forney by remainder (P = ΩΨ mod Λ), about 11 Toffolis per position	Parity milestone	None. It matches the public's 11 per position on 14% of Toffolis	High	Toy decoder at n = 10 (Dec 26)
3	dqi	In-place synchronized Euclid with in-register quotients (Khattar et al.), scheduled for weights 18 to 35	Parity milestone	Aim is 1.0 to 1.5x on the 86% key-equation share, not below public	Medium to low	Scaling fit n = 10 to 30 projected to n = 70 (Dec 29)
4	dqi	Reverse pass designed with the forward solve, keeping products in freed padding	Gain	Up to −7%	Low	Stage profile of our v1 (Jan 3)
5	dqi	Width toward 840 plus about 30 workspace	Gain	Up to −6.5%	Low	Register allocation on v1 (Jan 6)
6	invsqrt	In-place normalisation: x ↔ (e, m) in the same 22 qubits	Enabler	Removes about 10 to 20 qubits from our design	Medium	Bit-exact model and width count (Dec 26)
7	invsqrt	Quadratic table (about 320 entries) loaded by our synthesizer, no Newton step	Parity, maybe gain	0.9 to 1.3x	Low to medium	Bit-exact model at or below 1.1x public Q x C (Dec 26)
```
Only rows 1, 4 and 5 are true gains, and all three are small. Rows 2 and 3 are milestones on our own path to costs the public already has. Their value is that we derive them ourselves under the own-circuits rule; neither saves anything beyond the public's 11 Toffolis per position. The dqi estimate of 1.4x for the first build never counted them as gains, so no score figure was double-counted. The chemistry figure did lean on row 1b, and is corrected in the bottom line above.

Checked and rejected in this pass:
- Half-GCD and Berlekamp-Massey key-equation variants: no fewer quantum multiplies at n = 70.
- Lower-rank GF(2^12) multipliers: published bounds match Karatsuba near this size.
- Digit-recurrence invsqrt: about twice the Toffolis at a wider register.
- Gating Toffolis on measurement outcomes: the product-erase fixes these would apply to are already Toffoli-free (CZ only).

What the numbers say:
```
Chemistry	invsqrt	dqi	Product	Score
0.85x	1.3x	1.4x	1.55	29.1 (expected first own build)
0.85x	1.1x	1.1x	1.03	33.4
0.80x	1.0x	1.25x	1.00	33.7 (public level)
0.85x	1.0x	1.0x	0.85	35.6
0.75x	1.05x	1.05x	0.83	35.9
```
The top of the board (36.97) needs a product of about 0.76. With OpenPeach circuits only, that means chemistry near 0.75x and dqi and invsqrt both at or below public. Chemistry is the one place where our method is already ahead in design. dqi and invsqrt are where the months of public engineering must be matched before anything beats it.

## Assumption audit (Dec 22)
Svanik asked for six checks before any synthesizer or circuit code. Scripts are in /mnt/project-files/openpeach/analysis/audit/.

1. Loader scaling law: not confirmed, and the J lever is now unproven. We built real loaders in kickmix on genuine random tables (1,219 entries, 7 bits per word, 128-qubit cap), checked them correct on 8 of 8 test addresses, and counted their Toffolis:
```
Words per load (J)	Toffolis per load	Per word	Qubits
1	222	222	88
2	362	181	95
3	502	167	102
5	777	155	116
6	916	153	123
8	2,246	281	106
10	2,790	279	120
```
The fitted exponent is J^−0.17 to J^−0.22 for J = 1 to 5, not J^−0.5. Above J = 6, the 128-qubit cap forces a smaller workspace and cost per word nearly doubles. The √ law only holds when workspace is free; at this cap it does not. The public loader does J = 5 in about 215 Toffolis against our 777, so its synthesis is 3.6x better than this simple construction. Consequence: the J = 8 to 15 projections (0.97x to 0.925x) are withdrawn until our synthesizer beats the public at J = 5. The first job of synthesizer v0 is to reach the public's constant, not to raise J.

2. λ_eff floor: confirmed from verifier source. Re-derived from dfthc_math.evaluate_dfthc_vectors and reference.py only. 2Λ − E_gap = (Σ|λ| + Σλ) + ½Σ[(|w_B| + Σ|w_b|)² − W²] + (ecore − ηβ₁ − E_upper). The first two terms are non-negative by construction, and the constant is −21,021.2140 − 113 × 4.955105 + 22,140.2734 = 559.1325 Ha. The fixed shifts (S, β₁) come from the packaged file, and E_GAP_FLOOR = 3.914898 is a hard verifier constant, so λ_eff ≥ √(3.914898 × 559.13) = 46.79. The public measures 560.95 (non-negative terms 1.82 + 0.00), within 0.16% of the floor. The conclusion stands: chemistry can only gain on T × Q.

3. Parity versus gain in dqi: settled in the ranked table above. Forney by remainder and in-place Euclid are milestones, not gains.

4. Digit-recurrence invsqrt: rejection confirmed, by about 10x rather than 2x. The "14n − 14" figure is the T-count of the adder inside Muñoz-Coreas and Thapliyal's circuit. The full non-restoring square root is n²/2 + 3n − 4 Toffolis at 2n + 1 qubits (T-count 3.5n² + 21n − 28, per the Qrisp re-implementation, arXiv:2507.12603). At our precision (27-bit root, so a 54-bit radicand), that is 1,616 Toffolis at 109 qubits. It still needs a 27-bit reciprocal (about 1,460 Toffolis) and a reverse pass to clear remainders. Total is about 6,100 Toffolis at 110 or more qubits, or a cost near 670,000 against the public 59,876 (11x). A direct inverse-square-root recurrence is still about 8x. The door stays closed.

5. kickmix primitives: all present, and measurement-based uncompute is built in. Counts from built circuits:
- del_and: HMR plus classically conditioned CZ, zero Toffolis.
- GF(2^12) multiply: init_gf2_mul costs 63 Toffolis at 36 qubits; del_gf2_mul costs zero Toffolis.
- Multiply by a classical field constant (gf2_imul): 61 CNOTs, no Toffolis, so syndrome stepping is CNOT-only.
- GF inverse (Itoh-Tsujii): 315 Toffolis at 84 qubits; the scaffold variant uncomputes free.
- flip_if_equal on 12 bits costs 12 Toffolis. A hand-built zero test should get to 11, matching the public.
- init_lookup plus del_lookup, 128 entries by 35 bits: 140 Toffolis.
- gf2_phase_by_product: phase of a product with zero Toffolis.
Nothing either build assumes is missing.

6. Rule note. OpenPeach may implement any algorithm published in a paper (Khattar et al.'s synchronized Euclid, Gu et al., Low et al., Berry et al.), and may call kickmix library routines. It may not copy, slice, or load any part of a public notebook's circuit, table or words. Every circuit must be produced by OpenPeach generator code that is in our notebook, which is also what the milestone rule requires.

## OpenPeach build plans (all circuits our own)
Shared rules for all three plans:
- Every circuit is generated by our own Python code with the kickmix CircuitBuilder.
- The official reference circuits and the verifier source are allowed inputs: they are the hosts' spec, not the public lineage. No public notebook circuit, table or loader is used.
- Every candidate passes its official verifier locally, with two salts, before it goes into a submission.
- Generators live in openpeach/src/ in the project folder, one module per task, each with a small-size mode for fast iteration. The dqi verifier takes --m, --n and --degree, so decoders can be tested at toy sizes.

Expected overall score, ours only (cost ratios vs the public build: chemistry, invsqrt, dqi):
```
Milestone	Chemistry	invsqrt	dqi	Score
Jan 1, first full archive, scored locally only, not submitted (likely)	0.90x	1.5x	2.0x	about 24
Jan 10, targets met	0.85x	1.1x	1.3x	about 31.6
Jan 20, good outcome	0.80x	0.95x	1.0x	about 36.9
Jan 20, great outcome	0.75x	0.90x	0.85x	about 40.5
```
Because the score is a geometric mean, the weakest task sets the pace. dqi has the largest gap to close, so it starts on day one in parallel rather than last.

Submission gate: our first Kaggle submission scores 31 or more.

Why the first build is near 24: the three ratios behind that row are chemistry 0.9x, invsqrt 1.5x and dqi 2.0x, a product of 2.7.
- dqi at 2.0x alone cuts the score by about 21%.
- invsqrt at 1.5x cuts it by about 13%.
- Chemistry at 0.9x adds about 4%.
Those are the honest odds for first builds of a decoder and an invsqrt that the public took months to tune.

What 31 requires: the product of the three ratios must be 1.28 or less. Any of these combinations is enough:
- chemistry 0.90x, invsqrt 1.20x, dqi 1.19x
- chemistry 0.85x, invsqrt 1.20x, dqi 1.25x
- chemistry 1.00x, invsqrt 1.15x, dqi 1.10x

How we get there:
- Nothing is submitted until the local verifiers put us at 31 or more. The local verifiers use the same formulas as Kaggle and differ only in the salt, so the local score is a reliable forecast. Kaggle submissions are not needed to measure progress. [verified for all three tasks]
- Re-ordered effort:
  - dqi and invsqrt take most of the first two weeks, because they drag the score.
  - Chemistry runs alongside, since its fit and synthesizer jobs run on their own.
  - The dqi target for the first submission is 1.2x, which is a working decoder plus one optimisation round, not a polished one.
  - The invsqrt target is 1.2x, which means width at or below about 43 qubits at public-level Toffolis.
- Forecast date for the first 31+ submission: about Jan 6 to 8. It could come as early as Jan 3 if the dqi scaling study (Dec 29) projects 1.5x or better before optimisation. If by Jan 8 dqi is still above 1.4x, the first submission waits, and the remaining time goes to dqi.

Master timeline:
```
Dates	Chemistry	invsqrt	dqi
Dec 22 to 26	Fit harness, synthesizer v0	Bit-exact numeric model	Toy-size decoder (n = 10) passing the verifier
Dec 27 to Jan 1	Score-native fit, loaders v1	kickmix build v1	Full-size v1, profile
Jan 1	First full archive, scored locally only
Jan 2 to 10	Precision mask, J, synthesizer v2	Width squeeze	Reverse-pass redesign, Toffoli trims
Jan 13	Entry and merger deadline (rules must be accepted)
Jan 11 to 18	Final fit and polish	Polish	Polish and failure audit (300,000+ shots)
Jan 19	Final archive frozen and verified with three salts
Jan 20	Final submission deadline (11:59 PM UTC)
```

### Plan 1: chemistry (dfthcsos), OpenPeach-Chem
Design: train our own factorization for the score, not for accuracy, and load it with our own loader circuits.
- The score is λ_eff x T x Q. λ_eff is pinned near its 46.79 floor when E_gap sits at its floor [verified], so the job is to minimise T x Q while keeping error_1 and error_2 at 19 mHa or below.

What is new:
1. The cost model is inside the training objective.
2. Per-bit precision masks: a low bit held at 0 for every address is free in the loader.
3. A free choice of words per loader (J), instead of the inherited 5.
4. Our own multiplicative-complexity loader synthesizer, with unused addresses 1,219 to 2,047 treated as don't-cares and measurement-based erase.

Construction steps:
1. Fit harness (Dec 22 to 23): rebuild error_1, error_2, Λ, E_gap and λ_eff with analytic gradients in numpy, or JAX on CPU, in float64. Check it against the verifier's evaluate_dfthc_vectors on the sample submission (to 1e-9) and on the provided (65, 60, 60) baseline.
2. Loader synthesizer v0 (Dec 22 to 26): input a table of up to 2,048 rows by m output bits, plus a don't-care mask; output a kickmix circuit. Method: split the 11 address bits into high and low parts and build the shared AND products greedily, reusing linear combinations of address bits as AND inputs (the multiplicative-complexity trick). Each output is a CNOT parity of products. Every AND is erased by HMR plus a CZ fix, which costs 0 Toffolis. Test on random tables: Toffolis against m, against address count, and against free qubits.
3. Score-native fit (Dec 24 to 31): start from the official baseline and shrink toward the target shape with penalties on both errors, E_gap at the floor and Λ above 49. Round to words on our own Givens tree (compare a path tree with a log-depth tree). Scan shapes (R, B, C) and J using the cost model plus the synthesizer's measured cost law.
4. Precision masks (Jan 2 to 6): add per-(column, bit) zero masks, chosen greedily by error sensitivity, re-fit, and re-synthesize.
5. Synthesizer v2 (Jan 2 to 10): local search over the product schedule and better use of the free qubits. Target: per-bit efficiency within 1.1x of the public loaders.

Tests and verifier checks:
- Unit: the harness matches the verifier metrics exactly. Every synthesized loader reproduces its table on all 1,219 addresses in kickmix with clean workspace and no phase.
- Official: dfthcsos/verify.py on the full run directory with the default salt and two private salts. Each run takes about 25 seconds.

Milestones and kill gates:
- Gate C1 (Dec 26): synthesizer v0 reaches 300 Toffolis or fewer per 35-bit, 1,219-row random table. If it is above 450, switch to a two-level QROM design with measurement erase and accept a weaker chemistry ratio.
- Gate C2 (Dec 31): a passing fit at a shape and J whose modelled T x Q is at or below the public value.
- Gate C3 (Jan 10): a verified archive at 0.85x or better.

Compute: CPU float64 is enough. One verifier evaluation is about 1 second, so fits of 10^4 to 10^5 gradient steps run in hours on 4 cores. Synthesis runs in seconds to minutes per table. Svanik's MacBook or a Kaggle CPU notebook can run extra fit restarts in parallel.

Risks: the synthesizer is behind the public 200 Toffolis per table (at 1.5x, chemistry starts about 1.2x worse); the 20 mHa budget leaves no room for precision masks; the fit is non-convex, so restarts are needed.

Expected contribution: 0.75 to 0.95x of the public chemistry cost by Jan 20, worth +0.6 to +3.4 on the score compared with matching the public build.

Needed from Svanik: the official dfthc-sos starter kit dataset (the trainer and baselines named in SCORING_README). It is the hosts' own material, not public lineage.

### Plan 2: invsqrt, OpenPeach-Inv
Design: normalise, interpolate and rotate, with no Newton step.
1. Normalise: find e = floor(log2 x) with a priority encoder; shift x into a mantissa m in [1, 2) with a CSWAP barrel shifter, in place in the 22-qubit x register, which is restored at the end.
2. Interpolate: evaluate g(m) = m^-1/2 as a piecewise quadratic. The table holds about 160 intervals per octave, doubled to about 320 with e's parity as an address bit, so the √2 for odd e is built into the table. Coefficients are loaded by our own synthesized lookup and erased by measurement. Horner evaluation uses two narrow multiplies.
3. Rotate: the phase is 2π x 2^(-floor(e/2)) x g. Rather than shifting the value, each output bit's Z_POW angle depends only on its position, so the shift is applied by un-shifting the result bits into place before the fixed rotations. Then everything is uncomputed in reverse, using measurement erase wherever possible.

What is new: no Newton step (removes three wide multiplies); parity-folded tables; interval and coefficient widths sized by an exact bit-level error budget against the verifier's 2^-24/√x test, not by the paper's tighter target; workspace planned from the start around Q x Toffolis.

Construction steps:
1. Bit-exact numeric model (Dec 22 to 26): a Python fixed-point model of every step, run over all 3,133,452 inputs. Tune table size, coefficient widths, multiply truncation and rotation count, and report the worst-case error against tolerance and the predicted Toffolis and qubits.
2. kickmix build v1 (Dec 27 to Jan 1): normaliser, lookup, Horner multiplies (half-cost adders with measurement erase), un-shift, rotations, uncompute.
3. Width squeeze (Jan 2 to 10): reuse freed high bits of x as workspace after normalisation; compute coefficients in place; erase each coefficient by measurement right after use; merge the second multiply's output with the rotation register.
4. Rotation tuning: each Z_POW costs 0.56 log2(1/ε) + 5.3 T with ε set by our worst-case margin, so trade margin against rotation count with the numeric model.

Tests: unit (numeric model and kickmix circuit agree bit for bit on 10^5 random inputs); official invsqrt/verify_submission_invsqrt.py (200,540,928 shots, under 15 minutes on 4 cores) with two salts.

Milestones and kill gates: Gate I1 (Dec 26) the numeric model predicts cost at or below 1.3x public (above 1.6x: switch to a cubic table with a shorter Horner chain, or a digit-recurrence reciprocal square root, and re-model); Gate I2 (Jan 1) v1 passes the official verifier; Gate I3 (Jan 10) at or below 1.1x public.

Compute: CPU only. Risks: width (public 36 qubits is very tight; our first build is likely 60 to 75; each qubit is about 2.8% of the cost); error sizing at small x.

Expected contribution: 0.9 to 1.2x of public by Jan 20, worth −2.0 to +1.2 on the score.

### Plan 3: dqi, OpenPeach-DQI
Design: an in-place decoder in three stages, with the forward solve and reverse pass designed together.
1. Key equation, in place on the syndrome qubits: a synchronised extended Euclid gives the locator Λ and evaluator Ω. A second half-degree Euclid gives Ψ = (Λ')^-1 mod Λ. Then a product gives P = ΩΨ mod Λ, a polynomial whose value at each error location is the error value.
2. Position loop: step Λ and P to each position with CNOT-only constant multiplies; test Λ(x) = 0 with an 11-Toffoli OR tree, erased by measurement; the phase bit Tr(μ_j P(x)) is a CNOT parity, so the conditional phase is one CZ: about 11 Toffolis per position.
3. Reverse pass: undo the solve. Products the reverse needs are kept in padding the solve frees, instead of being deleted and recomputed.

What is new: Forney by remainder; a step schedule fitted to the weight window (only correct for k = 0 and 18 to 35, all but about 10^-6 of shots [verified]); joint forward and reverse design; classical pre-work on M that zeroes the phase functional on 70 positions, which are then skipped.

Construction steps: toy decoder (m = 63, n = 10, b = 6, Dec 22 to 26, passing --m 63 --n 10 --degree 6); scaling study (n = 14, 20, 30, Dec 27 to 29); full-size v1 (Dec 30 to Jan 3); optimisation (Jan 4 to 15: weight-window schedule, reverse-pass redesign, cheapest field basis, width squeeze); failure audit (Jan 16 to 18, 300,000+ shots, several salts).

Milestones and kill gates: D1 (Dec 26) toy decoder passes; D2 (Dec 29) scaling fit projects at or below 2x public Q²T at n = 70 (above 3x: simplify to a plain synchronised Euclid plus our position loop); D3 (Jan 10) verified full-size decoder at or below 1.3x.

Risks: hardest build; the second Euclid and modular product may cost more than they save (fall back to Gu et al.'s precomputed-reciprocal evaluation); in-place register juggling is error-prone.

Expected contribution: 0.85 to 1.3x of public by Jan 20, worth +1.9 to −2.8 on the score. It is the swing factor in the final score.

## Missing idea (Dec 21 search, ranked)
1. Load more words per loader circuit (chemistry). Every public chemistry submission splits the 75 angle words into 15 circuits of J = 5 words each. J is a free choice: the verifier reads it from the circuits, and the sample uses J = 8. Raising J means fewer, wider loaders; each word costs 7 extra persistent qubits, but the loaders need fewer Toffolis. [verified] The public loaders are multiplicative-complexity circuits (35 random output bits over 1,219 addresses, 199 to 244 Toffolis, ~37,000 CNOTs). [inferred] √ law: 2 x 75 x √(7 x 1,219 / J) predicts 6,197 at J = 5 vs 6,440 measured.
```
J	Circuits	Angle Toffolis	T total	Q total	Spare qubits per loader	Chemistry cost	Score alone
5 (public)	15	6,440	12,862	405	82	1.000x	33.68
8	10	5,431	11,853	426	61	0.969x	34.03
10	8	4,857	11,279	440	47	0.953x	34.23
15	5	3,718	10,140	475	12	0.925x	34.57
```
(Withdrawn after audit check 1: the √ law does not hold at the 128-qubit cap.)

2. Chemistry λ_eff is already at a hard floor, so only T x Q can improve [verified]: 2Λ − E_gap = (non-negative terms) + 559.13 Ha, so λ_eff ≥ √(3.914898 x 559.13) = 46.79; the public table sits at 46.86. Scaling the identity weights moves λ_eff only upward.

3. A verifier blind spot we should not use: the dqi and invsqrt verifiers track each shot's classical state and sign. They cannot tell a coherent uncompute from a Z-basis reset (R) of garbage qubits, which is physically a measurement and would wreck the quantum algorithm. A submission built on that would score better but is not a valid circuit, and it risks disqualification when prize code is published. We will not use it. [inferred]

Checked and not new: the weight window and coset trick in dqi; classical-bit conditioning; unused addresses 1,219 to 2,047 as don't-cares; trading ranks for bases (at most 2%); the free sign of each basis vector (negligible).

## Fallback: the incremental plan
```
Track	Bet	Gain on its task	Score if it lands alone	Odds	Kill test and date
1. Primary	Chemistry: refit the angle words with the weights at a smaller shape, then compile our own loaders	0 to 21% (most likely 5 to 12% if it works at all)	34.3 to 36.4	Low to medium	Gate A, Dec 24: an unrounded joint fit passes both errors at 18 mHa or below at a shape that is at least 5% cheaper
2. Insurance	invsqrt: many-interval piecewise-linear first guess with fewer workspace qubits	0 to 20%	up to 36.3	Low to medium	Gate D, Dec 26: modelled cost at or below 0.93x of 59,876
3. Stretch	dqi: our own generator with a reverse pass no costlier than the forward solve	0 to 7%	up to 34.5	Low	Gate B, Jan 2: a small-n prototype matches the public decoder's cost per key-equation step
```
Score targets that combine tracks: chemistry 0.88x → 35.2; chemistry 0.90x + invsqrt 0.93x → 35.7; chemistry 0.95x + invsqrt 0.93x → 35.1; chemistry 0.85x + invsqrt 0.92x + dqi 0.95x → 37.2.

Track 1 (chemistry shape refit): T and Q are fixed by the shape and loaders [verified: the cost model reproduces T = 12,862 and Q = 405]; public work only re-tunes W and H2_I at frozen words. Why it might fail [verified]: at the public words, the best rank-reduced fit with one column fewer raises error_2 from 20.0 to 25.0 mHa, and five columns fewer gives 48.8 mHa; the singular-value spectrum is flat, so all 45 columns carry signal. Steps: fit harness (reproduce error_1 = error_2 = 20.00 mHa, E_gap = 3.9149, λ_eff = 46.862); unrounded joint fits at (9, 127, 44), (9, 127, 42), (9, 120, 45), (9, 111, 45); rounding to 7-bit words with W/H2_I refit (Gate C ≤ 0.95x); loader compiler (reproduce ~215 Toffolis per circuit first); full local verify with two seeds.

Track 2 (invsqrt redesign): public build 36 qubits, 1,426 mean Toffolis, 33 rotations ≈ 237 Toffoli-equivalents, 59,875.75 [verified]. Idea: many linear intervals with an MBU-erased lookup that adds straight into the output (after Gu, Kemeny, Yelin and Lukin, arXiv:2610.22367); target fewer than 14 workspace qubits. Gate D (Dec 26): modelled cost ≤ 0.93x.

Track 3 (dqi generator): public decoder 900 qubits, 316,059 mean Toffolis, 0 failures in 102,400 shots, R = 1.191, cost 3.0497e11; forward 126,865 (40%), position loop 44,275 (14%: 4,025 positions at 11 each), reverse 147,715 (46%). The reverse costs more because the solve deletes temporaries by measurement for free (15,855 HMR, 11,918 R) and the reverse must recompute them. Gate B (Jan 2).

## Ruled out (and why)
- dqi uncompute by measurement: the decoder works in place; no syndrome register holds its input between the first Toffoli and the final restore. [verified, segment simulation]
- Textbook Berlekamp-Massey port: 440,000 Toffolis at 1,837 qubits. [inferred, arXiv:2610.22367]
- dqi per-position cuts and precomputed reciprocal: already at 11 Toffolis per position. [verified]
- dqi width cuts: 60 spare qubits, busy during the loop. [verified]
- dqi phase-only Forney: already free (CZ only). [verified]
- dqi failure budget: k ≥ 18 window, ~0.08 expected misses; each failure ~0.5%; R = 1.191 is a fixed floor. [verified]
- Fewer rotation bits for chemistry: the public build already uses 7-bit words. [verified]
- SelectSwap or dense-encoding QROM for loaders: no better than the public ANF loaders. [inferred]
- Weight-only chemistry refits: saturated. [verified]
- Column pruning at frozen words: +5 mHa per column dropped. [verified]

## Task detail
Scoring:
```
Task	Reference cost	Public cost	Ratio	Formula
invsqrt	2,076,774	59,875.75	34.7x	Q x (Toffolis + T/4); a non-Clifford Z_POW costs 0.56 log2(1/ε) + 5.3 T
dqi	2.4439 x 10^13	3.0497 x 10^11	80.1x	R(ε+) x Q² x T
dfthcsos	3,355,599,588	244,109,870 (top notebook: slightly lower)	13.7x	λ_eff x T_total x Q_total
```
The score is the geometric mean of the ratios, so a 10% cost cut on one task adds about 3.6% to the score. [verified] Every verifier counts expected Toffolis (CCX, CCZ, CSWAP actually executed), and gates under a classical condition count only when it is set. [verified]

dfthcsos facts [verified]: public shape (9, 127, 45), 7-bit words, J = 5, 15 loaders; T = 6,440 + 335 + 4,137 + 1,950 = 12,862; Q = 83 + 35 + 287 = 405. Rejection: error_1 or error_2 above 20 mHa, Λ ≤ 49.0, E_gap ≤ 3.914898 Ha, or any ANGLE circuit above 128 qubits. The public table sits at error_1 = error_2 = 20.00 mHa and E_gap = 3.9149, λ_eff = 46.862. One evaluation of the verifier's metric takes about 1 second on CPU.

dqi facts [verified]: m = 4,095 positions, n = 70 syndromes, GF(2^12). Test weights mass at 26 to 35; only 0.08 expected shots in 102,400 have k ≤ 17. The public decoder fails every shot with k from 1 to 17 and passes k = 0 and 18 to 35. Clopper-Pearson at 2^-128 gives R = 1.191 at 0 failures, 1.197 at 1 and 1.229 at 10.

invsqrt facts: the public circuit passes the 200,540,928-shot verify at 59,875.75 (36 qubits, 1,426.25 mean Toffolis, 33 rotations) [verified]; the 33.68120 notebook's "delayed phase" inverse is the same circuit [verified by hash and score].

Submission format [verified]: one zip containing invsqrt.kmb, dqi.kmb, and dfthcsos/ holding angle_k_0..n-1.kmb plus submission.npz (U, W, H2_I, H1_I, Hsym_lower, tree_edges, angle_words). Any malformed file fails the whole submission. Inputs are seeded from the file hash plus a secret salt, so any edit draws fresh tests. Public and private splits each verify once.

Public state of the art:
- Top public notebook: 33.68120 ("Borrowed Carry and Delayed Phase Correction"). It reuses the 33.68 build's circuits by hash and adds a W and H2_I refit worth about +0.0006. [verified]
- Leaderboard top: 36.97325 (per Svanik). dren712's audit (mid-December, top then 36.40) estimated the leaders need about 0.61x of public dqi. [inferred]
- Lineages: invsqrt: Syed Asad Ali's builder → Moran Zavdi → Atakan Aldemir (borrowed qubit); dqi: Tony Li's generator, with Youich Wada's two-window and coset work; chemistry: Seven Controls refit and the evgendvorkin V97 lineage, both at frozen words. [inferred from credits]

Open questions:
1. Can a joint U refit hold 20 mHa at any shape at least 5% cheaper? (Test 1, Dec 24)
2. Does the builder dataset contain the loader compiler and the invsqrt generator?
3. What is the daily submission limit, and how many submissions are left?
4. Does the macOS kickmix wheel score identically? (One invsqrt verify on the MacBook)

Sources: competition data (verifier source, SCORING_README, vqcc708_baseline.bin, vqcc72_baseline.bin, the 33.68120 notebook); papers: Khattar et al. (arXiv:2510.10967; companion arXiv:2610.23832), Low et al. (PRX 15, 041016, 2025), Rubin et al. (PNAS 2024), Babbush et al. (arXiv:2603.28846), Gu, Kemeny, Yelin and Lukin (arXiv:2610.22367), Halving the cost of QROM (arXiv:2605.20334), arXiv:2511.20618 (GF multipliers); public writeups: dren712 audit, AustenLynn tracker, wahyurahmaniar notebook, evgendvorkin V97; kickmix on PyPI: https://pypi.org/project/kickmix/
