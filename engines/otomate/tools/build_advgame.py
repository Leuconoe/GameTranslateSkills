"""Otomate advGame LayeredFS build (scr.pack family, first seen NORN9 LOFN): text packs + exefs (strings + glyph tables,
LZ4 re-compressed) + Hangul atlas cells in the font CPK, with static proofs. FFU titles use build_layeredfs.py.

usage: python -I -X utf8 build_advgame.py <P> <title_adapter.py> <out_name> [--rows <tsv>] [--map <tsv>] [--uncompressed]
                                          [--images <dir of translated texture entries for the font CPK, e.g. 00224.bin>]
  title adapter: A = otomate_adapter.AdvGame(...) and FONT = dict(cpk='romfs_original/system.cpk', tree='cpk/system',
                 faces=[(name, [page entry names], cell px, advance px), ...], ttf=<OFL ttf>, refs='国口漢一')
                 optional EXEFS_PATCH = '<P-relative TSV>' (otomate_adapter.exefs_patch_load: verified title code/data
                 edits + strings appended in the .rodata page tail, e.g. repointed speaker-name tables); applied on
                 the text overlay before the glyph tables; .text/.data may then differ from the original only there
  rows  default 30_translation/text/translation_manifest_merged.tsv (canonical + supplement) else the canonical manifest;
        a hand-made TSV with the manifest header for probes (reports then stay in the build dir)
  map   append-only Hangul slot map (sjis_remap TSV), default <P>/40_build/font/HANGUL_SLOT_MAP.tsv; created with
        KS X 1001 (2,350 syllables + 51 jamo) on first use, extended with any other char the game cannot draw.
 -> <P>/40_build/<out_name>/{romfs/<packs, font cpk>, exefs/main}   (LayeredFS contents only)
    <P>/40_build/<out_name>_build/{overlay, pages, readback, FONT_COVERAGE.tsv, FONT_ATLAS_MANIFEST.tsv,
                                    glyphs_<face>.png, mock_<n>.png, FILES_SHA256.tsv, BUILD_REPORT.json}
    full builds also copy FONT_COVERAGE.tsv / FONT_ATLAS_MANIFEST.tsv to 30_translation/text.
Fails (assert) on: readback mismatch (overlay and final artefacts), a drawable char without a glyph in every face,
blank new glyph, exefs .text/.data change or .rodata change outside text literals + mapped table entries, CPK
re-extract mismatch, untouched CPK entry raw change, any non-slot atlas cell change.
"""
import argparse
import csv
import hashlib
import importlib.util
import json
import shutil
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import advfont  # noqa: E402
import cpk  # noqa: E402
from advfont import sjis_remap  # noqa: E402
from otomate_adapter import exefs_patch_apply, exefs_patch_load, nso_load, nso_save  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('P')
ap.add_argument('adapter')
ap.add_argument('name')
ap.add_argument('--rows')
ap.add_argument('--map')
ap.add_argument('--uncompressed', action='store_true')
ap.add_argument('--images', help='dir of translated texture entries (<entry name> files) replacing font-CPK entries')
a = ap.parse_args()
P, ADP = Path(a.P), Path(a.adapter)
spec = importlib.util.spec_from_file_location(ADP.stem, ADP)
AD = importlib.util.module_from_spec(spec)
spec.loader.exec_module(AD)
A, FONT = AD.A, AD.FONT
OUT, WRK = P / '40_build' / a.name, P / '40_build' / f'{a.name}_build'
assert not OUT.exists() and not WRK.exists(), f'refuse: {OUT} exists (new name per build)'
EXT, TXT = P / '10_extract', P / '30_translation' / 'text'
MAP = Path(a.map) if a.map else P / '40_build' / 'font' / 'HANGUL_SLOT_MAP.tsv'
sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
rep = {'name': a.name, 'adapter': str(ADP), 'ttf': [FONT['ttf'], sha(Path(FONT['ttf']).read_bytes())]}

# ---- rows -> expected values
man = Path(a.rows) if a.rows else (TXT / 'translation_manifest_merged.tsv' if (TXT / 'translation_manifest_merged.tsv')
                                   .exists() else TXT / 'translation_manifest.tsv')
with open(man, encoding='utf-8-sig', newline='') as fh:
    rows = list(csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE))
for r in rows:
    r['value'] = r['ja'] if 'extract_only' in r['notes'].split(';') else (r['target_ko'] or r['ja'])
rep.update(rows_file=str(man), rows_sha256=sha(man.read_bytes()), rows=len(rows),
           translated=sum(r['value'] != r['ja'] for r in rows))

# ---- 1. text overlay + readback
OV = WRK / 'overlay'
files = A.inject(rows, EXT, OV)
got = A.read([OV, EXT], rows)
bad = [r['id'] for r, v in zip(rows, got) if v != r['value']]
assert not bad, ('overlay readback', bad[:10])
rep['overlay'] = dict(files=files, readback_mismatch=0)

# ---- 2. drawable chars of the final text, slot map (append-only)
orig_main = (EXT / 'exefs' / 'main').read_bytes()
u2s0, c2u0, _ = advfont.tables(nso_load(orig_main)[1])
corpus = set(''.join(advfont.strings([EXT], A.packs)))
junk = {ch for ch in corpus if advfont.resolve(ch, u2s0, c2u0) is None}  # undrawable already (exefs binary runs)
final = set(''.join(advfont.strings([OV, EXT], A.packs)))
need = sorted((final - junk | {ch for r in rows for ch in r['value']}) - {'\n'})
faces = [advfont.Face(n, [(EXT / FONT['tree'] / p).read_bytes() for p in pages], cs) for n, pages, cs, _ in FONT['faces']]
adv = {n: v for n, _, _, v in FONT['faces']}
pool = advfont.slot_pool(faces, c2u0, corpus)
m = sjis_remap.load(MAP) if MAP.exists() else {}
assert all(c in set(pool) for c in m.values()), 'an assigned slot left the pool (corpus or faces changed)'
added = sjis_remap.assign(m, sjis_remap.ksx1001_hangul() + [ch for ch in need if advfont.resolve(ch, u2s0, c2u0) is None],
                          pool)
if added or not MAP.exists():
    MAP.parent.mkdir(parents=True, exist_ok=True)
    sjis_remap.save(MAP, m)
rep['slot_map'] = dict(path=str(MAP), chars=len(m), added=len(added), added_non_hangul=''.join(
    c for c in added if not '가' <= c <= '힣' and not 'ㄱ' <= c <= 'ㅣ'), pool=len(pool), pool_left=len(pool) - len(m),
    sha256=sha(MAP.read_bytes()))

# ---- 3. exefs: text overlay (or original) + glyph tables, original header/flags (LZ4) kept
base = OV / 'exefs' / 'main' if (OV / 'exefs' / 'main').exists() else EXT / 'exefs' / 'main'
base_b, s_exp = base.read_bytes(), nso_load(orig_main)
xp = getattr(AD, 'EXEFS_PATCH', None)
if xp:  # verified title code/data edits + appended strings, on the text overlay and (expected) on the original
    patch = exefs_patch_load(P / xp)
    sb = nso_load(base_b)
    ch = exefs_patch_apply(sb, patch)
    exefs_patch_apply(s_exp, patch)
    base_b = nso_save(base_b, sb)
    rep['exefs_patch'] = dict(path=xp, sha256=sha((P / xp).read_bytes()), rows=len(patch),
                              bytes_changed={k: len(v) for k, v in ch.items()})
new_main = advfont.patch_exefs(base_b, m, compress=not a.uncompressed, header=orig_main)
s_new, s_base, s_orig = nso_load(new_main), nso_load(base_b), nso_load(orig_main)
assert s_new[0] == s_exp[0] and s_new[2] == s_exp[2] and len(s_new[1]) == len(s_exp[1]), '.text/.data changed'
if xp:
    for i, k in enumerate(('text', 'ro', 'data')):
        if k != 'ro':  # text/data: only the patch bytes differ from the original
            assert {j for j, (x, y) in enumerate(zip(s_new[i], s_orig[i])) if x != y} <= ch[k], (k, 'stray change')
u2s, c2u, (uo, co) = advfont.tables(s_new[1])
allowed = {uo + 2 * ord(ch) + k for ch in m for k in (0, 1)} | \
          {co + 2 * advfont.sjis_cell(c) + k for c in m.values() for k in (0, 1)}
stray = [i for i, (x, y) in enumerate(zip(s_new[1], s_base[1])) if x != y and i not in allowed]
assert not stray, ('rodata change outside the mapped table entries', stray[:5])
(OUT / 'exefs').mkdir(parents=True)
(OUT / 'exefs' / 'main').write_bytes(new_main)
rep['exefs'] = dict(flags=hex(struct.unpack_from('<I', new_main, 0xC)[0]), size=[len(orig_main), len(new_main)],
                    rodata_changed_vs_original=sum(x != y for x, y in zip(s_new[1], s_orig[1])),
                    text_literals_changed='exefs/main' in files, sha256=sha(new_main))

# ---- 4. coverage on the patched tables
miss = [ch for ch in need if (advfont.resolve(ch, u2s, c2u) or (1 << 30,))[0] >= min(f.ncell for f in faces)]
ks_miss = [ch for ch in sjis_remap.ksx1001_hangul() if advfont.resolve(ch, u2s, c2u) is None]
assert not miss and not ks_miss, ('no glyph cell', ''.join(miss[:40]), ''.join(ks_miss[:40]))

# ---- 5. atlas cells
slot_cells = {advfont.sjis_cell(c) for c in m.values()}
rep['faces'] = {}
repl = {}
(WRK / 'pages').mkdir(parents=True)
for f, (n, pages, cs, _) in zip(faces, FONT['faces']):
    orig_pages = [p.copy() for p in f.pages]
    prm = advfont.fit(f, FONT['ttf'], FONT.get('refs', '国口漢一'))
    blank = []
    for ch, code in m.items():
        g = advfont.draw(prm, ch)
        if not ch.isspace() and not g[..., 0].any():
            blank.append(ch)
        f.cell(advfont.sjis_cell(code))[:] = g
    assert not blank, (n, ''.join(blank[:20]))
    for k, (pn, o, p) in enumerate(zip(pages, orig_pages, f.pages)):
        diff = np.argwhere((o != p).any(-1))
        cells = {k * f.cpp + (y // cs) * f.cols + x // cs for y, x in diff}
        assert cells <= slot_cells, (n, pn, sorted(cells - slot_cells)[:5])
        if len(diff):
            repl[pn] = advfont.ktx_save(f.heads[k], p)
            (WRK / 'pages' / pn).write_bytes(repl[pn])
    rep['faces'][n] = dict(prm, pages_changed=[pn for pn in pages if pn in repl])
src_cpk = EXT / FONT['cpk']
if a.images:  # translated UI textures: whole-entry replacements for the font CPK (not glyph pages)
    names = {e['name'] for e in cpk.entries(str(src_cpk))[1]}
    font_pages = {p for _, pages, _, _ in FONT['faces'] for p in pages}
    imgs = sorted(p for p in Path(a.images).iterdir() if p.is_file())
    for p in imgs:
        assert p.name in names and p.name not in font_pages, ('image entry', p.name)
        repl[p.name] = p.read_bytes()
        (WRK / 'pages' / p.name).write_bytes(repl[p.name])
    rep['images'] = dict(dir=str(a.images), entries={p.name: sha(repl[p.name]) for p in imgs})
dst = OUT / 'romfs' / Path(FONT['cpk']).relative_to('romfs_original')
dst.parent.mkdir(parents=True, exist_ok=True)
dst.write_bytes(cpk.repack(str(src_cpk), repl))
nent, cbad = cpk.verify(str(dst), [str(WRK / 'pages'), str(EXT / FONT['tree'])])
assert not cbad, cbad[:5]
(_, eo), (_, en) = cpk.entries(str(src_cpk)), cpk.entries(str(dst))
ob, nb = src_cpk.read_bytes(), dst.read_bytes()
raw_bad = [x['name'] for x, y in zip(eo, en) if x['name'] not in repl and
           ob[x['offset']:x['offset'] + x['size']] != nb[y['offset']:y['offset'] + y['size']]]
assert [x['name'] for x in eo] == [y['name'] for y in en] and not raw_bad, raw_bad[:5]
rep['cpk'] = dict(path=dst.relative_to(OUT).as_posix(), entries=nent, replaced=sorted(repl), reextract_mismatch=0,
                  untouched_raw_identical=nent - len(repl), size=[len(ob), len(nb)], sha256=sha(nb))

# ---- 6. final artefacts: packs, readback from the output tree, re-extracted font check
for rel in files:
    if rel.startswith('romfs_original/'):
        shutil.copyfile(OV / rel, OUT / 'romfs' / Path(rel).relative_to('romfs_original'))
RB = WRK / 'readback'
for rel in A.packs:
    if (OUT / 'romfs' / Path(rel).relative_to('romfs_original')).exists():
        (RB / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(OUT / 'romfs' / Path(rel).relative_to('romfs_original'), RB / rel)
(RB / 'exefs').mkdir(parents=True, exist_ok=True)
shutil.copyfile(OUT / 'exefs' / 'main', RB / 'exefs' / 'main')
got = A.read([RB, EXT], rows)
bad = [r['id'] for r, v in zip(rows, got) if v != r['value']]
assert not bad, ('final readback', bad[:10])
ent = {e['name']: e for e in en}
rb_faces = [advfont.Face(n, [cpk.read(str(dst), ent[p]) for p in pages], cs) for n, pages, cs, _ in FONT['faces']]
u2r, c2r, _ = advfont.tables(nso_load((RB / 'exefs' / 'main').read_bytes())[1])
for f, rf in zip(faces, rb_faces):
    assert all((p == q).all() for p, q in zip(f.pages, rf.pages)), f.name
assert all(advfont.resolve(ch, u2r, c2r) == advfont.resolve(ch, u2s, c2u) for ch in need)
rep['readback'] = dict(rows=len(rows), mismatch=0, font_pages_reextracted='identical', drawable_chars=len(need),
                      preexisting_undrawable_ignored=len(junk))

# ---- 7. reports: coverage, atlas manifest, glyph sheets, mock text boxes
cov = {ch: 0 for ch in need}
for r in rows:
    for ch in r['value']:
        if ch in cov:
            cov[ch] += 1
psha = {n: {p: (sha((EXT / FONT['tree'] / p).read_bytes()), sha(repl.get(p) or (EXT / FONT['tree'] / p).read_bytes()))
            for p in pages} for n, pages, _, _ in FONT['faces']}
with open(WRK / 'FONT_COVERAGE.tsv', 'w', encoding='utf-8', newline='') as fc, \
        open(WRK / 'FONT_ATLAS_MANIFEST.tsv', 'w', encoding='utf-8', newline='') as fm:
    fc.write('codepoint\tcharacter\tcount_in_rows\tsjis\tcell\thalf_width\tsource\t' +
             '\t'.join(n for n, *_ in FONT['faces']) + '\tstatus\n')
    fm.write('codepoint\tcharacter\tglyph_id\tatlas_page\tatlas_width\tatlas_height\tx\ty\twidth\theight\tbearing_x\t'
             'bearing_y\tadvance_x\tline_height\tpadding\tuv_origin\tsource_sha256\ttarget_sha256\troundtrip_status\t'
             'render_probe_status\tstatus\tnotes\n')
    for ch in sorted(set(need) | set(m)):
        c, half = advfont.resolve(ch, u2s, c2u)
        disp = repr(ch)[1:-1] if not ch.isprintable() else ch
        src = 'slot' if ch in m else 'original'
        fc.write(f'U+{ord(ch):04X}\t{disp}\t{cov.get(ch, 0)}\t{u2s[ord(ch)]:04X}\t{c}\t{int(half)}\t{src}\t' +
                 '\t'.join('ok' for _ in faces) + '\tcovered\n')
        for f, (n, pages, cs, av) in zip(faces, FONT['faces']):
            pn = pages[c // f.cpp]
            k = c % f.cpp
            fm.write(f'U+{ord(ch):04X}\t{disp}\t{c}\t{pn}\t{f.pages[0].shape[1]}\t{f.pages[c // f.cpp].shape[0]}\t'
                     f'{k % f.cols * cs}\t{k // f.cols * cs}\t{cs}\t{cs}\t0\t0\t{av / 2 if half else av}\t{cs}\t0\t'
                     f'top-left\t{psha[n][pn][0]}\t{psha[n][pn][1]}\tpass\tpass\tverified\t'
                     f'{n} {src}{" sjis %04X slot %s" % (m[ch], m[ch].to_bytes(2, "big").decode("cp932")) if ch in m else ""}\n')
from PIL import Image  # noqa: E402
o_faces = [advfont.Face(n, [(EXT / FONT['tree'] / p).read_bytes() for p in pages], cs) for n, pages, cs, _ in FONT['faces']]
for f, of in zip(faces, o_faces):  # glyph sheet: original kanji/kana row, then new Hangul/jamo/extra cells
    demo = '国口漢一あア「」、。！？…ＡＢ０１' + ''.join(list(m)[:16 * 14]) + ''.join(rep['slot_map']['added_non_hangul'])
    cells = [(of if i < 16 else f).cell(advfont.resolve(ch, u2s0 if i < 16 else u2s, c2u0 if i < 16 else c2u)[0])
             for i, ch in enumerate(demo) if advfont.resolve(ch, u2s0 if i < 16 else u2s, c2u0 if i < 16 else c2u)]
    rows_img = [np.concatenate(cells[i:i + 16] + [np.zeros_like(cells[0])] * (16 - len(cells[i:i + 16])), 1)
                for i in range(0, len(cells), 16)]
    g = np.concatenate(rows_img, 0).astype(np.float32) / 255
    col = g[..., 0:1] * 255 + (1 - g[..., 0:1]) * np.array([70, 40, 25])
    img = g[..., 3:4] * col + (1 - g[..., 3:4]) * np.array([40, 70, 120])
    Image.fromarray(img.astype(np.uint8), 'RGB').save(WRK / f'glyphs_{f.name}.png')
samples = [r for r in rows if r['value'] != r['ja']][:12]
vis = lambda t: A.TOKEN.sub(lambda k: k.group() if k.group() == '%N' else '', t)  # noqa: E731
for i, r in enumerate(samples):
    ims = []
    for f, of in zip(faces, o_faces):
        ims.append(advfont.render(of, vis(r['ja']), u2s0, c2u0, adv[f.name])[0])
        im, ms = advfont.render(f, vis(r['value']), u2s, c2u, adv[f.name])
        assert not ms, (r['id'], ms)
        ims.append(im)
    sheet = Image.new('RGB', (max(x.width for x in ims), sum(x.height for x in ims)), (0, 0, 0))
    y = 0
    for x in ims:
        sheet.paste(x, (0, y))
        y += x.height
    sheet.save(WRK / f'mock_{i:02d}_{r["id"]}.png')
rep['proof'] = dict(glyph_sheets=[f'glyphs_{f.name}.png' for f in faces], mocks=len(samples),
                    mock_note='mock layout: fixed face advance, half advance for single-byte codes, fill white / '
                              'outline brown (real colours come from the game shader)')
if not a.rows:
    for fn in ('FONT_COVERAGE.tsv', 'FONT_ATLAS_MANIFEST.tsv'):
        shutil.copyfile(WRK / fn, TXT / fn)
with open(WRK / 'FILES_SHA256.tsv', 'w', encoding='utf-8', newline='') as fh:
    fh.write('path\tsize\tsha256\n')
    for p in sorted(OUT.rglob('*')):
        if p.is_file():
            fh.write(f'{p.relative_to(OUT).as_posix()}\t{p.stat().st_size}\t{sha(p.read_bytes())}\n')
(WRK / 'BUILD_REPORT.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
print(json.dumps(rep, ensure_ascii=False, indent=1, default=str))
