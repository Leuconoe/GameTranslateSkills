"""studio51_table_adapter.py - bulk_tool adapter for Studio51 (PinkLady engine) `Studio51.Localization.Table`
MonoBehaviours: typetree-stripped, parsed raw. Root = romfs (SRC_REL).

  python -I scripts/bulk/bulk_tool.py extract|inject|verify|roundtrip -p <_work/TID> --adapter <this file> ...
  python -I studio51_table_adapter.py noop -p <_work/TID>              every table re-encoded unchanged: file byte-exact
  python -I studio51_table_adapter.py mutation -p <_work/TID> --out D  every row -> Hangul probe (tokens/line breaks
                                                                       kept), inject, read back, re-parse: mismatch 0
  python -I studio51_table_adapter.py selftest

Raw form (after the MonoBehaviour head m_GameObject/m_Enabled/m_Script): m_Name, table id, int32 count, then count x
(key, LANGS strings). Unity string = int32 byte length + UTF-8 + pad to 4. Every table must consume its object exactly.
Config (optional) <_work/TID>/30_translation/text/studio51_table.json:
  {"file": "Data/globalgamemanagers.assets", "langs": 2, "src_col": 0, "ref_col": 1, "target_col": 0}
  col = language index after the key (Expelled from Paradise: 0 = Japanese, 1 = English).
Row key: source_file = config file, source_key = `<table m_Name>|<path_id>|<entry key>`. Real LF/CR/TAB in a cell is
written as `\\n` `\\r` `\\t` in the manifest (notes `esc`). Rows whose source cell is empty are not extracted.
The `Speaker` table key IS the lookup name (Japanese) - only its value column is translated; keys never change.
"""
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from ucommon import UnityPy, esc, overlay_root, unesc, w_atomic  # noqa: E402

SRC_REL = '10_extract/romfs_original'
TOKEN = re.compile(r'<[^<>]*>|\{[^{}]*\}')  # <ruby=..>..</ruby> <bind=..> <sprite name=..> <mark=..> {0} {1:00}
CLASS = 'Table'
JP = re.compile(r'[぀-ヿ一-鿿]')
DEF = {'file': 'Data/globalgamemanagers.assets', 'langs': 2, 'src_col': 0, 'ref_col': 1, 'target_col': 0}


def cfg_of(src_root):
    p = Path(src_root).resolve().parent.parent / '30_translation' / 'text' / 'studio51_table.json'
    c = dict(DEF)
    if p.exists():
        c.update(json.loads(p.read_text(encoding='utf-8')))
    return c


# ---------------- raw codec ----------------
def rstr(b, p):
    n = struct.unpack_from('<i', b, p)[0]
    if not 0 <= n <= len(b) - p - 4:
        raise ValueError(f'string length {n} at {p}')
    s = b[p + 4:p + 4 + n].decode('utf-8')
    p += 4 + n
    return s, p + (-p % 4)


def wstr(s):
    b = s.encode('utf-8')
    return struct.pack('<i', len(b)) + b + b'\0' * (-len(b) % 4)


def parse(raw, langs):
    """raw -> (head bytes, name, table id, [(key, [cells])]); asserts exact consumption and dump identity."""
    name, p = rstr(raw, 28)
    tid, p = rstr(raw, p)
    cnt = struct.unpack_from('<i', raw, p)[0]
    p += 4
    ents = []
    for _ in range(cnt):
        key, p = rstr(raw, p)
        cells = []
        for _ in range(langs):
            v, p = rstr(raw, p)
            cells.append(v)
        ents.append((key, cells))
    assert p == len(raw), f'table {name}: {len(raw) - p} trailing bytes'
    t = (raw[:28], name, tid, ents)
    assert dump(t) == raw, f'table {name}: re-encode differs'
    return t


def dump(t):
    head, name, tid, ents = t
    return head + wstr(name) + wstr(tid) + struct.pack('<i', len(ents)) + b''.join(
        wstr(k) + b''.join(wstr(v) for v in cells) for k, cells in ents)


def tables(env):
    """[(object, parsed)] of every MonoBehaviour whose script class is Table (script in the same file)."""
    scripts = {o.path_id: o.read() for o in env.objects if o.type.name == 'MonoScript'}
    out = []
    for o in env.objects:
        if o.type.name != 'MonoBehaviour':
            continue
        raw = o.get_raw_data()
        fid, pid = struct.unpack_from('<iq', raw, 16)
        sc = scripts.get(pid) if fid == 0 else None
        if sc is not None and sc.m_ClassName == CLASS:
            out.append((o, raw))
    return out


def load(path, c):
    env = UnityPy.load(str(path))
    tabs = {}
    for o, raw in tables(env):
        t = parse(raw, c['langs'])
        keys = [k for k, _ in t[3]]
        assert len(keys) == len(set(keys)), f'duplicate key in table {t[1]}'
        tabs[(t[1], o.path_id)] = (o, t)
    return env, tabs


def split_key(sk):
    name, pid, key = sk.split('|', 2)
    return (name, int(pid)), key


# ---------------- adapter API ----------------
def extract(src_root):
    c = cfg_of(src_root)
    _, tabs = load(Path(src_root) / c['file'], c)
    for (name, pid), (_, t) in tabs.items():
        for key, cells in t[3]:
            s = cells[c['src_col']]
            if not s:
                continue
            ref = cells[c['ref_col']] if c.get('ref_col') is not None else ''
            e = bool(re.search(r'[\n\r\t]', s + ref))
            notes = ['s51', f'tab={name}'] + (['esc'] if e else []) + ([] if JP.search(s) else ['nojp'])
            if name == 'Speaker':
                notes.insert(0, 'speaker')
            yield {'source_file': c['file'], 'source_key': f'{name}|{pid}|{key}', 'ja': esc(s),
                   'en': esc(ref), 'notes': ';'.join(notes)}


def inject(rows, src_root, out_root):
    c = cfg_of(src_root)
    env, tabs = load(Path(src_root) / c['file'], c)
    by = {}
    for r in rows:
        tk, key = split_key(r['source_key'])
        by.setdefault(tk, {})[key] = unesc(r['value'])
    for tk, vals in by.items():
        o, (head, name, tid, ents) = tabs[tk]
        ix = {k: i for i, (k, _) in enumerate(ents)}
        for key, v in vals.items():
            ents[ix[key]][1][c['target_col']] = v
        new = dump((head, name, tid, ents))
        parse(new, c['langs'])
        o.set_raw_data(new)
    w_atomic(overlay_root(out_root) / c['file'], env.file.save())
    return [c['file']]


def read(roots, rows):
    if not rows:
        return []
    c = cfg_of(roots[-1])
    p = next(Path(x) / c['file'] for x in roots if (Path(x) / c['file']).exists())
    _, tabs = load(p, c)
    out = []
    for r in rows:
        tk, key = split_key(r['source_key'])
        hit = next((cells for k, cells in tabs[tk][1][3] if k == key), None) if tk in tabs else None
        out.append(None if hit is None else esc(hit[c['target_col']]))
    return out


# ---------------- CLI ----------------
def noop(prj):
    rom = Path(prj) / SRC_REL
    c = cfg_of(rom)
    src = rom / c['file']
    env, tabs = load(src, c)
    for o, t in tabs.values():
        o.set_raw_data(dump(t))
    # UnityPy re-packs object padding (file size differs), so the gate is: every object raw-exact, same object/type set
    old = {o.path_id: (o.type.name, o.get_raw_data()) for o in UnityPy.load(str(src)).objects}
    new = {o.path_id: (o.type.name, o.get_raw_data()) for o in UnityPy.load(env.file.save()).objects}
    same = old == new
    rows = sum(len(t[3]) for _, t in tabs.values())
    print(f"noop {c['file']} tables={len(tabs)} entries={rows} objects={len(old)} all_objects_raw_exact={same}")
    return 0 if same else 1


def probe(s):
    """Hangul probe keeping tokens and line breaks: every non-token, non-space, non-escape run -> 가나다... cycle."""
    out, i, n = [], 0, 0
    for m in re.finditer(TOKEN.pattern + r'|\\[nrt]|\s+', s):
        seg = s[i:m.start()]
        out.append(''.join(chr(0xAC00 + (n + j) * 28 % 11172) for j in range(len(seg))))
        n += len(seg)
        out.append(m.group(0))
        i = m.end()
    seg = s[i:]
    out.append(''.join(chr(0xAC00 + (n + j) * 28 % 11172) for j in range(len(seg))))
    return ''.join(out)


def mutation(prj, out):
    rom = Path(prj) / SRC_REL
    rows = [dict(r, value=probe(r['ja'])) for r in extract(rom)]
    for i, r in enumerate(rows):
        r['id'] = str(i)
    inject(rows, rom, out)
    got = read([overlay_root(out), rom], rows)
    bad = [r['source_key'] for r, g in zip(rows, got) if g != r['value']]
    tok = [r['source_key'] for r in rows if TOKEN.findall(r['ja']) != TOKEN.findall(r['value'])]
    print(f'mutation rows={len(rows)} mismatch={len(bad)} token_drift={len(tok)} out={overlay_root(out)}')
    for b in bad[:10]:
        print('MISMATCH', b)
    return 0 if not bad and not tok else 1


def selftest():
    head = b'\0' * 12 + b'\1\0\0\0' + struct.pack('<iq', 0, 5) + b'\0' * 0
    head = head[:28]
    ents = [('k1', ['「あ」\n二行', '"A"']), ('名前', ['名前', 'Name']), ('e', ['', 'only en'])]
    raw = dump((head, 'Session001', 'Session001', ents))
    t = parse(raw, 2)
    assert t[1] == 'Session001' and t[3] == ents and len(raw) % 4 == 0
    for bad in (raw + b'\0\0\0\0', raw[:-4]):
        try:
            parse(bad, 2)
            raise SystemExit('selftest: accepted malformed table')
        except (AssertionError, ValueError, struct.error, UnicodeDecodeError):
            pass
    assert esc('a\nb') == 'a\\nb' and unesc('a\\nb') == 'a\nb'
    p = probe('<ruby=い>淹</ruby>れて\\n{0}<bind=select>選択')
    assert TOKEN.findall(p) == ['<ruby=い>', '</ruby>', '{0}', '<bind=select>'] and '\\n' in p and not JP.search(
        TOKEN.sub('', p)), p
    assert split_key('Speaker|12|？？？（男A）') == (('Speaker', 12), '？？？（男A）')
    print('studio51_table_adapter selftest OK')
    return 0


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['noop', 'mutation', 'selftest'])
    ap.add_argument('-p')
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    if a.cmd == 'selftest':
        return selftest()
    if a.cmd == 'mutation':
        if not a.out or Path(a.out).exists():
            sys.exit('refuse: --out must be a new directory')
        return mutation(a.p, a.out)
    return noop(a.p)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
