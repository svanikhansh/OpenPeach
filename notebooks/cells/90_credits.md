## Credits and lineage

Third-party work is used under its original licence (Apache-2.0) and credited here and in `/kaggle/working/credits/`.

* **Syed Asad Ali** is the original builder of the inverse-square-root lineage. The 36-qubit invsqrt circuits in the
  Atlas descend from his builder, then from Moran Zavdi's work and Atakan Aldemir's borrowed-qubit work. His NOTICE is
  copied to `credits/` as his licence requires, and he is named first here.
* **The 33.937 public lineage** (used when its notebook outputs are attached; their NOTICE, LICENSE and CREDITS files
  are copied to `credits/extra_inputs/`): **lijiancheng123**'s V30 inverse (VQCC Private Review V30: joint conditional
  additions in the middle lane, the 7-bit threshold code with its subspace dynamic program, eleven products on ten
  working lines, the 33-angle LP fit), which credits **areebbb** (QAI Hidden Costs of Quantum Circuits v47, the DIV2
  product reuse), **wellkilo** (the Apache-2.0 V11 inverse and the compressed flags), **Atakan Aldemir** (V6) and
  **Roman M**, after maoxin123's R24 and M15; **Kaliden Aiarys** (v7: the 529 phase-block to CZ collapse, the
  Clifford pair cancellation and the minimax angle refit) with **KozyKappa** (V33 phase controls); and **Ertuğrul
  Özer** (ozertuu, J5: the M15 decoder and the chemistry set) with Moran Zavdi.
* **Atakan Aldemir**: "QCC: phase checks and shorter XOR networks" V2 (leaderboard 33.94667), used as an attached
  candidate set when present (its rewritten chemistry loaders and dqi; its invsqrt is lijiancheng123's V30). Its own
  notebook names the circuit authors and upstream contributors and carries their Apache-2.0 notices; the member
  checksums come from the public refit notebook built on it, which credits Avazaku for the projected search. Its V2 files
  are read from **goodpjw2008**'s "QCC | Past the One-Norm Kink" (LB 33.9466), which keeps them unchanged except for its
  own chemistry weight refit. Its Version 5 (leaderboard 33.95328) supplies the dqi decoder f05f4d57 when attached:
  Atakan Aldemir's V13 decoder with 84 shared products, Vladislav Lavrentev's pre-reset reuse and four-wire caches, a
  free CNOT resynthesis of 4,094 linear blocks, wire routing, and his six-direction cache (12 products of a repeated
  multiply replaced by six cached directions, measured and paid back with conditional CZs, the 24-control zero test
  folded to free the wires), then the x^64 coordinate change of the field.
* **Mingkang Yan**: "Fewer gates, same failed shot" (leaderboard 33.95330), whose notebook names **Syed Asad Ali** as
  the original circuit builder and adapts Atakan Aldemir's V5. Its beam relayout of the V5 decoder (dqi 316ce3d9:
  2,016 word swaps replaced by an input placement, the 55-XOR mask network by a 26-XOR beam-search one, 192,591 linear
  instructions removed, every Toffoli unchanged) is rebuilt byte-for-byte by `stage_dqi_relayout.py`, a port of its
  matrix searches, register allocator and streamed KMB rewrite.
* **Kaliden Aiarys**: "VQCC | Phase Blocks, 5-Word QROM and Carry Reuse" (33.96825), whose notebook names **Syed Asad
  Ali** as the original circuit builder. Its KMB form of **Kydyrbek Kozykorpesh** (kozykappa) V36's parity carry
  reuse and of **Atakan Aldemir** V6's early carry window on lijiancheng123's V30 inverse (064a11bf -> 6e067667,
  -0.375 expected Toffolis per shot) is rebuilt byte-for-byte by `stage_invsqrt_parity.py`, a port of its KMB
  reader/writer, the two rewrites and kozykappa's exact expected-charge counter.
* **Kirill Tymchishin** (kirilltym): "Quantum Circuits | Exact Gauge + 5-Word QROM" (V27), whose notebook names
  **Syed Asad Ali** as the original circuit builder: its grouped-parity and four-selector rebuild of the 15 chemistry
  loaders (12,856 -> 12,842 Toffolis per forward + reverse pass) is rebuilt byte-for-byte by `stage_chem_selector.py`,
  which carries its compiler (code cells 6-18), fitted GF(2) tables and hash pins unchanged.
* **Vladislav Lavrentev** (lightningv08): "33.94229 | 15 Loaders · 6 Fewer Toffolis" V23, the dqi decoder e00da566
  (DQI product routing, early writes, reuse before reset and rank-four caches), built on Atakan Aldemir's hybrid DQI
  and maoxin123's M15/M28 work, as its notebook credits. The matched-draw comparison with f49a1192 is from manwithacat's
  RezOps briefing (Dec 24).
* **Tony Li**: the 32.85306 task generators. The invsqrt is built from v90 KMX with Geremie Yeo's v50 divider and
  jackvd's v220 carry. The dqi is built from recovered stages with the D16 product synthesis, on Youich Wada's
  two-window and coset work. The chemistry loaders come from team ThemBones and Almond Labs. Stage 4 rebuilds Tony's
  dqi with his own build functions.
* **Asterios Panoras**: the QCC Circuit Atlas (kmx sources, factorizations, family tables, the kmsim semantics used to
  check the invsqrt passes). Every public author credited in its `circuits.csv` and `families.csv` is credited here
  too. The chosen chemistry family and invsqrt source are named in the summary table, and their authors are in the
  Atlas rows. The Atlas frontier set is goodpjw2008's 33.62344 notebook.
* **orecord**: the pipeline structure, the time-multiplexed invsqrt generator, the fixed-word chemistry refit
  (Stage 2b) and the pre-flight checks.
* **OpenSalt** (this notebook): the guarded stage framework and the Stage 2a, 3 and 4 optimizers, and the Stage 2c
  chemistry loader compiler (exact checker + synthesizer). The chemistry fitters in `chem_codesign` are adapted from
  **Syed Asad Ali**'s dfthcsos generator (pure error_2 floor, alternating eigen fit), Apache-2.0.
* The verifiers and kickmix are the competition's own (Google Quantum AI), used unchanged.
