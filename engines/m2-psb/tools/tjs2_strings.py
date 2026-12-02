#!/usr/bin/env python3
"""tjs2_strings.py - export / replace string constants in KiriKiri compiled TJS2 bytecode (`TJS2100`).

  python -I tjs2_strings.py export   <root> [--all] [--out strings.tsv]     # JP-bearing strings (or --all)
  python -I tjs2_strings.py roundtrip <root>                                # parse+rebuild every file, byte-identical
  python -I tjs2_strings.py inject   <root> <tsv> --out <dir>                # rows with non-empty ko -> <dir>/<file>
  python -I tjs2_strings.py selftest

Layout (krkrz tjsByteCodeLoader): 'TJS2' '100\\0' u32 filesize | 'DATA' u32 size(incl. 8-byte header)
  bytes(cnt,pad4) shorts(cnt*2,pad4) ints longs doubles | strings: cnt, {u32 len, UTF-16LE len*2, pad4} |
  octets: cnt, {u32 len, bytes, pad4} | 'OBJS' ... (objects reference constants by INDEX only).
Replacing a string therefore rewrites only the DATA chunk, its size and the file size; OBJS stays byte-identical.
The pool is shared by literals and identifiers (member names, keys): translate only player-visible literals.

TSV: file<TAB>index<TAB>ja<TAB>ko<TAB>notes (\\\\ \\n \\t \\r escaped). inject fails closed when ja differs from the
current constant, when %-format / newline signatures differ, or when the re-parsed output differs anywhere except
the replaced indices.
"""
import argparse, os, re, struct, sys
from pathlib import Path

MAGIC = b'TJS2100\0'
JP = re.compile(r'[\u3040-\u30ff\u4e00-\u9fff\uff01-\uff9f]')
SIG = re.compile(r'%[-+ #0-9.]*[a-zA-Z%]|\n')


def _pad(n):
    return (n + 3) & ~3


def esc(s):
    return s.replace('\\', '\\\\').replace('\n', '\\n').replace('\t', '\\t').replace('\r', '\\r')


def unesc(s):
    return re.sub(r'\\(.)', lambda m: {'n': '\n', 't': '\t', 'r': '\r', '\\': '\\'}[m.group(1)], s)


def parse(b):
    """-> (pre, strings, post, tail): pre = DATA body before the string table, post = octets + rest of DATA,
    tail = everything after the DATA chunk (OBJS ...)."""
    if b[:8] != MAGIC or struct.unpack_from('<I', b, 8)[0] != len(b) or b[12:16] != b'DATA':
        raise ValueError('not a TJS2100 bytecode file')
    dend = 12 + struct.unpack_from('<I', b, 16)[0]
    o = 20
    for unit, padded in ((1, True), (2, True), (4, False), (8, False), (8, False)):
        n = struct.unpack_from('<I', b, o)[0]
        o += 4 + (_pad(n * unit) if padded else n * unit)
    pre_end = o
    n = struct.unpack_from('<I', b, o)[0]
    o += 4
    strs = []
    for _ in range(n):
        ln = struct.unpack_from('<I', b, o)[0]
        strs.append(b[o + 4:o + 4 + ln * 2].decode('utf-16le', 'surrogatepass'))
        o += 4 + _pad(ln * 2)
    if o > dend:
        raise ValueError('string table overruns DATA chunk')
    return b[20:pre_end], strs, b[o:dend], b[dend:]


def build(pre, strs, post, tail):
    st = [struct.pack('<I', len(strs))]
    for s in strs:
        e = s.encode('utf-16le', 'surrogatepass')
        st.append(struct.pack('<I', len(e) // 2) + e + b'\0' * (_pad(len(e)) - len(e)))
    data = pre + b''.join(st) + post
    body = b'DATA' + struct.pack('<I', len(data) + 8) + data + tail
    return MAGIC + struct.pack('<I', len(body) + 12) + body


def files(root):
    root = Path(root)
    for p in sorted(root.rglob('*.tjs')):
        if p.is_file() and not p.is_symlink():
            with p.open('rb') as f:
                if f.read(8) == MAGIC:
                    yield p.relative_to(root).as_posix(), p


def cmd_export(a):
    out = open(a.out, 'w', encoding='utf-8', newline='\n') if a.out else sys.stdout
    out.write('file\tindex\tja\tko\tnotes\n')
    n = 0
    for rel, p in files(a.root):
        for i, s in enumerate(parse(p.read_bytes())[1]):
            if a.all or JP.search(s):
                out.write(f'{rel}\t{i}\t{esc(s)}\t\t\n')
                n += 1
    print(f'exported {n} strings', file=sys.stderr)


def cmd_roundtrip(a):
    n = bad = 0
    for rel, p in files(a.root):
        b = p.read_bytes()
        n += 1
        if build(*parse(b)) != b:
            bad += 1
            print('MISMATCH', rel)
    print(f'roundtrip files={n} mismatch={bad}')
    return 1 if bad or not n else 0


def load_tsv(path):
    rows = {}
    with open(path, encoding='utf-8-sig', newline='') as f:
        head = f.readline().rstrip('\r\n').split('\t')
        if head[:4] != ['file', 'index', 'ja', 'ko']:
            raise SystemExit(f'bad TSV header: {head}')
        for ln, line in enumerate(f, 2):
            c = line.rstrip('\r\n').split('\t')
            if len(c) < 4 or not c[3]:
                continue
            key = (c[0], int(c[1]))
            if key in rows:
                raise SystemExit(f'line {ln}: duplicate {key}')
            rows[key] = (unesc(c[2]), unesc(c[3]))
    return rows


def replace(b, edits):
    """edits {index: (ja, ko)} -> new bytes, verified by re-parsing."""
    pre, strs, post, tail = parse(b)
    new = list(strs)
    for i, (ja, ko) in edits.items():
        if i >= len(strs) or strs[i] != ja:
            raise ValueError(f'index {i}: source text differs')
        if sorted(SIG.findall(ja)) != sorted(SIG.findall(ko)):
            raise ValueError(f'index {i}: format/newline signature differs')
        new[i] = ko
    nb = build(pre, new, post, tail)
    p2, s2, q2, t2 = parse(nb)
    assert (p2, q2, t2) == (pre, post, tail) and s2 == new, 'rebuild verification failed'
    return nb


def cmd_inject(a):
    rows = load_tsv(a.tsv)
    by = {}
    for (rel, i), v in rows.items():
        by.setdefault(rel, {})[i] = v
    root, out, n = Path(a.root), Path(a.out), 0
    for rel, edits in sorted(by.items()):
        b = (root / rel).read_bytes()
        if build(*parse(b)) != b:
            raise SystemExit(f'{rel}: unmodified rebuild is not byte-identical')
        try:
            nb = replace(b, edits)
        except ValueError as e:
            raise SystemExit(f'{rel}: {e}')
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(nb)
        n += len(edits)
        print(f'{rel}: {len(edits)} strings, {len(b)} -> {len(nb)} bytes')
    print(f'inject files={len(by)} strings={n}')


def selftest():
    def sec(cnt, payload):
        return struct.pack('<I', cnt) + payload
    pre = sec(3, b'abc\0') + sec(1, b'\1\0\0\0') + sec(1, b'\2\0\0\0') + sec(0, b'') + sec(1, struct.pack('<d', 1.5))
    strs = ['name', 'セーブしますか？', '%d時間%02d分']
    post = sec(1, struct.pack('<I', 2) + b'xy\0\0')
    tail = b'OBJS' + struct.pack('<I', 12) + b'\0' * 4
    b = build(pre, strs, post, tail)
    assert parse(b) == (pre, strs, post, tail) and build(*parse(b)) == b
    nb = replace(b, {1: (strs[1], '저장할까요?'), 2: (strs[2], '%d시간 %02d분')})
    _, s2, _, t2 = parse(nb)
    assert s2 == ['name', '저장할까요?', '%d시간 %02d분'] and t2 == tail and nb.endswith(tail)
    assert struct.unpack_from('<I', nb, 8)[0] == len(nb)
    for bad in ({1: ('wrong', 'x')}, {2: (strs[2], '%d시간')}):
        try:
            replace(b, bad)
            raise AssertionError('should fail')
        except ValueError:
            pass
    assert unesc(esc('a\\b\nc\td\re')) == 'a\\b\nc\td\re'
    print('selftest ok')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    e = sp.add_parser('export'); e.add_argument('root'); e.add_argument('--all', action='store_true'); e.add_argument('--out')
    r = sp.add_parser('roundtrip'); r.add_argument('root')
    i = sp.add_parser('inject'); i.add_argument('root'); i.add_argument('tsv'); i.add_argument('--out', required=True)
    sp.add_parser('selftest')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        return selftest()
    return {'export': cmd_export, 'roundtrip': cmd_roundtrip, 'inject': cmd_inject}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
