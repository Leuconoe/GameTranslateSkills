"""unity_textasset_adapter.py - bulk_tool adapter for Unity TextAssets holding KAG-style scenario scripts, JSON data
tables and TSV tables (selected by container path), edited in place. Root = romfs (SRC_REL).

  python -I scripts/bulk/bulk_tool.py extract|inject|verify|roundtrip -p <_work/TID> --adapter <this file> [--merged]
  python -I unity_textasset_adapter.py inventory -p <_work/TID>        every TextAsset of the configured files: container,
                                                                       Japanese char count, owning source / codec
  python -I unity_textasset_adapter.py noop -p <_work/TID>             re-dump every selected TextAsset unchanged:
                                                                       codec identity + all objects raw-exact
  python -I unity_textasset_adapter.py mutation -p <_work/TID> --out D every injectable row -> Hangul probe (tokens and
                                                                       line structure kept), inject, read back, re-parse
  python -I unity_textasset_adapter.py selftest

Config: <_work/TID>/30_translation/text/textasset_table.json
  {"kag": {"attrs": {"seladd": ["text"], "dic": ["text"]}},
   "segments": [["regex over container path", "label"], ...],            first match -> notes seg=<label>
   "sources": [{"file": "Data/StreamingAssets/scenario/scenario00", "codec": "kag", "container": "regex"},
               {"file": "Data/data.unity3d", "codec": "json", "container": "regex", "fields": ["title", "text"],
                "extract_only_fields": ["mythology"]},
               {"file": "Data/data.unity3d", "codec": "tsv", "container": "regex", "cols": [1, 14], "skip_prefix": "//"}]}
  "container_files": ["Data/globalgamemanagers"] (optional) = also read ResourceManager containers from those files (loose
  player builds whose resources.assets has no container table of its own).
  container = re.search over the TextAsset's container path (AssetBundle m_Container, or the ResourceManager path for
  data.unity3d / resources.assets). A TextAsset may belong to one source only; a source must select >= 1 asset.
  Optional "name" = re.search over the TextAsset m_Name (for objects without a container path, e.g. resources.assets
  dependencies). "file" may hold `*` / `?` in its last part: one source per matching file (e.g. 517 scenario bundles).
  json options: "fields": ["*"] = every key; "slots": [0] = only that position of the values after a key (per-language
  arrays `"Text": ["ja", "zh"]`); "speaker_field": "Command" = speaker of each row from the latest `【name】` value.

Codecs (row kind = first notes field; source_key = <assets file>|<path_id>|<unit key>):
  kag   lines: `;` comment, `*` label, `[...]` / `@...` command, `【name】` / `【name/suffix】` speaker, blank, else message text.
        msg:<k>        k-th run of consecutive text lines, joined with the 2-char `\\n`; notes spk=<previous speaker>
        spk:<k>        k-th speaker line, name part only (`/suffix` and the brackets stay)
        tag:<k>:<attr> attribute of the k-th command line whose command is in kag.attrs (kind choice for seladd)
        Ordinals survive a changed line count; a value may never create or remove structure: message lines must stay
        text lines (no blank line, no leading `[` `;` `*` `【`), names hold no 【】/, quoted attrs no `"` `]`, unquoted
        attrs no whitespace `"` `]`.  Inline `[...]` tags (e.g. `[主人公]`) are TOKENs; config
        "bracket_tags": "主人公|主人公愛称" (regex for the inside) limits that to the listed names, so displayed
        bracketed text (`[人形]` labels) is translatable (default: every `[...]` span; bulk_tool reads it via configure).
  json  every string value whose last preceding key is in fields (tolerant scanner: raw LF/CR/TAB inside strings, as
        Unity MiniJSON/JsonUtility accept). Key json:<field>#<k> = k-th string value of that field name. A literal with
        raw LF/CRLF/TAB is shown with 2-char `\\n` / `\\t` (notes raw=lf|crlf) and written back raw; other literals keep
        their JSON escapes as-is (value must be a valid JSON string body). Raw-form literals never hold a backslash.
  tsv   cells of cols (0-based) on lines not starting with skip_prefix; key tsv:L<line0>:C<col>; CR kept.
        "sep": "," = plain unquoted CSV (a `"` in a data line or a value holding sep/`"` is refused).
  kag options: CRLF scripts are parsed/written in LF form (mixed or lone CR refused); "line_kinds": {"#": "l"} makes
        lines starting with that char non-text (label); a speaker line may carry a tail after 】 or miss the 】 (tail
        kept verbatim, only the name part is a row).
Rows of any other kind (supp_text classes ui_prefab / u3d_ui / il2cpp_literal ..., e.g. from --merged) go to
unity_adapter, applied after this adapter's edits to the same file (chained, one write per file).
"""
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from ucommon import JP, UnityPy, load_env, overlay_root, read_manifest, w_atomic  # noqa: E402,F401

SRC_REL = '10_extract/romfs_original'
TOKEN = re.compile(r'\[[^\[\]\n]*\]|<[^<>]*>|\\[tr]|%[A-Za-z_]\w*%')  # \r: JSON `\n\r` line breaks (escape form)
MINE = ('msg', 'name', 'choice', 'attr', 'json', 'tsv', 'rec')
SPK = re.compile(r'【([^】/]*)((?:/[^】]*)?)】')
SPK_LINE = re.compile(r'【([^】/]*)((?:/[^】]*)?)(?:】.*)?')  # tail after 】 (`;【x】` comment, stray char) or a missing 】 kept verbatim
SPK_AT = re.compile(r'[＠@](.*)()')  # `＠name` speaker line (line_kinds {"＠": "s"})
TAGLINE = re.compile(r'\s*(?:<(?:[^<>"\n]|"[^"\n]*")*>\s*)+(?://.*)?')  # quoted attrs may hold < >; trailing // comment
ATTR = re.compile(r'(\w+)\s*=\s*(?:"([^"]*)"|([^\s\]"]+))')  # `value = "x"` (spaces) occurs in Rejet scripts
STR = re.compile(r'"((?:[^"\\]|\\.)*)"', re.S)
JSTR = re.compile(r'(?:[^"\\\x00-\x1f]|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*')


# ---------------- config / containers ----------------
BRACKET_ANY = r'\[[^\[\]\n]*\]'
TOKEN_DEFAULT = TOKEN


def token_re(c):
    """config "bracket_tags" = regex for the inside of the `[...]` spans that are tags (e.g. "主人公|主人公愛称");
    other bracketed text is displayed text and translatable. Absent = every `[...]` span is a tag (default)."""
    bt = c.get('bracket_tags')
    if bt is None:
        return TOKEN_DEFAULT
    return re.compile(TOKEN_DEFAULT.pattern.replace(BRACKET_ANY, r'\[(?=[^\[\]\n]*\])(?:' + bt + r')\]', 1))


def configure(project_root):
    """bulk_tool hook (called before it reads TOKEN): apply the title config's bracket_tags"""
    global TOKEN
    p = Path(project_root) / '30_translation' / 'text' / 'textasset_table.json'
    if p.exists():
        TOKEN = token_re(json.loads(p.read_text(encoding='utf-8')))


def cfg_of(src_root):
    global TOKEN
    p = Path(src_root).resolve().parent.parent / '30_translation' / 'text' / 'textasset_table.json'
    c = json.loads(p.read_text(encoding='utf-8'))
    TOKEN = token_re(c)
    c.setdefault('kag', {}).setdefault('attrs', {})
    c.setdefault('segments', [])
    c['sources'] = expand_globs(c['sources'], src_root)
    for rel in c.get('container_files', ()):  # loose player build: ResourceManager lives in Data/globalgamemanagers
        f = str(Path(src_root) / rel)
        if f not in _CF:
            _CF[f] = containers(UnityPy.load(f))
        c.setdefault('_cont', {}).update(_CF[f])
    return c


_CF = {}  # container_files cache: path -> {(assets file name, path_id): container}


def expand_globs(sources, src_root):
    """A source whose file holds `*` or `?` stands for one source per matching file (sorted; e.g. one Addressables bundle
    per scenario). `[` is not a wildcard (bundle names may hold brackets). No match is an error."""
    out = []
    for s in sources:
        f = s['file']
        if '*' not in f and '?' not in f:
            out.append(s)
            continue
        pat = re.compile('.*?'.join(re.escape(p).replace(r'\?', '.') for p in f.split('*')) + r'\Z')
        d = Path(src_root) / Path(f).parent
        hits = sorted(p for p in d.iterdir() if p.is_file() and pat.match(f'{Path(f).parent.as_posix()}/{p.name}'))
        if not hits:
            raise SystemExit(f'source file pattern {f!r} matches nothing under {src_root}')
        out += [dict(s, file=f'{Path(f).parent.as_posix()}/{p.name}') for p in hits]
    return out


def containers(env, extra=None):
    """{(assets file name, path_id): container path} from AssetBundle m_Container and ResourceManager m_Container
    (+ extra = config container_files mapping, used only where the file itself has none)."""
    out = {}
    for o in env.objects:
        if o.type.name == 'AssetBundle':
            for k, v in o.read_typetree()['m_Container']:
                out.setdefault((o.assets_file.name, v['asset']['m_PathID']), k)
        elif o.type.name == 'ResourceManager':
            ext = o.assets_file.externals
            for k, v in o.read_typetree()['m_Container']:
                fid = v['m_FileID']
                an = o.assets_file.name if fid == 0 else Path(ext[fid - 1].path).name
                out.setdefault((an, v['m_PathID']), k)
    for k, v in (extra or {}).items():
        out.setdefault(k, v)
    return out


def selected(env, c, rel):
    """[(source index, src cfg, obj, container)] of the TextAssets of one file, in container order."""
    cont, hits, seen = containers(env, c.get('_cont')), [], {}
    for o in env.objects:
        if o.type.name != 'TextAsset':
            continue
        cp = cont.get((o.assets_file.name, o.path_id), '')
        nm = None
        for si, s in enumerate(c['sources']):
            if s.get('name') and nm is None:
                nm = o.peek_name() or ''
            if s['file'] == rel and re.search(s['container'], cp) and (not s.get('name') or re.search(s['name'], nm)):
                assert o.path_id not in seen, f'{cp}: selected by sources {seen[o.path_id]} and {si}'
                seen[o.path_id] = si
                hits.append((si, s, o, cp))
    for si, s in enumerate(c['sources']):
        if s['file'] == rel:
            assert si in seen.values(), f'source {si} ({s["container"]}) selects no TextAsset in {rel}'
    return sorted(hits, key=lambda h: (h[0], h[3], h[2].path_id))


def segment(c, cp):
    return next((lab for rx, lab in c['segments'] if re.search(rx, cp)), '')


def script(o):
    return o.read_typetree()['m_Script']


# ---------------- kag codec ----------------
def line_kind(ln, extra=None):
    """kag.line_kinds (extra): line prefix -> kind (c comment, l label, k command, s speaker, t text, tag = command only
    when the whole line is <tags>, else text), e.g. {"#": "l"} or {"//": "c", "<": "tag", "＠": "s"}."""
    if not ln.strip():
        return 'b'
    k = {';': 'c', '*': 'l', '[': 'k', '@': 'k', '【': 's'}.get(ln[0], 't')  # @ = KAG line-mode command
    for p, v in (extra or {}).items():
        if ln.startswith(p):
            k = v
    if k == 'tag':  # also used for indent prefixes ("\t", " "): an indented `//` line is a comment
        k = 'k' if TAGLINE.fullmatch(ln) else 'c' if ln.lstrip().startswith('//') else 't'
    return k


def kag_units(s, attrs, kinds=None):
    """[(kind, key, ja, loc, speaker)]; loc: msg (i, j) line span, name (line, start, end), tag (line, start, end)."""
    assert '\r' not in s, 'kag: CR in script'
    L, out, i, nm, ns, nt, spk = s.split('\n'), [], 0, 0, 0, 0, ''
    while i < len(L):
        k = line_kind(L[i], kinds)
        if k == 't':
            j = i
            while j < len(L) and line_kind(L[j], kinds) == 't':
                j += 1
            assert not any('\\t' in x for x in L[i:j]), f'kag: literal \\t in text line {i}'
            out.append(('msg', f'msg:{nm}', '\\n'.join(L[i:j]).replace('\t', '\\t'), (i, j),  # raw TAB <-> 2-char \t
                        spk if line_kind(L[i - 1], kinds) == 's' else ''))
            nm, i = nm + 1, j
            continue
        if k == 's':
            m = SPK_LINE.fullmatch(L[i]) or SPK_AT.fullmatch(L[i])
            assert m, f'kag speaker form line {i}: {L[i]!r}'
            out.append(('name', f'spk:{ns}', m[1], (i, m.start(1), m.end(1)), ''))
            spk, ns = m[1], ns + 1
        elif k == 'k':
            m = re.match(r'\s*[\[<](\S+?)[\s\]>]', L[i])  # indented <case ...> lines
            want = attrs.get(m[1], ()) if m else ()
            if want:
                for a in ATTR.finditer(L[i]):
                    if a[1] in want:
                        g = 2 if a[2] is not None else 3
                        out.append(('choice' if m[1] in ('seladd', 'case') else 'attr', f'tag:{nt}:{a[1]}', a[g],
                                    (i, a.start(g), a.end(g)), g == 2))
                nt += 1
        i += 1
    return out


def kag_check(kind, v, quoted, rid, kinds=None):
    bad = None
    if '\t' in v or '\r' in v or '\n' in v:
        bad = 'raw control char'
    elif kind == 'msg':
        for ln in v.replace('\\t', '\t').split('\\n'):
            if line_kind(ln, kinds) != 't':
                bad = f'line {ln!r} would not stay a text line'
    elif kind == 'name':
        bad = 'empty / 【】/ in name' if not v or re.search(r'[【】/]', v) else None
    elif quoted:
        bad = '" ] > in quoted attr' if re.search(r'["\]>]', v) else None
    else:
        bad = 'empty / whitespace / " / ] in unquoted attr' if not v or re.search(r'[\s"\]]', v) else None
    if bad:
        raise SystemExit(f'refuse {rid}: {bad}: {v[:60]!r}')


def kag_apply(s, attrs, edits, kinds=None):
    """edits {key: (value, id)} -> new script; every edited unit's current text must be its row ja (checked by caller)."""
    units = {u[1]: u for u in kag_units(s, attrs, kinds)}
    L = s.split('\n')
    span, sub = {}, collections.defaultdict(list)
    for key, (v, rid) in edits.items():
        kind, _, _, loc, extra = units[key]
        kag_check(kind, v, extra if kind in ('choice', 'attr') else None, rid, kinds)
        if kind == 'msg':
            span[loc[0]] = (loc[1], v.replace('\\t', '\t').split('\\n'))
        else:
            sub[loc[0]].append((loc[1], loc[2], v))
    out, i = [], 0
    while i < len(L):
        if i in span:
            j, new = span[i]
            out += new
            i = j
            continue
        ln = L[i]
        for a, b, v in sorted(sub.get(i, ()), reverse=True):
            ln = ln[:a] + v + ln[b:]
        out.append(ln)
        i += 1
    return '\n'.join(out)


# ---------------- json codec ----------------
def json_units(s, fields, xo=(), jp_only=True, slots=None, spk_field=None, spk_out=None):
    """[(kind 'json', key, ja, (start, end) of the literal body, raw flag | None)].
    fields '*' = every key. slots = 0-based positions of the value after its key (e.g. [0] = first element of a per-language
    array `"Text": ["ja", "zh"]`); n in the key still counts every value of that key. spk_field: the latest value of that
    key gives the speaker (`【name】` -> name, else '') stored in spk_out[unit key]."""
    out, cnt, last, pos, cur = [], collections.Counter(), None, 0, ''
    for m in STR.finditer(s):
        if re.match(r'\s*:', s[m.end():m.end() + 64]):
            last, pos = m[1], 0
            continue
        k, p = last, pos
        pos += 1
        n = cnt[k]
        cnt[k] += 1
        if spk_field is not None and k == spk_field:
            sm = SPK.search(m[1])
            cur = sm[1] if sm else ''
        if k not in fields and k not in xo and '*' not in fields or (slots is not None and p not in slots):
            continue
        lit = m[1]
        if jp_only and not JP.search(lit):
            continue
        raw = None
        if re.search(r'[\n\r\t]', lit):
            assert '\\' not in lit, f'json: raw control chars and backslash in one literal ({k}#{n})'
            raw = 'crlf' if '\r\n' in lit else 'lf'
            assert raw == 'lf' and '\r' not in lit or raw == 'crlf' and '\n' not in lit.replace('\r\n', ''), k
            ja = lit.replace('\r\n', '\\n').replace('\n', '\\n').replace('\t', '\\t')
        else:
            ja = lit
        out.append(('json', f'json:{k}#{n}', ja, (m.start(1), m.end(1)), raw, k in xo))
        if spk_out is not None:
            spk_out[f'json:{k}#{n}'] = cur
    return out


def json_body(v, raw, rid):
    if raw:
        b = v.replace('\\n', '\r\n' if raw == 'crlf' else '\n').replace('\\t', '\t')
        if '\\' in b or '"' in b or '\r' in b.replace('\r\n', '') or (raw == 'lf' and '\r' in b):
            raise SystemExit(f'refuse {rid}: backslash / quote / stray CR in raw-form value: {v[:60]!r}')
        return b
    if not JSTR.fullmatch(v):
        raise SystemExit(f'refuse {rid}: not a valid JSON string body (escape " and \\): {v[:60]!r}')
    return v


def json_apply(s, fields, xo, edits):
    units = {u[1]: u for u in json_units(s, fields, xo, False)}
    for key, (v, rid) in sorted(edits.items(), key=lambda e: -units[e[0]][3][0]):
        _, _, _, (a, b), raw, _ = units[key]
        s = s[:a] + json_body(v, raw, rid) + s[b:]
    return s


def json_ok(s):
    try:
        json.loads(s.lstrip('﻿'), strict=False)
        return True
    except ValueError:
        return False


# ---------------- tsv codec ----------------
def tsv_units(s, cols, skip, jp_only=True, sep='\t'):
    """sep other than TAB = plain unquoted CSV (e.g. `id,title,#label,`); a `"` in a data line is refused."""
    out = []
    for li, ln in enumerate(s.split('\n')):
        if not ln.strip() or (skip and ln.startswith(skip)):
            continue
        assert sep == '\t' or '"' not in ln, f'tsv: quoted CSV line {li} not supported: {ln[:60]!r}'
        cells = ln.rstrip('\r').split(sep)
        for ci in cols:
            if ci < len(cells) and (not jp_only or JP.search(cells[ci])):
                out.append(('tsv', f'tsv:L{li}:C{ci}', cells[ci], (li, ci), None))
    return out


def tsv_apply(s, cols, skip, edits, sep='\t'):
    L = s.split('\n')
    units = {u[1]: u for u in tsv_units(s, cols, skip, False, sep)}
    for key, (v, rid) in edits.items():
        if re.search(r'[\t\r\n]', v) or sep in v or (sep != '\t' and '"' in v):
            raise SystemExit(f'refuse {rid}: TAB / line break / separator {sep!r} in tsv value')
        li, ci = units[key][3]
        cr = L[li].endswith('\r')
        cells = L[li].rstrip('\r').split(sep)
        cells[ci] = v
        L[li] = sep.join(cells) + ('\r' if cr else '')
    return '\n'.join(L)


# ---------------- rec codec ----------------
def rec_units(s, pat, jp_only=True):
    """Every match of pattern (re.M|re.S) -> its named group v; key rec:<k> = k-th match. Raw LF/CRLF inside v is shown
    as the 2-char `\\n` (raw flag crlf|lf). A backslash in a source value is refused (would be ambiguous)."""
    out = []
    for k, m in enumerate(re.finditer(pat, s, re.M | re.S)):
        v = m['v']
        assert '\\' not in v and '\t' not in v, f'rec: backslash/TAB in value {k}: {v[:40]!r}'
        raw = 'crlf' if '\r\n' in v else 'lf' if '\n' in v else ''
        if not jp_only or JP.search(v):
            out.append(('rec', f'rec:{k}', v.replace('\r\n', '\\n').replace('\n', '\\n'), m.span('v'), raw))
    return out


def rec_apply(s, pat, edits):
    """Splice values back; the result must re-parse to the same match count with every edited value read back."""
    units = {u[1]: u for u in rec_units(s, pat, False)}
    nl = '\r\n' if '\r\n' in s else '\n'
    new = s
    for key, (v, rid) in sorted(edits.items(), key=lambda e: -units[e[0]][3][0]):
        _, _, _, (a, b), raw = units[key]
        if re.search(r'[\r\n\t]', v) or '\\' in v.replace('\\n', ''):
            raise SystemExit(f'refuse {rid}: raw control char / backslash in rec value')
        new = new[:a] + v.replace('\\n', '\r\n' if raw == 'crlf' else '\n' if raw == 'lf' else nl) + new[b:]
    got = {u[1]: u[2] for u in rec_units(new, pat, False)}
    for key, (v, rid) in edits.items():
        if len(got) != len(units) or got.get(key) != v:
            raise SystemExit(f'refuse {rid}: value breaks the record pattern: {v[:60]!r}')
    return new


# ---------------- per-source dispatch ----------------
def kag_lf(s):
    """CRLF script -> (LF form, True); extract and apply both parse the LF form, so keys/locations agree. Mixed or lone
    CR is refused (a CRLF rewrite would not be byte-identical)."""
    if '\r' not in s:
        return s, False
    t = s.replace('\r\n', '\n')
    assert '\r' not in t and t.count('\n') == s.count('\r\n'), 'kag: mixed LF/CRLF or lone CR in script'
    return t, True


def units_of(src, s, c, jp_only=True):
    if src['codec'] == 'kag':
        kc = c['kag']
        return [(k, key, ja, loc, sp, False)
                for k, key, ja, loc, sp in kag_units(kag_lf(s)[0], kc['attrs'], kc.get('line_kinds'))]
    if src['codec'] == 'json':
        return json_units(s, src['fields'], src.get('extract_only_fields', ()), jp_only, src.get('slots'))
    if src['codec'] == 'tsv':
        return [u + (False,) for u in tsv_units(s, src['cols'], src.get('skip_prefix', ''), jp_only,
                                                src.get('sep', '\t'))]
    if src['codec'] == 'rec':
        return [u + (False,) for u in rec_units(s, src['pattern'], jp_only)]
    raise SystemExit(f'unknown codec {src["codec"]}')


def apply_of(src, s, c, edits):
    if src['codec'] == 'kag':
        t, crlf = kag_lf(s)
        n = kag_apply(t, c['kag']['attrs'], edits, c['kag'].get('line_kinds'))
        return n.replace('\n', '\r\n') if crlf else n
    if src['codec'] == 'json':
        return json_apply(s, src['fields'], src.get('extract_only_fields', ()), edits)
    if src['codec'] == 'rec':
        return rec_apply(s, src['pattern'], edits)
    return tsv_apply(s, src['cols'], src.get('skip_prefix', ''), edits, src.get('sep', '\t'))


def files_of(c):
    return list(dict.fromkeys(s['file'] for s in c['sources']))


# ---------------- adapter API ----------------
def extract(src_root):
    src_root = Path(src_root)
    c = cfg_of(src_root)
    for rel in files_of(c):
        env = load_env(src_root / rel)
        for si, src, o, cp in selected(env, c, rel):
            seg = segment(c, cp)
            spk = {}
            if src['codec'] == 'json' and src.get('speaker_field'):
                json_units(script(o), src['fields'], (), False, src.get('slots'), src['speaker_field'], spk)
            for kind, key, ja, loc, extra, xo in units_of(src, script(o), c):
                notes = [kind, f'ta={cp}'] + ([f'seg={seg}'] if seg else [])
                if src['codec'] == 'json' and extra:
                    notes.append(f'raw={extra}')
                if xo:
                    notes.append('extract_only')
                r = {'source_file': rel, 'source_key': f'{o.assets_file.name}|{o.path_id}|{key}', 'ja': ja,
                     'notes': ';'.join(notes)}
                if kind == 'msg' and extra:
                    r['speaker'] = extra
                if spk.get(key):
                    r['speaker'] = spk[key]
                yield r


def mine(r):
    return r.get('notes', '').split(';')[0] in MINE


def split_key(sk):
    an, pid, key = sk.split('|', 2)
    return an, int(pid), key


def _edit_file(path, rel, rows, c, rom):
    env = load_env(path, rel, rom)
    sel = {(o.assets_file.name, o.path_id): (src, o) for _, src, o, _ in selected(env, c, rel)}
    per = collections.defaultdict(dict)
    for r in rows:
        an, pid, key = split_key(r['source_key'])
        per[(an, pid)][key] = (r['value'], r['id'], r['ja'])
    for k, ed in per.items():
        src, o = sel[k]
        t = o.read_typetree()
        s = t['m_Script']
        cur = {u[1]: u[2] for u in units_of(src, s, c, False)}
        for key, (_, rid, ja) in ed.items():
            assert cur.get(key) == ja, f'source identity {rid}: {cur.get(key)!r} != {ja!r}'
        new = apply_of(src, s, c, {key: (v, rid) for key, (v, rid, _) in ed.items()})
        if src['codec'] == 'json' and json_ok(s):
            assert json_ok(new), f'json parse broken in {k}'
        t['m_Script'] = new
        o.save_typetree(t)
    return env.file.save(packer='original')


def inject(rows, src_root, out_root):
    import unity_adapter as UA
    src, ov = Path(src_root), overlay_root(out_root)
    c = cfg_of(src)
    by = collections.defaultdict(list)
    for r in rows:
        if mine(r):
            by[r['source_file']].append(r)
    written = []
    for rel, rs in sorted(by.items()):
        w_atomic(ov / rel, _edit_file(src / rel, rel, rs, c, src))
        written.append(rel)
    other = [r for r in rows if not mine(r)]
    if other:
        edits, shared, skipped = UA.plan(other)
        assert not shared, 'unity_adapter shared Utage rows are not supported here'
        for rel, es in sorted(edits.items()):
            # chained on this adapter's overlay: pass bytes, a file UnityPy keeps open cannot be replaced on Windows
            base = (ov / rel).read_bytes() if (ov / rel).exists() else src / rel
            data = UA.apply_file(base, rel, es, src)
            if data is not None:
                w_atomic(ov / rel, data)
                written.append(rel) if rel not in written else None
        if skipped:
            print(f'unity_textasset_adapter: unity_adapter skipped {dict(skipped)}')
    return written


def read(roots, rows):
    import unity_adapter as UA
    roots = [Path(x) for x in roots]
    c = cfg_of(roots[-1])
    out = [None] * len(rows)
    by = collections.defaultdict(list)
    for i, r in enumerate(rows):
        if mine(r):
            by[r['source_file']].append(i)
    for rel, idx in by.items():
        p = next((x / rel for x in roots if (x / rel).exists()), None)
        if p is None:
            continue
        env = load_env(p, rel, roots[-1])
        vals = {}
        for _, src, o, _ in selected(env, c, rel):
            for u in units_of(src, script(o), c, False):
                vals[(o.assets_file.name, o.path_id, u[1])] = u[2]
        for i in idx:
            out[i] = vals.get(split_key(rows[i]['source_key']))
    oi = [i for i, r in enumerate(rows) if not mine(r)]
    if oi:
        for i, v in zip(oi, UA.read(roots, [rows[i] for i in oi])):
            out[i] = v
    return out


# ---------------- CLI ----------------
def inventory(prj):
    rom = Path(prj) / SRC_REL
    c = cfg_of(rom)
    print('file\tassets\tpath_id\tname\tcontainer\tbytes\tjp_chars\tsource\tcodec\tsegment')
    for rel in files_of(c):
        env = load_env(rom / rel)
        own = {o.path_id: (si, src) for si, src, o, _ in selected(env, c, rel)}
        cont = containers(env, c.get('_cont'))  # container_files paths too (loose resources.assets), as selected()
        for o in env.objects:
            if o.type.name != 'TextAsset':
                continue
            t = o.read_typetree()
            cp = cont.get((o.assets_file.name, o.path_id), '')
            si, src = own.get(o.path_id, ('-', {'codec': 'unselected'}))
            raw = t['m_Script'].encode('utf-8', 'surrogateescape')
            print(rel, o.assets_file.name, o.path_id, t['m_Name'], cp, len(raw), len(JP.findall(t['m_Script'])), si,
                  src['codec'], segment(c, cp), sep='\t')


def raw_objs(env):
    """{(assets file, path_id): raw}; a single serialized file is keyed by path_id only (a loose .assets reloaded from
    bytes gets another assets_file name)."""
    d = {(o.assets_file.name, o.path_id): o.get_raw_data() for o in env.objects}
    return {k[1]: v for k, v in d.items()} if len({k[0] for k in d}) == 1 else d


def noop(prj):
    rom = Path(prj) / SRC_REL
    c = cfg_of(rom)
    bad = 0
    for rel in files_of(c):
        env = load_env(rom / rel)
        n = 0
        for _, src, o, _ in selected(env, c, rel):
            t = o.read_typetree()
            s = t['m_Script']
            us = units_of(src, s, c)
            same = apply_of(src, s, c, {u[1]: (u[2], u[1]) for u in us if not u[5]}) == s
            bad += not same
            t['m_Script'] = s
            o.save_typetree(t)
            n += 1
        data = env.file.save(packer='original')
        a, b = raw_objs(UnityPy.load(str(rom / rel))), raw_objs(UnityPy.load(data))
        print(f'noop {rel} textassets={n} objects={len(a)} raw_equal={a == b} '
              f'byte_identical={data == (rom / rel).read_bytes()}')
        bad += a != b
    print(f'noop bad={bad}')
    return 1 if bad else 0


def probe(r, n):
    k, ja = r['notes'].split(';')[0], r['ja']
    if k == 'msg':
        return '\\n'.join(f'가나{n}다 ' + ''.join(TOKEN.findall(ln)) + ' 라마바' for ln in ja.split('\\n'))
    if k == 'name':
        return f'이름{n}'
    if k in ('choice', 'attr', 'tsv'):
        return f'선택{n}'
    if k == 'json':
        return '\\n'.join(f'한글{n}' + ''.join(TOKEN.findall(ln)) for ln in ja.split('\\n'))
    if k == 'rec':
        return '\\n'.join(f'한글{n}' for ln in ja.split('\\n'))
    return ja


def mutation(prj, out):
    prj = Path(prj)
    rows = read_manifest(prj / '30_translation/text/translation_manifest.tsv')
    for n, r in enumerate(rows):
        r['value'] = r['ja'] if 'extract_only' in r['notes'].split(';') else probe(r, n)
    if Path(out).exists():
        sys.exit(f'refuse: {out} exists')
    src = prj / SRC_REL
    files = inject(rows, src, out)
    ov = overlay_root(out)
    got = read([ov, src], rows)
    bad = [(r['id'], r['value'], g) for r, g in zip(rows, got) if g != r['value']]
    for b in bad[:20]:
        print('MISMATCH', *b, sep='\t')
    c, jbad, nta = cfg_of(src), 0, 0
    for rel in files:
        env = UnityPy.load(str(ov / rel))
        for _, s, o, _ in selected(env, c, rel):
            nta += 1
            if s['codec'] == 'json':
                jbad += not json_ok(script(o))
    print(f'mutation rows={len(rows)} changed={sum(r["value"] != r["ja"] for r in rows)} mismatch={len(bad)} '
          f'files={len(files)} textassets_reparsed={nta} json_parse_fail={jbad}')
    return 1 if bad or jbad else 0


def selftest():
    attrs = {'seladd': ['text'], 'dic': ['text']}
    s = (';//[HEADER]\n;//章\n[bg学園 slot=0]\n\n【草薙　結衣/player】\n「おはよう、[主人公]。\n　元気？」\n\n'
         'ナレーション。\n@varadd trust value=1\n\n[dic no=1 text=居合]\n[seladd text="教室へ行く" target=*a]\n*a|\n【月人】\n「はい」')
    u = kag_units(s, attrs)
    assert [x[:3] for x in u] == [
        ('name', 'spk:0', '草薙　結衣'), ('msg', 'msg:0', '「おはよう、[主人公]。\\n　元気？」'), ('msg', 'msg:1', 'ナレーション。'),
        ('attr', 'tag:0:text', '居合'), ('choice', 'tag:1:text', '教室へ行く'), ('name', 'spk:1', '月人'),
        ('msg', 'msg:2', '「はい」')], u
    assert u[1][4] == '草薙　結衣' and u[2][4] == '' and u[3][4] is False and u[4][4] is True
    ed = {'spk:0': ('쿠사나기 유이', 'a'), 'msg:0': ('"안녕, [主人公]."', 'b'), 'msg:1': ('내레이션\\n둘째 줄', 'c'),
          'tag:0:text': ('거합', 'd'), 'tag:1:text': ('교실로 간다', 'e')}
    n = kag_apply(s, attrs, ed)
    assert '【쿠사나기 유이/player】\n"안녕, [主人公]."\n\n내레이션\n둘째 줄\n@varadd trust value=1\n\n[dic no=1 text=거합]' in n, n
    assert '[seladd text="교실로 간다" target=*a]' in n
    v = {x[1]: x[2] for x in kag_units(n, attrs)}
    assert all(v[k] == ed[k][0] for k in ed) and v['msg:2'] == '「はい」'
    assert kag_apply(s, attrs, {x[1]: (x[2], 'i') for x in u}) == s
    # CRLF script + `#` label lines (kag.line_kinds) + speaker tails / missing 】 (Koroshiya to Strawberry Plus)
    kc = {'kag': {'attrs': attrs, 'line_kinds': {'#': 'l'}}}
    tb = kag_units('【a】\n＜一＞\t\n二', attrs)  # trailing TAB in a text line <-> 2-char \t
    assert tb[1][2] == '＜一＞\\t\\n二' and kag_apply('【a】\n＜一＞\t\n二', attrs, {'msg:0': ('＜하나＞\\t\\n둘', 'i')}) == \
        '【a】\n＜하나＞\t\n둘'
    try:
        kag_apply('【a】\n＜一＞\t\n二', attrs, {'msg:0': ('\\t\\n둘', 'x')})
        raise AssertionError('accepted a TAB-only (blank) line')
    except SystemExit:
        pass
    cr = '#replay_a\r\n【白川】;【白川】\r\n「一」\r\n【アモン\r\n「二」\r\n【ヨダカ/？？？】s\r\n「三」\r\n'
    cu = units_of({'codec': 'kag'}, cr, kc)
    assert [x[1:3] for x in cu] == [('spk:0', '白川'), ('msg:0', '「一」'), ('spk:1', 'アモン'), ('msg:1', '「二」'),
                                    ('spk:2', 'ヨダカ'), ('msg:2', '「三」')], cu
    assert apply_of({'codec': 'kag'}, cr, kc, {x[1]: (x[2], 'i') for x in cu}) == cr
    cn = apply_of({'codec': 'kag'}, cr, kc, {'spk:0': ('시라카와', 'a'), 'spk:1': ('아몬', 'b'), 'msg:2': ('"셋"', 'c')})
    assert cn == '#replay_a\r\n【시라카와】;【白川】\r\n「一」\r\n【아몬\r\n「二」\r\n【ヨダカ/？？？】s\r\n"셋"\r\n', cn
    for bad in ('a\r\nb\nc', 'a\rb'):
        try:
            units_of({'codec': 'kag'}, bad, kc)
            raise AssertionError(f'accepted mixed newline {bad!r}')
        except AssertionError as e:
            assert 'kag:' in str(e), e
    try:
        apply_of({'codec': 'kag'}, cr, kc, {'msg:0': ('#x', 'x')})
        raise AssertionError('accepted # line under line_kinds')
    except SystemExit:
        pass
    # tag-line syntax (Rejet ALICE=ALICE): `//` comment, whole-line <tags> = command, `＠name`, inline <color> in text
    tk = {'kag': {'attrs': {'case': ['value']}, 'line_kinds': {'//': 'c', '<': 'tag', '\t': 'tag', '＠': 's'}}}
    ts = ('//■選択肢\r\n<voice name="F06">\r\n＠？？？\r\n沒想到，%name%。\r\n<pb>\r\n＠%name%\r\n'
          '<color value="a9">（有什麼\r\n　他在笑）</color>\r\n<pb>\r\n<select>\r\n<case value="耐心等待" block="1-A">\r\n</select>\r\n')
    tu = units_of({'codec': 'kag'}, ts, tk)
    assert [x[:3] for x in tu] == [('name', 'spk:0', '？？？'), ('msg', 'msg:0', '沒想到，%name%。'),
                                   ('name', 'spk:1', '%name%'), ('msg', 'msg:1', '<color value="a9">（有什麼\\n　他在笑）</color>'),
                                   ('choice', 'tag:0:value', '耐心等待')], tu
    assert apply_of({'codec': 'kag'}, ts, tk, {x[1]: (x[2], 'i') for x in tu}) == ts
    tn = apply_of({'codec': 'kag'}, ts, tk, {'spk:0': ('???', 'a'), 'msg:1': ('<color value="a9">(무슨\\n　그가 웃는)</color>', 'b'),
                                            'tag:0:value': ('참고 기다린다', 'c')})
    assert '＠???\r\n' in tn and '<color value="a9">(무슨\r\n　그가 웃는)</color>\r\n<pb>' in tn and 'value="참고 기다린다"' in tn, tn
    for key, val in (('msg:0', '<pb>'), ('msg:0', '//x'), ('msg:0', '＠x'), ('tag:0:value', 'a>b')):
        try:
            apply_of({'codec': 'kag'}, ts, tk, {key: (val, 'x')})
            raise AssertionError(f'accepted {key} {val!r}')
        except SystemExit:
            pass
    assert TOKEN.findall('沒想到，%name%。') == ['%name%']
    lk = tk['kag']['line_kinds']
    assert line_kind('<if condition="好感度 <= 30">', lk) == 'k' and line_kind('<set x="1">//ぼかし', lk) == 'k'
    assert line_kind('回到<tips name="辞書0109">現實</tips>', lk) == 't'
    assert [x[2] for x in units_of({'codec': 'kag'}, '\t<case value = "再次" block = "1">\r\n', tk)] == ['再次']
    # rec codec: regex records (quoted multi-line CSV cell, record end `,#`)
    rp = r'^\d+,[^,\r\n]*,"(?P<v>[^"]*)",#\r?$'
    rs = 'id,f,t,#\r\n0,F01,"名字？\r\n叫我",#\r\n1,F02,"好",#\r\n'
    ru = rec_units(rs, rp)
    assert [x[1:3] for x in ru] == [('rec:0', '名字？\\n叫我'), ('rec:1', '好')], ru
    assert rec_apply(rs, rp, {'rec:0': ('이름?\\n불러', 'a')}) == rs.replace('名字？\r\n叫我', '이름?\r\n불러')
    for bad in ('가"나', '가\\x'):
        try:
            rec_apply(rs, rp, {'rec:1': (bad, 'x')})
            raise AssertionError(f'rec accepted {bad!r}')
        except SystemExit:
            pass
    for key, val in (('msg:0', '[主人公], 안녕'), ('msg:0', 'a\\n\\nb'), ('spk:0', '가/나'), ('tag:0:text', '거 합'),
                     ('tag:1:text', '가"나'), ('msg:1', '*라벨')):
        try:
            kag_apply(s, attrs, {key: (val, 'x')})
            raise AssertionError(f'accepted {key} {val!r}')
        except SystemExit:
            pass
    j = '{\r\n "data": [{"no": "1", "title": "居合", "text": "■一般\\n刀\\"x\\""},\r\n' \
        '{"title": "ゼウス", "text": "a\r\n\t神"}, {"file": "bg_学園", "mythology": "日本"}]\r\n}'
    ju = json_units(j, ['title', 'text'], ['mythology'])
    assert [x[1:3] for x in ju] == [('json:title#0', '居合'), ('json:text#0', '■一般\\n刀\\"x\\"'),
                                    ('json:title#1', 'ゼウス'), ('json:text#1', 'a\\n\\t神'), ('json:mythology#0', '日本')]
    assert ju[3][4] == 'crlf' and ju[1][4] is None and ju[4][5] and json_ok(j)
    jn = json_apply(j, ['title', 'text'], ['mythology'], {'json:text#1': ('가\\n\\t나', 'x'), 'json:title#0': ('거합', 'y'),
                                                          'json:text#0': ('일반\\n"칼"'.replace('"', '\\"'), 'z')})
    assert '"text": "가\r\n\t나"' in jn and '"title": "거합"' in jn and json_ok(jn)
    back = {x[1]: x[2] for x in json_units(jn, ['title', 'text'], (), jp_only=False)}  # Hangul reads back
    assert back['json:title#0'] == '거합' and back['json:text#1'] == '가\\n\\t나' and 'json:title#0' not in \
        {x[1] for x in json_units(jn, ['title', 'text'])}
    assert json_apply(j, ['title', 'text'], (), {x[1]: (x[2], 'i') for x in ju[:4]}) == j
    for key, val in (('json:text#1', 'a"b'), ('json:text#0', 'a"b'), ('json:text#0', 'a\\qb')):
        try:
            json_apply(j, ['title', 'text'], (), {key: (val, 'x')})
            raise AssertionError(f'accepted {val!r}')
        except SystemExit:
            pass
    # per-language arrays (Kenka Bancho Otome): slots [0] = Japanese element, '*' = any key, speaker from Command
    la = ('[\r\n\t{\r\n\t\t"Command": "\\n【斗々丸】",\r\n\t\t"Text": [\r\n\t\t\t"「おう」\\nいくぜ",\r\n\t\t\t"「喔」"\r\n'
          '\t\t]\r\n\t},\r\n\t{"Command": "[seladd text=\\"\\" target=*a]", "Text": ["行く", "去"]},\r\n'
          '\t{"Command": "[bg]", "Text": []}\r\n]')
    sp = {}
    lu = json_units(la, ['Text'], (), True, [0], 'Command', sp)
    assert [x[1:3] for x in lu] == [('json:Text#0', '「おう」\\nいくぜ'), ('json:Text#2', '行く')], lu
    assert sp == {'json:Text#0': '斗々丸', 'json:Text#2': ''}, sp
    assert json_apply(la, ['Text'], (), {x[1]: (x[2], 'i') for x in lu}) == la
    ln = json_apply(la, ['Text'], (), {'json:Text#0': ('「응」\\n가자', 'a'), 'json:Text#2': ('간다', 'b')})
    assert json.loads(ln)[0]['Text'] == ['「응」\n가자', '「喔」'] and json.loads(ln)[1]['Text'] == ['간다', '去'], ln
    nm = '{\r\n\t"ひなこ": [\r\n\t\t"ひなこ",\r\n\t\t"日南子"\r\n\t],\r\n\t"player": ["player", "player"]\r\n}'
    assert [x[1:3] for x in json_units(nm, ['*'], (), True, [0])] == [('json:ひなこ#0', 'ひなこ')]
    assert TOKEN.findall('肩慣らし。\\n\\rいくぜ') == ['\\r']
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / 'a').mkdir()
        for nmf in ('scenario_x_1.bundle', 'scenario_x_#2.bundle', 'other.bundle'):
            (Path(td) / 'a' / nmf).write_bytes(b'')
        ex = expand_globs([{'file': 'a/scenario_*.bundle', 'codec': 'json'}, {'file': 'a/other.bundle'}], td)
        assert [x['file'] for x in ex] == ['a/scenario_x_#2.bundle', 'a/scenario_x_1.bundle', 'a/other.bundle'], ex
    t = '//\tタイトル\tx\r\n0\t無\t0\r\n1\t序章\t9\r\n'
    tu = tsv_units(t, [1], '//')
    assert [x[1:3] for x in tu] == [('tsv:L1:C1', '無'), ('tsv:L2:C1', '序章')]
    assert tsv_apply(t, [1], '//', {'tsv:L2:C1': ('서장', 'a')}) == t.replace('序章', '서장')
    cv = 'a_01,休憩と夜,#replay_01,\r\na_02,朝,#replay_02\r\n'  # unquoted CSV (sep ',')
    cu = tsv_units(cv, [1], '', True, ',')
    assert [x[1:3] for x in cu] == [('tsv:L0:C1', '休憩と夜'), ('tsv:L1:C1', '朝')]
    assert tsv_apply(cv, [1], '', {'tsv:L1:C1': ('아침', 'a')}, ',') == cv.replace('朝', '아침')
    for bad in ('가,나', '가"나'):
        try:
            tsv_apply(cv, [1], '', {'tsv:L0:C1': (bad, 'x')}, ',')
            raise AssertionError(f'accepted {bad!r}')
        except SystemExit:
            pass
    assert TOKEN.findall('「[主人公愛称]、<b>x</b>\\t') == ['[主人公愛称]', '<b>', '</b>', '\\t']
    # bracket_tags: only the listed `[...]` names are tags; a displayed `[label]` becomes translatable text
    tk = token_re({'bracket_tags': '主人公|主人公愛称'})
    assert tk.findall('[人偶]「[主人公愛称]、<b>x</b>%name%') == ['[主人公愛称]', '<b>', '</b>', '%name%']
    assert tk.findall('[主人公][主人公X]') == ['[主人公]'] and token_re({}) is TOKEN_DEFAULT
    r = {'notes': 'msg;ta=x', 'ja': '「[主人公]。\\n　ね」'}
    p = probe(r, 3)
    assert all(line_kind(x) == 't' for x in p.split('\\n')) and '[主人公]' in p
    print('unity_textasset_adapter selftest OK')
    return 0


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['inventory', 'noop', 'mutation', 'selftest'])
    ap.add_argument('-p')
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding='utf-8')
    if a.cmd == 'selftest':
        return selftest()
    if a.cmd == 'inventory':
        return inventory(a.p)
    if a.cmd == 'noop':
        return noop(a.p)
    return mutation(a.p, a.out)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
