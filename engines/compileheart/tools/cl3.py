#!/usr/bin/env python3
"""cl3.py - Compile Heart 'CL3L' file collections (shared tool; layout as documented by neptools cl3.hpp).

Header 0x18: 'CL3' + 'L', u32 0, u32 3, u32 section count, u32 section offset, u32 field_14.
Section 0x50: name[0x20], u32 count, u32 data size, u32 data offset (absolute), 0x24 zero.
  FILE_COLLECTION: count x FileEntry 0x230 = name[0x200], u32 field_200, u32 offset (relative to the section
  data offset), u32 size, u32 link_start, u32 link_count, 0x1C zero.
  FILE_LINK: count x 0x20 = u32 0, u32 linked file id, u32 link id, 0x14 zero.
Layout written by build(): header, sections, entry table and every file payload each padded to 0x40, links last.
Parsing keeps unknown bytes; build() of an unmodified file reproduces the original (checked by `roundtrip`).

  python -I cl3.py list <file.cl3>
  python -I cl3.py extract <file.cl3> <out dir>
  python -I cl3.py roundtrip <file-or-dir...>      rebuild unchanged == original bytes, + grow/shrink mutation
  python -I cl3.py selftest
"""
import os
import struct
import sys

PADS = (0x40, 0x20)  # payload/table alignment relative to the FILE_COLLECTION data: two builder variants seen
# (fc data at 0x100 -> 0x40; fc data at 0xE0 -> 0x20); parse() records the one the file uses


def _al(n, pad):
    return (n + pad - 1) & ~(pad - 1)


def parse(b):
    assert b[:3] == b'CL3' and b[3:4] == b'L', b[:4]
    f04, f08, nsec, soff, f14 = struct.unpack_from('<5I', b, 4)
    secs = []
    for i in range(nsec):
        o = soff + i * 0x50
        name = b[o:o + 0x20].split(b'\0')[0].decode()
        cnt, size, off = struct.unpack_from('<3I', b, o + 0x20)
        secs.append(dict(name=name, count=cnt, size=size, off=off, raw=bytes(b[o:o + 0x50])))
    fc = next(s for s in secs if s['name'] == 'FILE_COLLECTION')
    fl = next((s for s in secs if s['name'] == 'FILE_LINK'), None)
    files = []
    for i in range(fc['count']):
        o = fc['off'] + i * 0x230
        name = b[o:o + 0x200].split(b'\0')[0].decode('cp932')
        f200, off, size, ls, lc = struct.unpack_from('<5I', b, o + 0x200)
        files.append(dict(name=name, f200=f200, off=off, size=size, link_start=ls, link_count=lc,
                          raw=bytes(b[o:o + 0x230]), data=bytes(b[fc['off'] + off:fc['off'] + off + size])))
    links = []
    if fl:
        links = [bytes(b[fl['off'] + i * 0x20:fl['off'] + (i + 1) * 0x20]) for i in range(fl['count'])]
    marks = [f['off'] for f in files] + [fc['size']]
    pad = next(p for p in PADS + (1,) if all(m % p == 0 for m in marks))
    return dict(head=bytes(b[:soff]), soff=soff, secs=secs, files=files, links=links, size=len(b), pad=pad)


def build(c, repl=None):
    """repl: {file name: new bytes}. Payload offsets/sizes and section sizes are recomputed."""
    repl = repl or {}
    fc_i = next(i for i, s in enumerate(c['secs']) if s['name'] == 'FILE_COLLECTION')
    fc = c['secs'][fc_i]
    n = len(c['files'])
    pad = c.get('pad', PADS[0])
    pos = _al(n * 0x230, pad)  # payload area starts after the entry table (relative to fc data offset)
    table, body = bytearray(), bytearray()
    for f in c['files']:
        d = repl.get(f['name'], f['data'])
        e = bytearray(f['raw'])
        struct.pack_into('<2I', e, 0x204, pos + len(body), len(d))
        table += e
        body += d
        body += b'\0' * (_al(pos + len(body), pad) - pos - len(body))
    fc_data = table + b'\0' * (pos - len(table)) + body
    out = bytearray(c['head'])
    sec_area = bytearray()
    cur = fc.get('off') or _al(c['soff'] + 0x50 * len(c['secs']), 0x40)  # keep the original data offset
    link_off = cur + len(fc_data)
    for s in c['secs']:
        r = bytearray(s['raw'])
        if s['name'] == 'FILE_COLLECTION':
            struct.pack_into('<3I', r, 0x20, n, len(fc_data), cur)
        elif s['name'] == 'FILE_LINK':
            struct.pack_into('<3I', r, 0x20, len(c['links']), 0x20 * len(c['links']), link_off)
        else:
            raise ValueError('unknown CL3 section ' + s['name'])
        sec_area += r
    out += sec_area
    out += b'\0' * (cur - len(out))
    out += fc_data
    out += b''.join(c['links'])
    return bytes(out)


def roundtrip(path):
    b = open(path, 'rb').read()
    c = parse(b)
    assert build(c) == b, f'{path}: identity rebuild differs'
    if c['files']:
        f0 = c['files'][0]['name']
        for d in (c['files'][0]['data'] + b'GROW' * 33, c['files'][0]['data'][:1]):
            c2 = parse(build(c, {f0: d}))
            assert c2['files'][0]['data'] == d and [f['data'] for f in c2['files'][1:]] == [f['data'] for f in c['files'][1:]]
            assert c2['links'] == c['links']
    return len(c['files'])


def selftest():
    def mk(files, links):
        c = dict(head=b'CL3L' + struct.pack('<5I', 0, 3, 2, 0x40, 0) + b'\0' * 0x28, soff=0x40,
                 secs=[dict(name='FILE_COLLECTION', raw=b'FILE_COLLECTION'.ljust(0x50, b'\0')),
                       dict(name='FILE_LINK', raw=b'FILE_LINK'.ljust(0x50, b'\0'))],
                 files=[dict(name=n, data=d, raw=n.encode().ljust(0x200, b'\0') + struct.pack('<5I', 0, 0, 0, ls, lc) + b'\0' * 0x1C)
                        for n, d, ls, lc in files],
                 links=links)
        return build(c)
    lk = [struct.pack('<3I', 0, 1, 0) + b'\0' * 0x14]
    b = mk([('a.bin', b'x' * 70, 0, 1), ('b.tid', b'TID' + b'\0' * 10, 1, 0)], lk)
    c = parse(b)
    assert [f['data'] for f in c['files']] == [b'x' * 70, b'TID' + b'\0' * 10] and c['links'] == lk
    assert build(c) == b
    b2 = build(c, {'a.bin': b'y' * 200})
    c2 = parse(b2)
    assert c2['files'][0]['data'] == b'y' * 200 and c2['files'][1]['data'] == c['files'][1]['data']
    assert c2['files'][0]['link_count'] == 1 and c2['links'] == lk
    print('selftest ok')


def main(a):
    if not a or a[0] == 'selftest':
        return selftest()
    if a[0] == 'list':
        for f in parse(open(a[1], 'rb').read())['files']:
            print(f"{f['name']}\t{f['size']}\t{f['f200']}\t{f['link_start']}+{f['link_count']}")
    elif a[0] == 'extract':
        for f in parse(open(a[1], 'rb').read())['files']:
            p = os.path.join(a[2], f['name'])
            os.makedirs(os.path.dirname(p) or '.', exist_ok=True)
            open(p, 'wb').write(f['data'])
    elif a[0] == 'roundtrip':
        n = files = 0
        for t in a[1:]:
            ps = [os.path.join(dp, x) for dp, _, fn in os.walk(t) for x in fn if x.lower().endswith('.cl3') and open(os.path.join(dp, x), 'rb').read(4) == b'CL3L'] if os.path.isdir(t) else [t]
            for p in ps:
                files += roundtrip(p)
                n += 1
        print(f'roundtrip ok: {n} cl3, {files} entries')
    else:
        print(__doc__)
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]) or 0)
