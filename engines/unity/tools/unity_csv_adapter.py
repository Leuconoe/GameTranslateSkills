"""unity_csv_adapter.py - bulk_tool adapter for a Unity TextAsset holding a CSV localization table
(`ID,<lang>,<lang>,...` columns, one language replaced in place). Root = romfs (SRC_REL).

  python -I scripts/bulk/bulk_tool.py extract|inject|verify|roundtrip -p <_work/TID> --adapter <this file> ...
  python -I unity_csv_adapter.py noop -p <_work/TID>     re-save the table unchanged: every object raw-exact
  python -I unity_csv_adapter.py selftest

Config: <_work/TID>/30_translation/text/csv_table.json (found from the src root = <_work/TID>/10_extract/romfs_original)
  {"file": "Data/resources.assets", "textasset": "Message00", "id_col": "ID", "source_cols": ["JP", "EN"],
   "ref_col": "EN", "target_col": "EN", "comma": "¸"}
  source_cols: first non-empty cell is the row's source (notes `src=<col>`); ref_col goes to the manifest `en` column.
  target_col: the language slot that receives the value (the slot the game shows by default).
  comma: the table's in-cell comma substitute (the game turns it back into ','); manifest text uses ',' and inject
  writes the substitute, so translators type a normal comma.
Table form (asserted by a byte-exact reparse on every load): UTF-8 (BOM kept), LF rows, ',' separators, each non-empty
cell wrapped in '"' (',' or LF inside is kept, never '"'), empty cells bare. Rows without an ID (notes) and the
header row are never extracted. A value with '"', a raw line break or a TAB is refused on inject.
Row key: source_file = config file, source_key = `<textasset>|<path_id>|<ID>`; read() returns the target cell.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from ucommon import UnityPy, overlay_root, w_atomic  # noqa: E402,F401

SRC_REL = '10_extract/romfs_original'
TOKEN = re.compile(r'###|#\d+#|%%|<[^<>]*>|\{\d+\}')  # %% = in-text line break, ### / #1# = runtime substitutions
BREAK = re.compile(r'%%')
BOM = '﻿'


def cfg_of(src_root):
    p = Path(src_root).resolve().parent.parent / '30_translation' / 'text' / 'csv_table.json'
    c = json.loads(p.read_text(encoding='utf-8'))
    c.setdefault('id_col', 'ID')
    c.setdefault('comma', '')
    c.setdefault('ref_col', '')
    return c


# ---------------- table codec ----------------
def parse(s):
    """str -> (bom, [[cell]]) ; asserts the exact quoting form (dump(parse(s)) == s)."""
    bom = s.startswith(BOM)
    t, i, rows = s[bom:], 0, [[]]
    while True:  # quoted cells may hold ',' or LF (note rows); never '"'
        if t.startswith('"', i):
            j = t.index('"', i + 1)
            rows[-1].append(t[i + 1:j])
            i = j + 1
        else:
            rows[-1].append('')
        if i == len(t):
            break
        assert t[i] in ',\n', f'csv form at {i}: {t[max(0, i - 40):i + 40]!r}'
        if t[i] == '\n':
            rows.append([])
        i += 1
    assert dump(bom, rows) == s, 'csv round trip'
    return bom, rows


def dump(bom, rows):
    return (BOM if bom else '') + '\n'.join(','.join(f'"{c}"' if c else '' for c in r) for r in rows)


def header(rows, id_col):
    for i, r in enumerate(rows):
        if r and r[0] == id_col:
            return i, {n: j for j, n in enumerate(r)}
    raise SystemExit(f'csv: no header row starting with {id_col!r}')


def index(rows, hi):
    """ID -> row index of every ID row with text (empty IDs are notes; an ID row with only empty cells, e.g. a stray
    first line, is ignored). Duplicate IDs among text rows are refused."""
    ix = {}
    for i, r in enumerate(rows):
        if i != hi and r[0] and any(r[1:]):
            assert r[0] not in ix, f'duplicate id {r[0]}'
            ix[r[0]] = i
    return ix


# ---------------- Unity access ----------------
def text_asset(path, name):
    env = UnityPy.load(str(path))
    hits = [o for o in env.objects if o.type.name == 'TextAsset' and o.peek_name() == name]
    assert len(hits) == 1, f'TextAsset {name}: {len(hits)} hits in {path}'
    o = hits[0]
    t = o.read_typetree()
    return env, o, t


def load_table(path, c):
    env, o, t = text_asset(path, c['textasset'])
    bom, rows = parse(t['m_Script'])
    hi, cols = header(rows, c['id_col'])
    return env, o, t, bom, rows, hi, cols


def disp(s, c):
    return s.replace(c['comma'], ',') if c['comma'] else s


def enc(s, c):
    return s.replace(',', c['comma']) if c['comma'] else s


# ---------------- adapter API ----------------
def extract(src_root):
    c = cfg_of(src_root)
    _, o, _, _, rows, hi, cols = load_table(Path(src_root) / c['file'], c)
    srcs = [(n, cols[n]) for n in c['source_cols']]
    ref = cols.get(c['ref_col'])
    for i, r in enumerate(rows):
        if i == hi or not r[0]:
            continue
        name, ci = next(((n, j) for n, j in srcs if r[j]), (None, None))
        if name is None:
            continue
        yield {'source_file': c['file'], 'source_key': f"{c['textasset']}|{o.path_id}|{r[0]}", 'ja': disp(r[ci], c),
               'en': disp(r[ref], c) if ref is not None else '', 'notes': f'csv;src={name}'}


def inject(rows, src_root, out_root):
    c = cfg_of(src_root)
    env, o, t, bom, tab, hi, cols = load_table(Path(src_root) / c['file'], c)
    ix, tc = index(tab, hi), cols[c['target_col']]
    for r in rows:
        v = r['value']
        if re.search(r'["\t\r\n]', v):
            raise SystemExit(f"refuse {r['id']}: quote / TAB / line break in value {v[:40]!r}")
        tab[ix[r['source_key'].split('|', 2)[2]]][tc] = enc(v, c)
    t['m_Script'] = dump(bom, tab)
    parse(t['m_Script'])
    o.save_typetree(t)
    w_atomic(overlay_root(out_root) / c['file'], env.file.save())
    return [c['file']]


def read(roots, rows):
    if not rows:
        return []
    c = cfg_of(roots[-1])
    p = next(Path(x) / c['file'] for x in roots if (Path(x) / c['file']).exists())
    _, _, _, _, tab, hi, cols = load_table(p, c)
    ix, tc = index(tab, hi), cols[c['target_col']]
    out = []
    for r in rows:
        i = ix.get(r['source_key'].split('|', 2)[2])
        out.append(None if i is None else disp(tab[i][tc], c))
    return out


# ---------------- CLI ----------------
def noop(prj):
    rom = Path(prj) / SRC_REL
    c = cfg_of(rom)
    src = rom / c['file']
    env, o, t, bom, tab, hi, cols = load_table(src, c)
    t['m_Script'] = dump(bom, tab)
    o.save_typetree(t)
    new, old = env.file.save(), src.read_bytes()
    print(f"noop {c['file']} rows={len(tab)} cols={list(cols)} bytes={len(old)} identical={new == old}")
    return 0 if new == old else 1


def selftest():
    s = BOM + '"X",,,\n"ID","JP","EN","ZH"\n,"note, x","n\nm",\n"A","あ、い","a¸ b",""\n"B",,"only en","b"'
    try:
        parse(s)
        raise AssertionError('"" cell must be refused')
    except AssertionError as e:
        assert 'csv form' in str(e) or 'round trip' in str(e), e
    s = s.replace('""', '')
    bom, rows = parse(s)
    assert bom and dump(bom, rows) == s and rows[3] == ['A', 'あ、い', 'a¸ b', '']
    hi, cols = header(rows, 'ID')
    assert hi == 1 and cols == {'ID': 0, 'JP': 1, 'EN': 2, 'ZH': 3} and index(rows, hi) == {'A': 3, 'B': 4}
    c = {'comma': '¸'}
    assert disp('a¸ b', c) == 'a, b' and enc('가, 나', c) == '가¸ 나'
    assert parse('"a,b",')[1] == [['a,b', '']]
    for bad in ('"a"b",""', 'x,"b', 'a'):
        try:
            parse(bad)
            raise SystemExit(f'selftest: accepted {bad!r}')
        except AssertionError:
            pass
    assert TOKEN.findall('###GET %%#1#～<color=#F00>x</color>') == ['###', '%%', '#1#', '<color=#F00>', '</color>']
    print('unity_csv_adapter selftest OK')
    return 0


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['noop', 'selftest'])
    ap.add_argument('-p')
    a = ap.parse_args(argv)
    return selftest() if a.cmd == 'selftest' else noop(a.p)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
