"""Exact audits of an invsqrt circuit (analysis only; nothing here edits a submission).

Built in the Dec 22 research loop (RESEARCH_LOG.md, session 1). Every audit simulates the circuit on legal x with
the packed simulator semantics of `src/openpeach/stage_invsqrt.py` (64 shots per uint64 word).

Subcommands (output is JSON lines on stdout):

  classes     Toffolis/shot split by how many inputs each gate acts on non-trivially. On 19ac00a3, 47.5/shot go
              to gates that only act for x <= 4095; the public q33 spends 40.0 there.
  conditions  Classical-condition strengthening: for each Toffoli-like / T gate, a classical bit b such that on
              every shot where the gate acts non-trivially b is 1 (or 0). Adding "if b" is then exact. Hits on
              gates that act on only a few shots are chance matches: run with two seeds and keep only hits that
              agree (19ac00a3: none).
  phase-temps Temporaries computed by CCX into a clean qubit and then used only by diagonal gates until an HMR
              erases them. Z-only ones are a free Toffoli (Z s -> CZ a b); one-CZ ones are already one CCZ.
  rare        Delete, one at a time, each gate that acts on <= MAXN inputs, and re-run the exact model
              (restore, clean scratch, phase margin). Lists the deletions that still pass (19ac00a3: none of 21).

Usage:
  python tools/invsqrt_audit.py classes     CIRCUIT [--stride N]
  python tools/invsqrt_audit.py conditions  CIRCUIT [--stride N] [--seed S]
  python tools/invsqrt_audit.py phase-temps CIRCUIT
  python tools/invsqrt_audit.py rare        CIRCUIT [--maxn 64]

Runtime on 10 Mac cores, all x: classes ~5 s, conditions ~10 min and ~1 GB, rare ~3 min for 21 gates.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'openpeach'))
import stage_invsqrt as S  # noqa: E402

DIAG = ('Z', 'CZ', 'CCZ')


def _rand_plane(rng, W):
    return rng.integers(0, 1 << 63, size=W, dtype=np.uint64) ^ (
        rng.integers(0, 2, size=W, dtype=np.uint64) << np.uint64(63))


def simulate(prog, xs, seed=0, before=None):
    """Run prog on xs. Calls before(k, op, q, act, bits) before op k (bits: dict bit -> plane, None if never written).

    Returns (q, valid, n). HMR outcomes come from numpy's generator seeded with `seed`, as in stage_invsqrt.
    """
    n = len(xs)
    pad = (-n) % 64
    xs_p = np.concatenate([xs, np.full(pad, xs[0])]) if pad else xs
    W = len(xs_p) // 64
    valid = np.full(W, S.ONES, dtype=np.uint64)
    if pad:
        last = np.zeros(64, np.uint8)
        last[:64 - pad] = 1
        valid[-1] = np.packbits(last, bitorder='little').view(np.uint64)[0]
    q = np.zeros((prog.num_qubits(), W), np.uint64)
    q[prog.x_qubits()] = S.x_planes(xs_p)
    rng = np.random.default_rng(seed)
    bits, zero, stack = {}, np.zeros(W, np.uint64), []
    for k, o in enumerate(prog.ops):
        nm, qs = o.name, o.qs
        if nm == 'PUSH_CONDITION':
            stack.append(o.cond)
            continue
        if nm == 'POP_CONDITION':
            stack.pop()
            continue
        act = valid.copy()
        for c in stack:
            act &= bits.get(c, zero)
        if o.cond is not None:
            act &= bits.get(o.cond, zero)
        if before is not None:
            before(k, o, q, act, bits)
        if nm == 'CX':
            q[qs[1]] ^= q[qs[0]] & act
        elif nm == 'X':
            q[qs[0]] ^= act
        elif nm == 'CCX':
            q[qs[2]] ^= q[qs[0]] & q[qs[1]] & act
        elif nm == 'SWAP':
            d = (q[qs[0]] ^ q[qs[1]]) & act
            q[qs[0]] ^= d
            q[qs[1]] ^= d
        elif nm == 'CSWAP':
            d = (q[qs[1]] ^ q[qs[2]]) & act & q[qs[0]]
            q[qs[1]] ^= d
            q[qs[2]] ^= d
        elif nm in ('HMR', 'R'):
            q[qs[0]] &= ~act
            if nm == 'HMR':
                b = o.bs[0]
                bits[b] = (bits.get(b, zero) & ~act) | (_rand_plane(rng, len(valid)) & act)
        elif nm == 'BIT_STORE0':
            bits[o.bs[0]] = bits.get(o.bs[0], zero) & ~act
        elif nm == 'BIT_STORE1':
            bits[o.bs[0]] = bits.get(o.bs[0], zero) | act
        elif nm == 'BIT_INVERT':
            bits[o.bs[0]] = bits.get(o.bs[0], zero) ^ act
    return q, valid, n


def acting_plane(o, q, act):
    """Shots on which a Toffoli-like or T-like gate acts non-trivially (None for other gates)."""
    qs = o.qs
    if o.name == 'CCX':
        return q[qs[0]] & q[qs[1]] & act
    if o.name == 'CCZ':
        return q[qs[0]] & q[qs[1]] & q[qs[2]] & act
    if o.name == 'CSWAP':
        return q[qs[0]] & (q[qs[1]] ^ q[qs[2]]) & act
    if o.name == 'Z_POW' and not S.is_rotation(o.num) and S.frac_of(o.num) % S.Fraction(1, 2) != 0:
        return q[qs[0]] & act
    return None


def acting_counts(prog, xs, seed=0):
    """{op: (shots acting non-trivially, shots executed)} for every Toffoli-like gate."""
    out = {}

    def before(k, o, q, act, bits):
        if o.name in S.TOFF:
            out[k] = (S.popcount(acting_plane(o, q, act)), S.popcount(act))

    _, _, n = simulate(prog, xs, seed, before)
    return out, n


def cmd_classes(prog, xs, args):
    cnt, n = acting_counts(prog, xs)
    scale = S.MAX_X / n  # inputs, not samples, when strided
    edges = [('acts on <= 4095 inputs', 4095), ('0.13%-1%', 0.01 * S.MAX_X), ('1%-10%', 0.1 * S.MAX_X),
             ('>10%', float('inf'))]
    cls = {lab: 0.0 for lab, _ in edges}
    for nt, runs in cnt.values():
        for lab, hi in edges:
            if nt * scale <= hi:
                cls[lab] += runs / n
                break
    print(json.dumps({'toffoli_per_shot_by_class': {k: round(v, 3) for k, v in cls.items()},
                      'total': round(sum(cls.values()), 3), 'samples': n}))


def cmd_conditions(prog, xs, args):
    nb = prog.max_bit() + 1
    found = []

    def before(k, o, q, act, bits):
        P = acting_plane(o, q, act)
        if P is None or not act.any():
            return
        keys = [b for b in bits if b < nb]
        if not keys:
            return
        B = np.stack([bits[b] for b in keys])
        best = (0, None)
        for pol, ok in ((1, ~(P & ~B).any(axis=1)), (0, ~(P & B).any(axis=1))):
            for j in np.flatnonzero(ok):
                s = S.popcount(act & (~B[j] if pol else B[j]))
                if s > best[0]:
                    best = (s, (int(keys[j]), pol))
        if best[1] is not None:
            found.append(dict(op=k, gate=o.text(), acting=S.popcount(P), bit=best[1][0], polarity=best[1][1],
                              saving=best[0] / len(xs)))

    simulate(prog, xs, args.seed, before)
    for r in sorted(found, key=lambda r: -r['saving']):
        print(json.dumps(r))
    print(json.dumps(dict(candidates=len(found), seed=args.seed,
                          total_saving=round(sum(r['saving'] for r in found), 4),
                          note='hits acting on few shots are chance matches; keep only those stable across seeds')))


def cmd_phase_temps(prog, xs, args):
    cnt, n = acting_counts(prog, xs)
    ops = prog.ops
    bit_uses = {}
    for k, o in enumerate(ops):
        for b in list(o.bs) + ([o.cond] if o.cond is not None else []):
            bit_uses.setdefault(b, []).append(k)
    res = []
    for k, o in enumerate(ops):
        if o.name != 'CCX' or cnt.get(k, (0, 0))[1] == 0:
            continue
        a, b, s = o.qs
        uses, erase = [], None
        for j in range(k + 1, len(ops)):
            p = ops[j]
            if s not in p.qs:
                tgt = p.qs[-1] if p.name in ('CX', 'CCX') else (p.qs[0] if p.name in ('X', 'HMR', 'R') else None)
                if (a in p.qs or b in p.qs) and (p.name in ('SWAP', 'CSWAP') or tgt in (a, b)):
                    break
                continue
            if p.name in ('Z', 'CZ'):
                uses.append(j)
                continue
            if p.name == 'HMR':
                erase = j
            break
        if erase is None:
            continue
        m = ops[erase].bs[0]
        clean_fix = all(ops[j].name in DIAG or ops[j].name in ('PUSH_CONDITION', 'POP_CONDITION')
                        for j in bit_uses.get(m, []) if j > erase)
        if not clean_fix:
            continue
        n_cz = sum(ops[j].name == 'CZ' for j in uses)
        res.append(dict(ccx=k, gate=o.text(), exe=round(cnt[k][1] / n, 4), uses=[ops[j].text() for j in uses],
                        n_cz=n_cz, toffoli_delta=round(-cnt[k][1] / n if n_cz == 0 else 0.0, 4)))
    for r in res:
        print(json.dumps(r))
    print(json.dumps(dict(candidates=len(res), z_only=sum(r['n_cz'] == 0 for r in res),
                          free_toffoli=round(-sum(r['toffoli_delta'] for r in res), 4))))


def cmd_rare(prog, xs, args):
    cnt, n = acting_counts(prog, xs)
    base, _ = S.evaluate(prog)
    print(json.dumps(dict(baseline_ok=base['ok'], cost=base['cost'], margin=base['margin_units'])))
    rare = sorted((k for k, (nt, runs) in cnt.items() if nt <= args.maxn and runs), key=lambda k: cnt[k][0])
    passed = []
    for k in rare:
        cand = prog.copy()
        cand.ops = cand.ops[:k] + cand.ops[k + 1:]
        r, _ = S.evaluate(cand)
        print(json.dumps(dict(op=k, gate=prog.ops[k].text(), acting=cnt[k][0], ok=r['ok'],
                              cost=r['cost'] if r['ok'] else None)), flush=True)
        if r['ok']:
            passed.append(k)
    print(json.dumps(dict(tested=len(rare), deletable=passed)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=('classes', 'conditions', 'phase-temps', 'rare'))
    ap.add_argument('circuit')
    ap.add_argument('--stride', type=int, default=1)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--maxn', type=int, default=64)
    args = ap.parse_args()
    prog = S.Prog.load(args.circuit)
    xs = np.arange(1, S.MAX_X + 1, args.stride, dtype=np.int64)
    {'classes': cmd_classes, 'conditions': cmd_conditions, 'phase-temps': cmd_phase_temps,
     'rare': cmd_rare}[args.cmd](prog, xs, args)


if __name__ == '__main__':
    main()
