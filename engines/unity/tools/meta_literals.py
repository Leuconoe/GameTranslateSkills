"""meta_literals.py - IL2CPP global-metadata.dat (v24-v31) string-literal extract / no-op / inject / verify.

  python -I meta_literals.py extract <meta> <out.tsv>             all literals: index<TAB>bytes<TAB>text(escaped)
  python -I meta_literals.py noop <meta>                           empty and identity change sets -> byte-identical
  python -I meta_literals.py inject <meta> <manifest> <out_file> [safety.tsv]
  python -I meta_literals.py verify <meta> <manifest> <out_file> [safety.tsv]
  python -I meta_literals.py selftest
Manifest rows: source_key `lit:<i>`, non-empty target_ko; every literal index holding the same text gets the value.
With safety.tsv (columns id, verdict) only ids whose verdict == safe are applied (usage review is per title).
<meta> may be a build root (-> <build>/romfs/<META_REL>, refused without romfs/); an <out_file> that is not a .dat is a
build root (-> <out>/romfs/<META_REL>, or <out>/<META_REL> when <out> is a romfs dir).

Format (v24 Unity 2017.4/2018 .. v31 Unity 2022): header = sanity, version, then int32 (offset, size) section pairs
only, the first section (string literal table) starting right after the header; v24 = 33 pairs (272 bytes), later
versions add/drop pairs but keep [8]=stringLiteralOffset [12]=stringLiteralSize (8 bytes/entry: uint32 length,
uint32 dataIndex) [16]=stringLiteralDataOffset [20]=stringLiteralDataSize; UTF-8 without NUL. header() checks that
every pair lies inside the file and after the header. Injection keeps the old data region and every other section in
place (nothing moves, so sections after the literal data stay valid), appends a new (8-aligned) blob = old blob + new
strings at file end, repoints [16]/[20] and rewrites only the entries of changed literals: no length limit, literal
indices never change, unchanged entries keep exact bytes. An empty change set returns the input bytes unchanged.
v35-v39 (Unity 6000.x, v39 = 6000.3): (offset, size, count) section triples; [8] literal table = n+1 monotonic uint32
data offsets, [20]/[24] literal data offset/size. Lengths come from adjacent offsets, so an injection rewrites the whole
table in place (same size) and appends one rebuilt data blob; every other section stays byte-identical.
"""
import collections
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
MAGIC = 0xFAB11BAF
META_REL = 'Data/Managed/Metadata/global-metadata.dat'


VERSIONS = range(24, 32)  # same literal slots [8..24) and pair-only header in all of these
# Unity 6000.x (v39 seen: 6000.3.17f1): header = (offset, size, count) section triples; [8] literal table = count
# uint32 data offsets (n + 1 entries, monotonic, literal i = data[e[i]:e[i+1]]), [20] literal data (count = n).
TRI_VERSIONS = range(35, 40)


def tri(b):
    return struct.unpack_from('<i', b, 4)[0] in TRI_VERSIONS


def header(b):
    magic, ver = struct.unpack_from('<Ii', b, 0)
    assert magic == MAGIC and (ver in VERSIONS or ver in TRI_VERSIONS), (hex(magic), ver)
    if ver in TRI_VERSIONS:
        lo, ls, lc, do, ds, dc = struct.unpack_from('<6I', b, 8)
        assert 32 <= lo <= len(b) and (lo - 8) % 12 == 0, ('header size', lo)
        for k in range(8, lo, 12):  # every (offset, size, count) triple: after the header, inside the file
            o, s, _ = struct.unpack_from('<III', b, k)
            assert s == 0 or (lo <= o and o + s <= len(b)), ('section', k, o, s, len(b))
        assert ls == 4 * lc and lc == dc + 1 and lo + ls <= len(b) and do + ds <= len(b), ('literal sections', ls, lc, dc)
        e = struct.unpack_from(f'<{lc}I', b, lo)
        assert e[0] == 0 and e[-1] == ds and all(x <= y for x, y in zip(e, e[1:])), 'literal offsets not monotonic'
        return lo, dc, do, ds
    _, _, lo, ls, do, ds = struct.unpack_from('<IiIIII', b, 0)
    assert 24 <= lo <= len(b) and (lo - 8) % 8 == 0, ('header size', lo)
    for k in range(8, lo, 8):  # every (offset, size) section pair: after the header, inside the file
        o, s = struct.unpack_from('<II', b, k)
        assert s == 0 or (lo <= o and o + s <= len(b)), ('section', k, o, s, len(b))
    assert ls % 8 == 0 and lo + ls <= len(b) and do + ds <= len(b)
    return lo, ls // 8, do, ds


def literals(b):
    lo, n, do, ds = header(b)
    if tri(b):
        e = struct.unpack_from(f'<{n + 1}I', b, lo)
        return [bytes(b[do + e[i]:do + e[i + 1]]) for i in range(n)]
    out = []
    for i in range(n):
        ln, idx = struct.unpack_from('<II', b, lo + i * 8)
        assert idx + ln <= ds, (i, idx, ln, ds)
        out.append(bytes(b[do + idx:do + idx + ln]))
    return out


def texts(b):
    out = []
    for r in literals(b):
        try:
            out.append(r.decode('utf-8'))
        except UnicodeDecodeError:
            out.append(None)
    return out


def inject(b, changes):
    """changes {index: str} -> new bytes (input bytes unchanged if nothing really changes)."""
    lo, n, do, ds = header(b)
    old = literals(b)
    enc = {i: s.encode('utf-8') for i, s in changes.items()}
    assert all(0 <= i < n for i in enc)
    enc = {i: e for i, e in enc.items() if e != old[i]}
    if not enc:
        return bytes(b)
    out = bytearray(b)
    out += b'\0' * (-len(out) % 8)
    new_do = len(out)
    if tri(b):  # offsets are adjacent: rewrite the whole table in place, append one rebuilt blob (old data stays dead)
        lits, pos = [enc.get(i, x) for i, x in enumerate(old)], 0
        for i, x in enumerate(lits):
            struct.pack_into('<I', out, lo + 4 * i, pos)
            pos += len(x)
        struct.pack_into('<I', out, lo + 4 * n, pos)
        out += b''.join(lits)
        assert len(out) < 2 ** 31
        struct.pack_into('<II', out, 20, new_do, pos)
        return bytes(out)
    blob = bytearray(b[do:do + ds])
    for i in sorted(enc):
        struct.pack_into('<II', out, lo + i * 8, len(enc[i]), len(blob))
        blob += enc[i]
    out += blob
    assert len(out) < 2 ** 31
    struct.pack_into('<II', out, 16, new_do, len(blob))
    return bytes(out)


def check(orig, new, changes):
    """Independent re-parse: (bad indices, stray byte offsets). Inside the original range only the header data
    offset/size and the table entries of changed literals may differ."""
    exp = texts(orig)
    for i, s in changes.items():
        exp[i] = s
    got = texts(new)
    bad = [i for i in range(len(exp)) if exp[i] != got[i]]
    if len(new) < len(orig):
        return bad, ['truncated']
    lo, n = header(orig)[:2]
    if tri(orig):  # data offset/size slots + the whole offset table (every later offset shifts)
        allowed = set(range(20, 28)) | set(range(lo, lo + 4 * (n + 1))) if changes else set()
    else:
        allowed = set(range(16, 24))
        for i in changes:
            allowed |= set(range(lo + i * 8, lo + i * 8 + 8))
    stray = [k for k, (x, y) in enumerate(zip(orig, new)) if x != y and k not in allowed]
    if not changes and len(new) != len(orig):
        stray.append('grown')
    return bad, stray


def safe_ids(path):
    if not path:
        return None
    from ucommon import read_manifest
    return {r['id'] for r in read_manifest(path) if r.get('verdict') == 'safe'}


def changes_from(rows, b, allow=None):
    """{index: value} from manifest literal rows (row['value'] if present, else target_ko)."""
    from ucommon import has_esc, unesc
    tx = texts(b)
    by_text = collections.defaultdict(list)
    for i, s in enumerate(tx):
        by_text[s].append(i)
    ch, stats = {}, collections.Counter()
    for r in rows:
        if not r.get('source_key', '').startswith('lit:'):
            continue
        v = r.get('value', r.get('target_ko', ''))
        ja = unesc(r['ja']) if has_esc(r) else r['ja']
        v = unesc(v) if has_esc(r) else v
        if not v or v == ja:
            stats['unchanged'] += 1
            continue
        if allow is not None and r['id'] not in allow:
            stats['skipped_not_safe'] += 1
            continue
        i0 = int(r['source_key'][4:])
        assert tx[i0] == ja, f'source identity mismatch at lit:{i0}'
        for i in by_text[ja]:
            ch[i] = v
        stats['rows_applied'] += 1
    return ch, stats


def esc_cell(s):
    return s.replace('\\', '\\\\').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')


def meta_in(x):
    """<meta> file, or an input build root dir -> <build>/romfs/META_REL (refused when the build lacks romfs/)."""
    from ucommon import base_root
    return Path(base_root(x)) / 'romfs' / META_REL if Path(x).is_dir() else Path(x)


def meta_out(x):
    """<out_file> (.dat), or a build dir -> <out>/romfs/META_REL (<out>/META_REL when <out> is a romfs dir)."""
    from ucommon import overlay_root
    return Path(x) if Path(x).suffix == '.dat' else overlay_root(x) / META_REL


def main(a):
    cmd = a[0] if a else ''
    if cmd == 'selftest':
        return selftest()
    if cmd == 'extract':
        b = Path(a[1]).read_bytes()
        tx = texts(b)
        with open(a[2], 'w', encoding='utf-8', newline='\n') as f:
            f.write('index\tbytes\ttext\n')
            for i, (raw, s) in enumerate(zip(literals(b), tx)):
                f.write(f'{i}\t{len(raw)}\t{esc_cell(s) if s is not None else "<non-utf8:" + raw.hex() + ">"}\n')
        return print(f'extract n={len(tx)} non_utf8={tx.count(None)} -> {a[2]}')
    if cmd == 'noop':
        b = Path(a[1]).read_bytes()
        ok = inject(b, {}) == b and inject(b, {i: s for i, s in enumerate(texts(b)) if s is not None}) == b
        print(f'noop identical={ok}')
        return 0 if ok else 1
    if cmd in ('inject', 'verify'):
        from ucommon import read_manifest, w_atomic
        b = Path(meta_in(a[1])).read_bytes()
        ch, stats = changes_from(read_manifest(a[2]), b, safe_ids(a[4] if len(a) > 4 else None))
        out = meta_out(a[3])
        if cmd == 'inject':
            new = inject(b, ch)
            bad, stray = check(b, new, ch)
            assert not bad and not stray, (bad[:5], stray[:5])
            if new != b:
                w_atomic(out, new)
            return print(f'inject changed={len(ch)} stats={dict(stats)} written={new != b}')
        bad, stray = check(b, out.read_bytes() if out.exists() else b, ch)
        print(f'verify changed={len(ch)} mismatch={len(bad)} stray={len(stray)}')
        return 1 if bad or stray else 0
    sys.exit(__doc__)


def synth(strs, ver=29, npairs=3, tail=b''):
    """Metadata image: header (npairs section pairs), literal table, data blob, optional section `tail` after the data
    (v24: 33 pairs, the identifier string section follows the literal data)."""
    data = b''.join(s.encode('utf-8') for s in strs)
    lo = 8 + 8 * npairs
    table, pos = b'', 0
    for s in strs:
        e = s.encode('utf-8')
        table += struct.pack('<II', len(e), pos)
        pos += len(e)
    do = lo + len(table)
    pairs = struct.pack('<IIII', lo, len(table), do, len(data))
    pairs += struct.pack('<II', do + len(data), len(tail)) if tail else b''
    return struct.pack('<Ii', MAGIC, ver) + pairs.ljust(lo - 8, b'\0') + table + data + tail


def synth3(strs, ver=39, tail=b''):
    """v35+ image: 3 section triples (literal offsets n+1, literal data, `tail` section), then table, data, tail."""
    offs = [0]
    for s in strs:
        offs.append(offs[-1] + len(s.encode('utf-8')))
    lo, table = 8 + 12 * 3, struct.pack(f'<{len(offs)}I', *offs)
    do = lo + len(table)
    hdr = struct.pack('<9I', lo, len(table), len(offs), do, offs[-1], len(strs), do + offs[-1], len(tail), 1)
    return struct.pack('<Ii', MAGIC, ver) + hdr + table + b''.join(s.encode('utf-8') for s in strs) + tail


def selftest():
    # v39 (Unity 6000.3): offset-table literals; a change rewrites the table + appends one blob, the tail section stays
    b = synth3(['ロード中', 'はい', 'Floor {0}'], tail=b'Sys\0')
    assert header(b) == (44, 3, 60, len('ロード中はいFloor {0}'.encode())) and texts(b) == ['ロード中', 'はい', 'Floor {0}']
    assert inject(b, {}) == b and inject(b, dict(enumerate(texts(b)))) == b
    new = inject(b, {1: '예', 0: '로딩'})
    assert texts(new) == ['로딩', '예', 'Floor {0}'] and new[len(b) - 4:len(b)] == b'Sys\0' and new[:20] == b[:20]
    assert check(b, new, {1: '예', 0: '로딩'}) == ([], []) and header(new)[2] % 8 == 0
    assert check(b, new, {})[1] and check(b, inject(b, {1: 'x'}), {1: '예', 0: '로딩'})[0] == [0, 1]
    try:
        header(b[:44] + struct.pack('<4I', 0, 9, 4, 3) + b[60:])
        raise AssertionError('non-monotonic v39 table accepted')
    except AssertionError as e:
        assert e.args[0] != 'non-monotonic v39 table accepted', e
    for bad in (synth(['a'], ver=23), synth(['a'], ver=32), synth(['a'], ver=24, npairs=33)[:200]):
        try:
            header(bad)
            raise AssertionError('bad header accepted')
        except AssertionError as e:
            assert e.args[0] != 'bad header accepted', e
    # v24 (Unity 2017.4): 33-pair header, a section right after the literal data must keep its bytes and its pair
    tail = b'System\0Object\0'
    b = synth(['ロード中', 'はい', 'Floor {0}'], ver=24, npairs=33, tail=tail)
    assert header(b) == (272, 3, 272 + 24, len('ロード中はいFloor {0}'.encode())) and inject(b, {}) == b
    assert inject(b, dict(enumerate(texts(b)))) == b
    new = inject(b, {1: '예'})
    assert texts(new) == ['ロード中', '예', 'Floor {0}'] and new[:16] == b[:16] and new[24:272] == b[24:272]
    assert new[len(b) - len(tail):len(b)] == tail and check(b, new, {1: '예'}) == ([], [])
    assert header(new)[2] >= len(b) and header(new)[2] % 8 == 0
    b = synth(['はい', 'OK', 'はい', 'いいえ'])
    assert header(b) == (32, 4, 64, len('はいOKはいいいえ'.encode())) and b[24:32] == b'\0' * 8
    assert texts(b) == ['はい', 'OK', 'はい', 'いいえ']
    assert inject(b, {}) == b and inject(b, {0: 'はい'}) == b
    rows = [{'id': 'x1', 'source_key': 'lit:0', 'ja': 'はい', 'value': '예', 'notes': ''},
            {'id': 'x2', 'source_key': 'lit:3', 'ja': 'いいえ', 'value': '아니요\\n!', 'notes': 'il2cpp_literal;esc'}]
    ch, st = changes_from(rows, b)
    assert ch == {0: '예', 2: '예', 3: '아니요\n!'}, ch
    new = inject(b, ch)
    assert texts(new) == ['예', 'OK', '예', '아니요\n!'] and new[:len(b)] != b
    assert check(b, new, ch) == ([], [])
    assert check(b, inject(b, {1: 'NG'}), ch)[0] == [0, 1, 2, 3]
    assert changes_from(rows, b, allow={'x2'})[0] == {3: '아니요\n!'}
    import tempfile
    with tempfile.TemporaryDirectory() as d:  # build-root forms of <meta> / <out_file>
        assert meta_out(d) == Path(d, 'romfs', META_REL) and meta_out(Path(d, 'romfs')) == Path(d, 'romfs', META_REL)
        assert meta_out(Path(d, 'x.dat')) == Path(d, 'x.dat')
        try:
            meta_in(d)
            raise AssertionError('build root without romfs/ accepted')
        except SystemExit:
            pass
        Path(d, 'romfs').mkdir()
        assert meta_in(d) == Path(d, 'romfs', META_REL)
    print('meta_literals selftest OK')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
