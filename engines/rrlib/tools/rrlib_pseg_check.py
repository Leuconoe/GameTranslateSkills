#!/usr/bin/env python3
"""Same-line `#P(x,y)` segment overlap check for rrlib tatc text, in estimated runtime pixels.

A row may hold several `#P(x,y)text` segments on one line (`\\n`-separated in the manifest); segments with the same y
are laid out side by side, so a Korean segment that is wider than the gap to the next x overlaps it at runtime.
Model (calibrated on Eden, Kashokuden r1/r2 2026-11-26): width units W/F/A = 2, else 1 (tokens/ruby readings
stripped); per scene (tatc source_file) the JP unit width u = min(18, min over JP same-y pairs of room_px / jp_units)
(JP never overlaps); KO px = ko_units * u * 0.944 (Hangul ~17 px where JP is 18).  Flag when KO px > room_px - 10,
or when a segment runs past x = max(1900, the JP segment's own end).

  python -I rrlib_pseg_check.py check <translation_manifest.tsv> [overlay edits.tsv (id, ko) ...]
  python -I rrlib_pseg_check.py selftest
Exit 1 when any segment is over.  Fix rows with bulk_tool review-apply (category pseg_width), then re-run.
"""
import collections
import csv
import re
import sys
import unicodedata

TOK = re.compile(r'#C\([^)]*\)|#T\d|#LC|#KW|\$\{[^}]*\}')
RUBY = re.compile(r'#R\([^,]*,([^)]*)\)')
SEG = re.compile(r'#P\((\d+),(\d+)\)')
KO_RATIO, UNIT_MAX, MARGIN, RIGHT = 0.944, 18.0, 10, 1900


def units(s):
    return sum(2 if unicodedata.east_asian_width(c) in 'WFA' else 1 for c in RUBY.sub(r'\1', TOK.sub('', s)))


def segs(t):
    return [(int(m[1]), int(m[2]), units(ln[m.end():])) for ln in t.split('\\n') if (m := SEG.match(ln))]


def check(rows, ko):
    """rows: dicts with id, source_file, ja; ko: id -> Korean text. Returns a list of finding strings."""
    u = collections.defaultdict(lambda: UNIT_MAX)
    for r in rows:
        js = segs(r['ja'])
        for a, b in zip(js, js[1:]):
            if a[1] == b[1] and a[2] and b[0] > a[0]:  # same-x pairs (stacked/overdrawn segments) carry no width info
                u[r['source_file']] = min(u[r['source_file']], (b[0] - a[0]) / a[2])
    out = []
    for r in rows:
        i = r['id']
        ks, k = segs(ko.get(i) or ''), KO_RATIO * u[r['source_file']]
        for j, (a, b) in enumerate(zip(ks, ks[1:])):  # same/left x = #T1/#T2 alternates or a new line, not side by side
            if a[1] == b[1] and b[0] > a[0] and a[2] * k > b[0] - a[0] - MARGIN:
                out.append(f'{i}\tseg{j}\tko_px {round(a[2] * k)}\troom_px {b[0] - a[0]}\tunits_max {int((b[0] - a[0] - MARGIN) / k)}')
        js = segs(r['ja'])
        for n, (x, y, ww) in enumerate(ks):
            jend = js[n][0] + js[n][2] * u[r['source_file']] if n < len(js) else 0
            if x + ww * k > max(RIGHT, jend):
                out.append(f'{i}\tseg{n}\toffscreen x {x}\tunits {ww}\tunits_max {int((RIGHT - x) / k)}')
    return out


def read_tsv(path):
    csv.field_size_limit(1 << 30)
    return list(csv.DictReader(open(path, encoding='utf-8-sig'), delimiter='\t', quoting=csv.QUOTE_NONE))


def selftest():
    rows = [dict(id='A', source_file='s1', ja='#P(100,900)あいうえお\\n#P(400,900)かき'),   # JP 10 units / 300 px -> u 18
            dict(id='B', source_file='s1', ja='#P(100,900)あ\\n#P(300,900)い'),
            dict(id='C', source_file='s2', ja='#P(1800,900)あ'),
            dict(id='D', source_file='s2', ja='#P(460,790)#T1「あ\\n#P(460,790)#T2「い\\n#P(460,790)#T0　う')]  # alternates
    ko = {'A': '#P(100,900)가나다라마바사\\n#P(400,900)아자',  # 14 units * 17 = 238 <= 290 ok
          'B': '#P(100,900)가나다라마바사아자차카\\n#P(300,900)타',  # 20 units * 17 = 340 > 190 -> over
          'C': '#P(1800,900)가나다라마',  # 1800 + 10*17 = 1970 > 1900 -> offscreen
          'D': '#P(460,790)#T1「가나다라마바사\\n#P(460,790)#T2「가나다\\n#P(460,790)#T0　가나다라마바사'}  # not flagged
    f = check(rows, ko)
    assert [x.split('\t')[0] for x in f] == ['B', 'C'], f
    assert units('#C(1,2)가#R(漢,かん)a${FirstName}') == 2 + 4 + 1
    ko['B'] = '#P(100,900)가나다\\n#P(300,900)타'
    assert [x.split('\t')[0] for x in check(rows, ko)] == ['C']
    print('selftest OK')


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    if sys.argv[1:2] == ['selftest']:
        return selftest()
    if sys.argv[1:2] != ['check'] or len(sys.argv) < 3:
        raise SystemExit(__doc__)
    rows = read_tsv(sys.argv[2])
    ko = {r['id']: r['target_ko'] for r in rows}
    for f in sys.argv[3:]:
        ko.update({r['id']: r['ko'] for r in read_tsv(f)})
    found = check(rows, ko)
    print('\n'.join(found))
    print('over', len(found), 'rows', len(rows))
    sys.exit(1 if found else 0)


if __name__ == '__main__':
    main()
