#!/usr/bin/env python3
"""nep_adapter.py - generic bulk_tool adapter core for Compile Heart Neptunia titles (DW_PACK .pac -> CL3L ->
STCM2L scripts with an embedded GBNL dialogue table; GBNL .gbin / GSTL .gstr databases; cp932 text).

A title adapter (<P>/90_tools/scripts/<title>_adapter.py) only supplies configuration:

    import sys; sys.path.insert(0, r'<GameTranslateSkills>/engines/compileheart/tools')
    from nep_adapter import Neptunia
    A = Neptunia(pacs=['romfs_original/data/GAME00000.pac', 'romfs_original/data/SYSTEM00000.pac', ...])
    SRC_REL, TOKEN, extract, inject, read = A.SRC_REL, A.TOKEN, A.extract, A.inject, A.read

Source tree (SRC_REL = 10_extract): `unpack` decodes the text-bearing entries of every configured pac into
10_extract/pac/<pac stem>/<entry path> (cl3 / gbin / gstr). Rows:
  script dialogue  source_file pac/<stem>/<...>/main.cl3, key '<inner file>#r<row>:<field>', notes 'msg'
  script literals  key '<inner file>@<action addr hex>+<extra off>' (STCM string records with Japanese), 'stcm'
  database         source_file pac/<stem>/database/<name>.gbin|gstr, key 'r<row>:<field>', notes 'db'
Real line feeds become the 2-char escape \\n in the manifest. Only strings with Japanese are extracted.
inject writes rebuilt files under <out>/pac/<stem>/...; `build` re-packs them into <out>/romfs/data/... pacs
(dwpack.repack: replaced entries appended, everything else byte-identical) and verifies every replaced entry.

CLI (python -I -X utf8 nep_adapter.py ...):
  unpack <title adapter.py> <P>                     decode text entries of the configured pacs into 10_extract/pac
  build <title adapter.py> <P> <overlay dir>        overlay/pac/<stem> -> overlay/romfs/<pac rel> (+ verify)
  mutation <title adapter.py> <P> <new out dir>     every row changed (grow), inject, read back, pac repack + verify
  corpus <title adapter.py> <P> <out.txt>           all original strings (one per line) for sjis_remap --corpus
"""
import importlib.util
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'otomate' / 'tools'))
import cl3  # noqa: E402
import dwpack  # noqa: E402
import gbnl  # noqa: E402
import nep_stcm  # noqa: E402
import stcm2  # noqa: E402

JP = re.compile(r'[぀-ヿ㐀-鿿！-｠]')
# DB/UI inline tags (Re;Birth1-3): #n (line break), #FontColor[%u]..#FontColorB / #FontColorD, #FontPos[..],
# #FontScale[..], #FontFade[..], #Icon[%u]; printf args %s %d %u %02d %f; script dialogue uses real LF (manifest \n)
TOKEN = re.compile(r'\\n|#n|#(?:FontColor[A-Z]?|FontPos|FontScale|FontFade|Icon)(?:\[[^\]]*\])?|'
                   r'%[-+ 0-9.]*[sdfux]|<[^<>]*>')
BREAK = re.compile(r'\\\\n|\\n|#n')  # bulk_tool width check: #n is an in-text line break in DB/UI text
TEXT_RE = r'\.(cl3|gbin|gstr)$'


def _junk(s):
    """STCM string records are found by shape only; short binary words can decode as cp932 (RB2/RB3: '鎗!',
    '杦<', '\\x80迄', PUA). Such literals are kept out of injection (extract_only) until reviewed."""
    if any('\x80' <= c <= '\x9f' or '' <= c <= '' for c in s):
        return True
    if len(s) == 2 and s[1] in '!"#$%&\'()*+,-./:;<=>?@[]^_`{|}~':
        return True
    return len(s) == 1 and '一' <= s <= '鿿'


class Neptunia:
    SRC_REL = '10_extract'
    TOKEN = TOKEN
    BREAK = BREAK

    def __init__(self, pacs, enc='cp932', script_re=r'(^|/)event/', db_re=r'(^|/)database/',
                 skip_keys=None, remap=None, inline=None):
        """pacs: pac paths relative to 10_extract. script_re / db_re select cl3 / table entries (entry path).
        skip_keys: {file name regex: key regex} rows never extracted (flags, runtime-compared strings).
        inline: {file name regex: (row offset, width)} NUL-terminated char[width] text stored inside the GBNL rows
        (declared as one i8 field; e.g. Re;Birth1-3 stcharamonster*.gbin monster names (8, 32)). Same key
        'r<row>:<offset>'; written in place (zero-filled), so a value must stay below width bytes.
        remap: sjis_remap map TSV -> text codec 'sjisremap' (cp932 + Hangul on spare kanji codes): the manifest
        stays Unicode Korean, inject encodes through the map, read decodes it back (original text is unchanged
        because slots never occur in the original corpus)."""
        if remap:
            import sjis_remap
            self.remap = sjis_remap.register('sjisremap', remap)
            enc = 'sjisremap'
        self.pacs = list(pacs)
        self.enc = enc
        self.script_re, self.db_re = re.compile(script_re), re.compile(db_re)
        self.skip = [(re.compile(f), re.compile(k)) for f, k in (skip_keys or {}).items()]
        self.inline = [(re.compile(f), o, w) for f, (o, w) in (inline or {}).items()]
        gbnl.ENC = stcm2.ENC = enc

    @staticmethod
    def stem(pac):
        return Path(pac).stem

    # ---- unpack ----
    def unpack(self, src):
        src = Path(src)
        n = 0
        for pac in self.pacs:
            p = src / pac
            P = dwpack.parse(str(p))
            for e in P['ents']:
                if not re.search(TEXT_RE, e['name'], re.I):
                    continue
                o = src / 'pac' / self.stem(pac) / dwpack.rel(e['name'])
                o.parent.mkdir(parents=True, exist_ok=True)
                o.write_bytes(dwpack.read_entry(str(p), P, e))
                n += 1
        return n

    def files(self, src):
        src = Path(src)
        for pac in self.pacs:
            base = src / 'pac' / self.stem(pac)
            for dp, _, fn in os.walk(base):
                for f in sorted(fn):
                    rel = (Path(dp) / f).relative_to(src).as_posix()
                    inner = rel.split('/', 2)[2]
                    if f.endswith('.cl3') and self.script_re.search(inner):
                        yield rel, 'cl3'
                    elif f.endswith(('.gbin', '.gstr')) and self.db_re.search(inner):
                        yield rel, 'db'

    # ---- text views ----
    def _skipped(self, rel, k):
        return any(f.search(rel) and kr.search(k) for f, kr in self.skip)

    def _cl3_strings(self, data):
        """{key: text} of every STCM inside a CL3L file."""
        out = {}
        if data[:4] != b'CL3L':
            return out
        for f in cl3.parse(data)['files']:
            d = f['data']
            if d[:6] != b'STCM2L':
                continue
            try:
                pf = stcm2.parse(d)
            except AssertionError:
                continue  # battle/UI parts with exports outside the code: no dialogue table (checked by survey)
            for k, v in nep_stcm.messages(d).items():
                out[f"{f['name']}#{k}"] = v.replace('\n', '\\n')
            for x in pf['acts']:
                for o, (s, _) in sorted(stcm2.strings(x).items()):
                    out[f"{f['name']}@{x.addr:X}+{o}"] = s
        return out

    def _inline_fields(self, rel):
        return [(o, w) for f, o, w in self.inline if f.search(rel)]

    def _strings_of(self, rel, data):
        if rel.endswith('.cl3'):
            return self._cl3_strings(data)
        g = gbnl.parse(data)
        out = {k: v.replace('\n', '\\n') for k, v in gbnl.strings(g).items()}
        for o, w in self._inline_fields(rel):
            for r in range(g['cnt']):
                p = g['do'] + r * g['ms'] + o
                k = f'r{r}:{o}'
                assert k not in out, (rel, k)
                out[k] = data[p:p + w].split(b'\0')[0].decode(self.enc)
        return out

    def corpus(self, src):
        """every decoded string of every unpacked cl3/gbin/gstr (no Japanese filter, any directory): the original
        text corpus that sjis_remap keeps its slots out of. Unparsable entries fall back to a raw cp932 scan."""
        src = Path(src)
        for pac in self.pacs:
            for p in sorted((src / 'pac' / self.stem(pac)).rglob('*')):
                if not re.search(TEXT_RE, p.name, re.I):
                    continue
                data = p.read_bytes()
                try:
                    yield from self._strings_of(p.relative_to(src).as_posix(), data).values()
                except Exception:  # noqa: BLE001 - corpus only: be conservative, never fail
                    yield from (m.decode('cp932', 'ignore') for m in re.findall(
                        rb'(?:[\x81-\x9f\xe0-\xfc][\x40-\x7e\x80-\xfc])+', data))

    # ---- adapter API ----
    def extract(self, src):
        src = Path(src)
        for rel, kind in self.files(src):
            ss = self._strings_of(rel, (src / rel).read_bytes())
            for k, s in ss.items():
                if not JP.search(s) or self._skipped(rel, k):
                    continue
                assert '\\' not in s.replace('\\n', ''), f'backslash in text breaks the LF escape: {rel} {k}'
                note = 'db' if kind == 'db' else ('msg' if '#' in k else 'stcm')
                if note == 'stcm' and _junk(s):
                    note = 'stcm;extract_only;suspect'  # binary data that happens to decode; unflag after review
                yield dict(source_file=rel, source_key=k, ja=s, notes=note)

    def _build(self, rel, data, repl):
        repl = {k: v.replace('\\n', '\n') for k, v in repl.items()}
        if not rel.endswith('.cl3'):
            g = gbnl.parse(data)
            fields = self._inline_fields(rel)
            inl = {k: v for k, v in repl.items() if int(k.split(':')[1]) in {o for o, _ in fields}}
            out = bytearray(gbnl.build(g, {k: v for k, v in repl.items() if k not in inl}))
            for k, v in inl.items():
                r, o = int(k.split(':')[0][1:]), int(k.split(':')[1])
                w = dict(fields)[o]
                raw = v.encode(self.enc)
                assert b'\0' not in raw and len(raw) < w, f'{rel} {k}: {len(raw)} bytes, inline field holds {w - 1}'
                p = g['do'] + r * g['ms'] + o
                out[p:p + w] = raw.ljust(w, b'\0')
            return bytes(out)
        c = cl3.parse(data)
        new = {}
        for f in c['files']:
            mine = {k.split(f['name'], 1)[1]: v for k, v in repl.items() if k.startswith(f['name'] + '#') or k.startswith(f['name'] + '@')}
            if not mine:
                continue
            d = f['data']
            lit = {(int(k[1:].split('+')[0], 16), int(k.split('+')[1])): v for k, v in mine.items() if k[0] == '@'}
            if lit:
                d = stcm2.build(stcm2.parse(d), lit)
            msg = {k[1:]: v for k, v in mine.items() if k[0] == '#'}
            if msg:
                d = nep_stcm.rebuild(d, msg)
            assert nep_stcm.col_names(d) == nep_stcm.col_names(f['data']), f'{rel}: COLLECTION_LINK names moved'
            new[f['name']] = d
        return cl3.build(c, new)

    def inject(self, rows, src, out):
        src, out = Path(src), Path(out)
        by = {}
        for r in rows:
            if r['value'] != r['ja']:
                by.setdefault(r['source_file'], {})[r['source_key']] = r['value']
        files = []
        for rel, repl in sorted(by.items()):
            nd = self._build(rel, (src / rel).read_bytes(), repl)
            p = out / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(nd)
            files.append(rel)
        return files

    def read(self, roots, rows):
        cache, res = {}, []
        orig = Path(roots[-1])
        for r in rows:
            rel = r['source_file']
            if rel not in cache:
                data = next((Path(root) / rel).read_bytes() for root in roots if (Path(root) / rel).exists())
                cache[rel] = self._remap(rel, (orig / rel).read_bytes(), data)
            res.append(cache[rel][r['source_key']])
        return res

    def _remap(self, rel, odata, ndata):
        """original key -> text in the new file (STCM literal keys carry action addresses: map by order)."""
        new = self._strings_of(rel, ndata)
        if not rel.endswith('.cl3') or odata == ndata:
            return new
        old = self._strings_of(rel, odata)
        lit_o = [k for k in old if '@' in k]
        lit_n = [k for k in new if '@' in k]
        assert len(lit_o) == len(lit_n), rel
        m = {k: v for k, v in new.items() if '#' in k}
        m.update({ko: new[kn] for ko, kn in zip(lit_o, lit_n)})
        return m

    # ---- pac build ----
    def build(self, src, overlay):
        src, overlay = Path(src), Path(overlay)
        done = []
        for pac in self.pacs:
            root = overlay / 'pac' / self.stem(pac)
            if not root.is_dir():
                continue
            dst = overlay / 'romfs' / Path(pac).relative_to('romfs_original')
            dst.parent.mkdir(parents=True, exist_ok=True)
            names = dwpack.repack(str(src / pac), str(root), str(dst))
            assert dwpack.verify(str(dst), str(root), str(src / pac)) == 0, dst
            done.append((str(dst), len(names)))
        return done


def _load(adapter_path):
    spec = importlib.util.spec_from_file_location(Path(adapter_path).stem, adapter_path)
    A = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(A)
    return A


def mutation(adapter_path, P, out):
    import csv
    P, out = Path(P), Path(out)
    assert not out.exists(), f'refuse: {out} exists'
    A = _load(adapter_path)
    rows = list(csv.DictReader(open(P / '30_translation/text/translation_manifest.tsv', encoding='utf-8-sig'),
                               delimiter='\t'))
    for i, r in enumerate(rows):  # grow every row; every 3rd row also shrinks to one char (length both ways)
        r['value'] = r['ja'][:1] if i % 3 == 2 else 'テスト' + r['ja'] + 'おわり'
    src = P / A.SRC_REL
    files = A.inject(rows, src, out)
    got = A.read([out, src], rows)
    bad = [(r['id'], r['value'], g) for r, g in zip(rows, got) if g != r['value']]
    built = A.A.build(src, out) if hasattr(A, 'A') else []
    print(f'mutation files={len(files)} rows={len(rows)} mismatch={len(bad)} pacs={built}', bad[:3])
    return 1 if bad else 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    a = sys.argv[1:]
    if a and a[0] == 'unpack':
        print('unpacked', _load(a[1]).A.unpack(Path(a[2]) / '10_extract'))
    elif a and a[0] == 'build':
        print(_load(a[1]).A.build(Path(a[2]) / '10_extract', a[3]))
    elif a and a[0] == 'corpus':
        lines = sorted({re.sub(r'\s', ' ', t) for t in _load(a[1]).A.corpus(Path(a[2]) / '10_extract')})
        Path(a[3]).write_text('\n'.join(lines) + '\n', encoding='utf-8')
        print('corpus', len(lines), 'unique strings,', len(set(''.join(lines))), 'chars ->', a[3])
    elif a and a[0] == 'mutation':
        sys.exit(mutation(a[1], a[2], a[3]))
    else:
        sys.exit(__doc__)
