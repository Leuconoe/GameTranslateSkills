"""Generic bulk_tool adapter core for Otomate/Idea Factory ADV titles (STCM2L scripts + GBIN/GSTR DB + exefs literals).

A title adapter (in <P>/90_tools/scripts) only supplies configuration:

    import sys; sys.path.insert(0, r'<GameTranslateSkills>/engines/otomate/tools')
    from otomate_adapter import Otomate
    A = Otomate(scripts=['cpk/STORY/SCRIPT'], db='cpk/SYSTEM/DATABASE', kind={...}, internal={...},
                skip_db={...}, skip_db_re=r'...', exefs_debug=r'...')
    SRC_REL, TOKEN, extract, inject, read = A.SRC_REL, A.TOKEN, A.extract, A.inject, A.read

advGame titles (scr.pack bytecode, NORN9 LOFN) use `AdvGame(packs=[...], skip=..., exefs=..., exefs_debug=...)` instead.

kind/internal keys are (callee fingerprint, param count, param index). Fingerprint = first 8 opcodes of the called
routine ('C' = call) or 'op<N>' for a direct opcode. Unknown Japanese strings get kind 'other' (review them with
`survey`). Only strings containing Japanese are extracted; internal keys are never extracted.

Source tree (SRC_REL = 10_extract): <script dirs>/{init/,}*.DAT, <db>/*.gbin|*.gstr, exefs/main.
inject writes changed files only under <out>/<source_file>; exefs/main becomes an uncompressed NSO with in-place
literal replacement capped at the original UTF-8 byte length (overflow refused).

CLI (python -I -X utf8 otomate_adapter.py ...):
  survey <10_extract> <script dir rel> [...]    fingerprint table: key, count, JP count, samples (TSV on stdout)
  mutation <title adapter.py> <P> <new out dir>  every manifest row changed (scripts/db grow, exefs fills its byte
                                                 cap), inject into a NEW dir, read every row back -> mismatch 0
"""
import collections
import hashlib
import importlib.util
import os
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stcm2, sysdb  # noqa: E402

JP = re.compile(r'[぀-ヿ㐀-鿿！-｠]')
# Type[n] = text style (Sullyland), SwitchTxt[n] = option wording swap (dbSwitchTxt row n, Sullyland)
TOKEN = re.compile(r'#(?:Color|Name|Pos|Scale|Scale2|CenterXY|Size|Wait|Ruby|Font|FontPos|Speed|Type|SwitchTxt)'
                   r'\[[^\]]*\]|#n|'
                   r'%[-+ 0-9.]*[sdfx]|\\n')
BREAK = re.compile(r'\\\\n|\\n|#n')  # bulk_tool width check: #n is an in-text line break (gallery/extra text)


def _num(fn):
    m = re.match(r'(\d+)', fn)
    return (0, int(m.group(1)), fn) if m else (1, 0, fn)


def fingerprint(acts, idx, x):
    if x.call:
        i = idx[x.op]
        return ','.join('C' if acts[j].call else str(acts[j].op) for j in range(i, min(i + 8, len(acts))))
    return f'op{x.op}'


# ---------- exefs (NSO) ----------
def nso_load(b):
    fl = struct.unpack_from('<I', b, 0xC)[0]
    segs = []
    for i in range(3):
        fo, mo, sz = struct.unpack_from('<III', b, 0x10 + i * 0x10)
        csz = struct.unpack_from('<I', b, 0x60 + i * 4)[0]
        d = b[fo:fo + csz]
        if fl & (1 << i):
            import lz4.block
            d = lz4.block.decompress(d, uncompressed_size=sz)
        segs.append(bytearray(d))
    return segs


def nso_save(b, segs, compress=False):
    """NSO with segment hashes recomputed. Default: uncompressed, hash-check flags cleared. compress=True keeps the
    original flag word (LZ4 + hash-check bits, NORN9 0x3F): segments LZ4-block compressed, hashes = SHA-256 of the
    uncompressed segment (as the loader checks them); header layout/MOD0/build id untouched.
    .text/.rodata may only GROW into the zero gap before the next segment's memory offset (exefs_patch appends there:
    same mapped pages, header size updated); .data never changes size (.bss follows it)."""
    h = bytearray(b[:0x100])
    fl = struct.unpack_from('<I', b, 0xC)[0] if compress else 0
    if not compress:
        struct.pack_into('<I', h, 0xC, 0)
    off, body = 0x100, []
    for i, d in enumerate(segs):
        size = struct.unpack_from('<I', b, 0x10 + i * 0x10 + 8)[0]
        if len(d) != size:
            mo = struct.unpack_from('<I', b, 0x10 + i * 0x10 + 4)[0]
            assert i < 2 and size < len(d) <= struct.unpack_from('<I', b, 0x20 + i * 0x10 + 4)[0] - mo, \
                f'segment {i} size {size:#x} -> {len(d):#x}: only text/rodata may grow, up to the next segment'
            struct.pack_into('<I', h, 0x10 + i * 0x10 + 8, len(d))
        c = bytes(d)
        if fl & (1 << i):
            import lz4.block
            c = lz4.block.compress(c, store_size=False)
        struct.pack_into('<I', h, 0x10 + i * 0x10, off)
        struct.pack_into('<I', h, 0x60 + i * 4, len(c))
        h[0xA0 + i * 0x20:0xC0 + i * 0x20] = hashlib.sha256(d).digest()
        body.append(c)
        off += len(c)
    return bytes(h) + b''.join(body)


SEG = {'text': 0, 'ro': 1, 'data': 2}


def exefs_patch_load(path):
    """verified exefs byte patch TSV (header seg/off/old/new/note; off hex, old/new hex bytes) -> list of rows.
    Title-specific code edits (e.g. repointed string xrefs, std::string compare lengths) are generated per title and
    kept as data; this applies them fail-closed. A row with empty `old` at off == current segment length appends."""
    import csv
    with open(path, encoding='utf-8', newline='') as fh:
        rows = list(csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE))
    return [dict(seg=r['seg'], off=int(r['off'], 16), old=bytes.fromhex(r['old']), new=bytes.fromhex(r['new']),
                 note=r.get('note', '')) for r in rows]


def exefs_patch_apply(segs, patch):
    """apply exefs_patch_load rows to nso_load segments in place; returns {seg: set(changed offsets)}."""
    ch = {k: set() for k in SEG}
    for r in patch:
        s, o = segs[SEG[r['seg']]], r['off']
        if not r['old']:
            assert o == len(s) and r['seg'] != 'data', ('append must start at the segment end', r['seg'], hex(o))
            s.extend(r['new'])
        else:
            assert len(r['old']) == len(r['new']) and bytes(s[o:o + len(r['old'])]) == r['old'], \
                ('exefs patch: original bytes differ', r['seg'], hex(o), r['note'])
            s[o:o + len(r['new'])] = r['new']
        ch[r['seg']] |= set(range(o, o + len(r['new'])))
    return ch


class _ExeView:
    def __init__(self, ro):
        self.ro = ro

    def __getitem__(self, k):
        s = int(k, 16)
        return bytes(self.ro[s:self.ro.index(b'\0', s)]).decode('utf-8').replace('\n', '\\n')


class Otomate:
    SRC_REL = '10_extract'
    TOKEN = TOKEN
    BREAK = BREAK

    def __init__(self, scripts, db, kind, internal=(), skip_db=(), skip_db_re=None, exefs_debug=None, exefs=True,
                 db_skip_keys=None, internal_re=None):
        """db_skip_keys: {db file name: regex} -> matching keys (e.g. r'^r\\d+:16$' = gbin field 16, r'^id20009$')
        are flag labels / runtime-compared strings, never extracted.
        internal_re: {(fingerprint, nparam, pidx): regex} -> strings of that key matching the regex are internal
        (a generic call carrying both display text and flag names, e.g. Sullyland 810.../1/0 '１章人形')."""
        self.scripts, self.db = list(scripts), db
        self.kind, self.internal = dict(kind), set(internal)
        self.internal_re = {k: re.compile(v) for k, v in (internal_re or {}).items()}
        self.skip_db = set(skip_db)
        self.db_skip_keys = {k: re.compile(v) for k, v in (db_skip_keys or {}).items()}
        self.skip_db_re = re.compile(skip_db_re) if skip_db_re else None
        self.exefs_debug = re.compile(exefs_debug) if exefs_debug else None
        self.exefs = exefs

    # ---- scripts ----
    def dat_files(self, src):
        for rel in self.scripts:
            base = Path(src) / rel
            for sub in ('init', ''):
                d = base / sub if sub else base
                if not d.is_dir():
                    continue
                for fn in sorted((f for f in os.listdir(d) if f.upper().endswith('.DAT')), key=_num):
                    yield f'{rel}/{sub + "/" if sub else ""}{fn}'

    def script_rows(self, data):
        """[(action_addr, extra_off, text, kind, key)] in file order."""
        pf = stcm2.parse(data)
        acts = pf['acts']
        idx = {x.addr: i for i, x in enumerate(acts)}
        out = []
        for x in acts:
            fp = fingerprint(acts, idx, x)
            ss = sorted(stcm2.strings(x).items())
            if self.kind.get((fp, len(x.params), 0)) == 'speaker' and not any(JP.search(s) for _, (s, _) in ss):
                # name-window change without Japanese text ('' / name token = heroine): speaker event only
                out.append((x.addr, None, ss[0][1][0] if ss else '', 'speaker_evt', None))
            for o, (s, pi) in ss:
                k = (fp, len(x.params), pi[0])
                if k in self.internal or not JP.search(s) or (k in self.internal_re and self.internal_re[k].search(s)):
                    continue
                out.append((x.addr, o, s, self.kind.get(k, 'other'), k))
        return pf, out

    # ---- exefs ----
    def exefs_rows(self, b):
        ro = nso_load(b)[1]
        seen, out = set(), []
        for m in re.finditer(rb'[\xe3-\xe9][\x80-\xbf]{2}', bytes(ro)):
            s = ro.rfind(b'\0', 0, m.start()) + 1
            if s in seen:
                continue
            seen.add(s)
            e = ro.index(b'\0', m.start())
            try:
                t = ro[s:e].decode('utf-8')
            except UnicodeDecodeError:
                continue
            if any(ord(c) < 0x20 and c != '\n' for c in t) or (self.exefs_debug and self.exefs_debug.search(t)):
                continue
            # cap = original byte length: trailing NUL runs may hold merged empty strings, never grow into them
            out.append((s, t.replace('\n', '\\n'), e - s))
        return out

    # ---- adapter API ----
    def extract(self, src):
        src = Path(src)
        for rel in self.dat_files(src):
            _, rows = self.script_rows((src / rel).read_bytes())
            spk, inq = '', False
            for a, o, s, kind, _ in rows:
                if kind in ('speaker', 'speaker_evt'):
                    spk = s  # name window persists; narration keeps it, so attribute quoted runs only
                    if kind == 'speaker_evt':
                        continue
                r = dict(source_file=rel, source_key=f'{a:X}+{o}', ja=s, notes=kind)
                if kind in ('msg', 'msg_namevar'):
                    body = self.TOKEN.sub('', s)
                    if body[:1] in '「『（':
                        inq = True
                    if inq and spk:
                        r['speaker'] = spk
                    if body[-1:] in '」』）':
                        inq = False
                yield r
        db = src / self.db
        for fn in sorted(os.listdir(db)):
            if fn in self.skip_db or (self.skip_db_re and self.skip_db_re.match(fn)) or not fn.endswith(('.gbin', '.gstr')):
                continue
            b = (db / fn).read_bytes()
            ss = sysdb.gbin_strings(sysdb.gbin_parse(b)) if fn.endswith('.gbin') else sysdb.gstr_strings(sysdb.gstr_parse(b))
            skip = self.db_skip_keys.get(fn)
            for k, s in sorted(ss.items(), key=lambda kv: [int(x) for x in re.findall(r'\d+', kv[0])]):
                if JP.search(s) and not (skip and skip.search(k)):
                    assert '\\' not in s, f'backslash in DB text breaks the LF escape: {fn} {k}'
                    # DB text may hold real LF (VB) besides '#n' (GHP): manifest carries LF as the 2-char escape \n
                    yield dict(source_file=f'{self.db}/{fn}', source_key=k, ja=s.replace('\n', '\\n'), notes='db')
        if self.exefs:
            for o, t, cap in self.exefs_rows((src / 'exefs' / 'main').read_bytes()):
                yield dict(source_file='exefs/main', source_key=f'{o:X}', ja=t, notes=f'exefs;maxbytes={cap}')

    def _build(self, rel, data, repl):
        if rel.upper().endswith('.DAT'):
            pf = stcm2.parse(data)
            return stcm2.build(pf, {(int(k.split('+')[0], 16), int(k.split('+')[1])): v for k, v in repl.items()})
        if rel.endswith(('.gbin', '.gstr')):
            repl = {k: v.replace('\\n', '\n') for k, v in repl.items()}
            if rel.endswith('.gbin'):
                return sysdb.gbin_build(sysdb.gbin_parse(data), repl)
            return sysdb.gstr_build(sysdb.gstr_parse(data), repl)
        if rel == 'exefs/main':
            segs = nso_load(data)
            ro = segs[1]
            for k, v in repl.items():
                s = int(k, 16)
                e = ro.index(b'\0', s)
                nb = v.replace('\\n', '\n').encode('utf-8')
                assert len(nb) <= e - s, f'exefs overflow at {k}: {len(nb)} > {e - s}'
                ro[s:e] = nb + b'\0' * (e - s - len(nb))
            return nso_save(data, segs)
        raise ValueError(rel)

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

    @staticmethod
    def _strings_of(rel, data):
        if rel.endswith('.gbin'):
            return {k: v.replace('\n', '\\n') for k, v in sysdb.gbin_strings(sysdb.gbin_parse(data)).items()}
        if rel.endswith('.gstr'):
            return {k: v.replace('\n', '\\n') for k, v in sysdb.gstr_strings(sysdb.gstr_parse(data)).items()}
        return _ExeView(nso_load(data)[1])

    def read(self, roots, rows):
        cache, res = {}, []
        for r in rows:
            rel = r['source_file']
            if rel not in cache:
                data = next((Path(root) / rel).read_bytes() for root in roots if (Path(root) / rel).exists())
                if rel.upper().endswith('.DAT'):
                    # keys are original action addresses; map by action order through the original file
                    cache[rel] = _dat_map((Path(roots[-1]) / rel).read_bytes(), data)
                else:
                    cache[rel] = self._strings_of(rel, data)
            res.append(cache[rel][r['source_key']])
        return res


class AdvGame(Otomate):
    """advGame engine (scr.pack bytecode, see advscr.py) + optional exefs literals.

    packs: romfs-relative pack paths under SRC_REL (e.g. 'romfs_original/scr.pack'); rows keyed
    '<entry 3 digits>:<addr hex>+<k>' (original offsets). skip: {pack rel: regex on '<entry>:<kind>'} for
    debug-only strings (e.g. r'^000:choice$' = NORN9 debug menu). Speaker = last `name` string, attached to quoted
    msg runs as in Otomate."""
    TOKEN = re.compile(r'%(?:N|h|S[0-9A-Fa-f]{4}|[CE][0-9A-Fa-f]{6}|Def\[\d+\])')
    BREAK = re.compile(r'%N')

    def __init__(self, packs, skip=None, exefs=True, exefs_debug=None):
        self.packs = list(packs)
        self.skip = {k: re.compile(v) for k, v in (skip or {}).items()}
        self.exefs, self.exefs_debug = exefs, re.compile(exefs_debug) if exefs_debug else None

    def extract(self, src):
        import advscr
        src = Path(src)
        for rel in self.packs:
            _, ents = advscr.pack_parse((src / rel).read_bytes())
            sk, d = self.skip.get(rel), advscr.dialect(rel)
            for i, e in enumerate(ents):
                sc = advscr.parse(e, d)
                spk, inq = '', False
                for x in sc['ins']:
                    for k, b in enumerate(x.strings()):
                        s, kind = b.decode('utf-8'), advscr.DIALECTS[d][1].get(x.op, f'op{x.op:02x}')
                        if kind == 'name':
                            spk = s
                        if not JP.search(s) or (sk and sk.search(f'{i:03d}:{kind}')):
                            continue
                        r = dict(source_file=rel, source_key=f'{i:03d}:{x.addr:X}+{k}', ja=s, notes=kind)
                        if kind == 'msg':
                            body = self.TOKEN.sub('', s)
                            if body[:1] in '「『（':
                                inq = True
                            if inq and spk:
                                r['speaker'] = spk
                            if body[-1:] in '」』）':
                                inq = False
                        yield r
        if self.exefs:
            for o, t, cap in self.exefs_rows((src / 'exefs' / 'main').read_bytes()):
                yield dict(source_file='exefs/main', source_key=f'{o:X}', ja=t, notes=f'exefs;maxbytes={cap}')

    def _build(self, rel, data, repl):
        if rel in self.packs:
            import advscr
            al, ents = advscr.pack_parse(data)
            by = {}
            for k, v in repl.items():
                i, kk = k.split(':', 1)
                by.setdefault(int(i), {})[kk] = v
            for i, r in by.items():
                ents[i] = advscr.build(advscr.parse(ents[i], advscr.dialect(rel)), r)
            return advscr.pack_build(al, ents)
        return super()._build(rel, data, repl)

    def read(self, roots, rows):
        import advscr
        cache, res = {}, []
        for r in rows:
            rel = r['source_file']
            if rel not in cache:
                data = next((Path(root) / rel).read_bytes() for root in roots if (Path(root) / rel).exists())
                if rel in self.packs:
                    _, orig = advscr.pack_parse((Path(roots[-1]) / rel).read_bytes())
                    _, new = advscr.pack_parse(data)
                    m, d = {}, advscr.dialect(rel)
                    for i, (a, b) in enumerate(zip(orig, new)):
                        if a == b:
                            m.update({f'{i:03d}:{k}': t for k, (t, _) in advscr.strings(advscr.parse(a, d)).items()})
                        else:
                            m.update({f'{i:03d}:{k}': t for k, t in advscr.read_map(a, b, d).items()})
                    cache[rel] = m
                else:
                    cache[rel] = self._strings_of(rel, data)
            res.append(cache[rel][r['source_key']])
        return res


def _dat_map(orig, new):
    """original key -> string in new file (actions matched by index, string records by order)."""
    a, b = stcm2.parse(orig), stcm2.parse(new)
    assert len(a['acts']) == len(b['acts'])
    m = {}
    for x, y in zip(a['acts'], b['acts']):
        sx, sy = sorted(stcm2.strings(x).items()), sorted(stcm2.strings(y).items())
        assert len(sx) == len(sy)
        for (o, _), (_, (t, _)) in zip(sx, sy):
            m[f'{x.addr:X}+{o}'] = t
    return m


# ---------- CLI ----------
def survey(src, rels):
    agg = collections.OrderedDict()
    for rel in rels:
        for p in sorted(Path(src, rel).rglob('*.DAT'), key=lambda q: _num(q.name)):
            pf = stcm2.parse(p.read_bytes())
            acts = pf['acts']
            idx = {x.addr: i for i, x in enumerate(acts)}
            for x in acts:
                fp = fingerprint(acts, idx, x)
                for o, (s, pi) in sorted(stcm2.strings(x).items()):
                    k = (fp, len(x.params), pi[0])
                    a = agg.setdefault(k, [0, 0, []])
                    a[0] += 1
                    if JP.search(s):
                        a[1] += 1
                    if len(a[2]) < 3 and (JP.search(s) or not a[1]):
                        a[2].append(s[:40].replace('\t', ' '))
    print('fingerprint\tnparam\tpidx\tcount\tjp\tsamples')
    for (fp, n, i), (c, j, ss) in sorted(agg.items(), key=lambda kv: -kv[1][1]):
        print(f'{fp}\t{n}\t{i}\t{c}\t{j}\t' + ' | '.join(ss))


def mutation(adapter_path, P, out):
    import csv
    P, out = Path(P), Path(out)
    assert not out.exists(), f'refuse: {out} exists'
    spec = importlib.util.spec_from_file_location(Path(adapter_path).stem, adapter_path)
    A = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(A)
    rows = list(csv.DictReader(open(P / '30_translation/text/translation_manifest.tsv', encoding='utf-8-sig'),
                               delimiter='\t'))
    for r in rows:
        if r['source_file'] == 'exefs/main':
            n = len(r['ja'].replace('\\n', '\n').encode()) // 3
            r['value'] = '가' * n if n else r['ja']
        else:
            r['value'] = '한국어 ' + r['ja'] + ' 끝'
    src = P / A.SRC_REL
    files = A.inject(rows, src, out)
    got = A.read([out, src], rows)
    bad = [(r['id'], r['value'], g) for r, g in zip(rows, got) if g != r['value']]
    print(f'mutation files={len(files)} rows={len(rows)} mismatch={len(bad)}', bad[:3])
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    a = sys.argv[1:]
    if a[0] == 'survey':
        survey(a[1], a[2:])
    elif a[0] == 'mutation':
        mutation(a[1], a[2], a[3])
    else:
        sys.exit(__doc__)
