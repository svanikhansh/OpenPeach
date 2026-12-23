## Credits and lineage

Third-party work is used under its original licence (Apache-2.0) and credited here and in `/kaggle/working/credits/`.

* **Syed Asad Ali** is the original builder of the inverse-square-root lineage. The 36-qubit invsqrt circuits in the
  Atlas descend from his builder, then from Moran Zavdi's work and Atakan Aldemir's borrowed-qubit work. His NOTICE is
  copied to `credits/` as his licence requires, and he is named first here.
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
* **OpenPeach** (this notebook): the guarded stage framework and the Stage 2a, 3 and 4 optimizers.
* The verifiers and kickmix are the competition's own (Google Quantum AI), used unchanged.
