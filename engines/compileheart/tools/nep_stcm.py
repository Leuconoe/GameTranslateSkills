#!/usr/bin/env python3
"""nep_stcm.py - GBNL message tables embedded in Neptunia STCM2L scripts (shared tool).

Neptunia Re;Birth event scripts (event/script/<id>/main.cl3 -> main.DAT, STCM2L) keep their dialogue in one GBNL
table stored as a GLOBAL_DATA item (16-byte item header: u32 type, u32 offset_unit, u32 field_8, u32 length;
the table = the item payload, GBNL footer last). Resizing that table moves every byte after it, so replace()
relocates, following the neptools STCM parameter tags (value >> 30 == 0 -> file offset):
  header u32@0x20 (EXPORT_DATA) and @0x2C (COLLECTION_LINK); the item length; every action's call target;
  every parameter word whose tag is 0 (memory offset) or whose param_0 is 0xFFFFFF41 (code ref in param_4);
  export addresses (+36); the COLLECTION_LINK tail u32@+4 (file end).
Fail closed: the result must re-parse with otomate stcm2.parse (call/global/export targets land on actions),
keep the action count, and every relocated word must land on the relocated image of its original target.

  python -I nep_stcm.py roundtrip <dir with *.cl3 | main.DAT ...>   identity + grow/shrink mutation per script
  python -I nep_stcm.py selftest
"""
import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'otomate' / 'tools'))
import gbnl  # noqa: E402
import stcm2  # noqa: E402

GLOBAL = 0xFFFFFF41


def u32(b, o):
    return struct.unpack_from('<I', b, o)[0]


def _consistent(g):
    """GBNL layout written by the engine tools: rows from 0, types right after (16-aligned), pool right after the
    types (16-aligned) up to the footer, every string offset inside the pool and at a string start."""
    b = g['b']
    ot = u32(b, g['ho'] + 0x24)
    nt = u32(b, g['ho'] + 0x20)
    if g['do'] != 0 or ot != (g['cnt'] * g['ms'] + 15) & ~15:
        return False
    if g['om'] and g['om'] != (ot + 4 * nt + 15) & ~15:
        return False
    span = g['pend'] - g['om']
    return all(v == gbnl.NIL or (v < span and (v == 0 or b[g['om'] + v - 1] == 0)) for v in g['ptr'].values())


def find_gbnl(d):
    """(start, end) of the embedded GBNL table inside GLOBAL_DATA, or None."""
    code = d.find(b'CODE_START_', 0x20, u32(d, 0x20))
    fo = d.find(b'GBNL', 0x30, code)
    if fo < 0:
        return None
    e = fo + 64
    assert d.find(b'GBNL', e, code) < 0, 'more than one GBNL table'
    for s in range(fo - 4, 0x30, -4):
        # data item header (u32 type 0, offset_unit 1, field_8 1, length); a row word may still match by chance,
        # so the block must also parse with the engine layout
        if u32(d, s - 4) == e - s and struct.unpack_from('<3I', d, s - 16) == (0, 1, 1):
            try:
                g = gbnl.parse(d[s:e])
            except (AssertionError, struct.error, ValueError):
                continue
            if _consistent(g):
                return s, e
    raise AssertionError('GBNL item header not found')


def col_names(d):
    """COLLECTION_LINK entry names [(name_0, name_1)] read through their absolute offsets."""
    col = u32(d, 0x2C)
    cs = lambda o: d[o:d.index(b'\0', o)] if o else b''  # noqa: E731
    return [(cs(u32(d, col + 0x40 + 0x20 * i)), cs(u32(d, col + 0x44 + 0x20 * i))) for i in range(u32(d, col + 8))]


def _shift(v, e, delta):
    return v + delta if v >= e else v


def replace(d, s, e, new):
    """d with bytes [s, e) (the embedded table payload) replaced by `new`; offsets after e are relocated."""
    pf = stcm2.parse(d)
    assert e <= pf['start'], 'table must sit in GLOBAL_DATA'
    delta = len(new) - (e - s)
    out = bytearray(d[:s] + new + d[e:])
    assert u32(d, s - 4) == e - s
    struct.pack_into('<I', out, s - 4, len(new))
    for o in (0x20, 0x2C):
        struct.pack_into('<I', out, o, _shift(u32(d, o), e, delta))
    assert u32(d, 0x3C) == 0, 'ID_TEXT block not supported here'
    n = len(d)
    for x in pf['acts']:
        na = x.addr + delta
        if x.call:
            struct.pack_into('<I', out, na + 4, _shift(x.op, e, delta))
        for i, (v1, v2, v3) in enumerate(x.params):
            o = na + 16 + 12 * i
            vals = [v1, v2, v3]
            if v1 == GLOBAL:
                vals[1] = _shift(v2, e, delta)
            for j, v in enumerate(vals):
                if not (v1 == GLOBAL and j == 1) and v >> 30 == 0 and e <= v <= n:
                    vals[j] = v + delta
            struct.pack_into('<3I', out, o, *vals)
    expo = pf['expo'] + delta
    for i in range(len(pf['exports'])):
        o = expo + i * 0x28 + 36
        struct.pack_into('<I', out, o, _shift(u32(d, pf['expo'] + i * 0x28 + 36), e, delta))
    col = pf['col'] + delta
    assert u32(d, pf['col'] + 4) == pf['col'] + 0x40
    struct.pack_into('<I', out, col + 4, col + 0x40)
    for i in range(u32(d, pf['col'] + 8)):  # COLLECTION_LINK entries: name_0 / name_1 absolute offsets
        for o in (0x40 + 0x20 * i, 0x44 + 0x20 * i):
            v = u32(d, pf['col'] + o)
            if v:
                struct.pack_into('<I', out, col + o, _shift(v, e, delta))
    out = bytes(out)
    assert col_names(out) == col_names(d), 'COLLECTION_LINK names moved'
    p2 = stcm2.parse(out)
    assert len(p2['acts']) == len(pf['acts'])
    for x, y in zip(pf['acts'], p2['acts']):
        assert y.addr == x.addr + delta and y.call == x.call and len(y.params) == len(x.params) and y.extra == x.extra
    return out


def messages(d, enc=None):
    r = find_gbnl(d)
    return {} if r is None else gbnl.strings(gbnl.parse(d[r[0]:r[1]]), enc)


def rebuild(d, repl, enc=None):
    r = find_gbnl(d)
    s, e = r
    new = gbnl.build(gbnl.parse(d[s:e]), repl, enc)
    return d if new == d[s:e] else replace(d, s, e, new)


def roundtrip(d, enc=None):
    r = find_gbnl(d)
    if r is None:
        return 0
    ms = messages(d, enc)
    assert rebuild(d, {}, enc) == d
    for f in (lambda t: t + 'あいうえお' * 7, lambda t: t[:1]):
        repl = {k: f(v) for k, v in ms.items()}
        d2 = rebuild(d, repl, enc)
        assert messages(d2, enc) == repl
        p1, p2 = stcm2.parse(d), stcm2.parse(d2)
        assert [sorted(stcm2.strings(x).items()) for x in p1['acts']] == [sorted(stcm2.strings(y).items()) for y in p2['acts']]
    return len(ms)


def selftest():
    # minimal STCM2L: header, GLOBAL_DATA (item header + GBNL table), CODE_START_, 2 actions (one calls the
    # other and points at a local string), EXPORT_DATA (1), COLLECTION_LINK tail
    tbl = bytearray(struct.pack('<iI', 1, 0) + struct.pack('<iI', 2, 3))
    tbl += b'\0' * (16 - len(tbl)) + struct.pack('<HHHH', 0, 0, 5, 4)
    tbl += b'\0' * (-len(tbl) % 16)
    om = len(tbl)
    pool = b'ab\0cd\0'
    tbl += pool + b'\0' * (-(om + len(pool)) % 16)
    tbl += b'GBNL' + struct.pack('<HHII', 1, 0, 16, 4) + struct.pack('<9I', 1, 0, 2, 8, 2, 16, 2, om, 0) + b'\0' * 12
    head = bytearray(b'STCM2L test'.ljust(0x20, b'\0') + b'\0' * 0x20)
    g = head + b'GLOBAL_DATA\0' + struct.pack('<4I', 0, 1, 1, len(tbl)) + tbl
    cs = len(g) + 12
    rec = struct.pack('<IIII', 0, 2, 1, 8) + b'hi\0\0' + b'\0' * 4
    a1 = cs
    a2_len = 16 + 12 * 2 + len(rec)
    a2 = a1 + 16
    act1 = struct.pack('<IIII', 1, a2, 0, 16)
    act2 = struct.pack('<IIII', 0, 7, 2, a2_len) + struct.pack('<3I', a2 + 16 + 24, 0x40000000, 0x40000000) + \
        struct.pack('<3I', GLOBAL, a1, 0x40000000) + rec
    body = g + b'CODE_START_\0' + act1 + act2
    expo = len(body) + 12
    exp = b'main'.ljust(36, b'\0') + struct.pack('<I', a1)
    col = expo + len(exp) + 16
    d = bytearray(body + b'EXPORT_DATA\0' + exp + b'COLLECTION_LINK\0' + struct.pack('<II', 0, col + 0x40) + b'\0' * 0x38)
    struct.pack_into('<I', d, 0x20, expo)
    struct.pack_into('<I', d, 0x2C, col)
    d = bytes(d)
    gbnl.ENC = 'cp932'
    assert messages(d) == {'r0:4': 'ab', 'r1:4': 'cd'}
    assert roundtrip(d) == 2
    d2 = rebuild(d, {'r1:4': 'x' * 50})
    assert messages(d2)['r1:4'] == 'x' * 50 and stcm2.parse(d2)['acts'][1].params[0][0] > stcm2.parse(d)['acts'][1].params[0][0]
    print('selftest ok')


def main(a):
    stcm2.ENC = gbnl.ENC
    if not a or a[0] == 'selftest':
        return selftest()
    if a[0] == 'roundtrip':
        import cl3
        n = m = 0
        for t in a[1:]:
            for dp, _, fn in os.walk(t):
                for f in sorted(fn):
                    p = os.path.join(dp, f)
                    if f.endswith('.cl3'):
                        b = open(p, 'rb').read()
                        if b[:4] != b'CL3L':
                            continue
                        ds = [x['data'] for x in cl3.parse(b)['files'] if x['data'][:6] == b'STCM2L']
                    elif f.upper().endswith('.DAT'):
                        ds = [open(p, 'rb').read()]
                    else:
                        continue
                    for d in ds:
                        try:
                            stcm2.parse(d)
                        except AssertionError:
                            print('skip (stcm2.parse)', p)
                            continue
                        m += roundtrip(d)
                        n += 1
        print(f'roundtrip ok: {n} scripts, {m} messages')
    else:
        print(__doc__)
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]) or 0)
