#!/usr/bin/env python3
"""mages_mpk.py - MAGES. MPK archive (v2, "MPK\\0", RomFS `manual.mpk`, `mask.mpk`, `sysse.mpk` ...): list / extract /
replace entries without changing the key set or order.

  python -I mages_mpk.py list    <a.mpk>
  python -I mages_mpk.py extract <a.mpk> <dir>
  python -I mages_mpk.py noop    <a.mpk> [...]      parse -> rebuild with no replacement == original bytes
  python -I mages_mpk.py selftest

Layout (v2.0): 0x00 "MPK\\0", u16 minor 0, u16 major 2, u64 entry count; entry table at 0x40, 256 B per entry:
u32 compression (0 = stored), u32 id, u64 offset, u64 stored size, u64 size, char name[224] (NUL padded).
Data blocks start at 0x800-aligned offsets in table order, gaps zero-filled, no tail padding after the last entry.
replace() keeps every header/table byte except offset/size fields, keeps order and names, re-lays the data with the
same alignment, and refuses compressed entries (none seen in the NSW titles so far).
"""
import struct
import sys

ALIGN = 0x800
TABLE = 0x40
ENT = 256


def parse(b):
    assert b[:4] == b'MPK\0', 'not an MPK'
    minor, major = struct.unpack_from('<HH', b, 4)
    assert major == 2, ('unsupported MPK version', major, minor)
    n = struct.unpack_from('<Q', b, 8)[0]
    ents = []
    for i in range(n):
        o = TABLE + i * ENT
        comp, eid, off, cs, size = struct.unpack_from('<IIQQQ', b, o)
        name = b[o + 32:o + ENT].split(b'\0')[0].decode('utf-8')
        ents.append(dict(i=i, comp=comp, id=eid, off=off, csize=cs, size=size, name=name))
    return ents


def data(b, e):
    return b[e['off']:e['off'] + e['csize']]


def read(b, name):
    for e in parse(b):
        if e['name'] == name:
            assert e['comp'] == 0, ('compressed entry', name)
            return data(b, e)
    raise KeyError(name)


def align(n):
    return (n + ALIGN - 1) // ALIGN * ALIGN


def replace(b, new):
    """rebuild the archive with entries in `new` ({name: bytes}) swapped in; unknown names are refused"""
    ents = parse(b)
    names = {e['name'] for e in ents}
    assert set(new) <= names, ('new key', sorted(set(new) - names))
    first = min(e['off'] for e in ents) if ents else align(TABLE + ENT * len(ents))
    out = bytearray(b[:first])  # header + table (+ original zero gap)
    for e in ents:
        if e['name'] in new:
            assert e['comp'] == 0, ('compressed entry', e['name'])
            blob = new[e['name']]
            csize = size = len(blob)
        else:
            blob, csize, size = data(b, e), e['csize'], e['size']
        off = align(len(out))
        out += b'\0' * (off - len(out))
        struct.pack_into('<QQQ', out, TABLE + e['i'] * ENT + 8, off, csize, size)
        out += blob
    return bytes(out)


def noop(path):
    b = open(path, 'rb').read()
    r = replace(b, {})
    ok = r == b
    print('OK ' if ok else 'BAD', path, 'entries=%d' % len(parse(b)), 'bytes=%d' % len(b),
          'rebuild=byte-identical' if ok else 'DIFF')
    return ok


def selftest():
    def build(items):
        n = len(items)
        h = bytearray(b'MPK\0' + struct.pack('<HHQ', 0, 2, n) + b'\0' * (TABLE - 16) + b'\0' * (ENT * n))
        for i, (nm, d) in enumerate(items):
            off = align(len(h))
            h += b'\0' * (off - len(h))
            struct.pack_into('<IIQQQ', h, TABLE + i * ENT, 0, i, off, len(d), len(d))
            h[TABLE + i * ENT + 32:TABLE + i * ENT + 32 + len(nm)] = nm.encode()
            h += d
        return bytes(h)
    a = build([('a.png', b'x' * 3000), ('b.png', b'y' * 10), ('c.png', b'z' * 5)])
    assert replace(a, {}) == a
    r = replace(a, {'b.png': b'Q' * 5000})
    assert [e['name'] for e in parse(r)] == ['a.png', 'b.png', 'c.png']
    assert read(r, 'b.png') == b'Q' * 5000 and read(r, 'c.png') == b'z' * 5 and read(r, 'a.png') == b'x' * 3000
    assert all(e['off'] % ALIGN == 0 for e in parse(r))
    assert replace(r, {'b.png': b'y' * 10}) == a
    try:
        replace(a, {'new.png': b''})
        refused = False
    except AssertionError:
        refused = True
    assert refused, 'new key accepted'
    print('selftest OK')


def main(argv):
    cmd = argv[0]
    if cmd == 'selftest':
        return selftest()
    if cmd == 'noop':
        return 0 if all([noop(p) for p in argv[1:]]) else 1
    b = open(argv[1], 'rb').read()
    if cmd == 'list':
        for e in parse(b):
            print(e['i'], e['id'], hex(e['off']), e['csize'], e['size'], e['comp'], e['name'])
    elif cmd == 'extract':
        import os
        os.makedirs(argv[2], exist_ok=True)
        for e in parse(b):
            assert e['comp'] == 0, ('compressed entry', e['name'])
            open(os.path.join(argv[2], e['name']), 'wb').write(data(b, e))
        print('extracted', len(parse(b)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]) or 0)
