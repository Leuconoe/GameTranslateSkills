"""unity_json_dict_adapter.py - bulk_tool adapter for Unity TextAssets that hold one flat JSON string dictionary per
(language, dictionary), found through the ResourceManager container (`Resources.Load` paths such as
`data/localization/en/common`). One language prefix is the slot replaced in place. Root = romfs (SRC_REL).

  python -I scripts/bulk/bulk_tool.py extract|check|merge|inject|verify|roundtrip -p <_work/TID> --adapter <this file> ...
  python -I unity_json_dict_adapter.py noop -p <_work/TID>     re-save every slot TextAsset unchanged: file byte-exact
  python -I unity_json_dict_adapter.py selftest

Config: <_work/TID>/30_translation/text/json_dict.json
  {"file": "Data/resources.assets", "manager": "Data/globalgamemanagers", "prefix": "data/localization/en/",
   "exclude": ["data/localization/en/ios"], "skip_keys": ["$type"],
   "token": "<[^<>]*>|\\{\\d+\\}|\\[/?CC\\]"}
  prefix: container prefix of the slot that is read and written (source = its current text, the slot the game shows).
  exclude: container paths left untouched. skip_keys: JSON keys never extracted (type annotations).
  token: optional regex of runtime markup the translation must keep (bulk_tool TOKEN). It is read when the module
  loads, from the project given by bulk_tool's -p/--project argument; without it TOKEN_DEFAULT applies.
Text form (asserted on every load by a byte-exact re-dump): optional UTF-8 BOM, then compact JSON
(`json.dumps(ensure_ascii=False, separators=(',', ':'))`, the Newtonsoft default), every value a string.
Row key: source_file = config file, source_key = `<container path>|<path_id>|<json key>`. Values holding real
LF/CR/TAB are stored as 2-char escapes with notes `esc`; inject turns them back.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from ucommon import UnityPy, esc, has_esc, overlay_root, unesc, w_atomic  # noqa: E402,F401

SRC_REL = '10_extract/romfs_original'
TOKEN_DEFAULT = r'<[^<>]*>|\{\d+\}'
BOM = '﻿'
CFG_REL = Path('30_translation') / 'text' / 'json_dict.json'


def _argv_project(argv):
    for i, a in enumerate(argv[:-1]):
        if a in ('-p', '--project'):
            return Path(argv[i + 1])
    return None


def _token():
    p = _argv_project(sys.argv)
    try:
        t = json.loads((p / CFG_REL).read_text(encoding='utf-8')).get('token') if p else None
    except FileNotFoundError:
        t = None
    return re.compile(t or TOKEN_DEFAULT)


TOKEN = _token()


def cfg_of(src_root):
    c = json.loads((Path(src_root).resolve().parent.parent / CFG_REL).read_text(encoding='utf-8'))
    c.setdefault('manager', 'Data/globalgamemanagers')
    c.setdefault('exclude', [])
    c.setdefault('skip_keys', ['$type'])
    return c


# ---------------- codec ----------------
def parse(s):
    """str -> (bom, dict); asserts dump(parse(s)) == s and string values only."""
    bom = s.startswith(BOM)
    d = json.loads(s[bom:])
    assert isinstance(d, dict) and all(isinstance(v, str) for v in d.values()), 'not a flat string dictionary'
    assert dump(bom, d) == s, 'json round trip'
    return bom, d


def dump(bom, d):
    return (BOM if bom else '') + json.dumps(d, ensure_ascii=False, separators=(',', ':'))


# ---------------- Unity access ----------------
def slot_ids(src_root, c):
    """[(container path, path_id)] of the slot, from the ResourceManager container (sorted by path)."""
    env = UnityPy.load(str(Path(src_root) / c['manager']))
    rm = [o for o in env.objects if o.type.name == 'ResourceManager']
    assert len(rm) == 1, 'ResourceManager'
    out = []
    for k, v in rm[0].read().m_Container:
        if k.startswith(c['prefix']) and k not in c['exclude']:
            out.append((k, v.m_PathID))
    assert out, f"no container path starts with {c['prefix']!r}"
    return sorted(out)


def load_slot(path, ids):
    """env, {path_id: (obj, typetree, bom, dict)} for the slot TextAssets of one serialized file."""
    env = UnityPy.load(str(path))
    want = {pid for _, pid in ids}
    tab = {}
    for o in env.objects:
        if o.path_id in want:
            assert o.type.name == 'TextAsset', (o.path_id, o.type.name)
            t = o.read_typetree()
            bom, d = parse(t['m_Script'])
            tab[o.path_id] = (o, t, bom, d)
    assert set(tab) == want, f'missing TextAssets {sorted(want - set(tab))[:5]}'
    return env, tab


def cell(v):
    return (esc(v), True) if re.search(r'[\n\r\t]', v) else (v, False)


# ---------------- adapter API ----------------
def extract(src_root):
    c = cfg_of(src_root)
    ids = slot_ids(src_root, c)
    _, tab = load_slot(Path(src_root) / c['file'], ids)
    for cp, pid in ids:
        for k, v in tab[pid][3].items():
            if k in c['skip_keys'] or not v.strip():
                continue
            text, e = cell(v)
            yield {'source_file': c['file'], 'source_key': f'{cp}|{pid}|{k}', 'ja': text, 'en': '',
                   'notes': 'json_dict;dict=' + cp.rsplit('/', 1)[-1] + (';esc' if e else '')}


def inject(rows, src_root, out_root):
    c = cfg_of(src_root)
    ids = slot_ids(src_root, c)
    env, tab = load_slot(Path(src_root) / c['file'], ids)
    touched = set()
    for r in rows:
        _, pid, k = r['source_key'].split('|', 2)
        o, t, bom, d = tab[int(pid)]
        assert k in d, (pid, k)
        v = unesc(r['value']) if has_esc(r) else r['value']
        if re.search(r'[\t\r\n]', v) and not has_esc(r):
            raise SystemExit(f"refuse {r['id']}: raw control char in value {v[:40]!r}")
        d[k] = v
        touched.add(int(pid))
    for pid in sorted(touched):
        o, t, bom, d = tab[pid]
        t['m_Script'] = dump(bom, d)
        parse(t['m_Script'])
        o.save_typetree(t)
    w_atomic(overlay_root(out_root) / c['file'], env.file.save())
    return [c['file']]


def read(roots, rows):
    if not rows:
        return []
    c = cfg_of(roots[-1])
    p = next(Path(x) / c['file'] for x in roots if (Path(x) / c['file']).exists())
    _, tab = load_slot(p, slot_ids(roots[-1], c))
    out = []
    for r in rows:
        _, pid, k = r['source_key'].split('|', 2)
        v = tab[int(pid)][3].get(k)
        out.append(None if v is None else cell(v)[0])
    return out


# ---------------- CLI ----------------
def noop(prj):
    rom = Path(prj) / SRC_REL
    c = cfg_of(rom)
    src = rom / c['file']
    env, tab = load_slot(src, slot_ids(rom, c))
    for o, t, bom, d in tab.values():
        t['m_Script'] = dump(bom, d)
        o.save_typetree(t)
    new, old = env.file.save(), src.read_bytes()
    print(f"noop {c['file']} assets={len(tab)} keys={sum(len(x[3]) for x in tab.values())} bytes={len(old)} "
          f"identical={new == old}")
    return 0 if new == old else 1


def selftest():
    s = BOM + '{"$type":"X, y","A":"a \\"q\\" <b>b</b>","B":"l1\\nl2\\r\\nl3","C":"é—’"}'
    bom, d = parse(s)
    assert bom and d['B'] == 'l1\nl2\r\nl3' and dump(bom, d) == s
    assert cell(d['B']) == ('l1\\nl2\\r\\nl3', True) and unesc(cell(d['B'])[0]) == d['B'] and cell('x') == ('x', False)
    for bad in ('{"A":1}', '{"A": "x"}', '["a"]', '{"A":"\\u00e9"}'):
        try:
            parse(bad)
            raise SystemExit(f'selftest: accepted {bad!r}')
        except AssertionError:
            pass
    assert _argv_project(['x', '-p', 'P', 'y']) == Path('P') and _argv_project(['x']) is None
    t = re.compile(r'<[^<>]*>|\{\d+\}|\[/?CC\]')
    assert t.findall('[CC]a[/CC] <i>b</i> {0} [OUR]') == ['[CC]', '[/CC]', '<i>', '</i>', '{0}']
    print('unity_json_dict_adapter selftest OK')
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
