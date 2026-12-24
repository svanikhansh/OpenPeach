# Copyright 2026 OpenSalt contributors. Licensed under the Apache License, Version 2.0.
# Syed Asad Ali is the original builder of the chemistry loader compiler lineage; this is an
# independent implementation benchmarked against the public loaders.
"""Exact symbolic checker for one dfthcsos ANGLE_k loader.

Every qubit value is a 2*NV-bit Python int: bit s < NV is the forward shot of address s (words start at
batch k-1, must end at batch k), bit NV + s the reverse shot (words start at batch k, must end at k-1).
The circuit is classical-reversible plus HMR / R and phase gates, so this covers every shot the verifier
runs *and every measurement outcome*: for each HMR record we keep its residual phase function
``value_at_measurement XOR (XOR of the values of every phase gate conditioned on that record)``, which must
be identically 0 (otherwise the outcome m = 1 leaves a phase, which the verifier sees with probability 1/2 per
shot). Unconditioned phase gates (Z, CZ, CCZ, NEG) must cancel on every shot. A value-changing gate under a
condition, or an R of a nonzero qubit, makes the result random and is an error.

``check_loader_kickmix`` runs the same per-loader check with kickmix's own simulator (as
``recover_words_from_circuits`` does), for cross-checks.
"""
from __future__ import annotations

import numpy as np

QUBIT_CAP = 128
VALUE_OPS = {'X', 'CX', 'CCX', 'SWAP', 'CSWAP'}
PHASE_OPS = {'Z', 'CZ', 'CCZ'}
IGNORED_OPS = {'INFO_TAG', 'DEBUG_PRINT', 'MARK'}


def bit_masks(values, nbits):
    """For each bit b < nbits an int whose bit s is bit b of values[s]."""
    values = np.asarray(values, dtype=np.int64)
    out = []
    for b in range(nbits):
        bits = ((values >> b) & 1).astype(np.uint8)
        out.append(int.from_bytes(np.packbits(bits, bitorder='little').tobytes(), 'little'))
    return out


def parse_registers(lines):
    regs, pend = {}, []
    for line in lines:
        t = line.split()
        if not t:
            continue
        if t[0] == 'APPEND_TO_REGISTER':
            pend.append(int(t[1][1:]))
        elif t[0] == 'REGISTER':
            regs[line.split('"')[1]] = pend
            pend = []
    return regs


def check_loader(text, prev, cur, max_errors=20) -> dict:
    """Exact check of one loader on all 2*NV verifier shots and every measurement outcome.

    Returns dict(ok, toffoli_static, toffoli_mean, qubits, errors, words_ok, clean, phase_ok, selection_ok).
    ``toffoli_static`` counts Toffoli-like instructions (``max_magic``); ``toffoli_mean`` is the expected
    executed count per pass (a conditioned one counts 1/2), so the verifier's ANGLES Toffolis for this
    loader are ``2 * toffoli_mean``.
    """
    prev = np.asarray(prev, dtype=np.int64)
    cur = np.asarray(cur, dtype=np.int64)
    nv, J = prev.shape
    ns = 2 * nv
    ALL = (1 << ns) - 1
    lines = text.splitlines()
    regs = parse_registers(lines)
    errors = []

    def err(msg):
        if len(errors) < max_errors:
            errors.append(msg)

    sel = regs.get('selection')
    wnames = sorted((n for n in regs if n.startswith('word_') and n[5:].isdigit()), key=lambda n: int(n[5:]))
    if sel is None or not wnames:
        return dict(ok=False, toffoli_static=0, toffoli_mean=0.0, qubits=0,
                    errors=['missing selection / word registers'])
    if [int(n[5:]) for n in wnames] != list(range(len(wnames))):
        err('word registers not numbered 0..J-1')
    words = [regs[n] for n in wnames]
    brot = len(words[0])
    if any(len(w) != brot for w in words):
        err('word registers differ in width')
    if len(words) != J:
        err(f'{len(words)} word registers, targets have J={J}')
    if len(sel) != (nv - 1).bit_length():
        err(f'selection has {len(sel)} qubits, need {(nv - 1).bit_length()}')
    public_list = list(sel) + [q for w in words for q in w]
    if len(public_list) != len(set(public_list)):
        err('public registers overlap')
    public = set(public_list)

    v = {}
    addr = np.concatenate([np.arange(nv), np.arange(nv)])
    sel_masks = bit_masks(addr, len(sel))
    for i, q in enumerate(sel):
        v[q] = sel_masks[i]
    expect = {}
    for j, reg in enumerate(words[:J]):
        start = bit_masks(np.concatenate([prev[:, j], cur[:, j]]), brot)
        end = bit_masks(np.concatenate([cur[:, j], prev[:, j]]), brot)
        for b in range(brot):
            v[reg[b]] = start[b]
            expect[reg[b]] = end[b]

    bit_rec = {}        # classical bit name -> record index
    residual = []       # per HMR record: phase function that must vanish
    phase = 0
    t_static = 0
    t_cond = 0
    max_q = max(public_list) if public_list else -1

    block = []          # PUSH_CONDITION stack (one level is checked exactly; deeper nesting is rejected)
    for ln, line in enumerate(lines):
        t = line.split()
        if not t:
            continue
        op = t[0]
        if op in ('APPEND_TO_REGISTER', 'REGISTER') or op in IGNORED_OPS:
            continue
        if op == 'PUSH_CONDITION':
            if len(t) != 3 or t[1] != 'if' or not t[2].startswith('b'):
                err(f'line {ln}: unsupported condition {line!r}')
            block.append(t[2] if len(t) == 3 else None)
            continue
        if op == 'POP_CONDITION':
            if not block:
                err(f'line {ln}: POP_CONDITION without PUSH_CONDITION')
            else:
                block.pop()
            continue
        cond = None
        if 'if' in t:
            i = t.index('if')
            cbits = t[i + 1:]
            args = t[1:i]
            if len(cbits) != 1 or not cbits[0].startswith('b'):
                err(f'line {ln}: unsupported condition {line!r}')
                continue
            cond = cbits[0]
        else:
            args = t[1:]
        if block:
            if cond is not None or len(block) > 1 or block[-1] is None:
                err(f'line {ln}: nested measurement conditions are not checked exactly ({line!r})')
                continue
            cond = block[-1]
        qs = [int(x[1:]) for x in args if x.startswith('q')]
        if qs:
            max_q = max(max_q, max(qs))
        if op in ('CCX', 'CCZ', 'CSWAP'):
            if cond is None:
                t_static += 1
            else:
                t_cond += 1
        g = v.get
        if op in PHASE_OPS or op == 'NEG':
            val = ALL
            if op != 'NEG':
                for q in qs:
                    val &= g(q, 0)
            if cond is None:
                phase ^= val
            else:
                r = bit_rec.get(cond)
                if r is not None:
                    residual[r] ^= val
            continue
        if op == 'HMR':
            cb = [x for x in args if x.startswith('b')]
            if cond is not None or len(cb) != 1 or len(qs) != 1:
                err(f'line {ln}: unsupported HMR form {line!r}')
                continue
            q = qs[0]
            bit_rec[cb[0]] = len(residual)
            residual.append(g(q, 0))
            v[q] = 0
            continue
        if op == 'R':
            q = qs[0]
            if g(q, 0):
                err(f'line {ln}: R of a qubit that is not |0> on some shot (q{q})')
            v[q] = 0
            continue
        if op not in VALUE_OPS:
            err(f'line {ln}: unsupported operation {op!r}')
            continue
        if op == 'X':
            new = {qs[0]: g(qs[0], 0) ^ ALL}
        elif op == 'CX':
            new = {qs[1]: g(qs[1], 0) ^ g(qs[0], 0)}
        elif op == 'CCX':
            new = {qs[2]: g(qs[2], 0) ^ (g(qs[0], 0) & g(qs[1], 0))}
        elif op == 'SWAP':
            new = {qs[0]: g(qs[1], 0), qs[1]: g(qs[0], 0)}
        else:  # CSWAP
            c, a, b = g(qs[0], 0), g(qs[1], 0), g(qs[2], 0)
            d = c & (a ^ b)
            new = {qs[1]: a ^ d, qs[2]: b ^ d}
        if cond is not None:
            if bit_rec.get(cond) is None:
                continue  # bit never written: always 0, the gate never runs
            if any(new[q] != g(q, 0) for q in new):
                err(f'line {ln}: value-changing gate conditioned on a measurement ({line!r})')
            continue
        v.update(new)

    qubits = max_q + 1
    if qubits > QUBIT_CAP:
        err(f'{qubits} qubits > {QUBIT_CAP}')
    sel_ok = all(v.get(q, 0) == sel_masks[i] for i, q in enumerate(sel))
    if not sel_ok:
        err('selection register changed')
    bad_words = [q for q, m in expect.items() if v.get(q, 0) != m]
    if bad_words:
        low = (1 << nv) - 1
        fw = sum(((v.get(q, 0) ^ expect[q]) & low).bit_count() for q in bad_words)
        rv = sum(((v.get(q, 0) ^ expect[q]) >> nv).bit_count() for q in bad_words)
        err(f'{len(bad_words)} word bits wrong (forward bit-errors {fw}, reverse {rv}), first q{bad_words[0]}')
    dirty = sorted(q for q, m in v.items() if q not in public and m)
    if dirty:
        err(f'{len(dirty)} workspace qubits not returned to |0>, first q{dirty[0]}')
    bad_res = [i for i, r in enumerate(residual) if r]
    if bad_res:
        err(f'{len(bad_res)} measurement records with uncorrected phase kickback, first record {bad_res[0]}')
    if phase:
        err(f'unconditioned phase flipped on {phase.bit_count()} shots')
    return dict(ok=not errors, toffoli_static=t_static + t_cond, toffoli_mean=t_static + 0.5 * t_cond,
                qubits=qubits, errors=errors, words_ok=not bad_words, clean=not dirty,
                phase_ok=not bad_res and not phase, selection_ok=sel_ok)


def check_loader_kickmix(text, prev, cur, shots=64, seed=0) -> dict:
    """The verifier's per-circuit check with kickmix's simulator (sampled outcomes): forward from ``prev``
    must give ``cur`` and reverse from ``cur`` must give ``prev``; selection kept, workspace clean, no phase."""
    import kickmix as km
    prev = np.asarray(prev, dtype=np.int64)
    cur = np.asarray(cur, dtype=np.int64)
    nv, J = prev.shape
    circuit = km.Circuit(text)
    regs = circuit.register_data
    sel = regs['selection']
    words = [regs[f'word_{j}'] for j in range(J)]
    brot = len(words[0])
    public = {q.id for r in (sel, *words) for q in r}
    work = [km.q(i) for i in range(circuit.num_qubits) if i not in public]
    sim = km.Simulator(batch_size=nv * shots, debug_print=False, seed=seed, counting_operations=True)
    sim.use_same_registers_as(circuit)
    addresses = np.tile(np.arange(nv, dtype=np.int64), shots)
    abits = ((addresses[None, :] >> np.arange(len(sel))[:, None]) & 1).astype(bool)
    place = np.int64(1) << np.arange(brot, dtype=np.int64)
    errors = []
    for label, start, end in (('forward', prev, cur), ('reverse', cur, prev)):
        sim.clear_for_shot()
        sim.write_across_shots(sel, abits)
        tiled = np.tile(start, (shots, 1))
        for j, w in enumerate(words):
            sim.write_across_shots(w, ((tiled[:, j][None, :] >> np.arange(brot)[:, None]) & 1).astype(bool))
        sim.do(circuit)
        if np.any(sim.read_phase_flipped_across_shots()):
            errors.append(f'{label}: uncorrected phase (measurement kickback)')
        if not np.array_equal(sim.read_across_shots(sel), abits):
            errors.append(f'{label}: the selection register changed')
        if work and np.any(sim.read_across_shots(km.array(work))):
            errors.append(f'{label}: workspace qubits are not returned to |0>')
        table = np.stack([place @ sim.read_across_shots(w).astype(np.int64) for w in words], axis=1)
        if not np.array_equal(table, np.tile(end, (shots, 1))):
            errors.append(f'{label}: wrong words')
    toff = sim.operation_statistics().num_toffoli_like / (2 * nv * shots)
    return dict(ok=not errors, errors=errors, toffoli_mean=float(toff), qubits=int(circuit.num_qubits))
