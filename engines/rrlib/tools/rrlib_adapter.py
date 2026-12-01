#!/usr/bin/env python3
"""rrlib (RSON / memfs / tatc) text adapter for scripts/bulk/bulk_tool.py.

Engine: `rrlib` VN runtime (Matsurika no Kei -kEi- series, NSW). Evidence: `@fileType` strings `rrlib/memfs`,
`rrlib/rfnt2`; containers `<name>.memfs` (RSON index) + `<name>.membody` (RZ blobs); scripts `.tatc`
(magic C1ABDEC0 'KUV ') inside common/script.memfs.

Formats (verified by byte-identical rebuild in selftest()):
  RZ blob      'RZ' + u32 BE raw size + zlib stream.
  RSON         'RSON' u32 total, u32 tail (offset of the root key map), u32 1; nodes: 0x4n small int, 0x48 int8,
               0x50 int16 BE, 0x21 true, 0x88 len utf16 string (+NUL), 0xb8 u32BE-len blob, 0xc8 n t typed array
               (t 0x10 u8 / 0x30 u16 / 0x20 u32, data aligned, zero pad before the tag), 0xe8 n w map
               (w 0: u16, 1: u32 back-distances: n value dists, n key dists, n u16 key hashes).
  memfs index  root map {alignBytes, hasSeparateBody, path: map{path string -> [offset, size]}, @fileType, @version}.
  tatc         header u32[...]: [4]=string count, [10..19]=(table,tableEnd, s1,s1End, s2,s2End, pool,poolEnd,
               code,codeLen); string table (offset,bytelen) into a UTF-16LE NUL-terminated pool; bytecode pushes
               a string with 0x0E + u32 BE index and calls a command with 0x2B 0x2C + u16 LE argc (command name =
               last pushed string).
Text call sites: NameMess(name, msg), GuideMess(text), SltAdd(a, b, choice). Mov(GAMESTR_DictWords, key) rows are
extracted `extract_only` (dictionary keys; compared at runtime, never injected).

Row key  source_file = tatc path inside script.memfs (e.g. `EV01/EV01_0005_01.tatc`)
         source_key  = `<string index>@<bytecode offset of the first text push>`; read() follows that push operand,
         so a string that also has a non-text use is cloned (appended) and only its text pushes are repointed.
Line breaks: source `\\n` (LF) or `\\r\\n` (CRLF) -> manifest `\\n`; notes `crlf` restores CRLF on inject.
"""
import re
import struct
import sys
import zlib
from pathlib import Path

SRC_REL = '10_extract/romfs_original'
SCRIPT = 'common/script.memfs'
BODY = 'common/script.membody'
TEXT = {('NameMess', 2): {0: 'name', 1: 'msg'}, ('GuideMess', 1): {0: 'guide'}, ('SltAdd', 3): {2: 'choice'}}
# required engine tags (#P(x,y) position, #PY(y), #LC, #C(..)color..#C(TR,prev), #T1/#T2/#T0 default/custom-name
# variants, #KW key wait, ${VAR}, 【N3】/【CH06】 choice/name codes). #R(reading,...)base ruby is NOT a token:
# Korean drops it and keeps the base text.
TOKEN = re.compile(r'#P\(\s*-?\d+\s*,\s*-?\d+\s*\)|#C\([^()]*\)|#T\d|#KW|#LC|#PY\(\s*-?\d+\s*\)|\$\{[^}]*\}|【[A-Z]+\d+】')
CALL = re.compile(rb'((?:\x0e[\x00-\xff]{4})+)\x2b\x2c([\x00-\xff]{2})')


# ---------- RZ ----------
def unrz(b):
    assert b[:2] == b'RZ', b[:4]
    u = zlib.decompress(b[6:])
    assert len(u) == int.from_bytes(b[2:6], 'big')
    return u


def rz(u):
    return b'RZ' + len(u).to_bytes(4, 'big') + zlib.compress(u, 9)


# ---------- memfs index ----------
class MemfsIndex:
    """script.memfs: entries [offset,size] (typed arrays) + path strings + path map + root key map."""

    def __init__(self, data):
        self.d = bytearray(data)
        d = self.d
        assert d[:4] == b'RSON' and struct.unpack_from('<I', d, 4)[0] == len(d)
        self.tail = struct.unpack_from('<I', d, 8)[0]
        i = 0x10
        while d[i] != 0xc8:
            i += 1
        self.first = i  # first entry tag (after any leading pad)
        self.ents = []  # (tag_pos, type, offset, size)
        while True:
            j = i
            while d[j] == 0:
                j += 1
            if d[j] != 0xc8 or d[j + 1] != 2:
                break
            t, k = d[j + 2], j + 3
            if t == 0x20:
                k = (k + 3) & ~3; o, s = struct.unpack_from('<II', d, k); k += 8
            elif t == 0x30:
                k = (k + 1) & ~1; o, s = struct.unpack_from('<HH', d, k); k += 4
            elif t in (0x10, 0x40):  # 1-byte elements (seen in small ssdata memfs); read-only, rebuild refuses
                o, s = d[k], d[k + 1]; k += 2
            else:
                raise ValueError(f'memfs entry type {t:#x} at {j:#x}')
            self.ents.append((j, t, o, s))
            i = k
        self.end = i  # end of the entry region
        while d[i] == 0:  # zero pad before the path strings (odd end after 1-byte entries, e.g. ssdata/mtfd_cho)
            i += 1
        self.paths = []
        while d[i] == 0x88 and len(self.paths) < len(self.ents):
            n = d[i + 1]
            self.paths.append(d[i + 2:i + 2 + n].decode('utf-16le'))
            i += 2 + n + 2
        assert len(self.paths) == len(self.ents), (len(self.paths), len(self.ents))
        self._mp = None  # maps are parsed lazily (only rebuild() needs them)

    @property
    def maps(self):
        if self._mp is None:
            self._mp = self._maps()
            for m, w, vals, keys in self._mp:
                for t in vals + keys:
                    assert 0 <= m - t < m, (m, t)
        return self._mp

    def _maps(self):
        """(pos, width, [abs value positions], [abs key positions]) for the path map and the root key map."""
        out = []
        for m in (self._find_map(), self.tail):
            d = self.d
            assert d[m] == 0xe8, hex(m)
            n, w = d[m + 1], d[m + 2]
            assert w in (0, 1)
            sz = 2 if w == 0 else 4
            k = m + 3
            k = (k + sz - 1) // sz * sz if w else k
            fmt = '<H' if w == 0 else '<I'
            dist = [struct.unpack_from(fmt, d, k + sz * x)[0] for x in range(2 * n)]
            out.append((m, w, [m - x for x in dist[:n]], [m - x for x in dist[n:]], k))
        return [(m, w, v, kk) for m, w, v, kk, _ in out]

    def _find_map(self):
        d = self.d
        i = self.end
        for p in self.paths:  # skip the path strings
            n = d[i + 1]
            i += 2 + n + 2
        while d[i] == 0:
            i += 1
        assert d[i] == 0xe8 and d[i + 1] == len(self.ents) & 0xff, hex(i)
        return i

    def rebuild(self, new):
        """new: list of (offset, size) per entry. Returns new bytes; widens u16 entries to u32 when needed."""
        d = self.d
        region = bytearray()
        newpos = {}
        pos = self.first
        for (tag, t, o, s), (no, ns) in zip(self.ents, new):
            if t not in (0x20, 0x30):
                raise ValueError(f'memfs rebuild: 1-byte entry type {t:#x} unsupported')
            if t == 0x30 and no <= 0xffff and ns <= 0xffff:
                body = b'\xc8\x02\x30'; data = struct.pack('<HH', no, ns); al = 2
            else:
                body = b'\xc8\x02\x20'; data = struct.pack('<II', no, ns); al = 4
            pad = (-(pos + 3)) % al
            region += b'\0' * pad
            newpos[tag] = pos + pad
            region += body + data
            pos += pad + 3 + len(data)
        delta = (self.first + len(region)) - self.end
        if delta % 4:
            raise ValueError(f'memfs rebuild delta {delta} not 4-aligned')
        out = bytearray(d[:self.first] + region + d[self.end:])

        def remap(x):
            if x < self.first:
                return x
            if x in newpos:
                return newpos[x]
            assert x >= self.end, hex(x)
            return x + delta

        for m, w, vals, keys in self.maps:
            nm = remap(m)
            n = len(vals)
            sz = 2 if w == 0 else 4
            k = nm + 3
            k = (k + sz - 1) // sz * sz if w else k
            fmt = '<H' if w == 0 else '<I'
            for x, t in enumerate(vals + keys):
                dist = nm - remap(t)
                assert 0 < dist < (1 << (8 * sz))
                struct.pack_into(fmt, out, k + sz * x, dist)
        struct.pack_into('<II', out, 4, len(out), remap(self.tail))
        return bytes(out)


# ---------- tatc ----------
class Tatc:
    def __init__(self, u):
        assert u[:8] == bytes.fromhex('c1abdec04b555620'), u[:8]
        self.u = u
        self.h = list(struct.unpack_from('<20I', u))
        h = self.h
        self.cnt = h[4]
        t0, t1, a0, a1, b0, b1, p0, p1, c0, cl = h[10:20]
        assert t1 - t0 == self.cnt * 8 and c0 + cl == len(u)
        ol = [struct.unpack_from('<II', u, t0 + 8 * k) for k in range(self.cnt)]
        self.strs = [u[p0 + o:p0 + o + n].decode('utf-16le') for o, n in ol]
        for o, n in ol:
            assert u[p0 + o + n:p0 + o + n + 2] == b'\0\0'
        self.pool_used = max(o + n + 2 for o, n in ol)
        self.code = bytearray(u[c0:c0 + cl])
        self.calls = []  # (cmd, argc, [(push_offset, string index)] args in order)
        for m in CALL.finditer(self.code):
            seq = m.group(1)
            ids = [(m.start() + q, int.from_bytes(seq[q + 1:q + 5], 'big')) for q in range(0, len(seq), 5)]
            if any(i >= self.cnt for _, i in ids):
                continue
            argc = int.from_bytes(m.group(2), 'little')
            args = ids[:-1][-argc:] if argc else []
            if len(args) < argc:
                args = [(None, None)] * (argc - len(args)) + args
            self.calls.append((self.strs[ids[-1][1]], argc, args))

    def sites(self):
        """[(kind, string index, push offset, speaker)] for text + dictionary-key uses; and the non-text index set."""
        out, other = [], set()
        for cmd, argc, args in self.calls:
            kinds = TEXT.get((cmd, argc))
            spk = ''
            if cmd == 'NameMess' and argc == 2 and args[0][1] is not None:
                spk = self.strs[args[0][1]]
            for pos, (off, idx) in enumerate(args):
                if idx is None:
                    continue
                if kinds and pos in kinds:
                    out.append((kinds[pos], idx, off, spk if kinds[pos] == 'msg' else ''))
                elif cmd == 'Mov' and argc == 2 and pos == 1 and self.strs[args[0][1]] == 'GAMESTR_DictWords':
                    out.append(('dictword', idx, off, ''))
                    other.add(idx)
                else:
                    other.add(idx)
        # pushes outside matched call sites also count as non-text uses
        txt = {off for k, _, off, _ in out if k != 'dictword'}
        for m in re.finditer(rb'\x0e([\x00-\xff]{4})', self.code):
            i = int.from_bytes(m.group(1), 'big')
            if m.start() not in txt and i < self.cnt:
                other.add(i)
        return out, other

    def build(self, strs):
        h = list(self.h)
        u = self.u
        t0, t1, a0, a1, b0, b1, p0, p1, c0, cl = h[10:20]
        n = len(strs)
        grow = (n - self.cnt) * 8
        pool = bytearray()
        table = bytearray()
        for s in strs:
            b = s.encode('utf-16le')
            table += struct.pack('<II', len(pool), len(b))
            pool += b + b'\0\0'
        nt1 = t0 + len(table)
        mid = u[t1:p0]  # s1, s2 and gap: copied (bytecode-relative contents)
        np0 = nt1 + len(mid)
        pad1 = p1 - (p0 + self.pool_used)
        gap = c0 - p1
        np1 = np0 + len(pool) + pad1
        nc0 = np1 + gap  # originals put code at 2- or 4-aligned offsets; the pool is UTF-16 so parity is kept
        out = bytearray(u[:t0]) + table + mid + pool + b'\0' * pad1 + b'\0' * gap + self.code
        h[4] = n
        h[10:20] = [t0, nt1, a0 + grow, a1 + grow, b0 + grow, b1 + grow, np0, np1, nc0, cl]
        struct.pack_into('<20I', out, 0, *h)
        assert len(out) == nc0 + cl
        return bytes(out)


# ---------- helpers ----------
def to_row(s):
    assert '\\' not in s, 'literal backslash in source'
    s = s.replace('\t', '\\t')  # one source line carries a stray TAB (Iniden EV02_0009_02 #307); Korean may drop it
    if '\r\n' in s:
        assert '\n' not in s.replace('\r\n', '') and '\r' not in s.replace('\r\n', ''), 'mixed line breaks'
        return s.replace('\r\n', '\\n'), True
    assert '\r' not in s
    return s.replace('\n', '\\n'), False


def from_row(v, crlf):
    return v.replace('\\t', '\t').replace('\\n', '\r\n' if crlf else '\n')


def load_script(root):
    root = Path(root)
    idx = MemfsIndex((root / SCRIPT).read_bytes())
    body = (root / BODY).read_bytes()
    return idx, body


def tatc_files(root):
    idx, body = load_script(root)
    for (tag, t, o, s), p in zip(idx.ents, idx.paths):
        if p.endswith('.tatc'):
            yield p.removeprefix('/_bytecode/'), unrz(body[o:o + s])


# ---------- bulk_tool adapter API ----------
def extract(src_root):
    for rel, u in tatc_files(src_root):
        tc = Tatc(u)
        sites, other = tc.sites()
        seen = {}
        for kind, i, off, spk in sites:  # first text use wins; a dictionary-key row only when no text use exists
            if i not in seen or (seen[i][0] == 'dictword' and kind != 'dictword'):
                seen[i] = (kind, off, spk)
        for i, (kind, off, spk) in sorted(seen.items(), key=lambda x: x[1][1]):
            ja, crlf = to_row(tc.strs[i])
            notes = [kind] + (['crlf'] if crlf else []) + (['extract_only'] if kind == 'dictword' else []) \
                + (['shared'] if kind != 'dictword' and i in other else [])
            yield {'source_file': rel, 'source_key': f'{i}@{off}', 'ja': ja, 'notes': ';'.join(notes),
                   'speaker': spk}


def inject(rows, src_root, out_root):
    src_root, out_root = Path(src_root), Path(out_root)
    by = {}
    for r in rows:
        by.setdefault(r['source_file'], []).append(r)
    idx, body = load_script(src_root)
    new_body = bytearray(body)
    new_ents = [(o, s) for _, _, o, s in idx.ents]
    changed = 0
    # a title that translates its dictionary keys (dictword rows unflagged; the executable's headwords translated to
    # the same values) moves the key pushes of a cloned string together with its text pushes
    keys_translated = any(r['notes'].split(';')[0] == 'dictword' and 'extract_only' not in r['notes'].split(';')
                          for r in rows)
    for n, ((tag, t, o, s), p) in enumerate(zip(idx.ents, idx.paths)):
        rel = p.removeprefix('/_bytecode/')
        if rel not in by:
            continue
        u = unrz(body[o:o + s])
        tc = Tatc(u)
        sites, other = tc.sites()
        strs = list(tc.strs)
        dirty = False
        for r in by[rel]:
            i, off = map(int, r['source_key'].split('@'))
            crlf = 'crlf' in r['notes'].split(';')
            val = from_row(r['value'], crlf)
            if 'extract_only' in r['notes'].split(';') or val == strs[i]:
                continue
            dirty = True
            if i in other:  # clone: only the text pushes of this index move to the new string
                strs.append(val)
                ni = len(strs) - 1
                for kind, j, poff, _ in sites:
                    if j == i and (kind != 'dictword' or keys_translated):
                        tc.code[poff + 1:poff + 5] = ni.to_bytes(4, 'big')
            else:
                strs[i] = val
        if not dirty:
            continue
        blob = rz(tc.build(strs))
        new_ents[n] = (len(new_body), len(blob))
        new_body += blob
        changed += 1
    files = []
    if changed:
        for rel, data in ((SCRIPT, idx.rebuild(new_ents)), (BODY, bytes(new_body))):
            q = out_root / rel
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_bytes(data)
            files.append(rel)
    return files


def read(roots, rows):
    root = next(Path(r) for r in roots if (Path(r) / SCRIPT).exists())
    cache = dict(tatc_files(root))
    parsed = {}
    out = []
    for r in rows:
        rel = r['source_file']
        if rel not in parsed:
            parsed[rel] = Tatc(cache[rel])
        tc = parsed[rel]
        i, off = map(int, r['source_key'].split('@'))
        assert tc.code[off] == 0x0e
        j = int.from_bytes(tc.code[off + 1:off + 5], 'big')
        out.append(to_row(tc.strs[j])[0])
    return out


# ---------- self test (identity rebuilds on a real extract) ----------
def selftest(src_root):
    idx, body = load_script(src_root)
    raw = (Path(src_root) / SCRIPT).read_bytes()
    assert idx.rebuild([(o, s) for _, _, o, s in idx.ents]) == raw, 'memfs identity rebuild'
    # widen every entry: the rebuilt index must parse back to the same entries/paths
    wide = idx.rebuild([(o + 0x10000, s + 0x10000) for _, _, o, s in idx.ents])
    w = MemfsIndex(wide)
    assert [(o, s) for _, _, o, s in w.ents] == [(o + 0x10000, s + 0x10000) for _, _, o, s in idx.ents]
    assert w.paths == idx.paths
    # 1-byte entry ending on an odd offset, then a zero pad before the path string
    p = '/a.rtex'.encode('utf-16le')
    m = b'\xc8\x02\x40\x00\x8f\x00' + b'\x88' + bytes([len(p)]) + p + b'\x00\x00\x00'
    m = b'RSON' + struct.pack('<III', 16 + len(m), 0, 1) + m
    assert MemfsIndex(m).ents[0][2:] == (0, 0x8f) and MemfsIndex(m).paths == ['/a.rtex'], 'memfs pad before paths'
    n = 0
    for rel, u in tatc_files(src_root):
        tc = Tatc(u)
        assert tc.build(tc.strs) == u, f'tatc identity rebuild {rel}'
        t2 = Tatc(tc.build(tc.strs + ['X']))
        assert t2.strs[:-1] == tc.strs and t2.code == tc.code
        n += 1
    print(f'rrlib selftest ok: memfs entries={len(idx.ents)} tatc={n}')


def mutation_test(src_root, out_root):
    """inject a Korean value into every non-extract_only row -> read back exact; every other string, the bytecode
    (except repointed text pushes of shared strings) and every untouched memfs blob stay identical."""
    rows = list(extract(src_root))
    for k, r in enumerate(rows):
        keep = 'extract_only' in r['notes'].split(';')
        r['value'] = r['ja'] if keep else f'한글 시험 {k} \\n#P(1,2)둘째 줄' if '\\n' in r['ja'] else f'한글{k}'
    files = inject(rows, src_root, out_root)
    got = read([out_root, src_root], rows)
    bad = [(r['source_file'], r['source_key']) for r, v in zip(rows, got) if v != r['value']]
    assert not bad, bad[:5]
    old, new = dict(tatc_files(src_root)), dict(tatc_files(out_root))
    keys = {(r['source_file'], int(r['source_key'].split('@')[0])) for r in rows if 'extract_only' not in r['notes']}
    moved = 0
    for rel, u in old.items():
        a, b = Tatc(u), Tatc(new[rel])
        for i, s in enumerate(a.strs):
            if (rel, i) not in keys:
                assert b.strs[i] == s, (rel, i)
        assert len(a.code) == len(b.code)
        diff = {q for q in range(len(a.code)) if a.code[q] != b.code[q]}
        sites, other = a.sites()
        ops = {p for k, i, off, _ in sites if k != 'dictword' and i in other for p in range(off + 1, off + 5)}
        assert diff <= ops, (rel, sorted(diff - ops)[:5])
        moved += bool(diff)
    idx_old, body_old = load_script(src_root)
    idx_new, body_new = load_script(out_root)
    assert body_new[:len(body_old)] == body_old and idx_new.paths == idx_old.paths
    print(f'rrlib mutation ok: rows={len(rows)} files={files} tatc_with_repointed_pushes={moved}')


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'selftest':
        selftest(sys.argv[2])
    elif len(sys.argv) == 4 and sys.argv[1] == 'mutation':
        mutation_test(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        sys.exit('usage: rrlib_adapter.py selftest <romfs root> | mutation <romfs root> <new out dir>')
