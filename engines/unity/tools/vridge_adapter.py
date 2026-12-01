"""vridge_adapter.py - bulk_tool adapter for VRIDGE Unity (IL2CPP) ADV titles: CRI `scrpt.cpk` JSON scenario + Unity UI.

  python -I scripts/bulk/bulk_tool.py extract|inject|verify|roundtrip -p <_work/TID> --adapter <this file> ...
  python -I vridge_adapter.py mutation -p <_work/TID> --out <new dir>   every injectable row -> probe Hangul, inject,
                                                                         read back (mismatch 0) + CPK/JSON re-parse
  python -I vridge_adapter.py noop -p <_work/TID>        every row-owning Unity file force-rewritten unchanged:
                                                         all objects raw-exact (writes only a tmp copy)
  python -I vridge_adapter.py selftest

Root = SRC_REL (romfs). Overlays go to overlay_root(out) = <out>/romfs.

Scenario (`Data/StreamingAssets/scrpt.cpk`, CRI CPK via engines/otomate/tools/cpk.py): every entry is JSON
{bgm,bgp,egp,cid,label,message[]} XOR-obfuscated with a repeating key (default b'hogehoge66', $GT_VRIDGE_KEY);
a byte equal to its key byte is stored unchanged (so plaintext never needs 0x00). Re-serialisation is
json.dumps(indent=2, ensure_ascii=False) with CRLF -> byte-identical for unchanged entries. Rows (source_key):
  <entry>|<msg>|mess      XMESS argument[] (display lines) joined by the 2-char `\\n`; speaker = message name
  name|<ja>               shared XMESS speaker name: every message whose name == ja (kind name)
  <entry>|<msg>|mrnd<k>   MRND choice argument k (k>=3): first comma field; a `<dir>＠` prefix (右/左/上/下/時間切れ...)
                          stays source and only the text after ＠ is the row
  <entry>|<msg>|arg0      XPLACE place caption / XBGTEXT chapter title (English, `&nbsp;` = space)
Entries in SKIP_SCRIPTS (developer test scripts, unreferenced) are not extracted.
Changed entries are appended uncompressed by cpk.repack (no change -> byte-identical CPK).

Unity (source_key <assets file>|<path_id>|<dot path> or ...|raw#<k>): MonoBehaviour string leaves with Japanese in
the AssetBundles under StreamingAssets/Switch/AssetBundles and the loose Data/level*, sharedassets*.assets.
Loose files are typetree-stripped: typetrees come from TypeTreeGenerator over the Il2CppDumper DummyDll
(ucommon.dummy_dir); a class the generator cannot build borrows the node of the same class from a bundle (donor);
a class with neither is handled as raw length-prefixed UTF-8 strings (raw#<k> = k-th Japanese string of the object).
`Language` components: only texts[0] / words[0] (Japanese slot, langMode 0) - also English values there;
`dataWords.ui` and other slots are never rows. Every touched typetree object must re-serialise raw-identical
before edits (else inject refuses). Rows of SKIP_CLASSES (debug/test) are never extracted; PLACEHOLDER texts are
extracted with notes extract_only;placeholder (runtime-overwritten).
IL2CPP literals (global-metadata.dat, `lit:<i>`): screen-facing heuristic (supp_text.lit_keep) rows with notes
il2cpp_literal;extract_only, injected through unity_adapter only after an xref review (safety TSV + unflag).
"""
import collections
import json
import os
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'otomate' / 'tools'))
import cpk  # noqa: E402
from ucommon import UnityPy, dummy_dir, esc, overlay_root, tget, tset, unesc, w_atomic  # noqa: E402,F401

SRC_REL = '10_extract/romfs_original'
SCRPT = 'Data/StreamingAssets/scrpt.cpk'
AB = 'Data/StreamingAssets/Switch/AssetBundles'
GGM = 'Data/globalgamemanagers.assets'
META = 'Data/Managed/Metadata/global-metadata.dat'
KEY = os.environ.get('GT_VRIDGE_KEY', 'hogehoge66').encode()
SKIP_SCRIPTS = {'TEST_00'}
SKIP_BUNDLES = {'mgr/test.unity3d', 'mgr/debug.unity3d'}
SKIP_CLASSES = re.compile(r'^(Test|PrjDebug)|^(AppGameDataStreamingEg|AutoBranchData)$')  # debug, data tables, auto-play test branches
PLACEHOLDER = re.compile(r'^(あ)+$|文字数|文字制限|^[０-９]+$|ＭＡＸ|^テキスト$')
JP = re.compile(r'[぀-ヿ㐀-鿿！-｠]')
DIR_PREFIX = re.compile(r'^([^,＠]{1,6})＠')
TOKEN = re.compile(r'<[^<>]*>|&nbsp;|№\d+@|%[A-Z_]+%|\{\d+\}')
BREAK = re.compile(r'\\\\n|\\n')


# ---------------- scenario codec ----------------
def xor(b, key=KEY):
    """Involution: dec == enc. A byte equal to its key byte is stored as-is."""
    n = len(key)
    return bytes(c if c == key[i % n] else c ^ key[i % n] for i, c in enumerate(b))


def jdump(j):
    return json.dumps(j, ensure_ascii=False, indent=2).replace('\n', '\r\n').encode('utf-8')


def scripts(path):
    """[(entry name, json)] of one scrpt.cpk (decoded + parsed)."""
    _, es = cpk.entries(path)
    return [(e['name'], json.loads(xor(cpk.read(path, e)).decode('utf-8'))) for e in es]


def untab(s):
    return s.replace('\\t', '\t')


def split_choice(arg):
    """MRND choice 'label,M_ON,target' -> (prefix kept as source, label text, rest)."""
    lab, rest = arg.split(',', 1)
    m = DIR_PREFIX.match(lab)
    return (m.group(0), lab[m.end():], rest) if m else ('', lab, rest)


def script_units(name, j):
    """(source_key, ja, kind, speaker) of one script entry (names handled separately)."""
    for i, m in enumerate(j['message']):
        f, a = m['function'], m['argument']
        if f == 'XMESS' and a:
            assert not any('\\' in x or '\n' in x for x in a), (name, i)
            yield f'{name}|{i}|mess', '\\n'.join(a), 'mess', m['name']
        elif f == 'MRND':
            for k in range(3, len(a)):
                _, lab, _ = split_choice(a[k])
                if lab:
                    yield f'{name}|{i}|mrnd{k}', lab, 'choice', ''
        elif f in ('XPLACE', 'XBGTEXT') and a:
            yield f'{name}|{i}|arg0', a[0], 'place' if f == 'XPLACE' else 'bgtext', ''


def sget(j, key):
    i, fld = key.split('|')[1:]
    m = j['message'][int(i)]
    if fld == 'mess':
        return '\\n'.join(m['argument'])
    if fld.startswith('mrnd'):
        return split_choice(m['argument'][int(fld[4:])])[1]
    return m['argument'][0]


def sset(j, key, v):
    i, fld = key.split('|')[1:]
    m = j['message'][int(i)]
    if fld == 'mess':
        m['argument'] = v.split('\\n')
    elif fld.startswith('mrnd'):
        k = int(fld[4:])
        pre, _, rest = split_choice(m['argument'][k])
        m['argument'][k] = f'{pre}{v},{rest}'
    else:
        m['argument'][0] = v


# ---------------- Unity side ----------------
_GEN, _DONOR = {}, {}


def unity_files(rom):
    out = []
    for dp, dn, fn in os.walk(rom / AB):
        dn.sort()
        for f in sorted(fn):
            rel = Path(dp, f).relative_to(rom).as_posix()
            if f.endswith('.unity3d') and rel[len(AB) + 1:] not in SKIP_BUNDLES:
                out.append(rel)
    data = sorted(p.name for p in (rom / 'Data').iterdir() if re.fullmatch(r'level\d+|sharedassets\d+\.assets', p.name))
    return out + [f'Data/{n}' for n in data]


def is_loose(rel):
    return not rel.endswith('.unity3d')


def donors(rom):
    """{class: typetree node} from the bundles (same classes as the stripped loose files)."""
    key = str(rom)
    if key not in _DONOR:
        d = {}
        for rel in unity_files(rom):
            if is_loose(rel):
                continue
            for o in UnityPy.load(str(rom / rel)).objects:
                if o.type.name == 'MonoBehaviour' and o.serialized_type and o.serialized_type.node:
                    d.setdefault(script_name(o), o.serialized_type.node)
        _DONOR[key] = d
    return _DONOR[key]


def load(path, rel, rom):
    """(env, file object, [objects of this file]) - loose files get globalgamemanagers.assets + the generator."""
    if not is_loose(rel):
        env = UnityPy.load(str(path))
        return env, env.file, list(env.objects)
    env = UnityPy.load(str(path), str(rom / GGM))
    d = dummy_dir(rom)
    if d:
        ver = next(iter(env.objects)).assets_file.unity_version
        if ver not in _GEN:
            from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator
            _GEN[ver] = TypeTreeGenerator(ver)
            _GEN[ver].load_local_dll_folder(str(d))
        env.typetree_generator = _GEN[ver]
    name = Path(rel).name
    f = next(v for k, v in env.files.items() if Path(k).name == name)
    return env, f, [o for o in env.objects if o.assets_file.name == name]


def script_name(o):
    try:
        return o.parse_monobehaviour_head().m_Script.deref_parse_as_object().m_ClassName
    except Exception:
        return '?'


def tree_of(o, rom):
    """(typetree, nodes or None) or (None, 'raw')."""
    try:
        return o.read_typetree(), None
    except Exception:
        node = donors(rom).get(script_name(o))
        if node is not None:
            try:
                return o.read_typetree(nodes=node), node
            except Exception:
                pass
    return None, 'raw'


def raw_strings(b):
    """[(offset, length)] of aligned length-prefixed UTF-8 strings with Japanese (raw fallback scan)."""
    out, i = [], 0
    while i + 4 <= len(b):
        n = struct.unpack_from('<i', b, i)[0]
        if 0 < n < 4096 and i + 4 + n <= len(b):
            try:
                s = b[i + 4:i + 4 + n].decode('utf-8')
            except UnicodeDecodeError:
                s = ''
            if s and JP.search(s) and '\0' not in s:
                out.append((i, n))
                i = (i + 4 + n + 3) & ~3
                continue
        i += 4
    return out


def raw_get(b, spots, k):
    """value of the k-th raw string in (possibly edited) bytes b; spots = source scan."""
    d = 0
    for j, (off, n) in enumerate(spots):
        m = struct.unpack_from('<i', b, off + d)[0]
        if j == k:
            return b[off + d + 4:off + d + 4 + m].decode('utf-8')
        d += ((4 + m + 3) & ~3) - ((4 + n + 3) & ~3)


def raw_set(b, spots, edits):
    """edits {k: value} applied to source bytes b (spots = raw_strings(b))."""
    out, pos = bytearray(), 0
    for k, (off, n) in enumerate(spots):
        if k in edits:
            e = edits[k].encode('utf-8')
            out += b[pos:off] + struct.pack('<i', len(e)) + e + b'\0' * (-len(e) % 4)
            pos = (off + 4 + n + 3) & ~3
    return bytes(out + b[pos:])


def leaves(t, path=()):
    if isinstance(t, str):
        yield path, t
    elif isinstance(t, dict):
        for k, v in t.items():
            yield from leaves(v, path + (k,))
    elif isinstance(t, list):
        for i, v in enumerate(t):
            yield from leaves(v, path + (str(i),))


def ui_rows(cls, t):
    """(path, value) rows of one MonoBehaviour typetree."""
    for p, v in leaves(t):
        if p[0] in ('m_Name', 'm_Script', 'm_GameObject'):
            continue
        if cls == 'Language':
            if not (len(p) == 4 and p[0] in ('dataTexts', 'dataWords') and p[2] in ('texts', 'words') and p[3] == '0'):
                continue
            if v.strip() and (JP.search(v) or re.search('[A-Za-z]{2}', v)):
                yield p, v
        elif JP.search(v):
            yield p, v


def unity_units(rom):
    for rel in unity_files(rom):
        _, _, objs = load(rom / rel, rel, rom)
        for o in objs:
            if o.type.name != 'MonoBehaviour':
                continue
            cls = script_name(o)
            if SKIP_CLASSES.search(cls):
                continue
            an = o.assets_file.name
            t, how = tree_of(o, rom)
            if t is None:
                raw = o.get_raw_data()
                for k, (off, n) in enumerate(raw_strings(raw)):
                    yield rel, f'{an}|{o.path_id}|raw#{k}', raw[off + 4:off + 4 + n].decode('utf-8'), f'ui;cls={cls};raw'
                continue
            for p, v in ui_rows(cls, t):
                flags = 'ui' + (';esc' if re.search(r'[\n\r\t]', v) else '') + f';cls={cls}'
                if PLACEHOLDER.search(v):
                    flags += ';extract_only;placeholder'
                yield rel, f'{an}|{o.path_id}|{".".join(p)}', esc(v) if ';esc' in flags else v, flags


# ---------------- bulk adapter API ----------------
def extract(src_root):
    rom = Path(src_root)
    names, rows = collections.Counter(), []
    for name, j in scripts(rom / SCRPT):
        if name in SKIP_SCRIPTS:
            continue
        for key, ja, kind, spk in script_units(name, j):
            rows.append(dict(source_file=SCRPT, source_key=key, ja=ja, notes=kind, speaker=spk))
            if spk:
                names[spk] += 1
    for n in names:  # a raw TAB in a name (data typo `ルナ<TAB>`) is stored as the 2-char `\\t` (notes tab)
        e = n.replace('\t', '\\t')
        rows.append(dict(source_file=SCRPT, source_key=f'name|{e}', ja=e, notes=f'name;uses={names[n]}' + (';tab' if e != n else '')))
    for rel, key, v, notes in unity_units(rom):
        rows.append(dict(source_file=rel, source_key=key, ja=v, notes=notes))
    import supp_text as ST
    from meta_literals import texts
    seen = {r['ja'] for r in rows}
    for i, s in enumerate(texts((rom / META).read_bytes())):
        if s is None or s in seen or not ST.lit_keep(s)[0] or not re.fullmatch(r'[\s!-~぀-ヿ㐀-鿿　-〿！-｠…‥―─※←-↓○●◆◇■□★☆♪]+', s):
            continue
        seen.add(s)
        e = bool(re.search(r'[\n\r\t]', s))
        rows.append(dict(source_file=META, source_key=f'lit:{i}', ja=esc(s) if e else s,
                         notes='il2cpp_literal;extract_only' + (';esc' if e else '')))
    return rows


def part(r):
    return 'scr' if r['source_file'] == SCRPT else 'lit' if r['source_key'].startswith('lit:') else 'ui'


def unity_key(sk):
    an, pid, path = sk.split('|', 2)
    return an, int(pid), path


def unity_apply(path, rel, rom, es):
    """New bytes of one Unity file with es = [(source_key, ja, value)]; asserts identity + raw-exact re-serialise."""
    env, f, objs = load(path, rel, rom)
    by = {(o.assets_file.name, o.path_id): o for o in objs}
    per = collections.defaultdict(list)
    for sk, ja, v in es:
        an, pid, p = unity_key(sk)
        per[(an, pid)].append((p, ja, v, sk))
    for k, items in per.items():
        o = by[k]
        raw = o.get_raw_data()
        t, node = tree_of(o, rom)
        if t is None:
            spots = raw_strings(raw)
            ed = {}
            for p, ja, v, sk in items:
                kk = int(p.split('#')[1])
                assert raw_get(raw, spots, kk) == ja, f'source identity {sk}'
                ed[kk] = v
            o.set_raw_data(raw_set(raw, spots, ed))
            continue
        o.save_typetree(t, nodes=node)
        assert o.get_raw_data() == raw, f'{rel}|{k}: typetree does not re-serialise raw-identical; refuse'
        for p, ja, v, sk in items:
            pp = tuple(p.split('.'))
            assert tget(t, pp) == ja, f'source identity {sk}'
            tset(t, pp, v)
        o.save_typetree(t, nodes=node)
    return f.save(packer='original') if not is_loose(rel) else f.save()


def unity_read(path, rel, rom, keys):
    _, _, objs = load(path, rel, rom)
    by = {(o.assets_file.name, o.path_id): o for o in objs}
    src = {(o.assets_file.name, o.path_id): o for o in load(rom / rel, rel, rom)[2]}
    cache, out = {}, []
    for sk in keys:
        an, pid, p = unity_key(sk)
        try:
            o = by[(an, pid)]
            if p.startswith('raw#'):
                out.append(raw_get(o.get_raw_data(), raw_strings(src[(an, pid)].get_raw_data()), int(p[4:])))
                continue
            if (an, pid) not in cache:
                cache[(an, pid)] = tree_of(o, rom)[0]
            out.append(tget(cache[(an, pid)], tuple(p.split('.'))))
        except Exception as e:
            out.append(f'<err {type(e).__name__}: {e}>')
    return out


def _val(r, k='value'):
    return unesc(r[k]) if 'esc' in r.get('notes', '').split(';') else r[k]


def inject(rows, src_root, out_root):
    src, out = Path(src_root), overlay_root(out_root)
    written = []
    scr = [r for r in rows if part(r) == 'scr']
    if scr:
        names = {untab(r['ja']): untab(r['value']) for r in scr if r['source_key'].startswith('name|')}
        per = collections.defaultdict(list)
        for r in scr:
            if not r['source_key'].startswith('name|'):
                per[r['source_key'].split('|')[0]].append(r)
        repl = {}
        for name, j in scripts(src / SCRPT):
            if name in SKIP_SCRIPTS:
                continue
            orig = jdump(j)
            for r in per.get(name, ()):
                assert sget(j, r['source_key']) == r['ja'], f'source identity {r["id"]}'
                sset(j, r['source_key'], r['value'])
            for m in j['message']:
                if m['function'] == 'XMESS' and m['name'] in names:
                    m['name'] = names[m['name']]
            new = jdump(j)
            if new != orig:
                repl[name] = xor(new)
        w_atomic(out / SCRPT, cpk.repack(str(src / SCRPT), repl))
        written.append(SCRPT)
    ui = collections.defaultdict(list)
    for r in rows:
        if part(r) == 'ui':
            ui[r['source_file']].append((r['source_key'], _val(r, 'ja'), _val(r)))
    for rel, es in sorted(ui.items()):
        es = [e for e in es if e[1] != e[2]] or None
        if es is None:  # unchanged file: copy is byte-identical by definition; skip the rewrite
            continue
        w_atomic(out / rel, unity_apply(src / rel, rel, src, es))
        written.append(rel)
    lit = [r for r in rows if part(r) == 'lit']
    if lit:
        import unity_adapter as UA
        written += [f for f in UA.inject(lit, src, out) if f not in written]
    return written


def read(roots, rows):
    roots = [Path(x) for x in roots]
    rom = roots[-1]
    first = lambda rel: next((x / rel for x in roots if (x / rel).exists()), None)  # noqa: E731
    out = [None] * len(rows)
    scr = [i for i, r in enumerate(rows) if part(r) == 'scr']
    if scr:
        cur = dict(scripts(first(SCRPT)))
        names = collections.defaultdict(set)
        for name, j in scripts(rom / SCRPT):
            if name in SKIP_SCRIPTS:
                continue
            for mi, m in enumerate(j['message']):
                if m['function'] == 'XMESS' and m['name']:
                    names[m['name']].add(cur[name]['message'][mi]['name'])
        for i in scr:
            sk = rows[i]['source_key']
            if sk.startswith('name|'):
                s = names.get(untab(sk[5:]), set())
                out[i] = s.pop().replace('\t', '\\t') if len(s) == 1 else f'<inconsistent {sorted(s)}>'
            else:
                out[i] = sget(cur[sk.split('|')[0]], sk)
    ui = collections.defaultdict(list)
    for i, r in enumerate(rows):
        if part(r) == 'ui':
            ui[r['source_file']].append(i)
    for rel, idx in ui.items():
        got = unity_read(first(rel), rel, rom, [rows[i]['source_key'] for i in idx])
        for i, v in zip(idx, got):
            out[i] = esc(v) if 'esc' in rows[i]['notes'].split(';') and isinstance(v, str) else v
    lit = [i for i, r in enumerate(rows) if part(r) == 'lit']
    if lit:
        import unity_adapter as UA
        for i, v in zip(lit, UA.read(roots, [rows[i] for i in lit])):
            out[i] = v
    return out


# ---------------- CLI ----------------
def mutation(prj, out):
    """Every injectable row gets a probe value (Hangul + source length class); inject; read back; CPK/JSON re-parse."""
    from ucommon import read_manifest
    rows = read_manifest(prj / '30_translation/text/translation_manifest.tsv')
    src = prj / SRC_REL
    for n, r in enumerate(rows):
        xo = 'extract_only' in r['notes'].split(';')
        if xo:
            r['value'] = r['ja']
        elif r['notes'].startswith('mess'):
            r['value'] = '\\n'.join(f'가나다{n}라마바사 아자차카' for _ in r['ja'].split('\\n'))
        else:
            r['value'] = f'한글{n}' + ('\\n둘째' if 'esc' in r['notes'].split(';') and '\\n' in r['ja'] else '')
            if '№' in r['ja']:
                r['value'] = re.match(r'№\d+@', r['ja']).group(0) + r['value']
    if Path(out).exists():
        sys.exit(f'refuse: {out} exists')
    files = inject(rows, src, out)
    got = read([overlay_root(out), src], rows)
    bad = [(r['id'], r['value'], g) for r, g in zip(rows, got) if g != r['value']]
    for b in bad[:20]:
        print('MISMATCH', *b, sep='\t')
    ov = overlay_root(out)
    n_js = len(scripts(ov / SCRPT)) if (ov / SCRPT).exists() else 0
    loaded = sum(bool(UnityPy.load(str(ov / f)).objects) for f in files if f != SCRPT and f != META)
    print(f'mutation rows={len(rows)} changed={sum(r["value"] != r["ja"] for r in rows)} mismatch={len(bad)} '
          f'files={len(files)} cpk_entries_reparsed={n_js} unity_files_reloaded={loaded}')
    return 1 if bad else 0


def noop(prj):
    """Every Unity file that owns a row is rewritten with value = ja (forced re-serialise): all objects raw-exact."""
    from ucommon import read_manifest
    rows = read_manifest(prj / '30_translation/text/translation_manifest.tsv')
    src, per, bad = prj / SRC_REL, collections.defaultdict(list), 0
    for r in rows:
        if part(r) == 'ui':
            per[r['source_file']].append((r['source_key'], _val(r, 'ja'), _val(r, 'ja')))
    for rel, es in sorted(per.items()):
        data = unity_apply(src / rel, rel, src, es)
        a = {o.path_id: o.get_raw_data() for o in UnityPy.load(str(src / rel)).objects}
        b = {o.path_id: o.get_raw_data() for o in UnityPy.load(data).objects}  # in memory: no file left behind
        same = (src / rel).read_bytes() == data
        print(f'noop {rel} rows={len(es)} objects={len(a)} raw_equal={a == b} byte_identical={same}')
        bad += a != b
    print(f'noop files={len(per)} bad_files={bad}')
    return 1 if bad else 0


def selftest():
    j = {'bgm': [], 'bgp': [], 'egp': [], 'cid': [], 'label': [], 'message': [
        {'function': 'XMESS', 'argument': ['な、なんだ？', 'あの女……。'], 'name': 'キッド', 'msgidx': 1, 'voice': '',
         'vid': 'VID_KID', 'value': '', 'said': ''},
        {'function': 'MRND', 'argument': ['SCR_MENU_0', '0', 'LSCR', '右＠撃て！,M_IF,C_X,C_GTE,150,C_END,SCR_A',
                                          '成功,M_ON,SCR_B'], 'name': '', 'msgidx': -1, 'voice': '', 'vid': '',
         'value': '', 'said': ''},
        {'function': 'XPLACE', 'argument': ['Ａ.Ｄ.２０２６　トウキョウ'], 'name': '', 'msgidx': -1, 'voice': '',
         'vid': '', 'value': '', 'said': ''}]}
    b = jdump(j)
    assert xor(xor(b)) == b and json.loads(xor(xor(b)).decode()) == j and b.startswith(b'{\r\n  "bgm"')
    assert xor(b'hoge') == b'hoge' and xor(b'\x00') == b'h'  # key byte kept, 0x00 -> key byte
    u = list(script_units('S', j))
    assert [x[:3] for x in u] == [('S|0|mess', 'な、なんだ？\\nあの女……。', 'mess'), ('S|1|mrnd3', '撃て！', 'choice'),
                                  ('S|1|mrnd4', '成功', 'choice'), ('S|2|arg0', 'Ａ.Ｄ.２０２６　トウキョウ', 'place')]
    assert u[0][3] == 'キッド'
    for key, ja, _, _ in u:
        assert sget(j, key) == ja
    sset(j, 'S|0|mess', '가\\n나\\n다')
    sset(j, 'S|1|mrnd3', '쏴라!')
    assert j['message'][0]['argument'] == ['가', '나', '다']
    assert j['message'][1]['argument'][3] == '右＠쏴라!,M_IF,C_X,C_GTE,150,C_END,SCR_A'
    assert untab('ルナ\\t') == 'ルナ\t'
    assert split_choice('時間切れ＠決断しろ！,M_IF,X') == ('時間切れ＠', '決断しろ！', 'M_IF,X')
    # raw strings: two JP strings, edit the first longer, read both back
    s1, s2 = 'クイック'.encode(), '決定'.encode()
    raw = b'\0' * 28 + struct.pack('<i', len(s1)) + s1 + b'\0' * (-len(s1) % 4) + b'\1\0\0\0' + \
        struct.pack('<i', len(s2)) + s2 + b'\0' * (-len(s2) % 4) + b'TAIL'
    sp = raw_strings(raw)
    assert len(sp) == 2 and raw_get(raw, sp, 1) == '決定'
    new = raw_set(raw, sp, {0: '퀵 세이브 합니다'})
    assert raw_get(new, sp, 0) == '퀵 세이브 합니다' and raw_get(new, sp, 1) == '決定' and new.endswith(b'TAIL')
    assert raw_set(raw, sp, {}) == raw
    # Language: only the Japanese slot (index 0) of texts/words; ui key field never
    t = {'m_Name': '', 'dataWords': [{'ui': '強制', 'words': ['強制', 'Forced', '強制略過']}],
         'dataTexts': [{'ui': {'m_PathID': 1}, 'texts': ['CONTINUE', 'CONTINUE', 'x']}, {'texts': ['', '']}]}
    assert list(ui_rows('Language', t)) == [(('dataWords', '0', 'words', '0'), '強制'),
                                            (('dataTexts', '0', 'texts', '0'), 'CONTINUE')]
    assert list(ui_rows('Text', {'m_Text': '決定', 'm_Name': '名前'})) == [(('m_Text',), '決定')]
    assert TOKEN.findall('№1@１章_プロローグ<color=#fff>%PLAYER_NAME%') == ['№1@', '<color=#fff>', '%PLAYER_NAME%']
    assert PLACEHOLDER.search('あああ') and PLACEHOLDER.search('ＥＶタイトルＭＡＸ文字数１４') and not PLACEHOLDER.search('決定')
    print('vridge_adapter selftest OK')


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['mutation', 'noop', 'selftest'])
    ap.add_argument('-p')
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding='utf-8')
    if a.cmd == 'selftest':
        return selftest()
    if a.cmd == 'noop':
        return noop(Path(a.p))
    return mutation(Path(a.p), Path(a.out))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
