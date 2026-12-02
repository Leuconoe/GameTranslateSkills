"""unity_l10n_adapter.py - bulk_tool adapter for key/value localization stores of Unity titles. Root = romfs (SRC_REL).

  python -I scripts/bulk/bulk_tool.py extract|inject|verify|roundtrip -p <_work/TID> --adapter <this file> ...
  python -I unity_l10n_adapter.py noop -p <_work/TID>              every owned object re-encoded unchanged: raw-exact
  python -I unity_l10n_adapter.py mutation -p <_work/TID> --out D  every row -> Hangul probe (tokens/line breaks kept),
                                                                   inject, read back, re-parse: mismatch 0
  python -I unity_l10n_adapter.py selftest

Config <_work/TID>/30_translation/text/unity_l10n.json (each section optional; at least one required):
  {"articy": {"file": "Data/resources.assets", "src": "127", "ref": "133", "target": "127",
              "speaker_classes": ["Entity", "GameCharacterTemplate"]},          optional: spk= context for Text/MenuText
   "string_tables": {"files": ["<bundle with src StringTables>"], "ref_files": ["<bundle, ref locale>"],
                     "shared_files": ["<bundle with SharedTableData>"]},
   "srt": {"files": ["<bundle with src TextAssets>"], "ref_files": ["<bundle, ref locale>"], "name": "regex"}}
Codecs (row kind = first notes field):
  articy  articy:draft `Articy.Unity.ArticyLocalizationPackage` MonoBehaviours (typetree-stripped, parsed raw; the class
          is resolved through m_Script -> MonoScript, also in an external file such as globalgamemanagers.assets).
          Raw = 28-byte MonoBehaviour head, m_Name `loc_<package>_<lang>`, keys (int32 n + n strings), values (int32 n +
          n strings), opaque tail. Unity string = int32 byte length + UTF-8 + pad to 4. `<lang>` is articy's language
          index (title-specific: read sample values to map it). src/ref/target select packages by that suffix; the
          target package's values are overwritten (keys never change). Key `art|<loc_<package>>|<loca key>`,
          notes `articy;f=<field>` (field = loca key after the first `.`, e.g. Text, DisplayName, MenuText).
  st      Unity Localization StringTable (typetree present in Addressables bundles): m_TableData[].m_Localized.
          Key `st|<table m_Name>|<m_Id>`; ref = same (SharedTableData path id, m_Id) in ref_files; notes key=<m_Key>.
  srt     SubRip subtitles in TextAssets: one row per cue (text lines joined with LF); index/timing lines and the
          newline style stay. Key `srt|<asset m_Name>|<cue index>`; ref asset = same name with the `_<locale>` suffix
          swapped (asset in ref_files whose name minus suffix matches). A value may not hold an empty line.
Real LF/CR/TAB are written `\\n` `\\r` `\\t` in the manifest (notes `esc`). Empty source cells are not extracted.
Bundles are saved with packer='original'; a replaced Addressables bundle needs aa_catalog.py patch (CRC/size).
"""
import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from ucommon import UnityPy, esc, overlay_root, unesc, w_atomic  # noqa: E402

SRC_REL = '10_extract/romfs_original'
CFG_REL = Path('30_translation') / 'text' / 'unity_l10n.json'
ART_CLASS = 'ArticyLocalizationPackage'
TOKEN = re.compile(r'<[^<>]*>|\{[^{}]*\}|\[[A-Za-z_]\w*\.[\w.]+\]')  # rich text, {0}, articy [Var.Name] substitution
LOC = re.compile(r'(.+)_(\d+)')
SRT_TIME = re.compile(r'\d+:\d+:\d+[,.]\d+ --> \d+:\d+:\d+[,.]\d+')


def cfg_of(src_root):
    p = Path(src_root).resolve().parent.parent / CFG_REL
    c = json.loads(p.read_text(encoding='utf-8'))
    assert any(k in c for k in ('articy', 'string_tables', 'srt')), f'{p}: no section'
    return c


# ---------------- raw articy codec ----------------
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


def rlist(b, p):
    n = struct.unpack_from('<i', b, p)[0]
    if not 0 <= n <= (len(b) - p) // 4:
        raise ValueError(f'list length {n} at {p}')
    out = []
    p += 4
    for _ in range(n):
        s, p = rstr(b, p)
        out.append(s)
    return out, p


def art_parse(raw):
    """raw -> [head, name, keys, vals, tail]; asserts equal list lengths, unique keys and dump identity."""
    name, p = rstr(raw, 28)
    keys, p = rlist(raw, p)
    vals, p = rlist(raw, p)
    assert len(keys) == len(vals) == len(set(keys)), f'{name}: keys/values mismatch or duplicate keys'
    t = [raw[:28], name, keys, vals, raw[p:]]
    assert len(t[4]) <= 64 and art_dump(t) == raw, f'{name}: re-encode differs'
    return t


def art_dump(t):
    head, name, keys, vals, tail = t
    return (head + wstr(name) + struct.pack('<i', len(keys)) + b''.join(map(wstr, keys)) + struct.pack('<i', len(vals))
            + b''.join(map(wstr, vals)) + tail)


_MS = {}


def script_class(o, src_root):
    """class name of a MonoBehaviour's m_Script (same file or an external serialized file under src_root/Data)."""
    fid, pid = struct.unpack_from('<iq', o.get_raw_data(), 16)
    sf = o.assets_file
    path = None if fid == 0 else Path(src_root) / 'Data' / Path(sf.externals[fid - 1].path.replace('\\', '/')).name
    k = str(path)
    if k not in _MS:
        objs = sf.objects.values() if path is None else UnityPy.load(str(path)).objects
        _MS[k] = {x.path_id: x.read().m_ClassName for x in objs if x.type.name == 'MonoScript'}
    return _MS[k].get(pid)


def art_load(path, src_root, objs=None):
    """env, {lang: {package: (object, parsed)}} of every ArticyLocalizationPackage in path. objs (a dict) is filled with
    {m_Name: (class, own articy id, raw)} of the other articy objects (own id = uint64 right after m_Name)."""
    env = UnityPy.load(str(path))
    pk = {}
    for o in env.objects:
        if o.type.name != 'MonoBehaviour':
            continue
        raw = o.get_raw_data()
        try:
            name, p = rstr(raw, 28)
        except (ValueError, UnicodeDecodeError, struct.error):
            continue
        m = LOC.fullmatch(name)
        if m and name.startswith('loc_') and script_class(o, src_root) == ART_CLASS:
            pk.setdefault(m.group(2), {})[m.group(1)] = (o, art_parse(raw))
        elif objs is not None and name and p + 8 <= len(raw):
            objs[name] = (script_class(o, src_root), struct.unpack_from('<Q', raw, p)[0], raw)
    return env, pk


def art_speakers(objs, classes, names):
    """{fragment m_Name: speaker} - a fragment's speaker is the one object of `classes` whose articy id occurs in the
    fragment raw (4-aligned uint64 scan); context for translators only (notes spk=), never used for injection.
    names = loca values; speaker shown as `<tech>.DisplayName` value when present, else the technical name."""
    ids = {i: n for n, (c, i, _) in objs.items() if c in classes}
    out = {}
    for n, (c, own, raw) in objs.items():
        if c in classes:
            continue
        hit = {ids[v] for (v,) in struct.iter_unpack('<Q', raw[:len(raw) // 8 * 8]) if v in ids and v != own}
        hit |= {ids[v] for (v,) in struct.iter_unpack('<Q', raw[4:4 + (len(raw) - 4) // 8 * 8]) if v in ids and v != own}
        if len(hit) == 1:
            s = hit.pop()
            out[n] = names.get(f'{s}.DisplayName') or s
    return out


# ---------------- Unity Localization StringTable ----------------
def st_tables(path):
    env = UnityPy.load(str(path))
    out = {}
    for o in env.objects:
        if o.type.name == 'MonoBehaviour':
            t = o.read_typetree()
            if 'm_TableData' in t and 'm_SharedData' in t:
                out[t['m_Name']] = (o, t)
    return env, out


def st_shared_keys(paths):
    keys = {}
    for p in paths:
        for o in UnityPy.load(str(p)).objects:
            if o.type.name == 'MonoBehaviour':
                t = o.read_typetree()
                if 'm_Entries' in t and 'm_TableCollectionName' in t:
                    keys[o.path_id] = {e['m_Id']: e['m_Key'] for e in t['m_Entries']}
    return keys


# ---------------- SRT TextAssets ----------------
def srt_parse(s):
    """s -> (nl, lines, {cue index: (first text line, end)}); refuses anything that is not plain SubRip."""
    nl = '\r\n' if '\r\n' in s else '\n'
    assert '\r' not in s.replace('\r\n', ''), 'mixed newlines'
    lines, cues, i = s.split(nl), {}, 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        assert lines[i].strip().isdigit() and i + 1 < len(lines) and SRT_TIME.fullmatch(lines[i + 1].strip()), (
            f'not SubRip at line {i}: {lines[i][:40]!r}')
        j = i + 2
        while j < len(lines) and lines[j].strip():
            j += 1
        assert lines[i].strip() not in cues, f'duplicate cue {lines[i]}'
        cues[lines[i].strip()] = (i + 2, j)
        i = j
    return nl, lines, cues


def srt_text(s):
    nl, lines, cues = srt_parse(s)
    return {k: '\n'.join(lines[a:b]) for k, (a, b) in cues.items()}


def srt_set(s, vals):
    nl, lines, cues = srt_parse(s)
    for k in sorted(vals, key=lambda k: -cues[k][0]):  # bottom-up keeps earlier spans valid
        v = vals[k].split('\n')
        assert all(x.strip() for x in v) and '\r' not in vals[k], f'cue {k}: empty line or CR in value'
        a, b = cues[k]
        lines[a:b] = v
    out = nl.join(lines)
    assert srt_parse(out)[2].keys() == cues.keys()
    return out


def base_name(n):
    return n.rsplit('_', 1)[0]


def ta_assets(path, name_re):
    env = UnityPy.load(str(path))
    return env, {t['m_Name']: (o, t) for o in env.objects if o.type.name == 'TextAsset'
                 for t in [o.read_typetree()] if re.search(name_re, t['m_Name'])}


# ---------------- adapter API ----------------
def rel(src_root, p):
    return Path(p).relative_to(src_root).as_posix() if Path(p).is_absolute() else p


def row(f, k, s, ref, kind, extra=()):
    e = bool(re.search(r'[\n\r\t]', s + ref))
    return {'source_file': f, 'source_key': k, 'ja': esc(s), 'en': esc(ref),
            'notes': ';'.join([kind, *extra] + (['esc'] if e else []))}


def extract(src_root):
    src_root, c = Path(src_root), cfg_of(src_root)
    if 'articy' in c:
        a = c['articy']
        objs = {} if a.get('speaker_classes') else None
        _, pk = art_load(src_root / a['file'], src_root, objs)
        ref = {b: dict(zip(t[2], t[3])) for b, (_, t) in pk.get(a.get('ref'), {}).items()}
        for b, (_, t) in pk[a['src']].items():
            rb = ref.get(b, {})
            spk = art_speakers(objs, set(a['speaker_classes']), dict(zip(t[2], t[3]))) if objs else {}
            for k, s in zip(t[2], t[3]):
                if s:
                    o, f = k.split('.', 1) if '.' in k else (k, '')
                    r = row(a['file'], f'art|{b}|{k}', s, rb.get(k, ''), 'articy', [f'f={f}'])
                    if f in ('Text', 'MenuText') and o in spk:
                        r['speaker'] = re.sub(r'[;|\t\r\n]', ' ', spk[o])
                    yield r
    if 'string_tables' in c:
        a = c['string_tables']
        sk = st_shared_keys(src_root / f for f in a.get('shared_files', ()))
        ref = {}
        for f in a.get('ref_files', ()):
            for _, t in st_tables(src_root / f)[1].values():
                for e in t['m_TableData']:
                    ref[(t['m_SharedData']['m_PathID'], e['m_Id'])] = e['m_Localized']
        for f in a['files']:
            for name, (_, t) in st_tables(src_root / f)[1].items():
                sid = t['m_SharedData']['m_PathID']
                for e in t['m_TableData']:
                    if e['m_Localized']:
                        k = sk.get(sid, {}).get(e['m_Id'], '')
                        yield row(f, f'st|{name}|{e["m_Id"]}', e['m_Localized'], ref.get((sid, e['m_Id']), ''), 'st',
                                  [f'key={esc(k).replace(";", ",")}'] if k else [])
    if 'srt' in c:
        a = c['srt']
        nre = a.get('name', '.')
        ref = {}
        for f in a.get('ref_files', ()):
            for n, (_, t) in ta_assets(src_root / f, nre)[1].items():
                ref[base_name(n)] = srt_text(t['m_Script'])
        for f in a['files']:
            for n, (_, t) in ta_assets(src_root / f, nre)[1].items():
                rb = ref.get(base_name(n), {})
                for k, s in srt_text(t['m_Script']).items():
                    if s.strip():
                        yield row(f, f'srt|{n}|{k}', s, rb.get(k, ''), 'srt')


def split(r):
    kind, unit, key = r['source_key'].split('|', 2)
    return kind, unit, key


def inject(rows, src_root, out_root):
    src_root, c = Path(src_root), cfg_of(src_root)
    by = {}
    for r in rows:
        kind, unit, key = split(r)
        by.setdefault((r['source_file'], kind), {}).setdefault(unit, {})[key] = unesc(r['value'])
    written = []
    for (f, kind), units in sorted(by.items()):
        if kind == 'art':
            a = c['articy']
            env, pk = art_load(src_root / f, src_root)
            for b, vals in units.items():
                o, t = pk[a['target']][b]
                src = dict(zip(pk[a['src']][b][1][2], pk[a['src']][b][1][3]))
                ix = {k: i for i, k in enumerate(t[2])}
                for k, v in vals.items():
                    assert k in src and k in ix, f'art key {k} not in src/target package'
                    t[3][ix[k]] = v
                new = art_dump(t)
                art_parse(new)
                o.set_raw_data(new)
            data = env.file.save()
        elif kind == 'st':
            env, tabs = st_tables(src_root / f)
            for name, vals in units.items():
                o, t = tabs[name]
                ix = {str(e['m_Id']): e for e in t['m_TableData']}
                for k, v in vals.items():
                    ix[k]['m_Localized'] = v
                o.save_typetree(t)
            data = env.file.save(packer='original')
        elif kind == 'srt':
            env, tas = ta_assets(src_root / f, c['srt'].get('name', '.'))
            for n, vals in units.items():
                o, t = tas[n]
                t['m_Script'] = srt_set(t['m_Script'], vals)
                o.save_typetree(t)
            data = env.file.save(packer='original')
        else:
            raise SystemExit(f'unknown row kind {kind}')
        w_atomic(overlay_root(out_root) / f, data)
        written.append(f)
    return written


def read(roots, rows):
    if not rows:
        return []
    src_root = Path(roots[-1])
    c = cfg_of(src_root)
    cache, out = {}, []
    for r in rows:
        kind, unit, key = split(r)
        f = r['source_file']
        if (f, kind) not in cache:
            p = next(Path(x) / f for x in roots if (Path(x) / f).exists())
            if kind == 'art':
                pk = art_load(p, src_root)[1][c['articy']['target']]
                cache[(f, kind)] = {b: dict(zip(t[2], t[3])) for b, (_, t) in pk.items()}
            elif kind == 'st':
                cache[(f, kind)] = {n: {str(e['m_Id']): e['m_Localized'] for e in t['m_TableData']}
                                    for n, (_, t) in st_tables(p)[1].items()}
            else:
                cache[(f, kind)] = {n: srt_text(t['m_Script'])
                                    for n, (_, t) in ta_assets(p, c['srt'].get('name', '.'))[1].items()}
        v = cache[(f, kind)].get(unit, {}).get(key)
        out.append(None if v is None else esc(v))
    return out


# ---------------- CLI ----------------
def files_of(c):
    fs = []
    if 'articy' in c:
        fs.append(('art', c['articy']['file']))
    for sec, kind in (('string_tables', 'st'), ('srt', 'srt')):
        fs += [(kind, f) for f in c.get(sec, {}).get('files', ())]
    return fs


def noop(prj):
    rom = Path(prj) / SRC_REL
    c = cfg_of(rom)
    ok = True
    for kind, f in files_of(c):
        src = rom / f
        if kind == 'art':
            env, pk = art_load(src, rom)
            n = 0
            for d in pk.values():
                for o, t in d.values():
                    o.set_raw_data(art_dump(t))
                    n += len(t[2])
            data = env.file.save()
        else:
            env = UnityPy.load(str(src))
            n = 0
            for o in env.objects:
                if o.type.name in ('MonoBehaviour', 'TextAsset'):
                    t = o.read_typetree()
                    if kind == 'srt' and o.type.name == 'TextAsset':
                        t['m_Script'] = srt_set(t['m_Script'], srt_text(t['m_Script']))
                    o.save_typetree(t)
                    n += 1
            data = env.file.save(packer='original')
        # UnityPy may re-pack padding, so the gate is: every object raw-exact, same object/type set
        old = {o.path_id: (o.type.name, o.get_raw_data()) for o in UnityPy.load(str(src)).objects}
        new = {o.path_id: (o.type.name, o.get_raw_data()) for o in UnityPy.load(data).objects}
        same = old == new
        ok &= same
        print(f'noop {kind} {f} units={n} objects={len(old)} bytes_identical={data == src.read_bytes()} '
              f'all_objects_raw_exact={same}')
    return 0 if ok else 1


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


def mutation(prj, out, limit=0):
    rom = Path(prj) / SRC_REL
    rows = [dict(r, value=probe(r['ja'])) for r in extract(rom)]
    if limit:
        rows = rows[:limit]
    inject(rows, rom, out)
    got = read([overlay_root(out), rom], rows)
    bad = [r['source_key'] for r, g in zip(rows, got) if g != r['value']]
    tok = [r['source_key'] for r in rows if TOKEN.findall(r['ja']) != TOKEN.findall(r['value'])]
    print(f'mutation rows={len(rows)} mismatch={len(bad)} token_drift={len(tok)} out={overlay_root(out)}')
    for b in bad[:10]:
        print('MISMATCH', b)
    return 0 if not bad and not tok else 1


def selftest():
    head = b'\0' * 12 + b'\1\0\0\0' + struct.pack('<iq', 1, 77) + b'\0' * 0
    t = [head[:28], 'loc_0x1_127', ['A.Text', 'B.DisplayName', 'C.Text'], ['Hi <i>you</i>\r\nthere', 'Café', ''],
         b'\0' * 8]
    raw = art_dump(t)
    assert art_parse(raw) == t and len(raw) % 4 == 0
    for bad in (raw[:-12], art_dump([t[0], t[1], t[2] + ['A.Text'], t[3] + ['x'], t[4]])):
        try:
            art_parse(bad)
            raise SystemExit('selftest: accepted malformed package')
        except (AssertionError, ValueError, struct.error, UnicodeDecodeError):
            pass
    s = '1\r\n00:00:01,000 --> 00:00:02,000\r\nOrio: Lunne!\r\nsecond \r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\n... a subway?\r\n\r\n'
    assert srt_text(s) == {'1': 'Orio: Lunne!\nsecond ', '2': '... a subway?'}
    assert srt_set(s, srt_text(s)) == s
    o = srt_set(s, {'1': '가\n나다', '2': '라'})
    assert srt_text(o) == {'1': '가\n나다', '2': '라'} and o.count('\r\n') == s.count('\r\n') - 0
    try:
        srt_set(s, {'1': 'a\n\nb'})
        raise SystemExit('selftest: accepted empty line in a cue')
    except AssertionError:
        pass
    assert TOKEN.findall('[CH1_MQ030.BaguettesEnergyCost] <color=yellow>{0}</color> [not a var]') == [
        '[CH1_MQ030.BaguettesEnergyCost]', '<color=yellow>', '{0}', '</color>']
    p = probe('Hi <i>you</i>\\r\\n[A.B] {0}')
    assert TOKEN.findall(p) == ['<i>', '</i>', '[A.B]', '{0}'] and '\\r\\n' in p and not re.search('[a-zA-Z]', TOKEN.sub('', p).replace('\\r\\n', ''))
    objs = {'Lunne': ('Entity', 7, b''), 'Orio': ('Entity', 8, b''),
            'DFr_1': ('DialogueFragment', 1, struct.pack('<IQQ', 0, 1, 7)), 'DFr_2': ('DialogueFragment', 2, struct.pack('<QQ', 7, 8)),
            'DFr_3': ('DialogueFragment', 3, b'\0' * 16)}
    assert art_speakers(objs, {'Entity'}, {'Lunne.DisplayName': 'Lunne M.'}) == {'DFr_1': 'Lunne M.'}
    assert base_name('C04_Subtitles_en') == 'C04_Subtitles' and LOC.fullmatch('loc_0x100_133').group(2) == '133'
    print('unity_l10n_adapter selftest OK')
    return 0


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['noop', 'mutation', 'selftest'])
    ap.add_argument('-p')
    ap.add_argument('--out')
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args(argv)
    if a.cmd == 'selftest':
        return selftest()
    if a.cmd == 'mutation':
        if not a.out or Path(a.out).exists():
            sys.exit('refuse: --out must be a new directory')
        return mutation(a.p, a.out, a.limit)
    return noop(a.p)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
