#!/usr/bin/env python3
"""gbnl.py - Compile Heart / Idea Factory GBNL tables: .gbin (GBNL footer), .gstr (GSTL header) and the GBNL
blocks embedded in STCM2L scripts (shared tool; field layout per neptools gbnl.hpp).

Header/footer 0x40: 'GBN'|'GST' + 'L', u16 1, u16 0, u32 16, u32 4, u32 flags, u32 descr_offset (0 for GBN,
  0x40 for GST), u32 count_msgs, u32 msg_size, u32 count_types, u32 offset_types, u32 string_count (= distinct
  pool strings), u32 offset_msgs (pool), u32 field_30, 3 x u32 0.
Type descriptor: u16 type (0 i32, 1 i8, 2 i16, 3 f32, 5 string, 6 i64), u16 offset in the row. String = u32
  offset into the pool (0xFFFFFFFF = nil); a string slot 8 bytes wide with a zero high dword (Otomate builds) is
  read the same way and written back as 8 bytes.
Pool: canonical order = first use in (row, field) order, deduplicated by offset; GBN pools are padded to 16 bytes
  (the footer follows), GST pools are not padded. build() keeps every non-string byte, writes the pool
  canonically and updates string_count; an unchanged table rebuilds byte-identical (checked by `roundtrip`).
Keys: 'r<row>:<field offset>'. Text codec: ENC (default cp932 = Neptunia; Otomate tables are utf-8).

  python -I gbnl.py dump <file> [--enc utf-8]
  python -I gbnl.py roundtrip <file-or-dir...> [--enc utf-8]
  python -I gbnl.py selftest
"""
import os
import struct
import sys

ENC = 'cp932'
NIL = 0xFFFFFFFF


def _cstr(b, o):
    return bytes(b[o:b.index(b'\0', o)])


def parse(b):
    b = bytes(b)
    if b[:3] == b'GST':
        ho, gst = 0, True
    else:
        assert b[-64:-61] == b'GBN', 'no GBNL footer'
        ho, gst = len(b) - 64, False
    assert b[ho + 3:ho + 4] == b'L', 'big-endian GBNL unsupported'
    flags, do, cnt, ms, nt, ot, nstr, om, f30 = struct.unpack_from('<9I', b, ho + 0x10)
    types = [struct.unpack_from('<HH', b, ot + 4 * i) for i in range(nt)]
    offs = sorted(o for _, o in types)
    slots = []  # (field offset, width)
    for t, o in types:
        if t == 5:
            nxt = min([x for x in offs if x > o] + [ms])
            slots.append((o, 8 if nxt - o >= 8 and all(
                struct.unpack_from('<I', b, do + r * ms + o + 4)[0] == 0 for r in range(cnt)) else 4))
    ptr = {}
    for r in range(cnt):
        for o, w in slots:
            v = struct.unpack_from('<I', b, do + r * ms + o)[0]
            ptr[(r, o)] = v
    pend = ho if not gst else len(b)
    return dict(b=b, gst=gst, ho=ho, do=do, cnt=cnt, ms=ms, om=om, nstr=nstr, slots=slots, ptr=ptr, pend=pend)


def strings(g, enc=None):
    enc = enc or ENC
    return {f'r{r}:{o}': _cstr(g['b'], g['om'] + v).decode(enc) for (r, o), v in g['ptr'].items() if v != NIL}


def build(g, repl=None, enc=None):
    enc = enc or ENC
    repl = repl or {}
    b = g['b']
    pool, at, newp = bytearray(), {}, {}
    for (r, o), v in sorted(g['ptr'].items()):
        if v == NIL:
            newp[(r, o)] = NIL
            continue
        k = f'r{r}:{o}'
        raw = repl[k].encode(enc) if k in repl else _cstr(b, g['om'] + v)
        assert b'\0' not in raw, k
        key = (v, raw)  # a shared slot stays shared while its users keep the same text
        if key not in at:
            at[key] = len(pool)
            pool += raw + b'\0'
        newp[(r, o)] = at[key]
    if not g['gst']:
        pool += b'\0' * (-(g['om'] + len(pool)) % 16)
    head = bytearray(b[:g['om']] if g['om'] else b[:g['pend']])
    for (r, o), v in newp.items():
        struct.pack_into('<I', head, g['do'] + r * g['ms'] + o, v)
    if g['gst']:
        struct.pack_into('<I', head, 0x28, len(at))
        return bytes(head) + bytes(pool)
    foot = bytearray(b[g['ho']:])
    struct.pack_into('<I', foot, 0x28, len(at))
    return bytes(head) + (bytes(pool) if g['om'] else b'') + bytes(foot)


def roundtrip(b, enc=None):
    g = parse(b)
    assert build(g, enc=enc) == bytes(b), 'identity rebuild differs'
    ss = strings(g, enc)
    if ss:
        repl = {k: v + 'あい'[:int(k.split(':')[0][1:]) % 2 + 1] for k, v in ss.items()}
        g2 = parse(build(g, repl, enc))
        assert strings(g2, enc) == repl, 'edit read-back differs'
        k0 = next(iter(ss))
        g3 = parse(build(g, {k0: ss[k0][:1]}, enc))
        assert strings(g3, enc) == {**ss, k0: ss[k0][:1]}, 'shrink read-back differs'
    return len(ss)


def selftest():
    # synthetic GBN: 3 rows x (i32 id, string, i16, pad) ; rows 0 and 2 share a string
    ms = 12
    rows = struct.pack('<iIh2x', 1, 0, 7) + struct.pack('<iIh2x', 2, 3, 8) + struct.pack('<iIh2x', 3, 0, 9)
    types = struct.pack('<HHHHHH', 0, 0, 5, 4, 2, 8)
    ot = 48
    body = rows + b'\0' * (ot - len(rows)) + types
    om = (len(body) + 15) & ~15
    body += b'\0' * (om - len(body))
    pool = 'あ'.encode('cp932') + b'\0' + b'xy\0'
    pool += b'\0' * (-(om + len(pool)) % 16)
    foot = b'GBNL' + struct.pack('<HHII', 1, 0, 16, 4) + struct.pack('<9I', 1, 0, 3, ms, 3, ot, 2, om, 0) + b'\0' * 12
    b = body + pool + foot
    g = parse(b)
    assert strings(g) == {'r0:4': 'あ', 'r1:4': 'xy', 'r2:4': 'あ'}
    assert build(g) == b
    g2 = parse(build(g, {'r2:4': 'zz'}))  # one user of a shared slot changes -> the slot splits
    assert g2['nstr'] == 3 and strings(g2) == {'r0:4': 'あ', 'r1:4': 'xy', 'r2:4': 'zz'}
    assert roundtrip(b) == 3
    # GST variant
    gh = b'GSTL' + struct.pack('<HHII', 1, 0, 16, 4) + struct.pack('<9I', 1, 0x40, 2, 8, 2, 0x50, 2, 0x58, 0) + b'\0' * 12
    gb = gh + struct.pack('<iI', 5, 0) + struct.pack('<iI', 6, 3) + struct.pack('<HHHH', 0, 0, 5, 4) + b'ab\0cd\0'
    assert strings(parse(gb)) == {'r0:4': 'ab', 'r1:4': 'cd'} and roundtrip(gb) == 2
    print('selftest ok')


def main(a):
    global ENC
    if '--enc' in a:
        ENC = a[a.index('--enc') + 1]
        a = [x for i, x in enumerate(a) if x != '--enc' and (i == 0 or a[i - 1] != '--enc')]
    if not a or a[0] == 'selftest':
        return selftest()
    if a[0] == 'dump':
        for k, v in strings(parse(open(a[1], 'rb').read())).items():
            print(f'{k}\t{v}')
    elif a[0] == 'roundtrip':
        n = s = 0
        for t in a[1:]:
            ps = [os.path.join(dp, x) for dp, _, fn in os.walk(t) for x in fn if x.endswith(('.gbin', '.gstr'))] \
                if os.path.isdir(t) else [t]
            for p in sorted(ps):
                s += roundtrip(open(p, 'rb').read())
                n += 1
        print(f'roundtrip ok: {n} tables, {s} strings')
    else:
        print(__doc__)
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]) or 0)
