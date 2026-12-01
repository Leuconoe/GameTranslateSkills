"""Generic NSW exefs NSO string-literal extractor / patcher (engine-independent).

Finds NUL-terminated CJK string literals in the non-text segments of an NSO (`exefs/main`) that the code actually
references: ADRP+ADD / ADR targets in .text and R_AARCH64_RELATIVE / DT_RELR addends (pointer tables). Each row's slot runs from
its referenced start to its NUL, cut short at any other referenced address inside it (linker tail-merged suffixes stay
byte-identical). A translation is written in place (same start, NUL padding). A pointer-only row (refs `c0p<n>`) whose
translation does not fit is moved into a `donor` row's slot (rows the title marks as never shown, e.g. developer error
messages) and every R_AARCH64_RELATIVE addend (+ the stored qword) that pointed at it is repointed; code-referenced rows
must fit. Output = uncompressed NSO (flags 0, segment hashes recomputed, build ID and segment sizes unchanged).
32-bit (A32) modules (npdm is_64bit = 0, e.g. Compile Heart Neptunia Re;Birth ports) are detected from the Elf32
dynamic table: pointers = R_ARM_RELATIVE (DT_REL, implicit addend = the stored word), code refs = `LDR Rd, [PC, #imm]`
literal + `ADD Rd, PC, Rd` (target = literal + ADD address + 8). Fixed-stride inline string arrays (char[N] tables
in .data: base referenced, every element = string + NUL padding to the stride, >= 4 elements) give element rows
with cap = stride and note `array@BASE+STRIDE` (in place only).

  python -I nso_strings.py extract <main> <table.tsv> [--enc utf32|utf16|utf8|cp932]
  python -I nso_strings.py apply   <main> <table.tsv> <out main>      # rows with non-empty `ko` are written
  python -I nso_strings.py verify  <main> <patched main> <table.tsv>  # read-back + re-extract == table, no stray bytes
  python -I nso_strings.py selftest <main> [--enc ...]                # identity, mutation and relocation round trips

TSV columns: addr (hex, module address), seg, enc, cap (bytes incl. NUL), refs (c<code>p<ptr>), ja, ko, notes
(`;`-separated: `tail_shared@ADDR` from extract, `donor` set by the title, `manual` = a row the title adds for an
in-place literal whose reference the extractor cannot see; verify skips only its re-extract). Text escapes: \\ \n \r \t.
Fail-closed: `ja` must match the source bytes; a donor row must have no `ko`.
"""
import hashlib, re, struct, sys

ENC = {'utf32': (4, 'utf-32-le'), 'utf16': (2, 'utf-16-le'), 'utf8': (1, 'utf-8'), 'cp932': (1, 'cp932')}
CJK = re.compile('[\u3040-\u30ff\u3400-\u9fff\uff01-\uff9f\u3000-\u303f\uac00-\ud7a3]')
ARRAYS = False  # inline string arrays: always for A32 modules; --arrays enables them for AArch64
COLS = ['addr', 'seg', 'enc', 'cap', 'refs', 'ja', 'ko', 'notes']


def esc(s):
    return s.replace('\\', '\\\\').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')


def unesc(s):
    return re.sub(r'\\(.)', lambda m: {'n': '\n', 'r': '\r', 't': '\t', '\\': '\\'}[m.group(1)], s)


def flags(r):
    return r.get('notes', '').split(';')


class Nso:
    def __init__(self, data):
        self.raw = bytes(data)
        assert self.raw[:4] == b'NSO0', 'not an NSO'
        fl = struct.unpack_from('<I', self.raw, 0xC)[0]
        self.segs, self.mem = [], []
        for i in range(3):
            fo, mo, sz = struct.unpack_from('<III', self.raw, 0x10 + i * 0x10)
            csz = struct.unpack_from('<I', self.raw, 0x60 + i * 4)[0]
            d = self.raw[fo:fo + csz]
            if fl & (1 << i):
                import lz4.block
                d = lz4.block.decompress(d, uncompressed_size=sz)
            assert len(d) == sz, f'segment {i} size'
            self.segs.append(bytearray(d))
            self.mem.append(mo)
        self.arm32 = self._dyn(4) is not None and self._dyn(8) is None
        self.pw = 4 if self.arm32 else 8  # pointer width

    def seg_of(self, a):
        for i in range(3):
            if self.mem[i] <= a < self.mem[i] + len(self.segs[i]):
                return i, a - self.mem[i]
        return None, None

    def put(self, a, b):
        i, o = self.seg_of(a)
        self.segs[i][o:o + len(b)] = b

    def get(self, a, n):
        i, o = self.seg_of(a)
        return bytes(self.segs[i][o:o + n])

    def save(self):
        """uncompressed NSO, compression/hash-check flags cleared, segment hashes recomputed."""
        h = bytearray(self.raw[:0x100])
        struct.pack_into('<I', h, 0xC, 0)
        off = 0x100
        for i, d in enumerate(self.segs):
            struct.pack_into('<I', h, 0x10 + i * 0x10, off)
            struct.pack_into('<I', h, 0x60 + i * 4, len(d))
            h[0xA0 + i * 0x20:0xC0 + i * 0x20] = hashlib.sha256(d).digest()
            off += len(d)
        return bytes(h) + b''.join(bytes(d) for d in self.segs)

    def _dyn(self, w):
        """{tag: value} of the dynamic table read with w-byte words, or None if it does not look valid."""
        tx = self.segs[0]
        mod0 = struct.unpack_from('<I', tx, 4)[0]
        if self.seg_of(mod0)[0] is None or self.get(mod0, 4) != b'MOD0':
            return None
        o = mod0 + struct.unpack('<i', self.get(mod0 + 4, 4))[0]
        end = self.mem[2] + len(self.segs[2])
        tags = {}
        for _ in range(256):
            if self.seg_of(o)[0] is None:
                return None
            t, v = struct.unpack('<qQ' if w == 8 else '<iI', self.get(o, 2 * w))
            o += 2 * w
            if t == 0:
                return tags if all(k in tags and 0 < tags[k] < end for k in (5, 6)) else None
            tags.setdefault(t, v)
        return None

    def relocs(self):
        """[(entry address, target slot offset, addend)] for every R_AARCH64_RELATIVE in .rela.dyn, then every DT_RELR
        slot (entry None: the addend is the slot's own qword)."""
        if self.arm32:  # Elf32 DT_REL R_ARM_RELATIVE: (None, slot, stored word)
            t = self._dyn(4)
            out = []
            for k in range(t.get(18, 0) // 8):
                off, info = struct.unpack('<II', self.get(t[17] + k * 8, 8))
                if info & 0xff == 23:
                    out.append((None, off, struct.unpack('<I', self.get(off, 4))[0]))
            return out
        tx = self.segs[0]
        mod0 = struct.unpack_from('<I', tx, 4)[0]
        if self.seg_of(mod0)[0] is None or self.get(mod0, 4) != b'MOD0':  # MOD0 may sit past .text (in .rodata)
            return []
        o = mod0 + struct.unpack('<i', self.get(mod0 + 4, 4))[0]
        tags = {}
        while True:
            t, v = struct.unpack('<qQ', self.get(o, 16))
            o += 16
            if t == 0:
                break
            tags.setdefault(t, v)
        out = []
        for k in range(tags.get(8, 0) // 24):  # DT_RELASZ
            e = tags[7] + k * 24  # DT_RELA
            off, info, add = struct.unpack('<QQq', self.get(e, 24))
            if info & 0xffffffff == 0x403:
                out.append((e, off, add))
        base = 0
        for k in range(tags.get(0x23, 0) // 8):  # DT_RELRSZ / DT_RELR: address entry, then 63-slot bitmaps
            w = struct.unpack('<Q', self.get(tags[0x24] + k * 8, 8))[0]
            slots = [w] if not w & 1 else [base + b * 8 for b in range(63) if w >> (b + 1) & 1]
            base = w + 8 if not w & 1 else base + 63 * 8
            out += [(None, s, struct.unpack('<q', self.get(s, 8))[0]) for s in slots]
        return out

    def refs(self):
        """{target: [code refs]}, {target: [pointer slots]}."""
        code, ptr = {}, {}
        tx = self.segs[0]
        ws = struct.unpack_from(f'<{len(tx) // 4}I', tx)
        adrp = {}
        for k, w in enumerate(ws if self.arm32 else ()):  # A32: LDR Rd,[PC,#+-imm] then ADD Rd, PC, Rd (or Rd, Rd, PC)
            if w & 0x0f7f0000 != 0x051f0000 or w >> 28 == 0xf:
                continue
            rd, la = (w >> 12) & 15, k * 4 + 8 + (w & 0xfff if w & 0x800000 else -(w & 0xfff))
            if rd == 15 or la % 4 or not 0 <= la < len(tx):
                continue
            for j in range(k + 1, min(k + 16, len(ws))):
                w2 = ws[j]
                if w2 >> 28 != 0xf and w2 & 0x0ff00ff0 == 0x00800000 and (w2 >> 12) & 15 == rd and \
                        {(w2 >> 16) & 15, w2 & 15} == {15, rd}:
                    code.setdefault((ws[la // 4] + self.mem[0] + j * 4 + 8) & 0xffffffff, []).append(self.mem[0] + k * 4)
                    break
                if (w2 >> 12) & 15 == rd and w2 & 0x0c100000 != 0x04000000:  # rd overwritten (not a store)
                    break
        for k, w in enumerate(() if self.arm32 else ws):
            pc = self.mem[0] + k * 4
            if w & 0x1f000000 == 0x10000000:  # ADR / ADRP
                imm = ((w >> 29) & 3) | (((w >> 5) & 0x7ffff) << 2)
                if imm & (1 << 20):
                    imm -= 1 << 21
                if w & 0x80000000:
                    adrp[w & 31] = ((pc & ~0xfff) + (imm << 12), k)
                else:
                    code.setdefault(pc + imm, []).append(pc)
                    adrp.pop(w & 31, None)
            elif w & 0xffc00000 == 0x91000000:  # ADD Xd, Xn, #imm12 (no shift)
                rn = (w >> 5) & 31
                if rn in adrp and k - adrp[rn][1] < 32:
                    code.setdefault(adrp[rn][0] + ((w >> 10) & 0xfff), []).append(pc)
                adrp.pop(w & 31, None)  # Xd now holds a full address (or junk), not a page base
            elif not ((w & 0x0a000000 == 0x08000000 and not w & 0x00400000)  # stores do not write Rt
                      or w & 0x1c000000 == 0x14000000):  # branches
                adrp.pop(w & 31, None)  # ponytail: assumes bits 0-4 = written reg; misses LDP Rt2 / pre-index Rn writes
        for _, off, add in self.relocs():
            ptr.setdefault(add, []).append(off)
        return code, ptr

    def read(self, a, enc, limit=1 << 16):
        """(text, end address of NUL) or (None, None) for a non-string."""
        unit, codec = ENC[enc]
        i, o = self.seg_of(a)
        if i is None or i == 0 or o % unit:
            return None, None
        seg, e = self.segs[i], o
        z = b'\0' * unit
        while e + unit <= len(seg) and seg[e:e + unit] != z:
            e += unit
            if e - o > limit:
                return None, None
        if e + unit > len(seg):
            return None, None
        try:
            s = bytes(seg[o:e]).decode(codec)
        except UnicodeDecodeError:
            return None, None
        if any(ord(c) < 0x20 and c not in '\n\r\t' for c in s):
            return None, None
        return s, self.mem[i] + e


def extract_rows(nso, enc='utf32'):
    import bisect
    code, ptr = nso.refs()
    unit = ENC[enc][0]
    targets = sorted(t for t in set(code) | set(ptr) if nso.seg_of(t)[0] not in (None, 0))
    rows = []
    arr = arrays(nso, targets, enc) if nso.arm32 or ARRAYS else {}
    tset = set(targets)
    for t, (base, stride) in sorted(arr.items()):
        s, _ = nso.read(t, enc)
        if t not in tset and s and CJK.search(s):
            rows.append(dict(addr=f'{t:X}', seg=str(nso.seg_of(t)[0]), enc=enc, cap=str(stride), refs='c0p0', ja=esc(s),
                             ko='', notes=f'array@{base:X}+{stride:X}'))
    for t in targets:
        s, e = nso.read(t, enc)
        if not s or not CJK.search(s):
            continue
        if t in arr and not any(t < u < t + arr[t][1] for u in targets):  # referenced element: slot = stride
            rows.append(dict(addr=f'{t:X}', seg=str(nso.seg_of(t)[0]), enc=enc, cap=str(arr[t][1]),
                             refs=f'c{len(code.get(t, []))}p{len(ptr.get(t, []))}', ja=esc(s), ko='',
                             notes=f'array@{arr[t][0]:X}+{arr[t][1]:X}'))
            continue
        # slot ends at the first other referenced address inside the string (shared tail) or at the NUL
        j = bisect.bisect_right(targets, t)
        cut = targets[j] if j < len(targets) and targets[j] <= e else None
        notes = ''
        if cut is not None:  # usable = bytes before the shared tail (text + NUL must fit there)
            s = nso.get(t, cut - t).decode(ENC[enc][1])
            cap, notes = cut - t, f'tail_shared@{cut:X}'
        else:
            cap = e - t + unit
        rows.append(dict(addr=f'{t:X}', seg=str(nso.seg_of(t)[0]), enc=enc, cap=str(cap),
                         refs=f'c{len(code.get(t, []))}p{len(ptr.get(t, []))}', ja=esc(s), ko='', notes=notes))
    return sorted(rows, key=lambda r: int(r['addr'], 16))


def arrays(nso, targets, enc, min_n=4):
    """{element addr: (base, stride)} for fixed-stride inline string arrays whose base is a referenced target in a
    writable/read-only data segment: stride = distance from the base to the first non-zero byte after its NUL;
    every element must be a NUL-terminated string (or all zero) followed only by zeros up to the next element."""
    out = {}
    unit = ENC[enc][0]
    z = b'\0' * unit
    for t in targets:
        i, o = nso.seg_of(t)
        if i in (None, 0) or t in out:
            continue
        seg = nso.segs[i]
        s, e = nso.read(t, enc)
        if s is None:
            continue
        q = e - nso.mem[i]
        while q < len(seg) and q - o <= 0x2000 and seg[q] == 0:
            q += 1
        stride = q - o
        if q >= len(seg) or stride % 4 or stride < 8 or stride > 0x2000:
            continue
        els = []
        while o + (len(els) + 1) * stride <= len(seg):
            b = bytes(seg[o + len(els) * stride:o + (len(els) + 1) * stride])
            n = next((k for k in range(0, len(b), unit) if b[k:k + unit] == z), None)
            if n is None or b[n:].strip(b'\0') or (n and nso.read(t + len(els) * stride, enc)[0] is None):
                break
            els.append(t + len(els) * stride)
        while els and not nso.get(els[-1], 1)[0]:  # trailing all-zero elements are not part of the table
            els.pop()
        if len(els) >= min_n:
            for a in els:
                out.setdefault(a, (t, stride))
    return out


def apply_rows(nso, rows):
    """write rows with non-empty ko; returns (in-place [(addr, cap)], moved {old addr: new addr}).
    Free pool = donor slots + slots of rows that move + the slack after each in-place text's NUL; adjacent free
    ranges merge, and moving rows are placed largest first (best fit)."""
    free, inplace, movers = [], [], []
    for r in rows:
        a, cap = int(r['addr'], 16), int(r['cap'])
        unit, codec = ENC[r['enc']]
        ja = unesc(r['ja']).encode(codec)
        assert nso.get(a, len(ja)) == ja, f'{r["addr"]}: source text mismatch'
        if 'donor' in flags(r):
            assert not r.get('ko') and not r['notes'].startswith('tail_shared'), f'{r["addr"]}: bad donor'
            free.append((a, a + cap))
        if not r.get('ko'):
            continue
        nb = unesc(r['ko']).encode(codec)
        assert len(nb) % unit == 0
        if len(nb) + unit <= cap:
            nso.put(a, nb + b'\0' * (cap - len(nb)))  # a shared tail starts at a + cap and stays untouched
            inplace.append((a, cap))
            s = -(-(a + len(nb) + unit) // 4) * 4
            if not r['notes'].startswith(('tail_shared', 'array@')) and s < a + cap:  # array padding stays zero
                free.append((s, a + cap))
            continue
        assert r['refs'].startswith('c0') and not r['refs'].endswith('p0'), \
            f'{r["addr"]}: {len(nb) + unit} B > cap {cap} and code-referenced (cannot move)'
        assert not r['notes'].startswith('tail_shared'), f'{r["addr"]}: shared tail cannot move'
        movers.append((r, a, nb, -(-(len(nb) + unit) // 4) * 4))
        free.append((a, a + cap))
    pool = []
    for s, e in sorted(free):
        if pool and s <= pool[-1][1] and nso.seg_of(s)[0] == nso.seg_of(pool[-1][0])[0]:
            pool[-1][1] = max(pool[-1][1], e)
        else:
            pool.append([s, e])
    moved = {}
    relocs = nso.relocs() if movers else []
    for r, a, nb, need in sorted(movers, key=lambda m: -m[3]):
        fit = [p for p in pool if p[1] - p[0] >= need]
        assert fit, f'{r["addr"]}: {need} B does not fit its slot ({r["cap"]} B) nor any free range ' \
                    f'(largest {max((p[1] - p[0] for p in pool), default=0)} B)'
        p = min(fit, key=lambda p: p[1] - p[0])
        new = p[0]
        p[0] += need
        nso.put(new, nb + b'\0' * (need - len(nb)))
        if new == a:  # grew into the free range right after its own slot
            inplace.append((a, need))
            continue
        hit = 0
        for e, off, add in relocs:
            if add == a:
                if e is not None:  # RELA entry addend (RELR keeps it in the slot below)
                    nso.put(e + 16, struct.pack('<q', new))
                pk = '<Q' if nso.pw == 8 else '<I'
                if nso.get(off, nso.pw) == struct.pack(pk, a):
                    nso.put(off, struct.pack(pk, new))
                hit += 1
        assert hit == int(r['refs'].split('p')[1]), f'{r["addr"]}: relocation count'
        moved[a] = new
    return inplace, moved


def load_tsv(p):  # plain TSV: fields never hold raw TAB/LF (escaped), quotes are literal
    lines = open(p, encoding='utf-8', newline='').read().split('\n')
    head = lines[0].rstrip('\r').split('\t')
    return [dict(zip(head, l.rstrip('\r').split('\t'))) for l in lines[1:] if l.strip()]


def save_tsv(p, rows):
    with open(p, 'w', encoding='utf-8', newline='') as f:
        f.write('\t'.join(COLS) + '\n')
        for r in rows:
            f.write('\t'.join(r.get(k, '') for k in COLS) + '\n')


def verify(src, dst, rows):
    """read every row back through its (possibly moved) pointer, re-extract the patched NSO, and prove that no byte
    changed outside translated slots, donor slots and the repointed relocation addends/qwords."""
    a, b = Nso(src), Nso(dst)
    assert a.raw[0x40:0x60] == b.raw[0x40:0x60], 'build id changed'
    assert [len(s) for s in a.segs] == [len(s) for s in b.segs], 'segment size changed'
    byaddr = {int(r['addr'], 16): r for r in rows}
    donors = [(int(r['addr'], 16), int(r['cap'])) for r in rows if 'donor' in flags(r)]
    allowed = [(int(r['addr'], 16), int(r['cap'])) for r in rows if r['ko']] + donors
    moved = {}
    for (e, off, x), (e2, off2, y) in zip(a.relocs(), b.relocs()):
        assert (e, off) == (e2, off2), 'relocation table reordered'
        if x != y:
            assert x in byaddr and byaddr[x]['ko'], f'{x:X}: repointed but not translated'
            assert any(d <= y < d + n for d, n in allowed), f'{x:X}: moved outside the free pool'
            assert moved.setdefault(x, y) == y
            allowed += [(off, a.pw)] + ([(e + 16, 8)] if e is not None else [])
    again = {}  # one table may mix encodings (Re;Birth2 main: UTF-8 UI strings + cp932 dialog strings)
    for enc in sorted({r['enc'] for r in rows}):
        again.update({int(x['addr'], 16): x for x in extract_rows(b, enc)})
    dstart = {d for d, _ in donors}
    for r in rows:
        ad = int(r['addr'], 16)
        if 'donor' in flags(r):
            continue
        want = unesc(r['ko'] or r['ja'])
        got = b.read(moved.get(ad, ad), r['enc'])[0] or ''
        if r['notes'].startswith('tail_shared') and not r['ko']:
            got = got[:len(want)]
        assert got == want, f'{r["addr"]}: read-back {got!r} != {want!r}'
        # re-extract finds it; a cut is only allowed at a donor's (developer-only) referenced start. A `manual` row
        # (added by the title for a literal whose reference pattern the extractor does not know; in place only) is
        # proven by the read-back above and the byte mask below.
        if r['ko'] and 'manual' not in flags(r):
            ag = again.get(moved.get(ad, ad))
            assert ag and (ag['ja'] == r['ko'] or int(ag['notes'].split('@')[1], 16) in dstart), \
                f'{r["addr"]}: re-extract mismatch'
    changed = 0
    for i in range(3):
        sa, sb = a.segs[i], b.segs[i]
        mask = bytearray(len(sa))
        for ad, n in allowed:
            j, o = a.seg_of(ad)
            if j == i:
                mask[o:o + n] = b'\1' * n
        for k in (k for k in range(len(sa)) if sa[k] != sb[k]) if sa != sb else ():
            assert mask[k], f'segment {i}: byte changed outside allowed ranges at +{k:X}'
            changed += 1
    return changed, len(allowed), moved


def main(argv):
    cmd = argv[1]
    enc = argv[argv.index('--enc') + 1] if '--enc' in argv else 'utf32'
    global ARRAYS
    ARRAYS = '--arrays' in argv
    if cmd == 'extract':
        rows = extract_rows(Nso(open(argv[2], 'rb').read()), enc)
        save_tsv(argv[3], rows)
        print(f'rows {len(rows)} -> {argv[3]}')
    elif cmd == 'apply':
        nso, rows = Nso(open(argv[2], 'rb').read()), load_tsv(argv[3])
        inplace, moved = apply_rows(nso, rows)
        open(argv[4], 'wb').write(nso.save())
        print(f'written {len(inplace)} in place, {len(moved)} moved into donor slots -> {argv[4]}')
    elif cmd == 'verify':
        rows = load_tsv(argv[4])
        changed, n, moved = verify(open(argv[2], 'rb').read(), open(argv[3], 'rb').read(), rows)
        print(f'verify PASS: {sum(1 for r in rows if r["ko"])} translated rows read back + re-extract exact '
              f'({len(moved)} moved); {changed} bytes changed, all inside {n} allowed ranges')
    elif cmd == 'selftest':
        raw = open(argv[2], 'rb').read()
        nso = Nso(raw)
        rows = extract_rows(nso, enc)
        for r in rows:
            r['ko'] = r['ja'] if not r['notes'] or r['notes'].startswith('array@') else ''
        before = [bytes(s) for s in nso.segs]
        apply_rows(nso, rows)
        assert [bytes(s) for s in nso.segs] == before, 'identity apply changed bytes'
        back = Nso(nso.save())
        assert [bytes(s) for s in back.segs] == before and back.raw[0x40:0x60] == nso.raw[0x40:0x60]
        # mutation: shortest fill in every free slot; relocation: the two largest c0 rows donate, one pointer-only
        # row gets a text longer than its slot
        unit = ENC[enc][0]
        free = [r for r in rows if not r['notes']]
        donors = sorted((r for r in free if r['refs'].startswith('c0')), key=lambda r: -int(r['cap']))[:2]
        mover = next(r for r in free if r['refs'].startswith('c0') and r not in donors and int(r['cap']) < 64)
        for r in rows:
            r['ko'] = '가' if not r['notes'] or r['notes'].startswith('array@') else ''
        for d in donors:
            d['ko'], d['notes'] = '', 'donor'
        mover['ko'] = '나' * (int(mover['cap']) // unit + 3)
        m = Nso(raw)
        inplace, moved = apply_rows(m, rows)
        changed, n, mv = verify(raw, m.save(), rows)  # reads the mover back through its (re)pointed address
        assert mv == moved
        print(f'selftest PASS: {len(rows)} rows identity + mutation ({len(inplace)} in place) + overflow row '
              f'{mover["addr"]} -> {mv.get(int(mover["addr"], 16), int(mover["addr"], 16)):X}; '
              f'{changed} bytes changed in {n} ranges')
    else:
        raise SystemExit(__doc__)


if __name__ == '__main__':
    main(sys.argv)
