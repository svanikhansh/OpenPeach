"""Writes dashboard/data/*.json ({rows, meta}) from numbers recorded in the repo docs.

Run: python3 tools/make_dashboard_data.py  (then redeploy the dashboard/ folder).
"""
import json
from pathlib import Path
OUT = Path(__file__).resolve().parent.parent / "dashboard" / "data"
def write(name, rows, sources):
    meta = [{"label": "Source", "value": s} for s in sources]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps({"rows": rows, "meta": meta}, indent=1))

write("scoreboard.json", [
    {"build": "OpenPeach (expected)", "score": 33.62274, "kind": "ours"},
    {"build": "Public 33.68 build", "score": 33.68, "kind": "public"},
    {"build": "Public 33.805 build", "score": 33.80525, "kind": "public"},
    {"build": "Leaderboard top", "score": 36.97, "kind": "leader"},
], ["docs/next_gains.md (33.62274, 33.80525)", "docs/research_brief.md (33.68, top 36.97)"])

write("tasks.json", [
    {"task": "invsqrt", "reference_cost": 2076774.233715282, "our_cost": 60127.79, "public_cost": 59285.14,
     "qubits": 36, "toffolis": 1433.2505, "unit": "Toffolis/shot"},
    {"task": "dqi", "reference_cost": 24439474177519.598, "our_cost": 3.050416e11, "public_cost": 3.046266e11,
     "qubits": 900, "toffolis": 316095.4, "unit": "Toffolis/shot"},
    {"task": "dfthcsos", "reference_cost": 3355599588.3155365, "our_cost": 244296642.568, "public_cost": 244109794.9,
     "qubits": 405, "toffolis": 12872, "unit": "T (Toffolis)"},
], ["notebooks/cells/01_config.py (REFERENCE_COSTS)", "docs/next_gains.md section 1 (ours vs public 33.805)",
    "docs/stage_invsqrt.md (receipt 1433.2505)", "docs/next_gains.md section 3 (dqi 316,095)", "docs/stage_chem.md (T = 12,872, Q = 405)"])

write("inv_segments.json", [
    {"segment": "Forward pass", "ops": "0-10151", "toffolis": 622.50},
    {"segment": "Rotation window", "ops": "10151-11620", "toffolis": 87.00},
    {"segment": "Uncompute head", "ops": "11620-12230", "toffolis": 34.50},
    {"segment": "Adders A1-A4", "ops": "12230-12940", "toffolis": 29.49},
    {"segment": "Adders A5-A18", "ops": "12940-21110", "toffolis": 143.51},
    {"segment": "Adders B1-B4 and glue", "ops": "21110-23690", "toffolis": 43.63},
    {"segment": "Tail (un-normalise)", "ops": "23690-35426", "toffolis": 472.63},
], ["RESEARCH_LOG.md session 1, Step 1 profile of Atlas 19ac00a3 (B1-B4 row = total 1433.26 minus the others)"])

write("inv_classes.json", [
    {"input_class": "Acts on x <= 4095 only", "ours": 47.5, "public_q33": 40.001},
    {"input_class": "0.13% to 1% of inputs", "ours": 21.376, "public_q33": 24.5},
    {"input_class": "1% to 10% of inputs", "ours": 88.125, "public_q33": 79.129},
    {"input_class": "More than 10% of inputs", "ours": 1276.256, "public_q33": 1264.5},
], ["RESEARCH_LOG.md session 1, exp_05 / tools/invsqrt_audit.py classes (all 3,133,452 x)"])

write("chem_cost.json", [
    {"part": "Outer state prep", "toffolis": 335},
    {"part": "Inner state prep", "toffolis": 4137},
    {"part": "Givens rotations", "toffolis": 1950},
    {"part": "Angle loaders", "toffolis": 6450},
], ["docs/stage_chem.md (heuristic 6,422 = 335 + 4,137 + 1,950; loaders 6,450 = 3,225 per pass)"])

write("chem_lambda.json", [
    {"label": "OpenPeach", "lambda_eff": 46.86153},
    {"label": "Public 33.805", "lambda_eff": 46.86203},
    {"label": "Floor", "lambda_eff": 46.79},
], ["docs/next_gains.md section 4", "docs/task_spec.md (floor ~46.79)"])

write("dqi_stages.json", [
    {"stage": "Key equation (forward)", "toffolis": 90686.5},
    {"stage": "Field 1 to 2 + D16", "toffolis": 3339.0},
    {"stage": "Position loop", "toffolis": 76945.8},
    {"stage": "Root 1330 to field 3", "toffolis": 23843.9},
    {"stage": "Field 3 to 4 + D16", "toffolis": 14431.0},
    {"stage": "Decoder return (reverse)", "toffolis": 106849.2},
], ["docs/next_gains.md section 3, liveness profile (512 official-sampler shots)"])

M = []
def m(id_, name, task, pts, status, where, note):
    M.append({"id": id_, "mechanism": name, "task": task, "max_points": pts, "status": status, "where": where, "note": note})
m("1", "Carry/uncompute restructuring as compiler passes", "invsqrt", 0.155, "killed", "next_gains", "0 found; needs a design rewrite")
m("1b", "Free a qubit q33-style, 4 carry slots", "invsqrt", 0.07, "killed", "next_gains", "superseded by #15")
m("2", "Replace the 7 conditional T fix-ups", "invsqrt", 0.006, "killed", "next_gains", "no Clifford/CCZ form")
m("3", "Idle-qubit borrow", "invsqrt", 0.013, "killed", "next_gains", "no idle qubit")
m("4", "Keep wider margin while cutting Toffolis", "invsqrt", 0.017, "open", "next_gains", "follows once Toffolis drop")
m("5", "Second salt on by default", "dqi", 0.06, "done", "next_gains", "protects ~0.06 against a failure")
m("6", "dqi idle-qubit borrow / reverse-pass MBU", "dqi", 0.025, "killed", "next_gains", "no cheap rebuild")
m("7", "Chemistry: 10 loader Toffolis", "dfthcsos", 0.0087, "open", "next_gains", "needs the public loaders' source")
m("8", "Free-instruction cancellation", "any", 0.0, "killed", "next_gains", "Cliffords are free")
m("9", "Rotation LP refit / drops", "invsqrt", 0.0, "killed", "next_gains", "already optimal")
m("10", "42-Toffoli GF multiply / 78-Toffoli inverse", "dqi", 0.0, "killed", "next_gains", "decoder already at 42/33")
m("11", "Horiguchi-Koetter (drop the Omega build)", "dqi", 0.0, "killed", "next_gains", "no Omega build exists")
m("12", "invsqrt at 35 qubits", "invsqrt", 0.0, "killed", "next_gains", ">= 168 Toffolis/shot to evict")
m("13", "Certified rotation refit, 34th rotation", "invsqrt", 0.0, "killed", "next_gains", "proved optimal")
m("14", "dqi stages 1-3", "dqi", 0.0, "killed", "next_gains", "no provable cuts")
m("15", "4th carry slot in uncompute adders", "invsqrt", 0.10, "killed", "stage_invsqrt_adder", "3-slot schedule is DP-optimal")
m("R13", "Rank-13 GF(4^6) multiply formula", "dqi", 0.56, "open", "rank13_search", "searched ~1e11 flips; rank 14 best")
m("TB", "Own chemistry loader synthesizer", "dfthcsos", 0.0, "killed", "track_chem / track_loader", "public is near the counting floor")
m("T1", "6-bit rounding-aware chemistry fit", "dfthcsos", 0.0, "killed", "track_chemfit", "130 / 206 mHa at 6 bits")
m("TC", "New invsqrt function family", "invsqrt", 0.0, "killed", "track_invsqrt", "none passes the model gate")
m("H1", "Classical-condition strengthening", "invsqrt", 0.0, "killed", "RESEARCH_LOG s1", "0 structural candidates")
m("H2", "Joint-support slot freeing", "invsqrt", 0.07, "killed", "RESEARCH_LOG s1", "0 of 30,251 subsets compress")
m("H3", "B-adder rescheduling", "invsqrt", 0.0076, "killed", "RESEARCH_LOG s1", "exactly branch-optimal")
m("M1", "Phase-only temporaries", "invsqrt", 0.0, "killed", "RESEARCH_LOG s1", "11 found, all minimal")
m("M2", "Rare-path gate deletion", "invsqrt", 0.0, "killed", "RESEARCH_LOG s1", "0 of 21 deletable")
m("S1", "Small-x normalisation rewrite", "invsqrt", 0.05, "open", "RESEARCH_LOG s1", "47.5 vs public 40.0 Toffolis/shot")
write("mechanisms.json", M, ["docs/next_gains.md section 5", "docs/rank13_search.md", "docs/track_*.md", "RESEARCH_LOG.md session 1"])
