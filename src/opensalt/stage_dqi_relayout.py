# Licensed under the Apache License, Version 2.0.
# Original circuit builder: Syed Asad Ali. Decoder: Atakan Aldemir, "QCC: phase checks and shorter XOR networks" V5.
# Relayout (matrix searches, input placement, streamed KMB rewrite): Mingkang Yan, "Fewer gates, same failed shot"
# (public Kaggle notebook, Dec 26 2026), ported here unchanged in behaviour so the notebook can rebuild his files.
"""Linear relayout of Atakan Aldemir's V5 dqi decoder (f05f4d57), after Mingkang Yan.

V5 conjugates the decoder by the GF(2)-linear map T (positions p -> 64p mod 4095). Each of the 70 syndrome words is
mapped by a 12-bit XOR network on entry and exit, and each of the 4,095 mask words by the transposed map; V5 also
moves whole mask words with 2,016 three-XOR swaps. This rewrite:

* replaces the 2,016 word swaps by an input placement (the header maps each logical mask bit to its destination);
* replaces the 55-XOR mask network by a 26-XOR one found by beam search (width 1,024) plus a free bit placement;
* keeps the 48-op syndrome network ('beam'), or uses 26 XORs + 4 SWAPs ('route').

Only CX/SWAP ops and the classical input placement change: every Toffoli, qubit and the decoder logic are
byte-for-byte V5's, so the cost at a given draw is V5's. The SHA-256 changes, so the board draws again: 'beam'
(316ce3d9) drew 33.95330 on the public board with 0 failed shots; 'route' (963dfdbc) drew 2 failed shots.
Every original 12-bit map is checked on basis vectors before it is replaced.
"""
import hashlib
import struct
from pathlib import Path
from random import Random

import numpy as np

V5_SHA = 'f05f4d5712275940c3d210d0dff3dfe93e18373d0a529f101f973cc1debdf1bd'
EXPECTED = {
    'mapped': '9cb613b3e8588325d96ea94edcb82cc1bf19cd92b796fd5b8159587744954544',
    'free': 'dddc399c9f4fa2058d2434097573999e372b9f710b9ad35517dfc3d1b948c4b7',
    'beam': '316ce3d9772dc7c6c447dbaaf5d1ccc6dd9580fa95885c532c5d8c99008bf1f0',
    'route': '963dfdbce51f81ea2628612692031711bd75b63114281d91e4094f882280a7bd',
}

TCOLS = [1, 198, 267, 686, 1397, 1167, 395, 68, 621, 1952, 774, 3304]
UNIT = [1 << i for i in range(12)]


def transpose(rows):
    return [sum(((row >> j) & 1) << i for i, row in enumerate(rows)) for j in range(12)]


def apply_rows(rows, gates):
    r = list(rows)
    for src, dst in gates:
        r[dst] ^= r[src]
    return r


def eliminate(order):
    r, gates = transpose(TCOLS), []

    def add(i, j):
        gates.append((i, j))
        r[j] ^= r[i]
    for pos, j in enumerate(order):
        if not r[j] & (1 << j):
            choices = [k for k in order[pos + 1:] if r[k] & (1 << j)]
            add(min(choices, key=lambda k: (r[k] ^ r[j]).bit_count()), j)
        for k in range(12):
            if k != j and r[k] & (1 << j):
                add(j, k)
    assert r == UNIT
    return gates[::-1]


def tune(order):
    g = eliminate(order)
    while True:
        best, move = g, None
        for i in range(11):
            for j in range(i + 1, 12):
                trial = order.copy()
                trial[i], trial[j] = trial[j], trial[i]
                h = eliminate(trial)
                if len(h) < len(best):
                    best, move = h, trial
        if move is None:
            return g
        g, order = best, move


def free_pivots(order):
    r, gates, live = TCOLS.copy(), [], set(range(12))
    for j in order:
        p = min((k for k in sorted(live) if r[k] & (1 << j)), key=lambda k: (r[k].bit_count(), k))
        live.remove(p)
        for k in range(12):
            if k != p and r[k] & (1 << j):
                gates.append((p, k))
                r[k] ^= r[p]
    assert sorted(r) == UNIT
    gates.reverse()
    assert apply_rows(r, gates) == TCOLS
    return gates, r


def beam(width, target):
    frontier = [(target.copy(), [])]
    for _ in range(40):
        seen = {}
        for m, path in frontier:
            for i in range(12):
                for j in range(12):
                    if i == j or (m[i] ^ m[j]).bit_count() > m[j].bit_count():
                        continue
                    q = m.copy()
                    q[j] ^= m[i]
                    key = tuple(sorted(q))
                    if key in seen:
                        continue
                    steps = path + [(i, j)]
                    if list(key) == UNIT:
                        return steps[::-1], q
                    seen[key] = q, steps
        frontier = sorted(seen.values(), key=lambda z: sum(x.bit_count() for x in z[0]))[:width]
    raise ValueError('No solution reached')


def networks():
    """The syndrome network (39 XORs), and the mask networks of the 'mapped', 'free' and beam layouts, in the
    exact order of the published notebook (one Random(2612) stream feeds the pivot orders)."""
    rng = Random(2612)
    trials = [tune(rng.sample(range(12), 12)) for _ in range(24)]
    network = min(trials, key=lambda g: (len(g), g))
    shared = [(b, a) for a, b in network[::-1]]
    assert apply_rows(UNIT, network) == transpose(TCOLS) and apply_rows(UNIT, shared) == TCOLS
    mask_trials = [free_pivots(rng.sample(range(12), 12)) for _ in range(2500)]
    independent, bit_order = min(mask_trials, key=lambda t: (len(t[0]), t[0]))
    return network, shared, independent, bit_order


def make_plan(name, network, shared, bit_order, independent):
    if name == 'mapped':
        gates, order = shared, UNIT
    elif name == 'free':
        gates, order = independent, bit_order
    else:
        gates, order = beam(1024, TCOLS)
    ops = [(33, a, b) for a, b in network]   # 33 = CX, 34 = SWAP
    syndrome = list(range(12))
    if name == 'route':
        order_now, swaps = UNIT.copy(), []
        for i, b in enumerate(order):
            if order_now[i] != b:
                j = order_now.index(b)
                swaps.append((34, i, j))
                order_now[i], order_now[j] = order_now[j], order_now[i]
        ops = [(g, b, a) for g, a, b in (swaps + [(33, a, b) for a, b in gates])[::-1]]
    rows = [1 << syndrome.index(i) for i in range(12)]
    for g, a, b in ops:
        if g == 34:
            rows[a], rows[b] = rows[b], rows[a]
        else:
            rows[b] ^= rows[a]
    assert rows == transpose(TCOLS)
    assert apply_rows(order, gates) == TCOLS and sorted(order) == UNIT
    return order, gates, ops, syndrome


def locate(f):
    f.seek(104)
    for _ in range(4165):
        kind, length = struct.unpack('<QQ', f.read(16))
        assert kind == 0
        f.seek(length, 1)
    blocks = {}
    for j in range(1, 12):
        kind, length = struct.unpack('<QQ', f.read(16))
        assert kind == j
        blocks[j] = (f.tell(), length)
        f.seek(length, 1)
    return blocks


def read_header(f):
    offset = locate(f)[1][0] - 16
    f.seek(0)
    return f.read(offset)


def encode(rows):
    return np.asarray(rows, dtype='<u4').tobytes()


def decode(buf):
    return np.frombuffer(buf, dtype='<u4').astype(int).tolist()


def allocate_inputs(f, cols, swaps, placement, syndrome):
    sources = list(range(49140))
    assert swaps % 3 == 0
    for j in range(0, swaps, 3):
        a, b = cols[0][j], cols[1][j]
        assert a != b and cols[0][j:j + 3] == [a, b, a] and cols[1][j:j + 3] == [b, a, b]
        sources[a], sources[b] = sources[b], sources[a]
    assert sorted(sources) == list(range(49140))
    lane = [x.bit_length() - 1 for x in placement]
    assert sorted(lane) == list(range(12))
    sources = [sources[k + lane[j]] for k in range(0, 49140, 12) for j in range(12)]
    destinations = [0] * 49140
    for dest, source in enumerate(sources):
        destinations[source] = dest
    assert all(destinations[12 * i + b] == 12 * ((64 * i) % 4095) + lane.index(b)
               for i in range(4095) for b in range(12))
    header = bytearray(read_header(f))
    cursor, check = 104, [None] * 49140
    for i in range(4165):
        kind, size, n, width = struct.unpack_from('<QQII', header, cursor)
        assert kind == 0 and width == 12 and size == 8 + n + 48
        start = cursor + 24
        name = header[start:start + n].decode()
        ids = struct.unpack_from('<12I', header, start + n)
        if i < 70:
            assert name == f'S{i}' and ids == tuple((1 << 31) + i * 12 + j for j in range(12))
            struct.pack_into('<12I', header, start + n, *(ids[syndrome[j]] for j in range(12)))
            assert len(set(struct.unpack_from('<12I', header, start + n))) == 12
        else:
            row = i - 70
            assert name == f'E{row}' and ids == tuple(range(12 * row, 12 * (row + 1)))
            struct.pack_into('<12I', header, start + n, *(destinations[j] for j in ids))
            for j, dest in zip(ids, struct.unpack_from('<12I', header, start + n)):
                assert check[dest] is None
                check[dest] = j
        cursor += 16 + size
    assert check == sources and cursor == len(header)
    return header


def relayout(source, dest, name, nets=None):
    """Write the `name` layout of the V5 decoder at `source` to `dest`; returns the instructions removed."""
    network, shared, independent, bit_order = nets or networks()
    placement, dual, plan, syndrome = make_plan(name, network, shared, bit_order, independent)
    with open(source, 'rb') as f, open(dest, 'wb') as g:
        layout = locate(f)

        def read(j, start, count):
            off, length = layout[j]
            assert start + count <= length
            f.seek(off + start)
            return f.read(count)
        old_ops = read(1, 0, 301161)
        assert all(x in (33, 34) for x in old_ops[:3360])
        assert old_ops[3360:] == bytes([194]) * 297801
        assert read(1, layout[1][1] - 3360, 3360) == old_ops[:3360][::-1]
        rows, pairs = UNIT * 70, []
        for j in (5, 6):   # the original syndrome map, every block, by basis propagation
            buf = read(j, 0, 4 * 3360)
            pairs.append(decode(buf))
            assert decode(read(j, layout[j][1] - len(buf), len(buf))) == pairs[-1][::-1]
        for op, a, b in zip(old_ops[:3360], *pairs):
            assert a // 12 == b // 12
            if op == 33:
                rows[b] ^= rows[a]
            else:
                rows[a], rows[b] = rows[b], rows[a]
        assert rows == transpose(TCOLS) * 70
        swaps = 36 * sum(i < (64 * i) % 4095 for i in range(4095))
        assert swaps == 72576
        cols = [decode(read(j, 0, 297801 * 4)) for j in (8, 9)]
        masks = UNIT * 4095   # the original mask map, every word
        for a, b in zip(cols[0][swaps:], cols[1][swaps:]):
            assert a // 12 == b // 12
            masks[a] ^= masks[b]
        assert masks == TCOLS * 4095
        q = [(x + a, x + b) for x in range(0, 840, 12) for _, a, b in plan]
        qops = bytes(op for op, _, _ in plan) * 70
        c = [(x + b, x + a) for x in range(0, 49140, 12) for a, b in dual]
        left, right = {1: qops + bytes([194]) * len(c)}, {1: qops[::-1]}
        for j in range(2):
            left[5 + j] = encode([v[j] for v in q])
            right[5 + j] = encode([v[j] for v in q[::-1]])
            left[8 + j] = encode([v[j] for v in c])
        cut = {1: 301161, 5: 4 * 3360, 6: 4 * 3360, 8: 4 * 297801, 9: 4 * 297801}
        tail = {1: 3360, 5: 4 * 3360, 6: 4 * 3360}
        head = allocate_inputs(f, cols, swaps, placement, syndrome)
        for pos, j in enumerate((1, 2, 5, 7, 8, 9)):
            delta = len(left.get(j, b'')) + len(right.get(j, b'')) - cut.get(j, 0) - tail.get(j, 0)
            offset = 32 + 8 * pos
            old = struct.unpack_from('<Q', head, offset)[0]
            struct.pack_into('<Q', head, offset, old + delta // (1 if j == 1 else 4))
        g.write(head)
        for j, (off, length) in layout.items():
            n = length - cut.get(j, 0) - tail.get(j, 0)
            assert n >= 0
            prefix, suffix = left.get(j, b''), right.get(j, b'')
            g.write(struct.pack('<QQ', j, n + len(prefix) + len(suffix)))
            g.write(prefix)
            f.seek(off + cut.get(j, 0))
            while n:
                block = f.read(min(n, 2 ** 20))
                assert block
                g.write(block)
                n -= len(block)
            g.write(suffix)
        assert not f.read(1)
    return swaps + (48 - len(plan)) * 140 + (55 - len(dual)) * 4095


def _sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for block in iter(lambda: f.read(1 << 24), b''):
            h.update(block)
    return h.hexdigest()


def cmd_dqi_relayout(a):
    """{"src": V5 dqi.kmb, "out": path, "layout": "beam"}: rebuild a Mingkang Yan layout of V5's decoder.

    Refuses any source but V5 (f05f4d57). The output's SHA-256 is checked against the published file; a mismatch is
    reported (match False), never silently shipped."""
    name = a.get('layout', 'beam')
    if name not in EXPECTED:
        raise ValueError(f'unknown layout {name!r}')
    src, out = Path(a['src']), Path(a['out'])
    if _sha(src) != V5_SHA:
        raise ValueError(f'{src} is not the V5 decoder f05f4d57')
    out.parent.mkdir(parents=True, exist_ok=True)
    removed = relayout(src, out, name)
    digest = _sha(out)
    return dict(out=str(out), layout=name, sha256=digest, expected=EXPECTED[name], match=digest == EXPECTED[name],
                instructions_removed=removed, bytes=out.stat().st_size)
