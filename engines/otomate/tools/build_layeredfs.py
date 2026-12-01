"""Otomate integrated LayeredFS build: Hangul FFU fonts + repacked CPKs (+ exefs main) with static proofs.
Generalised from the Glass Heart Princess title-local build_integrated.py (2026-11-26, second Otomate title VB);
N fonts since 2026-11-30 (Sullyland advfont/advfont2/sysfont, Collar x Malice font_Normal/font_Mail/sysfont).

usage: python -I -X utf8 build_layeredfs.py <P> <title_adapter.py> <verify_dir> <out_name>
           --font <face>=<ttf> [--font ...] [--font-scale <face>=<x>] [--font-fit <face>=<cjk ttf>]
           [--images <image_dir>] [--manifest <rows.tsv>]
       legacy (VB/GHP): ... <verify_dir> <out_name> <advfont_ttf> <sysfont_ttf> [<image_dir>]
  <verify_dir>  bulk_tool verify output (cpk/<CPK stem>/<entry path>, optional exefs/main)
  --font        WINDOW/FONT/<face>.ffu gets KS X 1001 Hangul + every char of the manifest values from <ttf>; the
                first --font is the primary face of FONT_ATLAS_MANIFEST.tsv
  --font-scale  Hangul ink box multiplier (ffu.add scale; 1.0 = fitted on the original 国口漢一)
  --font-fit    CJK font that carries the fit refs for a Hangul-only face (ffu.add fit_ttf); it also renders the
                used chars the face lacks (symbols)
  --images      textures: <CPK stem>/<entry path>, romfs/<loose romfs path>
  --manifest    rows to build instead of 30_translation/text/translation_manifest(_merged).tsv (dry builds of a
                partial translation); FONT_COVERAGE/FONT_ATLAS_MANIFEST then go to <out_name>_build, not 30_translation
 -> <P>/40_build/<out_name>/{romfs/<same path as the original .cpk>, exefs/main if changed}   (LayeredFS contents only)
    <P>/40_build/<out_name>_build/{repl, readback, FILES_SHA256.tsv, BUILD_REPORT.json}
    <P>/30_translation/text/FONT_COVERAGE.tsv, FONT_ATLAS_MANIFEST.tsv; <P>/50_test/font_probe/<out_name>_<face>.png
Original romfs = <P>/10_extract/romfs_original (base+update merged view, so update-provided CPKs are the patch base);
extracted CPK trees = <P>/10_extract/cpk/<CPK stem>. Fonts: WINDOW/FONT/<face>.ffu in whichever CPK has them.
Fails (assert) on: CPK re-extract mismatch (replaced entries; the rest must be raw byte-identical to the source CPK),
untouched-entry raw byte change, original glyph change, used char missing from a font, readback mismatch,
exefs .text/.data change.
  python -I -X utf8 build_layeredfs.py selftest     argument parsing (legacy + N-font forms)
"""
import argparse, collections, csv, hashlib, importlib.util, json, re, shutil, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def parse(argv):
    """-> namespace(P, adapter, verify, name, fonts {face: ttf} (ordered), scale, fit, images, manifest)"""
    ap = argparse.ArgumentParser(add_help=False)
    for k in ('P', 'adapter', 'verify', 'name'):
        ap.add_argument(k)
    ap.add_argument('legacy', nargs='*')
    ap.add_argument('--font', action='append', default=[])
    ap.add_argument('--font-scale', action='append', default=[])
    ap.add_argument('--font-fit', action='append', default=[])
    ap.add_argument('--images')
    ap.add_argument('--manifest')
    a = ap.parse_args(argv)
    kv = lambda xs: dict(x.split('=', 1) for x in xs)
    if a.legacy:  # <advfont_ttf> <sysfont_ttf> [<image_dir>]
        assert not a.font and len(a.legacy) in (2, 3), 'legacy form: <advfont_ttf> <sysfont_ttf> [<image_dir>]'
        a.font = [f'advfont={a.legacy[0]}', f'sysfont={a.legacy[1]}']
        a.images = a.legacy[2] if len(a.legacy) == 3 else a.images
    a.fonts, a.scale, a.fit = kv(a.font), {k: float(v) for k, v in kv(a.font_scale).items()}, kv(a.font_fit)
    assert a.fonts and set(a.scale) <= set(a.fonts) and set(a.fit) <= set(a.fonts), 'font options name unknown faces'
    return a


def selftest():
    a = parse(['p', 'ad.py', 'v', 'r1', 'A.ttf', 'S.ttf'])
    assert list(a.fonts.items()) == [('advfont', 'A.ttf'), ('sysfont', 'S.ttf')] and a.images is None
    assert parse(['p', 'ad.py', 'v', 'r1', 'A.ttf', 'S.ttf', 'img']).images == 'img'
    a = parse(['p', 'ad.py', 'v', 'r1', '--font', 'advfont=E:/f/a.ttf', '--font', 'advfont2=E:/f/n.ttf',
               '--font', 'sysfont=s.ttf', '--font-scale', 'advfont=1.06', '--font-fit', 'advfont2=E:/f/k.ttf',
               '--images', 'img', '--manifest', 'm.tsv'])
    assert list(a.fonts) == ['advfont', 'advfont2', 'sysfont'] and a.fonts['advfont'] == 'E:/f/a.ttf'
    assert a.scale == {'advfont': 1.06} and a.fit == {'advfont2': 'E:/f/k.ttf'} and a.manifest == 'm.tsv'
    for bad in (['p', 'a', 'v', 'r', 'x.ttf'], ['p', 'a', 'v', 'r', '--font', 'advfont=a', '--font-scale', 'zz=1']):
        try:
            parse(bad)
        except AssertionError:
            continue
        raise AssertionError(f'accepted {bad}')
    print('build_layeredfs selftest ok: legacy 2-font + N-font argument forms')


if __name__ == '__main__' and sys.argv[1:] == ['selftest']:
    sys.exit(selftest())

import cpk, ffu  # noqa: E402
from otomate_adapter import nso_load  # noqa: E402

A = parse(sys.argv[1:])
P, ADP, VER, NAME = Path(A.P), Path(A.adapter), Path(A.verify), A.name
TTF, IMG = A.fonts, Path(A.images) if A.images else None
FACES = list(TTF)
spec = importlib.util.spec_from_file_location(ADP.stem, ADP)
AD = importlib.util.module_from_spec(spec)
spec.loader.exec_module(AD)

OUT, WRK = P / '40_build' / NAME, P / '40_build' / f'{NAME}_build'
assert not OUT.exists() and not WRK.exists(), f'refuse: {OUT} exists (new name per build)'
EXT, ORIG = P / '10_extract', P / '10_extract' / 'romfs_original'
TXT, PROBE = P / '30_translation' / 'text', P / '50_test' / 'font_probe'
STRIP = re.compile(r'#[A-Za-z]+\d*\[[^\]]*\]|#n|%s|\\n')
sha = lambda b: hashlib.sha256(b).hexdigest()
rep = {'name': NAME, 'adapter': str(ADP), 'verify_dir': str(VER),
       'ttf': {k: [v, sha(Path(v).read_bytes())] for k, v in TTF.items()},
       'font_scale': A.scale, 'font_fit': {k: [v, sha(Path(v).read_bytes())] for k, v in A.fit.items()}}


def orig_cpk(stem):
    hits = [p for p in ORIG.rglob('*') if p.is_file() and p.suffix.lower() == '.cpk' and p.stem.upper() == stem.upper()]
    assert len(hits) == 1, (stem, hits)
    return hits[0]


# ---- manifest -> expected values (bulk_tool verify rule) and used chars
if A.manifest:
    man = Path(A.manifest)
    COV = WRK  # a dry build must not overwrite the canonical coverage reports
else:
    man = TXT / 'translation_manifest.tsv'
    if (TXT / 'translation_manifest_merged.tsv').exists():  # canonical + supplement (bulk_tool supp-merge)
        man = TXT / 'translation_manifest_merged.tsv'
    COV = TXT
rep['manifest'], rep['manifest_sha256'] = str(man) if A.manifest else man.name, sha(man.read_bytes())
with open(man, encoding='utf-8', newline='') as fh:
    rows = list(csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE))
for r in rows:
    r['value'] = r['ja'] if 'extract_only' in r['notes'].split(';') else (r['target_ko'] or r['ja'])
used = collections.Counter(ch for r in rows for ch in STRIP.sub('', r['value']))
rep['rows'], rep['used_chars'] = len(rows), len(used)
rep['rows_korean'] = sum(1 for r in rows if r['target_ko'])

# ---- fonts
fcpk = {p.parts[-4] for p in (EXT / 'cpk').glob('*/WINDOW/FONT/*.ffu') if p.stem in TTF}
assert len(fcpk) == 1, fcpk
FCPK = fcpk.pop()
fontdir = WRK / 'repl' / FCPK / 'WINDOW' / 'FONT'
fontdir.mkdir(parents=True)
fonts, rep['fonts'] = {}, {}
charset = list(dict.fromkeys(ffu.charset_default() + sorted(used)))
for face, ttf in TTF.items():
    src = (EXT / 'cpk' / FCPK / 'WINDOW' / 'FONT' / f'{face}.ffu').read_bytes()
    o, f = ffu.load(src), ffu.load(src)
    added, prm = ffu.add(f, ttf, charset, fit_ttf=A.fit.get(face), scale=A.scale.get(face, 1.0))
    if face in A.fit:  # chars the Hangul-only face lacks (symbols) come from the CJK fit font at its own fit
        more, prm['fallback'] = ffu.add(f, A.fit[face], charset)
        added += more
        prm['fallback_chars'] = ''.join(more)
    nb = ffu.save(f)
    g = ffu.load(nb)
    assert ffu.save(g) == nb, 're-parse mismatch'
    assert all(g['glyphs'][c] == v for c, v in o['glyphs'].items()), 'original glyph changed'
    assert g['tail'] == o['tail'] and g['head'][0x28:] == o['head'][0x28:] and g['head'][8:0x10] == o['head'][8:0x10]
    missing = [ch for ch in used if ffu.code(ch) not in g['glyphs']]
    blank = [ch for ch in added if not ch.isspace() and not any(ffu.decode(*g['glyphs'][ffu.code(ch)]).ravel())]
    ks_missing = [ch for ch in ffu.charset_default() if 0xAC00 <= ord(ch) <= 0xD7A3 and ffu.code(ch) not in g['glyphs']]
    assert not missing and not blank and not ks_missing, (face, missing[:20], blank[:20], ks_missing[:20])
    (fontdir / f'{face}.ffu').write_bytes(nb)
    fonts[face] = (o, g)
    rep['fonts'][face] = dict(params=prm, glyphs=[len(o['glyphs']), len(g['glyphs'])], added=len(added),
                              added_non_hangul=''.join(c for c in added if not 0xAC00 <= ord(c) <= 0xD7A3),
                              size=[len(src), len(nb)], sha256=sha(nb), missing_used=0, missing_ksx1001_hangul=0)

# ---- CPK repack + proofs
rep['cpk'] = {}
srcfiles = {r['source_file'] for r in rows}
names = {FCPK} | {d.name for d in (VER / 'cpk').iterdir() if d.is_dir()} if (VER / 'cpk').exists() else {FCPK}
if IMG:
    # tid_finalize writes loose romfs PNGs under final/ROMFS/ (case-insensitive on Windows): not a CPK stem
    names |= {d.name for d in IMG.iterdir() if d.is_dir() and d.name.lower() != 'romfs'}
for name in sorted(names):
    if IMG and (IMG / name).exists():  # translated textures go through the same repl tree (and its proofs)
        for p in (IMG / name).rglob('*'):
            if p.is_file():
                q = WRK / 'repl' / name / p.relative_to(IMG / name)
                q.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, q)
    roots = [WRK / 'repl' / name, VER / 'cpk' / name, EXT / 'cpk' / name]
    repl = {}
    for p in sorted((VER / 'cpk' / name).rglob('*')) if (VER / 'cpk' / name).exists() else []:
        rel = p.relative_to(VER / 'cpk' / name).as_posix()
        if p.is_file() and p.read_bytes() != (EXT / 'cpk' / name / rel).read_bytes():
            repl[rel] = p.read_bytes()
    if roots[0].exists():
        repl.update({p.relative_to(roots[0]).as_posix(): p.read_bytes() for p in roots[0].rglob('*') if p.is_file()})
    if not repl:
        continue
    src = orig_cpk(name)
    dst = OUT / 'romfs' / src.relative_to(ORIG)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(cpk.repack(str(src), repl))
    # replaced entries are re-extracted and compared; every other entry is proven raw byte-identical below, so the
    # extracted tree need not hold a full (slow CRILAYLA) extract of a big art CPK
    n, bad = cpk.verify(str(dst), [str(r) for r in roots if r.exists()], only=set(repl))
    assert not bad, (name, bad[:5])
    (_, eo), (_, en) = cpk.entries(str(src)), cpk.entries(str(dst))
    assert [e['name'] for e in eo] == [e['name'] for e in en]
    ob, nbt = src.read_bytes(), dst.read_bytes()
    raw_bad = [a['name'] for a, b in zip(eo, en) if a['name'] not in repl and (
        (a['offset'], a['size']) != (b['offset'], b['size']) or
        ob[a['offset']:a['offset'] + a['size']] != nbt[b['offset']:b['offset'] + b['size']])]
    assert not raw_bad, (name, raw_bad[:5])
    for e in en:  # readback tree: re-extract every manifest source file from the repacked CPK
        rel = f'cpk/{name}/{e["name"]}'
        if rel in srcfiles:
            q = WRK / 'readback' / rel
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_bytes(cpk.read(str(dst), e))
    rep['cpk'][name] = dict(path=dst.relative_to(OUT).as_posix(), entries=n, replaced=len(repl), reextract_mismatch=0,
                            untouched_raw_identical=n - len(repl), size=[len(ob), len(nbt)], sha256=sha(nbt))
    del ob, nbt

# ---- loose romfs images (e.g. SaveUtil/*.png): copied as-is, original path must exist in the base romfs
RD = next((d for d in IMG.iterdir() if d.is_dir() and d.name.lower() == 'romfs'), None) if IMG else None
if RD:
    loose = [p for p in RD.rglob('*') if p.is_file()]
    for p in loose:
        rel = p.relative_to(RD)
        assert (ORIG / rel).exists(), rel
        q = OUT / 'romfs' / rel
        q.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, q)
        assert q.read_bytes() == p.read_bytes()
    rep['loose_romfs'] = len(loose)

# ---- exefs (only when the verify overlay changed it)
ve = VER / 'exefs' / 'main'
if ve.exists() and ve.read_bytes() != (EXT / 'exefs' / 'main').read_bytes():
    (OUT / 'exefs').mkdir()
    shutil.copyfile(ve, OUT / 'exefs' / 'main')
    (WRK / 'readback' / 'exefs').mkdir(parents=True)
    shutil.copyfile(ve, WRK / 'readback' / 'exefs' / 'main')
    s, o = nso_load((OUT / 'exefs' / 'main').read_bytes()), nso_load((EXT / 'exefs' / 'main').read_bytes())
    assert s[0] == o[0] and s[2] == o[2] and len(s[1]) == len(o[1]), 'exefs .text/.data must be unchanged'
    rep['exefs'] = dict(rodata_bytes_changed=sum(a != b for a, b in zip(s[1], o[1])),
                        sha256=sha((OUT / 'exefs' / 'main').read_bytes()))
else:
    rep['exefs'] = None

# ---- full readback from the repacked artefacts
got = AD.read([str(WRK / 'readback'), str(EXT)], rows)
bad = [r['id'] for r, v in zip(rows, got) if v != r['value']]
assert not bad, bad[:20]
rep['readback'] = dict(rows=len(rows), mismatch=0)

# ---- coverage + glyph manifest (FFU = one bitmap per glyph: each glyph is its own virtual page)
F0 = FACES[0]  # primary face
fsha = {k: sha((fontdir / f'{k}.ffu').read_bytes()) for k in fonts}
osha = {k: sha((EXT / 'cpk' / FCPK / 'WINDOW' / 'FONT' / f'{k}.ffu').read_bytes()) for k in fonts}
order = {k: {c: i for i, c in enumerate(sorted(g['glyphs']))} for k, (_, g) in fonts.items()}
with open(COV / 'FONT_COVERAGE.tsv', 'w', encoding='utf-8', newline='') as fc, \
        open(COV / 'FONT_ATLAS_MANIFEST.tsv', 'w', encoding='utf-8', newline='') as fm:
    fc.write('codepoint\tcharacter\tcount\t' + '\t'.join(FACES) + '\tstatus\n')
    fm.write('codepoint\tcharacter\tglyph_id\tatlas_page\tatlas_width\tatlas_height\tx\ty\twidth\theight\tbearing_x\t'
             'bearing_y\tadvance_x\tline_height\tpadding\tuv_origin\tsource_sha256\ttarget_sha256\troundtrip_status\t'
             'render_probe_status\tstatus\tnotes\n')
    for ch in sorted(used):
        c, cp = ffu.code(ch), f'U+{ord(ch):04X}'
        disp = repr(ch)[1:-1] if not ch.isprintable() or ch in '\t' else ch
        st = {k: ('original' if c in fonts[k][0]['glyphs'] else 'added') for k in fonts}
        fc.write(f'{cp}\t{disp}\t{used[ch]}\t' + '\t'.join(st[k] for k in FACES) + '\tcovered\n')
        w, h, _ = fonts[F0][1]['glyphs'][c]
        i = order[F0][c]
        notes = '; '.join(f'{k} {st[k]}' + ('' if k == F0 else ' gid {} {}x{}'.format(
            order[k][c], *fonts[k][1]['glyphs'][c][:2])) for k in FACES)
        fm.write(f'{cp}\t{disp}\t{i}\t{i}\t{w}\t{h}\t0\t0\t{w}\t{h}\t0\t0\t{w}\t{h}\t0\ttop-left\t{osha[F0]}\t'
                 f'{fsha[F0]}\tpass\tpass\tverified\t{notes}\n')
rep['coverage'] = [str(COV / 'FONT_COVERAGE.tsv'), str(COV / 'FONT_ATLAS_MANIFEST.tsv')]

# ---- proof sheet: real KO lines (msg/choice/db) + symbol line, original JP line on top for comparison
from PIL import Image  # noqa: E402
PROBE.mkdir(parents=True, exist_ok=True)
pick = lambda kind, k: [r for r in rows if r['notes'].split(';')[0] == kind and re.search('[가-힣]', r['value'])][:k]
samples = pick('msg', 5) + pick('choice', 2) + pick('db', 2)
sym = '「」『』【】（）…―～！？＆○×☆ ABC abc 0123 %! 가각한힝 ㄱㅎㅏㅣ'
tag = NAME.replace('/', '_').replace('\\', '_')
for face, (o, g) in fonts.items():
    ims = [ffu.render(o, STRIP.sub('', samples[0]['ja']))[0]]
    miss = ''
    for t in [STRIP.sub('', r['value']) for r in samples] + [sym]:
        im, m = ffu.render(g, t[:40])
        ims.append(im); miss += ''.join(m)
    assert not miss, (face, miss)
    sheet = Image.new('RGBA', (max(i.width for i in ims), sum(i.height for i in ims)), (40, 70, 120, 255))
    y = 0
    for im in ims:
        sheet.paste(im, (0, y)); y += im.height
    sheet.save(PROBE / f'{tag}_{face}.png')
rep['proof'] = [str(PROBE / f'{tag}_{k}.png') for k in fonts]

# ---- file list
with open(WRK / 'FILES_SHA256.tsv', 'w', encoding='utf-8', newline='') as fh:
    fh.write('path\tsize\tsha256\n')
    for p in sorted(OUT.rglob('*')):
        if p.is_file():
            fh.write(f'{p.relative_to(OUT).as_posix()}\t{p.stat().st_size}\t{sha(p.read_bytes())}\n')
(WRK / 'BUILD_REPORT.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps({k: v for k, v in rep.items() if k != 'fonts'}, ensure_ascii=False, indent=1))
print(json.dumps({k: {x: v[x] for x in ('glyphs', 'added', 'params')} for k, v in rep['fonts'].items()},
                 ensure_ascii=False))
