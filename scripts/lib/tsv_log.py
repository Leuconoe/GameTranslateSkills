#!/usr/bin/env python3
"""tsv_log.py - append rows to a `<titles root>/_manage/*.tsv` log with one encoding/line-ending convention.

  python -I scripts/lib/tsv_log.py append <log.tsv> --header "c1<TAB>c2" (--rows rows.tsv | --row v1 v2 ...)
  python -I scripts/lib/tsv_log.py selftest

New file: UTF-8 with BOM (Excel / PowerShell 5 read Korean paths), CRLF, header first (--header required).
Existing file: its BOM and line ending are kept, --header (if given) must equal its header, a missing final newline
is repaired. Refuses a cell with TAB/CR/LF and a row whose column count differs from the header; nothing is written
on refusal. --rows: a UTF-8 TSV (a first line equal to the header is skipped). Never redirect console output into a
log (cp949 consoles); write it through this helper. Python import: append(path, rows, header=None).
"""
import argparse
import sys
import tempfile
from pathlib import Path


def append(path, rows, header=None):
    path, rows = Path(path), [[str(c) for c in r] for r in rows]
    if path.exists():
        raw = path.read_bytes()
        bom, text = raw.startswith(b'\xef\xbb\xbf'), raw.decode('utf-8-sig')
        eol = '\r\n' if '\r\n' in text else '\n'
        have = text.split(eol, 1)[0].split('\t')
        if header and list(header) != have:
            sys.exit(f'refuse: header {list(header)} != {path.name} header {have}')
        header, lead = have, ('' if not text or text.endswith(eol) else eol)
    else:
        if not header:
            sys.exit(f'refuse: {path} is new; pass --header')
        bom, eol, lead = True, '\r\n', '\t'.join(header) + '\r\n'
    bad = [f'row {i}: {len(r)} cols != {len(header)}' for i, r in enumerate(rows, 1) if len(r) != len(header)]
    bad += [f'row {i}: TAB/CR/LF in a cell' for i, r in enumerate(rows, 1) if any(ch in c for c in r for ch in '\t\r\n')]
    if bad:
        sys.exit('refuse: ' + '; '.join(bad[:10]))
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'ab') as fh:
        fh.write((b'\xef\xbb\xbf' if bom and not path.stat().st_size else b'') +
                 (lead + ''.join('\t'.join(r) + eol for r in rows)).encode('utf-8'))
    return len(rows)


def selftest():
    with tempfile.TemporaryDirectory(suffix=' [x]') as d:
        f = Path(d, '_manage', 'LOG.tsv')
        assert append(f, [['a', '경로 [JP]']], ['old', 'new']) == 1
        assert f.read_bytes() == '﻿old\tnew\r\na\t경로 [JP]\r\n'.encode('utf-8')
        append(f, [['b', 'c']])
        assert f.read_bytes().endswith(b'b\tc\r\n') and f.read_bytes().count(b'\xef\xbb\xbf') == 1
        g = Path(d, 'lf.tsv')
        g.write_bytes(b'x\ty\n1\t2')  # LF, no BOM, no final newline: kept / repaired
        append(g, [['3', '4']], ['x', 'y'])
        assert g.read_bytes() == b'x\ty\n1\t2\n3\t4\n'
        for rows, hdr in (([['1']], None), ([['1', 'a\tb']], None), ([['1', '2']], ['p', 'q'])):
            try:
                append(g, rows, hdr)
                raise AssertionError(f'accepted {rows} {hdr}')
            except SystemExit:
                assert g.read_bytes() == b'x\ty\n1\t2\n3\t4\n'
        try:
            append(Path(d, 'new.tsv'), [['1']])
            raise AssertionError('new file without header')
        except SystemExit:
            assert not Path(d, 'new.tsv').exists()
    print('selftest ok')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['append', 'selftest'])
    ap.add_argument('log', nargs='?')
    ap.add_argument('--header', help='TAB-separated column names (required for a new log)')
    ap.add_argument('--rows', help='UTF-8 TSV of rows to append')
    ap.add_argument('--row', nargs='+', help='one row as separate cells')
    sys.stdout.reconfigure(encoding='utf-8')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        return selftest()
    if not a.log or bool(a.rows) == bool(a.row):
        sys.exit('append needs <log.tsv> and exactly one of --rows / --row')
    header = a.header.split('\t') if a.header else None
    if a.rows:
        rows = [l.rstrip('\r').split('\t') for l in Path(a.rows).read_text(encoding='utf-8-sig').split('\n') if l.strip()]
        first = header or (Path(a.log).exists() and Path(a.log).read_text(encoding='utf-8-sig').splitlines()[0].split('\t'))
        rows = rows[1:] if rows and rows[0] == first else rows
    else:
        rows = [a.row]
    print(f'appended {append(a.log, rows, header)} rows -> {a.log}')


if __name__ == '__main__':
    sys.exit(main())
