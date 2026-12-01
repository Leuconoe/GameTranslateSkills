"""STCM2L (Otomate/Idea Factory) UTF-8 script codec: parse string records, repack with relocation.

Layout: header (0x20 'STCM2L <date>', u32@0x20 exports_pos, u32@0x2C collection_pos), GLOBAL_DATA,
CODE_START_ actions [u32 is_call, u32 opcode|target, u32 nparam, u32 length, nparam*(u32 v1,v2,v3), extra],
EXPORT_DATA (0x28 records, address @+36), COLLECTION_LINK (+0x40 tail, u32@+4 = file end).
Param v1: 0xFFFFFF41 -> global ref (v2 = action address); v1 inside the action -> local data pointer.
String record in extra: u32 0, u32 words, u32 1, u32 bytes, utf-8 bytes NUL-padded to `bytes`.
usage: python -I stcm2.py roundtrip <dir-with-DAT...>
"""
import os, struct, sys

GLOBAL = 0xFFFFFF41
ENC = 'utf-8'  # string record encoding; Compile Heart Neptunia scripts are cp932 (set stcm2.ENC = 'cp932')
EXP_M, COL_M = b'EXPORT_DATA\0', b'COLLECTION_LINK\0'


def u32(b, o):
    return struct.unpack_from('<I', b, o)[0]


class Act:
    __slots__ = ('addr', 'call', 'op', 'params', 'extra')


def parse(data):
    cs = data.find(b'CODE_START_', 0x20, u32(data, 0x20))  # GLOBAL_DATA size varies per title (VB: 5168)
    assert cs > 0, 'CODE_START_ missing'
    start, expo, col = cs + 12, u32(data, 0x20), u32(data, 0x2C)
    assert data[expo - 12:expo] == EXP_M and data[col - 16:col] == COL_M
    nexp, rem = divmod(col - 16 - expo, 0x28)
    assert not rem
    exports = [data[expo + i * 0x28:expo + (i + 1) * 0x28] for i in range(nexp)]
    acts, a, end = [], start, expo - 12
    while a < end:
        x = Act()
        x.addr, x.call, x.op, n, ln = a, u32(data, a), u32(data, a + 4), u32(data, a + 8), u32(data, a + 12)
        base = 16 + 12 * n
        assert base <= ln and a + ln <= end, hex(a)
        x.params = [list(struct.unpack_from('<III', data, a + 16 + 12 * i)) for i in range(n)]
        x.extra = data[a + base:a + ln]
        acts.append(x)
        a += ln
    assert a == end
    addrs = {x.addr for x in acts}
    for x in acts:
        if x.call:
            assert x.op in addrs, f'call target 0x{x.op:X}'
        for p in x.params:
            if p[0] == GLOBAL:
                assert p[1] in addrs, f'global 0x{p[1]:X}'
    for e in exports:
        assert u32(e, 36) in addrs
    return dict(data=data, start=start, expo=expo, col=col, acts=acts, exports=exports)


def local_off(x, p):
    """extra-relative offset of a local pointer param, else None."""
    v = p[0]
    base = 16 + 12 * len(x.params)
    if v >> 24 != 0xFF and x.addr + base <= v < x.addr + base + len(x.extra):
        return v - x.addr - base
    return None


def strings(x):
    """{extra_offset: (text, param_indices)} for valid ENC string records referenced by params."""
    out = {}
    for i, p in enumerate(x.params):
        o = local_off(x, p)
        if o is None or o + 16 > len(x.extra):
            continue
        z, w, one, sz = struct.unpack_from('<IIII', x.extra, o)
        if z or one != 1 or not sz or sz % 4 or w * 4 != sz or o + 16 + sz > len(x.extra):
            continue
        raw = x.extra[o + 16:o + 16 + sz]
        t = raw.find(b'\0')
        if t <= 0 or raw[t:] != b'\0' * (sz - t):
            continue
        try:
            s = raw[:t].decode(ENC)
        except UnicodeDecodeError:
            continue
        if any(ord(c) < 0x20 for c in s):
            continue
        out.setdefault(o, [s, []])[1].append(i)
    return out


def record(s):
    b = s.encode(ENC)
    assert b and b'\0' not in b
    sz = len(b) + 4 - len(b) % 4
    return struct.pack('<IIII', 0, sz // 4, 1, sz) + b + b'\0' * (sz - len(b))


def build(pf, repl=None):
    """repl: {(action_addr, extra_off): new_text}. Returns new file bytes."""
    repl = repl or {}
    data, acts = pf['data'], pf['acts']
    new_extra, lmap = [], []
    for x in acts:
        mine = sorted((o, t) for (a, o), t in repl.items() if a == x.addr)
        if not mine:
            new_extra.append(x.extra); lmap.append(None); continue
        st = strings(x)
        segs, buf, cur = [], bytearray(), 0
        for o, t in mine:
            assert o in st, f'no string record at 0x{x.addr:X}+{o}'
            old_end = o + 16 + u32(x.extra, o + 12)
            buf += x.extra[cur:o]; ns = len(buf); buf += record(t)
            segs.append((o, old_end, ns, len(buf))); cur = old_end
        buf += x.extra[cur:]
        new_extra.append(bytes(buf)); lmap.append(segs)
    newaddr, a = {}, pf['start']
    for x, e in zip(acts, new_extra):
        newaddr[x.addr] = a
        a += 16 + 12 * len(x.params) + len(e)
    out = bytearray(data[:pf['start']])
    expo = a + 12
    col = expo + 0x28 * len(pf['exports']) + 16
    struct.pack_into('<I', out, 0x20, expo)
    struct.pack_into('<I', out, 0x2C, col)
    for x, e, segs in zip(acts, new_extra, lmap):
        na, base = newaddr[x.addr], 16 + 12 * len(x.params)
        op = newaddr[x.op] if x.call else x.op
        out += struct.pack('<IIII', x.call, op, len(x.params), base + len(e))
        for p in x.params:
            v1, v2, v3 = p
            o = local_off(x, p)
            if o is not None:
                d = 0
                for so, se, ns, ne in segs or ():
                    if o >= se:
                        d = ne - se
                    elif o >= so:
                        assert o == so, 'pointer into string payload'
                        d = ns - so
                v1 = na + base + o + d
            if v1 == GLOBAL:
                v2 = newaddr[v2]
            out += struct.pack('<III', v1, v2, v3)
        out += e
    assert len(out) == expo - 12
    out += EXP_M
    for r in pf['exports']:
        r = bytearray(r); struct.pack_into('<I', r, 36, newaddr[u32(r, 36)]); out += r
    out += COL_M
    oc = pf['col']
    tail = bytearray(data[oc:])
    assert u32(tail, 4) == oc + 0x40, 'unexpected collection tail'
    struct.pack_into('<I', tail, 4, col + 0x40)
    if u32(tail, 8) and u32(data, 0x3C) == 0:
        # COLLECTION_LINK entries (Neptunia, neptools collection_link.hpp): u32@8 count, 0x20-byte entries at +0x40
        # (u32 name_0, u32 name_1 absolute offsets into the name strings that follow, u32 engine ptr, pad)
        n, d = u32(tail, 8), col - oc
        for i in range(n):
            for o in (0x40 + 0x20 * i, 0x44 + 0x20 * i):
                v = u32(tail, o)
                if v:
                    assert oc + 0x40 + 0x20 * n <= v < len(data), 'collection link name out of range'
                    struct.pack_into('<I', tail, o, v + d)
    elif len(data) != oc + 0x40:
        # ID_TEXT label block after the collection (VB): 'ID_TEXT\0', u32 count, pad to +0x88, count x u32 absolute
        # offsets into a NUL-string pool that runs to EOF; header u32@0x3C points at the offset table.
        assert tail[0x40:0x48] == b'ID_TEXT\0' and u32(data, 0x3C) == oc + 0xC8, 'unknown block after COLLECTION_LINK'
        n, d = u32(tail, 0x48), col - oc
        struct.pack_into('<I', out, 0x3C, oc + 0xC8 + d)
        for i in range(n):
            p = 0xC8 + 4 * i
            v = u32(tail, p)
            assert oc + 0xC8 + 4 * n <= v < len(data), 'ID_TEXT offset out of pool'
            struct.pack_into('<I', tail, p, v + d)
    else:
        assert u32(data, 0x3C) == 0, 'header 0x3C set without ID_TEXT block'
    out += tail
    return bytes(out)


def _selftest(path):
    data = open(path, 'rb').read()
    pf = parse(data)
    assert build(pf) == data, 'no-op rebuild differs'
    # length-changing edit: every string doubled, then parse back and compare all strings
    repl = {}
    for x in pf['acts']:
        for o, (s, _) in strings(x).items():
            repl[(x.addr, o)] = s + 'あ' * (len(s) % 3 + 1)
    nd = build(pf, repl)
    p2 = parse(nd)
    got = [s for x in p2['acts'] for o, (s, _) in sorted(strings(x).items())]
    want = [repl[(x.addr, o)] for x in pf['acts'] for o in sorted(strings(x))]
    assert got == want, 'edited strings do not read back'
    assert id_text(nd) == id_text(data), 'ID_TEXT labels moved wrong'
    return len(want)


def id_text(data):
    """labels of the optional ID_TEXT block (empty list when absent)."""
    if not u32(data, 0x3C):
        return []
    t = u32(data, 0x3C)
    n = u32(data, t - 0x80)
    return [data[o:data.index(b'\0', o)] for o in struct.unpack_from(f'<{n}I', data, t)]


if __name__ == '__main__':
    if sys.argv[1] == 'roundtrip':
        n = f = 0
        for root, _, files in os.walk(sys.argv[2]):
            for fn in sorted(files):
                if fn.upper().endswith('.DAT'):
                    n += _selftest(os.path.join(root, fn)); f += 1
        print(f'roundtrip OK files={f} strings={n} (no-op byte-identical + grow-edit read-back)')
