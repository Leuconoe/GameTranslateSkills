"""List / carve entries of an NSP (PFS0) without nstool `-x` (nstool 1.9.2 single-entry extraction fails when the output
path contains brackets, e.g. `_titles\\<name> [<TID>][JP]\\...`). Plain byte copy of the entry; no keys involved.
Then run `nstool -k prod.keys --part0|--part1 <dir> <carved.nca>` (works with bracketed paths).
XCI (gamecard, `HEAD` at 0x100): entries are `<partition>/<name>` from the nested HFS0 (update/normal/secure/logo) and
carve into `<outdir>/<partition>/<name>` (nstool 1.9.2 `-x /secure/<nca>` also fails on such paths, 2026-12-01 ALICE=ALICE).

  python -I pfs0_carve.py <file.nsp|file.xci>                     list: size<TAB>name
  python -I pfs0_carve.py <file.nsp> <outdir> <substring> [...]   carve every entry whose name contains a substring
  python -I pfs0_carve.py selftest
"""
import os, struct, sys


def entries(f):
    f.seek(0x100)
    if f.read(4) == b'HEAD':  # XCI: root HFS0 at header 0x130 -> partitions (update/normal/secure/logo) -> files
        f.seek(0x130)
        root = struct.unpack('<Q', f.read(8))[0]
        return [(f'{part}/{n}', off, size) for part, poff, _ in hfs0(f, root) for n, off, size in hfs0(f, poff)]
    f.seek(0)
    magic, n, st, _ = struct.unpack('<4sIII', f.read(16))
    assert magic == b'PFS0', f'not PFS0: {magic!r}'
    ents = [struct.unpack('<QQII', f.read(24)) for _ in range(n)]
    strs = f.read(st)
    base = 16 + 24 * n + st
    return [(strs[no:strs.index(b'\0', no)].decode(), base + off, size) for off, size, no, _ in ents]


def hfs0(f, at):
    """HFS0 at absolute offset `at` -> [(name, absolute data offset, size)] (0x40-byte entries, hashes not checked)."""
    f.seek(at)
    magic, n, st, _ = struct.unpack('<4sIII', f.read(16))
    assert magic == b'HFS0', f'not HFS0 at {at:#x}: {magic!r}'
    ents = [struct.unpack('<QQII', f.read(0x40)[:24]) for _ in range(n)]
    strs = f.read(st)
    base = at + 16 + 0x40 * n + st
    return [(strs[no:strs.index(b'\0', no)].decode(), base + off, size) for off, size, no, _ in ents]


def carve(f, off, size, out):
    f.seek(off)
    with open(out, 'wb') as o:
        while size:
            b = f.read(min(size, 1 << 24))
            assert b, 'short read'
            o.write(b)
            size -= len(b)


def selftest():
    import io, tempfile
    files = [('a.nca', b'A' * 7), ('b.cnmt.xml', b'<x/>')]
    names = b''.join(n.encode() + b'\0' for n, _ in files)
    names += b'\0' * (-len(names) % 16)
    hdr, data, no = b'', b'', 0
    for n, d in files:
        hdr += struct.pack('<QQII', len(data), len(d), no, 0)
        data += d
        no += len(n) + 1
    blob = struct.pack('<4sIII', b'PFS0', len(files), len(names), 0) + hdr + names + data
    f = io.BytesIO(blob)
    es = entries(f)
    assert [(n, s) for n, _, s in es] == [('a.nca', 7), ('b.cnmt.xml', 4)], es
    with tempfile.TemporaryDirectory() as t:
        for n, off, s in es:
            carve(f, off, s, os.path.join(t, n))
        assert open(os.path.join(t, 'b.cnmt.xml'), 'rb').read() == b'<x/>'

    def h(files, at):  # HFS0 image whose data offsets are relative; returns bytes
        nm = b''.join(n.encode() + b'\0' for n, _ in files)
        hd, dt, no = b'', b'', 0
        for n, d in files:
            hd += struct.pack('<QQII', len(dt), len(d), no, len(d)) + b'\0' * 40
            dt += d
            no += len(n) + 1
        return struct.pack('<4sIII', b'HFS0', len(files), len(nm), 0) + hd + nm + dt
    sec = h([('p.nca', b'PROG'), ('c.cnmt.nca', b'MT')], 0)
    root_at = 0x200
    root = h([('update', h([], 0)), ('secure', sec)], root_at)
    xci = bytearray(0x200)
    xci[0x100:0x104] = b'HEAD'
    xci[0x130:0x138] = struct.pack('<Q', root_at)
    f = io.BytesIO(bytes(xci) + root)
    es = entries(f)
    assert [(n, s) for n, _, s in es] == [('secure/p.nca', 4), ('secure/c.cnmt.nca', 2)], es
    f.seek(es[0][1])
    assert f.read(4) == b'PROG'
    print('selftest OK')


if __name__ == '__main__':
    a = sys.argv[1:]
    if a == ['selftest']:
        selftest()
    elif len(a) == 1 or len(a) >= 3:
        with open(a[0], 'rb') as f:
            for name, off, size in entries(f):
                print(f'{size}\t{name}')
                if len(a) >= 3 and any(w in name for w in a[2:]):
                    out = os.path.join(a[1], *name.split('/'))
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    carve(f, off, size, out)
                    print(f'  carved {name}')
    else:
        sys.exit(__doc__)
