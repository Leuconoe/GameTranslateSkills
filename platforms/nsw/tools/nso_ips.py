"""Build an Atmosphere/Eden exefs IPS32 patch for an NSW NSO (`exefs/main`) with original-byte guards.

Typical use: bypass a game-side name/text validator that rejects Hangul typed on the Switch software keyboard
(e.g. a kana-only branch in an IL2CPP `TextChecker.CheckText`), without rewriting or recompressing the NSO.
Finding the address is manual (Il2CppDumper method pointer -> disassemble the decompressed .text); this tool only
turns verified `address:original:patched` triples into a reproducible patch + JSON report, and refuses on any
guard mismatch (so it never applies to a different game build).

  python -I nso_ips.py build <main> --patch ADDR:ORIG_HEX:NEW_HEX [--patch ...] --out-dir <dir> [--note TEXT]
  python -I nso_ips.py selftest

ADDR = module (virtual) address as in Il2CppDumper / a disassembler with the NSO loaded at 0 (any segment).
IPS record offset = 0x100 (NSO header) + ADDR. File name = module ID (NSO 0x40..0x60) without trailing zero bytes;
install as `atmosphere/exefs_patches/<name>/<ID>.ips` (hardware) or `<load>/<TID>/<mod>/exefs/<ID>.ips` (Eden).
A patch built from the base `main` does not apply to an update's `main` (different module ID): use the build the game runs.
"""
import hashlib, json, struct, sys
from pathlib import Path

NSO_HEADER = 0x100


class Nso:
    """Minimal NSO0 reader: three segments (LZ4-decompressed when flagged) at their module addresses."""

    def __init__(self, data):
        self.raw = bytes(data)
        if self.raw[:4] != b'NSO0':
            raise ValueError('not an NSO0 image')
        fl = struct.unpack_from('<I', self.raw, 0xC)[0]
        self.segs, self.mem = [], []
        for i in range(3):
            fo, mo, sz = struct.unpack_from('<III', self.raw, 0x10 + i * 0x10)
            csz = struct.unpack_from('<I', self.raw, 0x60 + i * 4)[0]
            d = self.raw[fo:fo + csz]
            if fl & (1 << i):
                import lz4.block
                d = lz4.block.decompress(d, uncompressed_size=sz)
            if len(d) != sz:
                raise ValueError(f'segment {i} size mismatch')
            self.segs.append(bytes(d))
            self.mem.append(mo)

    def seg_of(self, a):
        for i in range(3):
            if self.mem[i] <= a < self.mem[i] + len(self.segs[i]):
                return i, a - self.mem[i]
        return None, None

    def get(self, a, n):
        i, o = self.seg_of(a)
        return self.segs[i][o:o + n]


def module_id(raw):
    return raw[0x40:0x60].rstrip(b'\0').hex().upper()


def parse_patch(spec):
    a, o, n = spec.split(':')
    a, o, n = int(a, 16), bytes.fromhex(o), bytes.fromhex(n)
    if not o or len(o) != len(n):
        raise ValueError(f'{spec}: original and patched bytes must be non-empty and the same length')
    return a, o, n


def ips32(records):
    out = bytearray(b'IPS32')
    for off, data in sorted(records):
        if off == 0x45454F46 or not 0 <= off <= 0xFFFFFFFF or not 0 < len(data) <= 0xFFFF:
            raise ValueError(f'IPS32 record out of range: {off:#x} len {len(data)}')
        out += struct.pack('>IH', off, len(data)) + data
    return bytes(out + b'EEOF')


def apply_ips32(image, ips):
    """Apply an IPS32 to a mapped image (header + segments), as the loader does; used for read-back checks."""
    assert ips[:5] == b'IPS32' and ips[-4:] == b'EEOF', 'not IPS32'
    img, p = bytearray(image), 5
    while p < len(ips) - 4:
        off, n = struct.unpack_from('>IH', ips, p)
        img[off:off + n] = ips[p + 6:p + 6 + n]
        p += 6 + n
    return bytes(img)


def mapped(nso):
    """NSO header + segments placed at their module addresses (what IPS offsets index)."""
    end = max(m + len(s) for m, s in zip(nso.mem, nso.segs))
    img = bytearray(NSO_HEADER + end)
    img[:NSO_HEADER] = nso.raw[:NSO_HEADER]
    for m, s in zip(nso.mem, nso.segs):
        img[NSO_HEADER + m:NSO_HEADER + m + len(s)] = s
    return bytes(img)


def build(main_bytes, specs, note=''):
    nso = Nso(main_bytes)
    records, rows = [], []
    for a, orig, new in specs:
        seg, _ = nso.seg_of(a)
        if seg is None or nso.seg_of(a + len(orig) - 1)[0] != seg:
            raise ValueError(f'{a:#x}: outside one NSO segment')
        found = nso.get(a, len(orig))
        if found != orig:
            raise ValueError(f'guard mismatch at {a:#x}: expected {orig.hex()}, found {found.hex()}')
        records.append((NSO_HEADER + a, new))
        rows.append({'address': f'{a:#x}', 'segment': ['text', 'rodata', 'data'][seg], 'ips_offset': f'{NSO_HEADER + a:#x}',
                     'original': orig.hex().upper(), 'patched': new.hex().upper()})
    ips = ips32(records)
    before = mapped(nso)
    after = apply_ips32(before, ips)
    for a, orig, new in specs:  # read-back: only the patched bytes changed
        o = NSO_HEADER + a
        assert after[o:o + len(new)] == new
    changed = sum(x != y for x, y in zip(before, after))
    assert changed <= sum(len(n) for _, _, n in specs)
    mid = module_id(nso.raw)
    report = {'source_sha256': hashlib.sha256(main_bytes).hexdigest().upper(), 'module_id': mid,
              'ips_name': f'{mid}.ips', 'ips_sha256': hashlib.sha256(ips).hexdigest().upper(), 'ips_size': len(ips),
              'format': 'IPS32', 'nso_header': f'{NSO_HEADER:#x}', 'patches': rows, 'changed_bytes': changed,
              'note': note, 'verification': 'PASS_GUARD_AND_READBACK'}
    return ips, report


def main(argv):
    if not argv or argv[0] not in ('build', 'selftest'):
        print(__doc__)
        return 2
    if argv[0] == 'selftest':
        return selftest()
    import argparse
    ap = argparse.ArgumentParser(prog='nso_ips.py build')
    ap.add_argument('main', type=Path)
    ap.add_argument('--patch', action='append', required=True, help='ADDR:ORIG_HEX:NEW_HEX (repeatable)')
    ap.add_argument('--out-dir', type=Path, required=True)
    ap.add_argument('--note', default='')
    a = ap.parse_args(argv[1:])
    ips, report = build(a.main.read_bytes(), [parse_patch(s) for s in a.patch], a.note)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    (a.out_dir / report['ips_name']).write_bytes(ips)
    (a.out_dir / (report['module_id'] + '.json')).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _fake_nso(text, rodata=b'RO\0\0', data=b'DA\0\0', mid=bytes.fromhex('35DB01485C02B29E0BD77E34475DB138')):
    """Uncompressed NSO0 (flags 0) with the given segments laid out back to back in memory."""
    h = bytearray(NSO_HEADER)
    h[:4] = b'NSO0'
    segs, foff, moff = [text, rodata, data], NSO_HEADER, 0
    for i, s in enumerate(segs):
        struct.pack_into('<III', h, 0x10 + i * 0x10, foff, moff, len(s))
        struct.pack_into('<I', h, 0x60 + i * 4, len(s))
        foff += len(s)
        moff += len(s)
    h[0x40:0x40 + len(mid)] = mid
    return bytes(h) + b''.join(segs)


def selftest():
    nop, tbz = bytes.fromhex('1f2003d5'), bytes.fromhex('e0010036')
    text = bytearray(0x40)
    text[0x3C:0x40] = tbz
    nso = _fake_nso(bytes(text))
    ips, rep = build(nso, [parse_patch('3c:E0010036:1F2003D5')])
    # Same record layout as the verified Kirameki Nurse Diary 1.0.2 patch (offset 0x100 + vaddr, 4-byte nop).
    assert ips == b'IPS32' + bytes.fromhex('0000013C0004') + nop + b'EEOF', ips.hex()
    assert rep['ips_name'] == '35DB01485C02B29E0BD77E34475DB138.ips' and rep['changed_bytes'] == 4
    assert rep['patches'][0]['segment'] == 'text'
    # rodata patch + two records sorted by offset
    ips2, rep2 = build(nso, [parse_patch('41:4F:58'), parse_patch('3c:E0010036:1F2003D5')])
    assert ips2.index(bytes.fromhex('0000013C')) < ips2.index(bytes.fromhex('00000141')) and rep2['changed_bytes'] == 5
    # module id: trailing zero bytes trimmed, but a trailing zero nibble is kept (...30 stays ...30)
    assert module_id(_fake_nso(bytes(text), mid=bytes.fromhex('AB30'))) == 'AB30'
    for bad, why in (('3c:E0010037:1F2003D5', 'guard mismatch'), ('3c:E001:1F2003D5', 'same length'),
                     ('3e:E0010036:1F2003D5', 'segment')):
        try:
            build(nso, [parse_patch(bad)])
            raise AssertionError(f'{bad} accepted')
        except ValueError as e:
            assert why in str(e), e
    print('nso_ips selftest ok')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
