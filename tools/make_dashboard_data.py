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
    {"build": "OpenSalt, 22 Dec", "score": 33.62274, "kind": "history"},
    {"build": "Public 33.805 build", "score": 33.80525, "kind": "public"},
    {"build": "V30, #1 public", "score": 33.93702, "kind": "public"},
    {"build": "Leaderboard top", "score": 36.97, "kind": "leader"},
    {"build": "OpenSalt", "score": 33.93698, "kind": "ours"},
], ["docs/next_gains.md (33.62274, 33.80525)", "V30 notebook (LB 33.93702)", "docs/research_brief.md (top 36.97)",
    "RESEARCH_LOG.md session 2 (33.93698 projected, default salt)"])

# Our build now = V30 invsqrt + Kaliden v7 chemistry + J5 dqi; public best = V30's own output.
write("tasks.json", [
    {"task": "invsqrt", "reference_cost": 2076774.233715282, "our_cost": 58597.44, "public_cost": 58597.44,
     "qubits": 36, "toffolis": 1388.656, "unit": "Toffolis/shot"},
    {"task": "dqi", "reference_cost": 24439474177519.598, "our_cost": 304626614249.2581, "public_cost": 304626614249.2581,
     "qubits": 900, "toffolis": 315701.1, "unit": "Toffolis/shot"},
    {"task": "dfthcsos", "reference_cost": 3355599588.3155365, "our_cost": 244109794.93688515, "public_cost": 244109795.18104935,
     "qubits": 405, "toffolis": 12862, "unit": "T (Toffolis)"},
], ["notebooks/cells/01_config.py (REFERENCE_COSTS)", "RESEARCH_LOG.md session 2 (official verifiers, default salt)"])

STRIP = json.loads((Path(__file__).resolve().parent / "dashboard_v30_strip.json").read_text())
write("inv_strip.json", STRIP["rows"], ["tools/dashboard_v30_strip.json: exact simulation of V30 064a11bf on every 7th input, "
      f"{STRIP['ops']} ops in 140 bins, total {STRIP['total']} Toffolis/shot, rotations at ops {STRIP['rot_first']}-{STRIP['rot_last']}"])
write("inv_strip_marks.json", [
    {"label": "Rotation block", "a": STRIP["rot_first"], "b": STRIP["rot_last"]},
], ["V30 064a11bf: the 33 rotations"])

write("inv_smallx.json", [
    {"block": "Head normalise", "ops": "36-76", "toffolis": 5.0, "max_inputs": 4095},
    {"block": "Rotation prep 1", "ops": "12111-12114", "toffolis": 2.0, "max_inputs": 255},
    {"block": "x = 1, 2, 3 compute", "ops": "12293-12385", "toffolis": 4.0, "max_inputs": 15},
    {"block": "Rotation window A", "ops": "12486-12609", "toffolis": 5.0, "max_inputs": 192},
    {"block": "Rotation window B", "ops": "12692-12745", "toffolis": 3.0, "max_inputs": 768},
    {"block": "Rotation window C", "ops": "12820", "toffolis": 1.0, "max_inputs": 507},
    {"block": "Rotation window D", "ops": "12892-12984", "toffolis": 6.0, "max_inputs": 3072},
    {"block": "Rotation window E", "ops": "13053-13086", "toffolis": 2.0, "max_inputs": 2064},
    {"block": "x = 1, 2, 3 restore", "ops": "13317-13358", "toffolis": 3.0, "max_inputs": 3},
    {"block": "Middle CCZ", "ops": "21900", "toffolis": 0.5, "max_inputs": 40},
    {"block": "Tail single", "ops": "32364", "toffolis": 1.0, "max_inputs": 192},
    {"block": "Tail un-normalise", "ops": "32872-33426", "toffolis": 3.531, "max_inputs": 4013},
], ["RESEARCH_LOG.md session 2: Toffolis that act on at most 4,095 inputs, V30 064a11bf, all 3,133,452 x (36.03/shot)"])

write("inv_lineage.json", [
    {"step": "OpenSalt, 22 Dec", "sha": "19ac00a3", "cost": 60127.79, "toffolis": 1433.26,
     "x_small": 47.5, "lt1": 21.4, "lt10": 88.1, "lt50": 1275.3, "ge50": 1.0},
    {"step": "Public 70.8 build", "sha": "6b4fea0d", "cost": 60057.88, "toffolis": 1431.32,
     "x_small": 48.2, "lt1": 23.4, "lt10": 88.4, "lt50": 1270.2, "ge50": 1.0},
    {"step": "Archive build", "sha": "d7c2b757", "cost": 59153.36, "toffolis": 1405.26,
     "x_small": 41.5, "lt1": 25.9, "lt10": 111.8, "lt50": 1224.0, "ge50": 2.0},
    {"step": "V30", "sha": "064a11bf", "cost": 58597.44, "toffolis": 1388.66,
     "x_small": 36.1, "lt1": 25.6, "lt10": 74.0, "lt50": 1253.0, "ge50": 0.0},
], ["RESEARCH_LOG.md session 2b profile (Toffolis/shot by how many inputs a gate acts on, stride-7 exact simulation)"])

write("inv_steps.json", [
    {"step": "R24 (maoxin123)", "cost": 59321.10, "why": "the base of the V30 line"},
    {"step": "Fourth carry wire", "cost": 59249.14, "why": "a measured-early qubit gives 16 adders a fourth work wire"},
    {"step": "Archive build", "cost": 59153.36, "why": "67 fewer Toffoli units, wider angle margin"},
    {"step": "V30", "cost": 58597.44, "why": "shared products, threshold code, 11 products for 12; spends T to cut Toffolis"},
], ["RESEARCH_LOG.md session 2b cost split"])

write("dqi_lottery.json", [
    {"k": k, "eps_plus": e, "R": r} for k, e, r in [
        (0, 0.00087, 1.1913), (1, 0.00091, 1.1967), (2, 0.00095, 1.2014), (3, 0.00098, 1.2056), (4, 0.00102, 1.2095),
        (5, 0.00105, 1.2131), (6, 0.00108, 1.2166), (7, 0.00111, 1.2199), (8, 0.00113, 1.2230)]
], ["data/competition/verifiers/dqi: clopper_pearson_upper_bound(k, 102400) and repetition_overhead"])
write("dqi_salts.json", [
    {"salt": "default", "failures": 0, "cost": 304626614249.2581},
    {"salt": "-alt", "failures": 1, "cost": 306023636156.8994},
    {"salt": "x1", "failures": 1, "cost": 306023213532.45605},
], ["official dqi verifier on J5 a245d193, 102,400 shots per salt (RESEARCH_LOG.md session 2b)"])

PER_TOF = 0.00695
write("levers.json", [
    {"lever": "Cut the 6 Toffolis that serve only x = 1, 2, 3", "points": round(6 * PER_TOF, 4), "status": "open"},
    {"lever": "Remove one of the 33 rotations", "points": 0.0502, "status": "open"},
    {"lever": "Double the angle margin", "points": 0.0322, "status": "open"},
    {"lever": "Cut 1 Toffoli per shot anywhere", "points": PER_TOF, "status": "open"},
    {"lever": "One more dqi failed shot (a bad draw)", "points": -0.052, "status": "risk"},
], ["RESEARCH_LOG.md session 2b marginal values at V30 (1 Toffoli/shot = 0.00695 points)",
    "dqi: -alt salt, 1 failure, 3.0602e11 vs 3.0463e11"])
write("chem_cost.json", [
    {"part": "Outer state prep", "toffolis": 335},
    {"part": "Inner state prep", "toffolis": 4137},
    {"part": "Givens rotations", "toffolis": 1950},
    {"part": "Angle loaders", "toffolis": 6440},
], ["docs/stage_chem.md (heuristic 6,422 = 335 + 4,137 + 1,950)", "chem_optimize on the J5 set: angles_T 6,440, T 12,862"])

write("chem_lambda.json", [
    {"label": "OpenSalt", "lambda_eff": 46.86209},
    {"label": "Public best", "lambda_eff": 46.86209},
    {"label": "Floor", "lambda_eff": 46.79},
], ["verify_chem on the J5 / Kaliden v7 set (lambda_eff 46.8620926)", "docs/task_spec.md (floor ~46.79)"])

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
m("S1", "Small-x rewrite of V30 (x = 1, 2, 3 first)", "invsqrt", 0.042, "open", "RESEARCH_LOG s2", "V30 spends 36.0/shot on x <= 4095")
m("V1", "Take V30 + Kaliden v7 + J5 into the notebook", "any", 0.314, "done", "RESEARCH_LOG s2", "33.62 to 33.937, tie with #1")
m("V2", "Symbolic checker (measurements as variables)", "invsqrt", 0.0, "open", "RESEARCH_LOG s2b", "how V25-V30 were validated")
m("V3", "Condition audit on V30", "invsqrt", 0.0, "killed", "RESEARCH_LOG s2", "0 hits stable across seeds")
m("V4", "Rare-gate deletion on V30", "invsqrt", 0.0, "killed", "RESEARCH_LOG s2", "0 of 50 deletable")
m("V5", "Our chemistry optimizer on J5", "dfthcsos", 0.0, "killed", "RESEARCH_LOG s2", "0 peephole, 0 pool swaps")
m("V6", "QCC dataset circuits", "any", 0.0, "killed", "RESEARCH_LOG s2", "worse on every task")
m("V7", "dqi draw: keep 0 failed shots", "dqi", 0.052, "done", "RESEARCH_LOG s2b", "default salt draws 0 failures")
m("V8", "Expected-cost dqi choice in the notebook", "dqi", 0.052, "done", "RESEARCH_LOG s3", "confirmed file pinned; others mean of 3 salts")
m("V9", "Keep the x <= 3 flag across the rotations", "invsqrt", 0.007, "killed", "RESEARCH_LOG s3", "no clean wire in ops 12320-13317")
m("V10", "x <= 3 ANDs as free CNOTs", "invsqrt", 0.0, "killed", "RESEARCH_LOG s3", "clean ANDs, no implied control")
write("mechanisms.json", M, ["docs/next_gains.md section 5", "docs/rank13_search.md", "docs/track_*.md", "RESEARCH_LOG.md sessions 1-2"])
