"""Compile Heart Neptunia integrated LayeredFS build: Hangul via sjis_remap slots (scripts, tables, FFU fonts) + repacked
DW_PACK .pac files (+ exefs UTF-8 UI strings) with static proofs. Generalised from the Re;Birth1 font PoC (2026-11-27).

usage: python -I -X utf8 build_layeredfs.py <P> <title_adapter.py> <out_name> <ttf> [--exefs <rows.tsv>] [--tid <TID>]
  <title_adapter.py>  exposes A = nep_adapter.Neptunia(..., remap=<HANGUL_SJIS_MAP.tsv>) (the map is the one in A.remap)
  --exefs             nso_strings table (addr seg enc cap refs ja ko notes) with readable Korean `ko`; written as
                      sjis_remap.to_slots(ko) UTF-8 (the engine converts UTF-8 -> SJIS for the same fonts)
 -> <P>/40_build/<out_name>/atmosphere/contents/<TID>/{romfs/<pac paths>, exefs/main}   (LayeredFS contents)
    <P>/40_build/<out_name>_build/{pac (inject overlay + fonts), readback, exefs_rows_slots.tsv, FONT_COVERAGE.tsv,
                                   FILES_SHA256.tsv, BUILD_REPORT.json};  <P>/50_test/font_probe/<out_name>_<font>.png
Fonts: every <P>/10_extract/pac/*/window/font/*.ffu; only the map's slot glyphs are replaced (one common scale per font
fitted on 口田目日, auto shear, original alpha levels), file size and every other glyph unchanged.
Fails (assert) on: a char neither cp932 nor mapped, a used char missing/blank in any font, inject read-back or built-pac
re-extract mismatch (every manifest row, decoded through the map), dwpack.verify, nso_strings.verify, exefs text/data
size change.
"""
import collections, csv, hashlib, importlib.util, json, re, shutil, sys
from pathlib import Path

T = Path(__file__).resolve().parent
sys.path[:0] = [str(T), str(T.parents[1] / 'otomate' / 'tools'), str(T.parents[2] / 'platforms' / 'nsw' / 'tools')]
import dwpack, ffu, nso_strings, sjis_remap  # noqa: E402

a = sys.argv[1:]
opt = lambda k: a[a.index(k) + 1] if k in a else None  # noqa: E731
P, ADP, NAME, TTF = Path(a[0]), Path(a[1]), a[2], a[3]
EXR = Path(opt('--exefs')) if opt('--exefs') else None
TID = opt('--tid') or P.name
assert re.fullmatch(r'[0-9A-F]{16}', TID), TID
spec = importlib.util.spec_from_file_location(ADP.stem, ADP)
AD = importlib.util.module_from_spec(spec)
spec.loader.exec_module(AD)
A = AD.A
assert getattr(A, 'remap', None), 'title adapter must set remap='
M = A.remap.m

EXT = P / '10_extract'
OUT, WRK = P / '40_build' / NAME, P / '40_build' / f'{NAME}_build'
assert not OUT.exists() and not WRK.exists(), f'refuse: {OUT} exists (new name per build)'
LFS = OUT / 'atmosphere' / 'contents' / TID
PROBE = P / '50_test' / 'font_probe'
STRIP = re.compile(r'#[A-Za-z]+\[[^\]]*\]|#[A-Za-z]+|%[-+ 0-9.]*[sdfux]|\\n|\n')
sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
co = lambda ch: M[ch] if ch in M else ffu.sjis(ch)  # noqa: E731
rep = dict(name=NAME, tid=TID, adapter=str(ADP), ttf=[TTF, sha(Path(TTF).read_bytes())], map_size=len(M))


def log(*x):
    print(*x, flush=True)


# ---- manifest values (bulk_tool rule: extract_only rows read back as source)
man = P / '30_translation' / 'text' / 'translation_manifest.tsv'
with open(man, encoding='utf-8-sig', newline='') as fh:
    rows = list(csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE))
for r in rows:
    r['value'] = r['ja'] if 'extract_only' in r['notes'].split(';') else (r['target_ko'] or r['ja'])
rep.update(manifest=str(man), manifest_sha256=sha(man.read_bytes()), rows=len(rows))
ex = []
if EXR:
    ex = nso_strings.load_tsv(EXR)
    rep.update(exefs_rows=str(EXR), exefs_rows_sha256=sha(EXR.read_bytes()), exefs_translated=sum(bool(r['ko']) for r in ex))
bad = [b for b in sjis_remap.check(M, sjis_remap.manifest_chars(man, 'target_ko')) if b[0] != 'jp']
bad += [b for b in sjis_remap.check(M, {c: r['addr'] for r in ex for c in nso_strings.unesc(r['ko'])}) if b[0] != 'jp']
assert not bad, f'unstorable/slot chars: {bad[:10]}'
# extract_only rows are written back byte-identical and are not rendered text (e.g. Re;Birth2's 93 stcm binary misreads
# such as '悊$'), so they are read back but left out of glyph coverage
used = collections.Counter(ch for r in rows if 'extract_only' not in r['notes'].split(';')
                           for ch in STRIP.sub('', r['value']))
used.update(ch for r in ex for ch in STRIP.sub('', nso_strings.unesc(r['ko'] or r['ja'])))
rep['used_chars'] = len(used)

# ---- fonts: map slots re-rendered from the OFL ttf
fonts, rep['fonts'] = {}, {}
for op in sorted(EXT.glob('pac/*/window/font/*.ffu')):
    rel = op.relative_to(EXT).as_posix()
    o, f = ffu.load(op.read_bytes()), ffu.load(op.read_bytes())
    got, prm = ffu.add(f, TTF, list(M), '口田目日', code_of=M.__getitem__, ref_code=ffu.sjis, replace=True,
                       shear='auto', levels='refs')
    assert len(got) == len(M), (rel, set(M) - set(got))
    nb = ffu.save(f)
    g = ffu.load(nb)
    assert ffu.save(g) == nb and len(nb) == op.stat().st_size, rel
    changed = sorted(c for c in g['glyphs'] if g['glyphs'][c] != o['glyphs'][c])
    assert set(changed) <= set(M.values()), (rel, 'non-slot glyph changed')
    missing = [ch for ch in used if co(ch) not in g['glyphs']]
    blank = [ch for ch in used if not ch.isspace() and co(ch) in g['glyphs']
             and not (ffu.decode(*g['glyphs'][co(ch)]) > 0).any()]
    assert not missing and not blank, (rel, missing[:20], blank[:20])
    q = WRK / rel
    q.parent.mkdir(parents=True, exist_ok=True)
    q.write_bytes(nb)
    fonts[op.stem] = (o, g, rel)
    rep['fonts'][op.stem] = dict(path=rel, params=prm, glyphs=len(g['glyphs']), slots_changed=len(changed),
                                 used_missing=0, used_blank=0, size=len(nb), sha256=sha(nb))
    log('font', rel, prm, 'changed', len(changed))
assert fonts, 'no window/font/*.ffu under 10_extract/pac'

# ---- inject + read back from the overlay
files = A.inject(rows, EXT, WRK)
got = A.read([WRK, EXT], rows)
miss = [r['id'] for r, v in zip(rows, got) if v != r['value']]
assert not miss, ('inject read-back', miss[:20])
rep['inject'] = dict(files=len(files), readback_mismatch=0)
log('inject files', len(files), 'read-back ok')

# ---- pac repack (append; dwpack.verify inside A.build) -> LayeredFS romfs
built = A.build(EXT, WRK)
LFS.mkdir(parents=True)
(WRK / 'romfs').rename(LFS / 'romfs')
rep['pacs'] = {}
srcfiles = {r['source_file'] for r in rows} | {v[2] for v in fonts.values()}
nrepl = {Path(p).relative_to(WRK / 'romfs').as_posix(): n for p, n in built}
reex = 0
for pac in A.pacs:
    rel_pac = Path(pac).relative_to('romfs_original').as_posix()
    dst = LFS / 'romfs' / rel_pac
    if not dst.exists():
        continue
    pp, stem = dwpack.parse(str(dst)), A.stem(pac)
    for e in pp['ents']:
        rel = f'pac/{stem}/{dwpack.rel(e["name"])}'
        if rel in srcfiles:
            q = WRK / 'readback' / rel
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_bytes(dwpack.read_entry(str(dst), pp, e))
            reex += 1
    rep['pacs'][rel_pac] = dict(entries=len(pp['ents']), replaced=nrepl[rel_pac], verify='PASS',
                                size=[(EXT / pac).stat().st_size, dst.stat().st_size])
got = A.read([WRK / 'readback', EXT], rows)
miss = [r['id'] for r, v in zip(rows, got) if v != r['value']]
assert not miss, ('built-pac re-extract', miss[:20])
for o, g, rel in fonts.values():
    assert (WRK / 'readback' / rel).read_bytes() == (WRK / rel).read_bytes(), rel
changed_files = sorted(set(files) | {v[2] for v in fonts.values()})
assert all((WRK / 'readback' / f).exists() for f in changed_files), 'a changed file was not re-extracted'
rep['readback'] = dict(rows=len(rows), mismatch=0, reextracted_files=reex, changed_files=len(changed_files),
                       translated_rows=sum(r['value'] != r['ja'] for r in rows))
log('built-pac re-extract', reex, 'files; rows', len(rows), 'mismatch 0')

# ---- exefs
if ex:
    slots = [dict(r, ko=A.remap.to_slots(r['ko'])) for r in ex]
    assert all(A.remap.from_slots(s['ko']) == r['ko'] for s, r in zip(slots, ex))
    nso_strings.save_tsv(WRK / 'exefs_rows_slots.tsv', slots)
    src = (EXT / 'exefs' / 'main').read_bytes()
    nso = nso_strings.Nso(src)
    inplace, moved = nso_strings.apply_rows(nso, slots)
    (LFS / 'exefs').mkdir()
    (LFS / 'exefs' / 'main').write_bytes(nso.save())
    dst = (LFS / 'exefs' / 'main').read_bytes()
    nb_changed, nranges, mv = nso_strings.verify(src, dst, slots)
    a0, b0 = nso_strings.Nso(src), nso_strings.Nso(dst)
    assert bytes(a0.segs[0]) == bytes(b0.segs[0]), 'exefs .text changed'
    rep['exefs'] = dict(translated=sum(bool(r['ko']) for r in ex), in_place=len(inplace), moved={f'{k:X}': f'{v:X}' for k, v in mv.items()},
                        bytes_changed=nb_changed, size=[len(src), len(dst)], sha256=sha(dst), verify='PASS')
    log('exefs', rep['exefs'])
else:
    rep['exefs'] = None

# ---- coverage table (every used char, every font)
with open(WRK / 'FONT_COVERAGE.tsv', 'w', encoding='utf-8', newline='') as fc:
    fc.write('codepoint\tcharacter\tcount\tsjis_code\tkind\t' + '\t'.join(fonts) + '\tstatus\n')
    for ch in sorted(used):
        disp = repr(ch)[1:-1] if not ch.isprintable() else ch
        fc.write(f'U+{ord(ch):04X}\t{disp}\t{used[ch]}\t{co(ch):04X}\t{"slot" if ch in M else "cp932"}\t'
                 + '\t'.join('slot' if ch in M else 'original' for _ in fonts) + '\tcovered\n')
rep['coverage'] = dict(used=len(used), slot=sum(ch in M for ch in used), missing=0, blank=0)

# ---- proof sheets: original JP line, then Korean lines (msg + db + exefs) per font
from PIL import Image  # noqa: E402
PROBE.mkdir(parents=True, exist_ok=True)
pick = lambda kind, k: [r for r in rows if r['notes'].split(';')[0] == kind and re.search('[가-힣]', r['value'])][:k]  # noqa: E731
lines = [STRIP.sub(' ', r['value']).strip()[:30] for r in pick('msg', 4) + pick('db', 3)]
lines += [STRIP.sub(' ', nso_strings.unesc(r['ko'])).strip()[:30] for r in ex if r['ko']][:3]
rep['proof'] = []
for k, (o, g, _) in fonts.items():
    ims = [ffu.render(o, STRIP.sub(' ', pick('msg', 1)[0]['ja']).strip()[:30], 1, ffu.sjis)[0]]
    for t in lines + ['「」『』（）…―～！？ ABC abc 0123 가각한힝 ㄱㅎㅏㅣ']:
        im, m = ffu.render(g, t, 1, co)
        assert not m, (k, m)
        ims.append(im)
    sheet = Image.new('RGBA', (max(i.width for i in ims), sum(i.height for i in ims)), (40, 70, 120, 255))
    y = 0
    for im in ims:
        sheet.paste(im, (0, y)); y += im.height
    sheet.save(PROBE / f'{NAME}_{k}.png')
    rep['proof'].append(str(PROBE / f'{NAME}_{k}.png'))

# ---- file list + report
with open(WRK / 'FILES_SHA256.tsv', 'w', encoding='utf-8', newline='') as fh:
    fh.write('path\tsize\tsha256\n')
    for p in sorted(OUT.rglob('*')):
        if p.is_file():
            fh.write(f'{p.relative_to(OUT).as_posix()}\t{p.stat().st_size}\t{sha(p.read_bytes())}\n')
(WRK / 'BUILD_REPORT.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
log(json.dumps(rep, ensure_ascii=False, indent=1))
log('BUILD PASS', OUT)
