"""aa_catalog.py - Addressables catalog (1.x catalog.json, 2.x catalog.bin): bundle CRC/size proof and patch for
replaced bundles. 2.x binary: each clean bundle's adjacent LE uint32 (m_Crc, m_BundleSize) pair must occur exactly
once in catalog.bin (prove); patch rewrites only those 8 bytes per overlay bundle; verify allows no other byte change.

  python -I aa_catalog.py prove  --romfs <romfs_original>                     recompute m_Crc/m_BundleSize of every
                                                                             local bundle option from the clean files
  python -I aa_catalog.py patch  --romfs <romfs_original> --overlay <build>  m_Crc/m_BundleSize of every bundle present
        under <build>/romfs/<aa>/ -> <build>/romfs/<aa>/catalog.json (catalog source: overlay copy if present, else romfs)
  python -I aa_catalog.py verify --romfs <romfs_original> --overlay <build>  independent reparse: only those two fields
        of the overlay bundles changed, every other entry/object/top-level field exact, values recomputed from the files
  python -I aa_catalog.py selftest
Options: --aa Data/StreamingAssets/aa (catalog dir), --catalog catalog.json.
CRC = zlib CRC-32 of the concatenated UNCOMPRESSED UnityFS block data (what AssetBundle.LoadFromFile(path, crc) checks);
`prove` must reproduce the clean catalog before `patch` is trusted. The AssetBundleRequestOptions JSON lives in
m_ExtraDataString (SerializationUtilities JsonObject: type 7, byte-len assembly, byte-len class, int32-len UTF-16 JSON);
entries in m_EntryDataString point into it by byte offset, so a JSON whose length changes shifts every later offset.
Only the two base64 strings of catalog.json are replaced (text splice), all other bytes stay as shipped.
"""
import argparse
import base64
import json
import re
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from ucommon import overlay_root, w_atomic  # noqa: E402

RUNTIME = '{UnityEngine.AddressableAssets.Addressables.RuntimePath}/'
NUM = {'m_Crc': re.compile(r'"m_Crc":(\d+)'), 'm_BundleSize': re.compile(r'"m_BundleSize":(\d+)')}


# ---------------- UnityFS ----------------
def _cstr(b, p):
    e = b.index(b'\0', p)
    return e + 1


def _dec(blk, usz, mode):
    from UnityPy.helpers import CompressionHelper as CH
    if mode == 0:
        return bytes(blk)
    if mode == 1:
        return CH.decompress_lzma(blk)
    if mode in (2, 3):
        return CH.decompress_lz4(blk, usz)
    raise SystemExit(f'unsupported UnityFS compression {mode}')


def bundle_crc(b):
    """CRC-32 of the uncompressed block data of a UnityFS file (= Unity AssetBundle CRC)."""
    b = bytes(b)
    if b[:8] != b'UnityFS\0':
        raise SystemExit('not a UnityFS bundle')
    ver = struct.unpack_from('>I', b, 8)[0]
    p = _cstr(b, _cstr(b, 12))
    _, csz, usz, flags = struct.unpack_from('>qIII', b, p)
    p += 20
    if ver >= 7:
        p = (p + 15) // 16 * 16
    if flags & 0x80:
        bi = b[len(b) - csz:]
    else:
        bi, p = b[p:p + csz], p + csz
    bi = _dec(bi, usz, flags & 0x3F)
    if flags & 0x200:
        p = (p + 15) // 16 * 16
    crc = 0
    nb = struct.unpack_from('>i', bi, 16)[0]
    for i in range(nb):
        u, c, f = struct.unpack_from('>IIH', bi, 20 + 10 * i)
        crc = zlib.crc32(_dec(b[p:p + c], u, f & 0x3F), crc)
        p += c
    return crc


# ---------------- catalog ----------------
def read_obj(ext, p):
    """SerializationUtilities object at offset p -> (type, value, end)."""
    t = ext[p]
    p += 1
    if t in (0, 1):
        n = struct.unpack_from('<i', ext, p)[0]
        return t, ext[p + 4:p + 4 + n].decode('ascii' if t == 0 else 'utf-16-le'), p + 4 + n
    if t == 2:
        return t, struct.unpack_from('<H', ext, p)[0], p + 2
    if t in (3, 4):
        return t, struct.unpack_from('<I' if t == 3 else '<i', ext, p)[0], p + 4
    if t == 5:
        return t, ext[p + 1:p + 1 + ext[p]].decode('ascii'), p + 1 + ext[p]
    if t in (6, 7):
        a = ext[p + 1:p + 1 + ext[p]].decode('ascii')
        p += 1 + ext[p]
        c = ext[p + 1:p + 1 + ext[p]].decode('ascii')
        p += 1 + ext[p]
        if t == 6:
            return t, (a, c), p
        n = struct.unpack_from('<i', ext, p)[0]
        return t, (a, c, ext[p + 4:p + 4 + n].decode('utf-16-le')), p + 4 + n
    raise SystemExit(f'unknown extra-data object type {t} at {p - 1}')


class Catalog:
    def __init__(self, text):
        self.text = text
        self.d = json.loads(text)
        self.ent = base64.b64decode(self.d['m_EntryDataString'])
        self.ext = base64.b64decode(self.d['m_ExtraDataString'])
        n = struct.unpack_from('<i', self.ent, 0)[0]
        self.entries = [list(struct.unpack_from('<7i', self.ent, 4 + 28 * i)) for i in range(n)]

    def options(self):
        """{romfs-relative-to-aa bundle path: (data offset, options dict)} for AssetBundleRequestOptions entries."""
        out = {}
        for e in self.entries:
            if e[4] < 0:
                continue
            t, v, _ = read_obj(self.ext, e[4])
            iid = self.d['m_InternalIds'][e[0]]
            if t == 7 and v[1].endswith('AssetBundleRequestOptions') and iid.startswith(RUNTIME):
                out[iid[len(RUNTIME):]] = (e[4], json.loads(v[2]))
        return out

    def decoded(self):
        return [(e[:4] + e[5:], read_obj(self.ext, e[4])[:2] if e[4] >= 0 else None) for e in self.entries]


def set_fields(js, vals):
    for k, v in vals.items():
        js, n = NUM[k].subn(f'"{k}":{v}', js)
        assert n == 1, (k, n)
    return js


def patch_text(cat, changes):
    """changes {data offset: {field: int}} -> new catalog text (only the two base64 strings replaced)."""
    ext, shifts = bytearray(cat.ext), []
    for off in sorted(changes, reverse=True):
        t, (a, c, js), end = read_obj(ext, off)
        assert t == 7
        new = set_fields(js, changes[off]).encode('utf-16-le')
        head = 1 + 1 + len(a) + 1 + len(c)
        ext[off + head:end] = struct.pack('<i', len(new)) + new
        shifts.append((off, len(new) + 4 + head - (end - off)))
    ents = [e[:] for e in cat.entries]
    for off, delta in shifts:
        for e in ents:
            if e[4] > off:
                e[4] += delta
    ent = struct.pack('<i', len(ents)) + b''.join(struct.pack('<7i', *e) for e in ents)
    text = cat.text
    for k, v in (('m_EntryDataString', ent), ('m_ExtraDataString', bytes(ext))):
        old, new = f'"{k}":"{cat.d[k]}"', f'"{k}":"{base64.b64encode(v).decode()}"'
        assert text.count(old) == 1, k
        text = text.replace(old, new)
    return text


# ---------------- Addressables 2.x binary catalog.bin ----------------
# AssetBundleRequestOptions are fixed-size records; m_Crc and m_BundleSize sit next to each other as two LE uint32.
# Without a format parser the clean pair (crc, size) of every local bundle must occur exactly once in the file (fail
# closed otherwise); patch overwrites only those 8 bytes, so no offset moves.
def bin_slots(cat, aa_dir):
    """{rel bundle path: (offset, crc_on, crc, size)} from the clean bundles; SystemExit unless each pair is unique."""
    out, bad = {}, []
    for f in sorted(Path(aa_dir).rglob('*.bundle')):
        b = f.read_bytes()
        crc, rel = bundle_crc(b), f.relative_to(aa_dir).as_posix()
        for on, pair in ((True, struct.pack('<II', crc, len(b))), (False, struct.pack('<II', 0, len(b)))):
            hits = [m.start() for m in re.finditer(re.escape(pair), cat)]
            if len(hits) == 1:
                out[rel] = (hits[0], on, crc, len(b))
                break
            if hits:
                bad.append(f'{rel}: (crc{"" if on else "=0"}, size) pair occurs {len(hits)}x')
                break
        else:
            bad.append(f'{rel}: (crc, size) pair not in catalog')
    if bad:
        sys.exit('catalog.bin slots unproven:\n' + '\n'.join(bad[:20]))
    offs = sorted(o for o, *_ in out.values())
    assert all(b - a >= 8 for a, b in zip(offs, offs[1:])), 'overlapping catalog.bin slots'
    return out


def bin_patch(cat, slots, rels, ov_aa):
    cat, rep = bytearray(cat), []
    for rel in rels:
        off, on, crc0, sz0 = slots[rel]
        b = (ov_aa / rel).read_bytes()
        new = (bundle_crc(b) if on else 0, len(b))
        cat[off:off + 8] = struct.pack('<II', *new)
        rep.append(f'{rel}\tcrc {crc0 if on else 0} -> {new[0]}\tsize {sz0} -> {new[1]}')
    return bytes(cat), rep


def is_bin(a):
    return a.catalog.endswith('.bin')


# ---------------- commands ----------------
def paths(a):
    rom = Path(a.romfs)
    if a.catalog is None:  # auto: 1.x json, else 2.x binary
        a.catalog = 'catalog.json' if (rom / a.aa / 'catalog.json').exists() else 'catalog.bin'
    ov = overlay_root(a.overlay) if a.overlay else None
    src = ov / a.aa / a.catalog if ov and (ov / a.aa / a.catalog).exists() else rom / a.aa / a.catalog
    return rom, ov, src


def prove(a):
    rom, _, src = paths(a)
    if is_bin(a):
        s = bin_slots(src.read_bytes(), rom / a.aa)
        print(f'prove catalog.bin bundles={len(s)} crc_on={sum(v[1] for v in s.values())} mismatch=0')
        return True
    opts = Catalog(src.read_text(encoding='utf-8')).options()
    bad, n, zero = [], 0, 0
    for rel, (_, o) in sorted(opts.items()):
        f = rom / a.aa / rel
        if not f.exists():
            bad.append(f'missing {rel}')
            continue
        if not o.get('m_Crc'):
            zero += 1
        b = f.read_bytes()
        got = (bundle_crc(b) if o.get('m_Crc') else 0, len(b))
        if got != (o.get('m_Crc', 0), o.get('m_BundleSize')):
            bad.append(f'{rel} catalog crc/size {o.get("m_Crc")}/{o.get("m_BundleSize")} file {got[0]}/{got[1]}')
        n += 1
    print(f'prove options={len(opts)} checked={n} crc_zero={zero} mismatch={len(bad)}', *bad[:20], sep='\n')
    return not bad


def targets(rom, ov, a, opts):
    rels = sorted(p.relative_to(ov / a.aa).as_posix() for p in (ov / a.aa).rglob('*.bundle'))
    miss = [r for r in rels if r not in opts]
    if miss:
        sys.exit(f'overlay bundles without a catalog option: {miss[:10]}')
    return rels


def bin_targets(ov, a, slots):
    rels = sorted(p.relative_to(ov / a.aa).as_posix() for p in (ov / a.aa).rglob('*.bundle'))
    miss = [r for r in rels if r not in slots]
    if miss:
        sys.exit(f'overlay bundles without a catalog slot: {miss[:10]}')
    return rels


def patch(a):
    rom, ov, src = paths(a)
    if is_bin(a):  # always from the clean catalog: offsets are fixed, every overlay bundle re-patched
        c0 = (rom / a.aa / a.catalog).read_bytes()
        slots = bin_slots(c0, rom / a.aa)
        new, rep = bin_patch(c0, slots, bin_targets(ov, a, slots), ov / a.aa)
        w_atomic(ov / a.aa / a.catalog, new)
        print(f'patch catalog.bin bundles={len(rep)} -> {ov / a.aa / a.catalog}', *rep, sep='\n')
        return
    cat = Catalog(src.read_text(encoding='utf-8'))
    opts = cat.options()
    changes, rep = {}, []
    for rel in targets(rom, ov, a, opts):
        off, o = opts[rel]
        b = (ov / a.aa / rel).read_bytes()
        vals = {'m_BundleSize': len(b)}
        if o.get('m_Crc'):
            vals['m_Crc'] = bundle_crc(b)
        changes[off] = vals
        rep.append(f'{rel}\tcrc {o.get("m_Crc")} -> {vals.get("m_Crc", 0)}\tsize {o["m_BundleSize"]} -> {len(b)}')
    out = ov / a.aa / a.catalog
    w_atomic(out, patch_text(cat, changes).encode('utf-8'))
    print(f'patch bundles={len(changes)} -> {out}', *rep, sep='\n')


def verify(a):
    rom, ov, _ = paths(a)
    if is_bin(a):  # independent: re-derive slots from clean files, every changed byte must be a target slot
        c0, c1 = (rom / a.aa / a.catalog).read_bytes(), (ov / a.aa / a.catalog).read_bytes()
        slots = bin_slots(c0, rom / a.aa)
        tg = bin_targets(ov, a, slots)
        bad = [] if len(c0) == len(c1) else ['catalog length differs']
        win = {}
        for rel in tg:
            off, on, _, _ = slots[rel]
            b = (ov / a.aa / rel).read_bytes()
            win[off] = struct.pack('<II', bundle_crc(b) if on else 0, len(b))
        if not bad:
            for i in (i for i in range(len(c0)) if c0[i] != c1[i]):
                if not any(o <= i < o + 8 for o in win):
                    bad.append(f'non-target byte differs at {i}')
            bad += [f'slot {o}: {c1[o:o + 8].hex()} != {w.hex()}' for o, w in win.items() if c1[o:o + 8] != w]
        print(f'catalog verify (bin) targets={len(tg)} changed_bytes={sum(x != y for x, y in zip(c0, c1))} '
              f'bad={len(bad)}', *bad[:20], sep='\n')
        return not bad
    c0 = Catalog((rom / a.aa / a.catalog).read_text(encoding='utf-8'))
    c1 = Catalog((ov / a.aa / a.catalog).read_text(encoding='utf-8'))
    bad = [f'top-level field differs: {k}' for k in c0.d if k not in ('m_EntryDataString', 'm_ExtraDataString')
           and c0.d[k] != c1.d.get(k)] + ([] if set(c0.d) == set(c1.d) else ['top-level key set differs'])
    o0, o1 = c0.options(), c1.options()
    tg = set(targets(rom, ov, a, o1))
    d0, d1 = c0.decoded(), c1.decoded()
    if len(d0) != len(d1):
        bad.append('entry count differs')
    iid = c0.d['m_InternalIds']
    for (e0, x0), (e1, x1) in zip(d0, d1):
        rel = iid[e0[0]][len(RUNTIME):] if iid[e0[0]].startswith(RUNTIME) else None
        if e0 != e1:
            bad.append(f'entry fields differ {iid[e0[0]]}')
        elif rel in tg and x0 and x0[0] == 7 and x0[1][1].endswith('AssetBundleRequestOptions'):
            j0, j1 = json.loads(x0[1][2]), json.loads(x1[1][2])
            b = (ov / a.aa / rel).read_bytes()
            want = dict(j0, m_BundleSize=len(b), **({'m_Crc': bundle_crc(b)} if j0.get('m_Crc') else {}))
            if j1 != want or x0[1][:2] != x1[1][:2]:
                bad.append(f'{rel}: options {j1} != expected')
        elif x0 != x1:
            bad.append(f'non-target extra data differs {iid[e0[0]]}')
    src_same = sum(1 for r in tg if o0[r][1] == o1[r][1])
    print(f'catalog verify entries={len(d1)} targets={len(tg)} targets_unchanged={src_same} bad={len(bad)}',
          *bad[:20], sep='\n')
    return not bad


def selftest():
    import tempfile
    # UnityFS with two stored blocks (compression 0): CRC covers the concatenated block data only
    data = [b'hello ', b'world' * 30]
    bi = b'\0' * 16 + struct.pack('>i', 2) + b''.join(struct.pack('>IIH', len(x), len(x), 0) for x in data) + \
        struct.pack('>i', 0)
    hdr = b'UnityFS\0' + struct.pack('>I', 6) + b'5.x.x\0' + b'2023.2.4f1\0'
    fs = hdr + struct.pack('>qIII', 0, len(bi), len(bi), 0x40) + bi + b''.join(data)
    assert bundle_crc(fs) == zlib.crc32(b''.join(data))
    # catalog: two bundle options (one CRC 0) + an ascii object; growing one JSON shifts later offsets only

    def jo(js):
        a, c = b'Unity.ResourceManager', b'UnityEngine.ResourceManagement.ResourceProviders.AssetBundleRequestOptions'
        e = js.encode('utf-16-le')
        return bytes([7, len(a)]) + a + bytes([len(c)]) + c + struct.pack('<i', len(e)) + e

    def mk(o1, o2):
        """catalog text: bundle a (o1), ascii object, bundle b (o2), one entry without data."""
        s = b'\0' + struct.pack('<i', 3) + b'abc'
        ents = [[0, 0, -1, 0, 0, 0, 0], [1, 0, -1, 0, len(o1), 1, 0], [2, 0, -1, 0, len(o1) + len(s), 2, 0],
                [3, 1, -1, 0, -1, 3, 0]]
        return json.dumps({'m_LocatorId': 'L', 'm_InternalIds': [RUNTIME + 'S/a.bundle', 'k', RUNTIME + 'S/b.bundle', 'x'],
                           'm_EntryDataString': base64.b64encode(struct.pack('<i', 4) + b''.join(
                               struct.pack('<7i', *e) for e in ents)).decode(),
                           'm_ExtraDataString': base64.b64encode(o1 + s + o2).decode(), 'z': [1, 2]},
                          separators=(',', ':'))
    cat = Catalog(mk(jo('{"m_Crc":5,"m_BundleSize":9,"x":1}'), jo('{"m_Crc":0,"m_BundleSize":7}')))
    assert set(cat.options()) == {'S/a.bundle', 'S/b.bundle'}
    new = Catalog(patch_text(cat, {0: {'m_Crc': 4294967295, 'm_BundleSize': 123456}}))
    assert new.options()['S/a.bundle'][1] == {'m_Crc': 4294967295, 'm_BundleSize': 123456, 'x': 1}
    assert new.options()['S/b.bundle'][1] == {'m_Crc': 0, 'm_BundleSize': 7}
    assert [x for _, x in new.decoded()][1:] == [x for _, x in cat.decoded()][1:]
    assert new.entries[1][4] - cat.entries[1][4] == 2 * (len('4294967295123456') - 2) and new.d['z'] == [1, 2]
    assert new.text.startswith('{"m_LocatorId":"L"') and new.text.endswith('"z":[1,2]}')
    with tempfile.TemporaryDirectory() as t:  # end to end: prove / patch / verify on files
        rom, ov = Path(t, 'rom'), Path(t, 'b')
        for r in ('S/a.bundle', 'S/b.bundle'):
            w_atomic(rom / 'aa' / r, fs)
        w_atomic(rom / 'aa' / 'catalog.json', mk(jo(f'{{"m_Crc":{zlib.crc32(b"".join(data))},"m_BundleSize":{len(fs)},'
                                                    f'"x":1}}'), jo(f'{{"m_Crc":0,"m_BundleSize":{len(fs)}}}')))
        ns = argparse.Namespace(romfs=str(rom), overlay=str(ov), aa='aa', catalog='catalog.json')
        assert prove(ns)
        data2 = [b'HELLO ', b'world' * 300]
        bi2 = bi[:16] + struct.pack('>i', 2) + b''.join(struct.pack('>IIH', len(x), len(x), 0) for x in data2) + bi[-4:]
        w_atomic(ov / 'romfs' / 'aa' / 'S/a.bundle', hdr + struct.pack('>qIII', 0, len(bi2), len(bi2), 0x40) + bi2 + b''.join(data2))
        patch(ns)
        assert verify(ns)
        assert Catalog((ov / 'romfs/aa/catalog.json').read_text()).options()['S/a.bundle'][1]['m_Crc'] == zlib.crc32(b''.join(data2))
    with tempfile.TemporaryDirectory() as t:  # 2.x catalog.bin: CRC-on slot patched in place, CRC-off slot keeps 0
        rom, ov = Path(t, 'rom'), Path(t, 'b')
        fs_b = hdr + struct.pack('>qIII', 0, len(bi), len(bi), 0x40) + bi + b''.join(data) + b'\0'  # size differs
        w_atomic(rom / 'aa' / 'S/a.bundle', fs)
        w_atomic(rom / 'aa' / 'S/b.bundle', fs_b)
        crc = zlib.crc32(b''.join(data))
        cat0 = b'HDR!' + struct.pack('<II', crc, len(fs)) + b'pad.' + struct.pack('<II', 0, len(fs_b)) + b'tail'
        w_atomic(rom / 'aa' / 'catalog.bin', cat0)
        ns = argparse.Namespace(romfs=str(rom), overlay=str(ov), aa='aa', catalog=None)
        assert prove(ns) and ns.catalog == 'catalog.bin'
        a2 = hdr + struct.pack('>qIII', 0, len(bi2), len(bi2), 0x40) + bi2 + b''.join(data2)
        w_atomic(ov / 'romfs' / 'aa' / 'S/a.bundle', a2)
        w_atomic(ov / 'romfs' / 'aa' / 'S/b.bundle', fs_b + b'xx')
        patch(ns)
        assert verify(ns)
        got = (ov / 'romfs/aa/catalog.bin').read_bytes()
        assert got == b'HDR!' + struct.pack('<II', zlib.crc32(b''.join(data2)), len(a2)) + b'pad.' + \
            struct.pack('<II', 0, len(fs_b) + 2) + b'tail'
        w_atomic(ov / 'romfs/aa/catalog.bin', got[:-1] + b'X')  # a non-slot byte change must fail verify
        assert not verify(ns)
        w_atomic(rom / 'aa' / 'catalog.bin', cat0 + struct.pack('<II', crc, len(fs)))  # ambiguous pair: fail closed
        try:
            prove(argparse.Namespace(romfs=str(rom), overlay=None, aa='aa', catalog='catalog.bin'))
            raise AssertionError('ambiguous slot accepted')
        except SystemExit:
            pass
    print('aa_catalog selftest OK')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['prove', 'patch', 'verify', 'selftest'])
    ap.add_argument('--romfs')
    ap.add_argument('--overlay')
    ap.add_argument('--aa', default='Data/StreamingAssets/aa')
    ap.add_argument('--catalog', default=None, help='default: catalog.json if present, else catalog.bin')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        return selftest()
    return 0 if {'prove': prove, 'patch': patch, 'verify': verify}[a.cmd](a) in (None, True) else 1


if __name__ == '__main__':
    sys.exit(main())
