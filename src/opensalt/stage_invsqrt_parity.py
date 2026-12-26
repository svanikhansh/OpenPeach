# Licensed under the Apache License, Version 2.0.
# Original circuit builder: Syed Asad Ali. Inverse: lijiancheng123 V30 (064a11bf).
# Parity carry reuse: Kydyrbek Kozykorpesh (kozykappa) V36. Early carry window: Atakan Aldemir V6.
# KMB form of both rewrites: Kaliden Aiarys, "VQCC | Phase Blocks, 5-Word QROM and Carry Reuse" (public Kaggle
# notebook, Dec 26 2026), ported here unchanged in behaviour so the notebook can rebuild the file.
"""Carry reuse on lijiancheng123's V30 inverse square root (064a11bf -> 4638f8b9 -> 6e067667).

Two late carry windows (records b680/b681) and one early window (b86/b681): when two measurement records agree,
their sign corrections cancel, so a carry saved on a spare wire need not be recomputed. Each window is wrapped in a
parity test of the two records, kept in an unused, zero-initialised classical record (b1033, then b1035) that is
toggled back afterwards, so both branches leave every wire and record as the original does. Expected cost per shot:

    V30 1,388.65625 Toffolis -> parity rewrite 1,388.40625 (-0.25) -> early window 1,388.28125 (-0.125)

T gates (5.5) and rotations (33) are unchanged. At 36 qubits that is 13.5 cost units (58,597.44 -> 58,583.94).
The rewrite branches on measured ancilla records only (measurement-based uncompute); it resets no garbage and reads
no data register. ``cmd_invsqrt_parity`` refuses any source but V30 and reports whether both SHA-256 values match.
"""
import hashlib
import struct
from functools import reduce
from pathlib import Path

V30_SHA = '064a11bfb481ac0cfb3edc58b718b83d3b5194c1b5b1aaff5d2207570f2d6beb'
PARITY_SHA = '4638f8b9661546ed1e7a341ab3c6f8ff69fc6e0873727af4f75a7698503a6f2a'
WINDOW_SHA = '6e0676676da03e4dd5aa00085e496712939177bc9697b1f2d52e1d374e8bb47b'
HEADER = struct.Struct('<16s4I9Q')


# ------------------------------------------------------------------------------------------------ KMB reader/writer

def rawparse(path):
    raw = Path(path).read_bytes()
    header = HEADER.unpack_from(raw)
    off = HEADER.size
    packets = []
    while off < len(raw):
        j, n = struct.unpack_from('<2Q', raw, off)
        assert j == len(packets)
        off += 16
        packets.append(raw[off:off + n])
        off += n
    assert off == len(raw) and len(packets) == 12
    args = {j: iter(a[0] for a in struct.iter_unpack('<I' if j != 10 else '<16s', p))
            for j, p in enumerate(packets) if 2 <= j <= 10}
    items = []
    for op in packets[1]:
        nq = (op >> 4) & 3
        operands = tuple(next(args[8 - nq * (nq + 1) // 2 + k]) for k in range(nq))
        b = next(args[8]) if op & 64 else None
        ctrl = next(args[9]) if op & 128 else None
        ang = next(args[10]) if op & 63 == 19 else None
        items.append((op & 63, operands, b, ctrl, ang))
    assert all(next(x, None) is None for x in args.values())
    assert len(items) == header[5] and sum(g[0] in (48, 49, 50) for g in items) == header[6]
    return header, packets, items


def write(file, hdr, packets, gates, width=None):
    p = [bytearray() for _ in range(12)]
    p[0] = packets[0]
    p[11] = packets[11]
    for op, w, r, c, ang in gates:
        n = len(w)
        p[1].append(op + 64 * (r is not None) + 128 * (c is not None))
        for j, x in enumerate(w):
            assert 0 <= x < (width or hdr[2])
            p[8 - n * (n + 1) // 2 + j] += struct.pack('<I', x)
        if r is not None:
            p[8] += struct.pack('<I', r)
        if c is not None:
            p[9] += struct.pack('<I', c)
        if ang is not None:
            p[10] += ang
    sizes = [len(p[1])] + [len(p[i]) // 4 for i in (2, 5, 7, 8, 9)] + [len(p[10]) // 16, 0, 0]
    raw = HEADER.pack(*hdr[:2], width or hdr[2], *hdr[3:5], *sizes)
    raw += b''.join(struct.pack('<QQ', i, len(x)) + bytes(x) for i, x in enumerate(p))
    Path(file).write_bytes(raw)
    assert rawparse(file)[2] == gates
    return hashlib.sha256(raw).hexdigest()


def _gate(op, *qs, bit=None, guard=None):
    return (op, qs, bit, guard, None)


def _cond(b, body):
    return [_gate(1, guard=b)] + body + [_gate(1)]


# --------------------------------------------------------------------------------------- the two rewrites (KMB ops)
# Offsets refer to the pinned circuit's KMX listing, which has 23 register declarations before the first op.

def carry(ops):
    """Parity carry reuse in the two late windows (kozykappa V36): 064a11bf -> 4638f8b9."""
    def part(i, j):
        return ops[i - 24:j - 23]
    swap = [_gate(34, 33, 27)]
    # The top carry is written directly to q4. Charge the sign of the product and the incoming carry separately
    # when b77 is set.
    direct = part(22170, 22171) + _cond(77, [_gate(32, 12, 3), _gate(16, 35)])
    direct += [_gate(49, 12, 3, 4), _gate(33, 35, 4)] + part(22174, 22177)
    direct += part(22181, 22185) + part(22203, 22203) + part(22205, 22208)
    tail = part(22126, 22134) + swap + part(22136, 22169) + direct
    tail += part(22212, 22212) + part(22218, 22235) + part(22240, 22255)
    # Restore the saved first carry, then erase the second only if needed.
    tail += swap + part(22256, 22256) + part(22265, 22280) + part(22282, 22286) + part(22289, 22292)
    tail += part(22300, 22300) + part(22135, 22135) + part(22186, 22192)

    def choose(bit, original, fast):
        # b1033 is an unused zero-initialised record. Leave it clean.
        parity = _cond(78, [_gate(2, bit=1033)]) + _cond(bit, [_gate(2, bit=1033)])
        flip = [_gate(2, bit=1033)]
        return parity + _cond(1033, original) + flip + _cond(1033, fast) + flip + parity
    branches = choose(681, part(22126, 22300), tail)
    # The complementary branch uses a different carry layout.
    fast = swap + part(21955, 22001) + _cond(77, [_gate(32, 12, 3), _gate(16, 34)])
    fast += [_gate(49, 12, 3, 4)] + part(22003, 22004) + [_gate(33, 34, 4)]
    fast += part(22017, 22018) + part(22027, 22062) + swap
    fast += part(22063, 22064) + [(o, tuple(27 if j == 35 else j for j in w), b, c, a)
                                  for o, w, b, c, a in part(22071, 22076)]
    fast += part(22084, 22084) + part(21948, 21954)
    earlier = choose(680, part(21948, 22084), fast)
    return ops[:21948 - 24] + earlier + part(22085, 22125) + branches + ops[22300 - 23:]


def add_window(gates):
    """Atakan Aldemir's early carry window (V6) on the parity-rewritten circuit: 4638f8b9 -> 6e067667."""
    def section(a, b):
        return gates[a - 23:b - 23]

    def remap(seq):
        return [(o, tuple(25 if x == 27 else x for x in w), b, g, a) for o, w, b, g, a in seq]
    toggle = _gate(2, bit=1035)
    parity = _cond(86, [toggle]) + _cond(681, [toggle])
    lower = remap(section(21671, 21707))
    upper = section(21707, 21711) + [_gate(32, 11, 3, guard=85), _gate(16, 32, guard=85), _gate(49, 11, 3, 4)]
    upper += section(21712, 21714) + [_gate(33, 32, 4), _gate(33, 12, 4)]
    cleanup = remap(section(21733, 21761))
    cleanup += [_gate(33, 27, 35), _gate(16, 35, bit=660), _gate(33, 6, 30), _gate(33, 27, 6),
                _gate(32, 6, 30, guard=660), _gate(33, 27, 6), _gate(33, 6, 30)]
    cleanup += [(o, w, 661 if b == 654 else b, 661 if g == 654 else g, a) for o, w, b, g, a in section(21664, 21671)]
    block = parity + _cond(1035, section(21664, 21783)) + [toggle] + _cond(1035, lower + upper + cleanup)
    return gates[:21664 - 23] + block + gates[21783 - 23:]


# ------------------------------------------------------------------------ expected charge (exact, per kozykappa V36)

def _plus(a, b):
    if not a or not b:
        return a or b
    result = a.copy()
    for monomial, coefficient in b.items():
        t = result.get(monomial, 0) ^ coefficient
        if t:
            result[monomial] = t
        else:
            result.pop(monomial, None)
    return result


def _times(a, b):
    if not a or not b:
        return {}
    if a == b:
        return a
    result = {}
    for i, x in a.items():
        for j, y in b.items():
            t = result.get(i | j, 0) ^ (x & y)
            if t:
                result[i | j] = t
            else:
                result.pop(i | j, None)
    return result


def _bits(x):
    while x:
        yield (x & -x).bit_length() - 1
        x &= x - 1


def _expected(predicate):
    """Probability that a guard polynomial over uniform measurement bits is 1."""
    if not predicate:
        return 0.0
    assert all(v == 1 for v in predicate.values())
    support = reduce(int.__or__, predicate, 0)
    active = list(_bits(support))
    assert len(active) <= 10
    hits = 0
    for x in range(1 << len(active)):
        a = sum(1 << v for i, v in enumerate(active) if x >> i & 1)
        hits += sum((a & m) == m for m in predicate) % 2
    return hits / (1 << len(active))


def charge(path):
    """Expected (Toffoli-like, T, rotation) gates per shot, exact over the measurement records."""
    _, _, ops = rawparse(path)
    b = {}
    stack = [{0: 1}]
    unit = {0: 1}
    n = 0
    ts = cc = rot = 0.0
    for op, w, key, g, a in ops:
        f = _times(stack[-1], b.get(g, {})) if g is not None else stack[-1]
        if op == 1:
            if g is None:
                stack.pop()
            else:
                stack.append(f)
        elif op == 2:
            b[key] = _plus(b.get(key, {}), f)
        elif op == 16 and key is not None:
            b[key] = _plus(_times(_plus(unit, f), b.get(key, {})), _times(f, {1 << n: 1}))
            n += 1
        elif op >= 48:
            cc += _expected(f)
        elif op == 19:
            x = int.from_bytes(a, 'little')
            if x % (1 << 125):
                rot += _expected(f)
            elif x % (1 << 126):
                ts += _expected(f)
    assert len(stack) == 1
    return cc, ts, rot


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def build(src, out, window=True):
    """Write the rewritten inverse to ``out``; return (sha of parity step, sha of output)."""
    h, p, ops = rawparse(src)
    assert h[2] == 36 and h[3] > 1033 and not any(r in (g[2], g[3]) for g in ops for r in (1033, 1035))
    new = carry(ops)
    out = Path(out)
    s1 = write(out, h, p, new)
    if not window:
        return s1, s1
    revised = add_window(new)
    s2 = write(out, (*h[:3], 1036, *h[4:]), p, revised)
    return s1, s2


def cmd_invsqrt_parity(a):
    src, out = Path(a['src']), Path(a['out'])
    window = bool(a.get('window', True))
    sha_in = _sha(src)
    if sha_in != V30_SHA:
        raise ValueError(f'invsqrt_parity needs the V30 inverse {V30_SHA[:8]}, got {sha_in[:8]}')
    s1, s2 = build(src, out, window)
    want = WINDOW_SHA if window else PARITY_SHA
    res = dict(out=str(out), sha256=s2, expected=want, match=(s2 == want), parity_sha=s1,
               parity_match=(s1 == PARITY_SHA), bytes=out.stat().st_size)
    if a.get('charge', True):
        before, after = charge(src), charge(out)
        res.update(charge_before=before, charge_after=after, toffoli_saved=before[0] - after[0])
    return res
