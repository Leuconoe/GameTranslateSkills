#!/usr/bin/env python3
"""krkr_adapter.py - bulk_tool adapter for KiriKiri Z titles with LOOSE RomFS files (no xp3, no M2 .m wrapping).

  python -I bulk_tool.py extract|inject|verify|roundtrip -p <_work/TID> --adapter krkr_adapter.py [--out DIR]
  python -I krkr_adapter.py selftest

Sources under SRC_REL (= effective RomFS: base + update already merged by the extract step):
  scn/*.scn                 emote PSB scenario; rows exactly as m2_adapter.values (dlg s<i>/t<j>, title, sel<k>,
                            selinfo) + *speaker / *disp display-name rows (texts[j][1][0][0]; texts[j][0] is an object id
                            used by stand/face/voice commands and is never rewritten)
  locale/tipsindex.ini      L<line> tipsidx : last TAB field of `\\t<id>\\t<idx>\\t<title>` lines (UTF-16LE BOM, CRLF)
  locale/tipsdetail.ks      L<line> tips    : body lines (not blank / `;` comment / `*label` / `@tag`)
Ruby: scn `[reading]base` and ks `[ruby text=..]` are not tokens here; Korean drops them (JP residue check catches them).
scn plain copies: a line whose display text has `\\n` or ruby carries texts[j][1][0][3] (ruby -> reading, `・` dropped, an
emphasis-only `[・]x` -> x) and [4] (ruby -> base), both without `\\n`; the save-slot summary reads them. Inject rewrites
them from every changed dlg value (and appends them to a 3-field line whose value now needs them); no new rows/keys.
Compiled TJS2 bytecode (`TJS2100`) UI strings are NOT covered (needs a TJS2 string-pool tool).
"""
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m2_adapter as M  # noqa: E402
import psb  # noqa: E402

SRC_REL = '10_extract/romfs_original'
TOKEN = re.compile(r'<[^<>]*>|\{\d+\}|%[-+ 0-9.]*[sdfx]')  # no `[..]`: ruby brackets are dropped in Korean
TEXTS = ('locale/tipsindex.ini', 'locale/tipsdetail.ks')
esc, unesc = M.esc, M.unesc


RUBY = re.compile(r'\[([^\[\]]*)\](.)')  # reading applies to the one following character


def plain(s, reading):
    """scn plain copy of a display string: [3] = plain(s, True), [4] = plain(s, False)"""
    return RUBY.sub(lambda m: (m.group(1).replace('・', '') or m.group(2)) if reading else m.group(2),
                    s.replace('\\n', ''))


def _plain_copy(L):
    r, b = plain(L[1], True), plain(L[1], False)
    if len(L) >= 5:
        L[3], L[4] = r, b
    elif len(L) == 3 and (r, b) != (L[1], L[1]):
        L.extend([r, b])


def _scn(root):
    return sorted(Path(root).glob('scn/*.scn'))


def _lines(path):
    return path.read_bytes().decode('utf-16').split('\r\n')


def _text_rows(rel, lines):
    for i, s in enumerate(lines, 1):
        if rel.endswith('.ini'):
            f = s.split('\t')
            if len(f) == 4 and f[3]:
                yield f'L{i}', 'tipsidx', f[3]
        elif s.strip() and not s.startswith((';', '*', '@')):
            yield f'L{i}', 'tips', s


def extract(src_root):
    src = Path(src_root)
    spk, disp = {}, {}
    for f in _scn(src):
        raw = f.read_bytes()
        for k, kind, v, extra in M.values(f.name, raw):
            yield {'source_file': f'scn/{f.name}', 'source_key': k, 'ja': esc(v), 'notes': kind, 'speaker': esc(extra)}
        for n, d in M.speakers(raw):
            if d is not None:
                disp[d] = disp.get(d, 0) + 1
            elif n is not None:
                spk[n] = spk.get(n, 0) + 1
    for rel in TEXTS:
        if (src / rel).exists():
            for k, kind, v in _text_rows(rel, _lines(src / rel)):
                yield {'source_file': rel, 'source_key': k, 'ja': esc(v), 'notes': kind}
    for sf, m in (('*speaker', spk), ('*disp', disp)):
        for n, c in sorted(m.items(), key=lambda x: -x[1]):
            yield {'source_file': sf, 'source_key': esc(n), 'ja': esc(n), 'notes': f'{sf[1:]};count={c}'}


def inject(rows, src_root, out_root):
    src, out = Path(src_root), Path(out_root)
    vals, spk, disp = M._maps(rows)
    written = []
    for f in _scn(src):
        sf = f'scn/{f.name}'
        if sf in vals or spk or disp:
            raw = f.read_bytes()
            nr = M.apply(f.name, raw, vals.get(sf, {}), spk, disp, _plain_copy)
            if sf in vals or nr != raw:
                (out / sf).parent.mkdir(parents=True, exist_ok=True)
                (out / sf).write_bytes(nr)
                written.append(sf)
    for rel in TEXTS:
        if rel in vals:
            lines = _lines(src / rel)
            for k, v in vals[rel].items():
                i = int(k[1:]) - 1
                if rel.endswith('.ini'):
                    f = lines[i].split('\t')
                    lines[i] = '\t'.join(f[:3] + [v])
                else:
                    lines[i] = v
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            bom = b'\xff\xfe' if (src / rel).read_bytes()[:2] == b'\xff\xfe' else b''  # keep the source's BOM state
            (out / rel).write_bytes(bom +'\r\n'.join(lines).encode('utf-16-le'))
            written.append(rel)
    return written


def read(roots, rows):
    roots = [Path(r) for r in roots]

    def pick(rel):
        return next(r / rel for r in roots if (r / rel).exists())
    cache = {}

    def entry(sf):
        if sf not in cache:
            p = pick(sf)
            if sf.startswith('scn/'):
                cache[sf] = {k: esc(v) for k, _, v, _ in M.values(p.name, p.read_bytes())}
            else:
                cache[sf] = {k: esc(v) for k, _, v in _text_rows(sf, _lines(p))}
        return cache[sf]
    named, ids = {}, {}
    if any(r['source_file'] in ('*speaker', '*disp') for r in rows):
        for f in _scn(roots[-1]):
            new = pick(f'scn/{f.name}')
            for (n0, d0), (n1, d1) in zip(M.speakers(f.read_bytes()), M.speakers(new.read_bytes())):
                if n0 is not None:
                    ids.setdefault(('*speaker', esc(n0)), set()).add(esc(n1))
                if n0 is not None or d0 is not None:
                    k = ('*speaker', esc(n0)) if d0 is None else ('*disp', esc(d0))
                    named.setdefault(k, set()).add(esc(d1 if d1 is not None else n1))
    out = []
    for r in rows:
        if r['source_file'] in ('*speaker', '*disp'):
            got = named.get((r['source_file'], r['source_key'])) or ids.get((r['source_file'], r['source_key']), set())
            out.append(next(iter(got)) if len(got) == 1 else f'<{len(got)} values>')
        else:
            out.append(entry(r['source_file']).get(r['source_key']))
    return out


def selftest():
    scn = {'scenes': [{'title': '', 'texts': [
        ['海斗', [[None, '[ひとみ]眸が\\n揺れる', 7, 'ひとみが揺れる', '眸が揺れる']], None, 200, {}],
        [None, [[None, '静かだ。', 4]], None, 200, {}],
        ['凛', [['？？？', '「誰？」', 4]], None, 200, {}],
        [None, [[None, '[・]す[・]べ[・]て\\n[スポ・ツ]Ｓだ', 6, 'すべてスポツだ', 'すべてＳだ']], None, 200, {}]],
        'selects': [{'text': '居酒屋って？'}]}]}
    with tempfile.TemporaryDirectory() as d:
        src, out = Path(d) / 'src', Path(d) / 'out'
        (src / 'scn').mkdir(parents=True)
        (src / 'locale').mkdir()
        (src / 'scn/a.txt.scn').write_bytes(psb.dump(scn))
        (src / 'locale/tipsindex.ini').write_bytes(b'\xff\xfe' + 'case1\r\n\t1001\t0\t喫煙所\r\n'.encode('utf-16-le'))
        (src / 'locale/tipsdetail.ks').write_bytes(
            b'\xff\xfe' + ';c\r\n*word1001|きつえんじょ\r\n場所。\r\n'.encode('utf-16-le'))
        rows = list(extract(src))
        by = {(r['source_file'], r['source_key']): r for r in rows}
        assert by[('scn/a.txt.scn', 's0/t0')]['ja'] == '[ひとみ]眸が\\\\n揺れる'
        assert by[('scn/a.txt.scn', 's0/sel0')]['ja'] == '居酒屋って？'
        assert by[('locale/tipsindex.ini', 'L2')]['ja'] == '喫煙所' and by[('locale/tipsdetail.ks', 'L3')]['ja'] == '場所。'
        assert ('*speaker', '海斗') in by and ('*disp', '？？？') in by and ('*speaker', '凛') not in by
        sl = psb.PSB((src / 'scn/a.txt.scn').read_bytes()).root()['scenes'][0]['texts']
        assert all((plain(L[1], True), plain(L[1], False)) == (L[3], L[4]) for t in sl for L in t[1] if len(L) >= 5)
        ko = {'s0/t0': '눈동자가\\\\n흔들린다', 's0/t1': '[고요]정적이\\\\n흐른다', 'L2': '흡연소', 'L3': '장소.',
              '海斗': '카이토', '？？？': '？？？'}
        for r in rows:
            r['value'] = ko.get(r['source_key'], r['ja'])
        assert sorted(inject(rows, src, out)) == ['locale/tipsdetail.ks', 'locale/tipsindex.ini', 'scn/a.txt.scn']
        got = read([out, src], rows)
        assert got == [r['value'] for r in rows], got
        t = psb.PSB((out / 'scn/a.txt.scn').read_bytes()).root()['scenes'][0]['texts']
        assert t[0][0] == '海斗' and t[0][1][0][0] == '카이토' and t[1][1][0][0] is None  # id kept, display set
        assert t[0][1][0][3:] == ['눈동자가흔들린다'] * 2  # plain copies follow the Korean line
        assert t[1][1][0][1:] == ['[고요]정적이\\n흐른다', 10, '고요적이흐른다', '정적이흐른다']  # appended to a 3-field line
        assert t[2][1][0][1:] == ['「誰？」', 4] and t[3][1][0] == sl[3][1][0]  # unchanged lines stay as they were
        assert (out / 'locale/tipsindex.ini').read_bytes().decode('utf-16') == 'case1\r\n\t1001\t0\t흡연소\r\n'
        for r in rows:
            r['value'] = r['ja']
        out2 = Path(d) / 'out2'
        inject(rows, src, out2)
        for rel in ('scn/a.txt.scn', *TEXTS):  # identity round trip is byte-exact
            assert (out2 / rel).read_bytes() == (src / rel).read_bytes(), rel
    print('krkr_adapter selftest OK')


if __name__ == '__main__':
    selftest() if sys.argv[1:] == ['selftest'] else sys.exit(__doc__)
