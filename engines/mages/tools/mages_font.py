#!/usr/bin/env python3
"""mages_font.py - Hangul into a MAGES. SC3 cell font (system/font.png, font2.png, ... : L8 grid of square cells).

SC3 text stores glyphs as cell indices (row-major, width//cell columns), so adding a character = drawing it into a
cell no script references and mapping index -> char in a charset TSV (index<TAB>char<TAB>score<TAB>method<TAB>alt).

  python -I mages_font.py build  --romfs R --mes-dir D --charset C --manifest M --font font.png=A.ttf --font font2.png=B.ttf
                                 --out OUT --charset-ko K --evidence E [--ks] [--cell 48] [--mes-module mages_mes]
                                 [--sdf SPREAD] [--widths font.png=font_.bin ...]
  python -I mages_font.py verify --romfs R --charset C --charset-ko K --manifest M --out OUT --evidence E
                                 [--coverage COV.tsv --atlas-manifest ATLAS.tsv]
  python -I mages_font.py selftest

build
  needed  = visible chars of the manifest target_ko (adapter tokens stripped: \\n <cXX[:hex]> [gN] / <XX[:hex]> <g:N>
            </ruby>; <ruby=R> keeps R) without a glyph,
            + (--ks) KS X 1001 Hangul 2,350 + compat jamo U+3131-3163, so review edits rarely need a rebuild.
  free    = cells >= the first CJK-ideograph cell that no MES line / SCX string references, that the charset maps
            (unmapped cells are custom/unknown glyphs, e.g. kaomoji parts) with a method other than `unknown`, and whose
            char is not needed; taken from the highest index down (kana/symbol rows never touched).
  render  = scripts/fonts/glyph_render.py, ONE size + ONE baseline per font: size makes the mean ink height of REF
            (国語東京会, rendered by the Korean font) equal the same chars in that atlas; baseline puts their ink centre
            on the atlas centre. Tiles are cell x cell, advance centred. Any clipped pixel aborts.
  --sdf S = the atlas stores a distance field, not coverage (stroke centres bright, a ~S px ramp outside the outline,
            edge at 128): tiles are rendered at SDF_SCALE x and encoded v = 127.5 + 127.5 * d / S (d = signed distance
            in cell px); the size shrinks until every tile's border row/column is 0 (the outer ramp is never cut).
  --widths png=bin: per-cell u16 BE advance table that belongs to that atlas; new cells get the REF cells' (full-width)
            value, every other entry stays byte-identical. Written to OUT/system/<bin> only when an entry changes.
  writes  OUT/system/<png> (only the chosen cells change), K (new rows, method `ko`), E/<png>.{png,tsv,json}, E/build.json.
verify  re-reads everything from disk: non-chosen cells byte-identical to R, chosen cells == evidence tiles and non-blank,
        width tables (if any) unchanged except new cells = full width, every needed char decodes through C+K to a cell
        that is either original-unchanged or new; writes coverage / atlas manifests in the validate-font-atlas.mjs
        format (one row per codepoint; atlas_page 0 = the shared cell grid).
New cells are full-width kanji cells (see ENGINE.md for the width tables).
"""
import importlib
import itertools
import argparse
import hashlib
import json
import os
import re
import struct
import sys
import sysconfig
import tempfile
from pathlib import Path

os.environ.setdefault('GT_PYLIB', sysconfig.get_paths()['purelib'])  # glyph_render's default lib dir is another ABI
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts' / 'fonts'))
import glyph_render as GR  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

REF = '国語東京会'
# two adapter dialects: <cXX[:hex]> [gN] (mages_adapter) and <XX[:hex]> <g:N> <ruby=R>B</ruby> (mages_msb)
TOKEN = re.compile(r'\\n|<c[0-9a-f]{2}(?::[0-9a-f]+)?>|\[g\d+\]|<[0-9A-F]{2}(?::[0-9a-f]*)?>|<g:\d+>|</ruby>')
RUBY = re.compile(r'<ruby=([^<>]*)>')  # the reading is encoded too: keep it
SDF_SCALE = 4
KS = sorted({bytes([a, b]).decode('euc-kr') for a in range(0xB0, 0xC9) for b in range(0xA1, 0xFF)})
JAMO = [chr(c) for c in range(0x3131, 0x3164)]
CJK = re.compile(r'[一-鿿]')
HANGUL = re.compile(r'[ㄱ-ㆎ가-힣]')


def read_charset(*paths):
    """-> {index: (char, method)}; later files override earlier ones (same rule as the adapter)."""
    out = {}
    for p in paths:
        if p and Path(p).exists():
            for line in Path(p).read_text(encoding='utf-8').split('\n')[1:]:
                g = line.split('\t')
                if len(g) >= 2 and g[0].isdigit():
                    out[int(g[0])] = (g[1], g[3] if len(g) > 3 else '')
    return out


def manifest_chars(path):
    lines = Path(path).read_text(encoding='utf-8-sig').split('\n')
    hdr = lines[0].split('\t')
    k, j = hdr.index('target_ko'), hdr.index('ja')
    s = set()
    for l in lines[1:]:
        g = l.split('\t')
        if len(g) > k:
            s |= set(TOKEN.sub('', RUBY.sub(r'\1', g[k] or g[j])))
    return s


def used_cells(romfs, mes_dir, module='mages_mes'):
    """every glyph index referenced by script/**/*.msb lines and script/*.scx string tables.
    module API: read_mes(b)[0] -> [(id, toks, _)] + tokenize(b)[0] (mages_mes), or read_mes(b)[1] -> [(id, bytes)]
    + tokens(bytes) generator that does not stop at 0xFF (mages_msb)."""
    sys.path.insert(0, str(mes_dir))
    M = importlib.import_module(module)
    if hasattr(M, 'tokens'):
        lines = lambda b: [list(M.tokens(d)) for _, d in M.read_mes(b)[1]]  # noqa: E731
        string = lambda d: list(itertools.takewhile(lambda t: t[:2] != ('c', 0xFF), M.tokens(d)))  # noqa: E731
    else:
        lines = lambda b: [t for _, t, _ in M.read_mes(b)[0]]  # noqa: E731
        string = lambda d: M.tokenize(d)[0]  # noqa: E731
    used, bad = set(), 0
    for p in sorted(Path(romfs, 'script').rglob('*.msb')):
        for toks in lines(p.read_bytes()):
            used |= {t[1] for t in toks if t[0] == 'g'}
    for p in sorted(Path(romfs, 'script').glob('*.scx')):
        d = p.read_bytes()
        _, st, rt = struct.unpack_from('<4sII', d)
        for k in range((rt - st) // 4):
            try:
                used |= {t[1] for t in string(d[struct.unpack_from('<I', d, st + 4 * k)[0]:]) if t[0] == 'g'}
            except (ValueError, IndexError):
                bad += 1
    return used, bad


def to_sdf(hr, s, spread):
    """hi-res coverage tile (s x the cell) -> cell tile v = 127.5 + 127.5 * d / spread, d = signed distance (cell px,
    + inside) to the 50 % coverage edge, averaged over each s x s block"""
    import numpy as np
    from scipy.ndimage import distance_transform_edt as edt
    m = np.asarray(hr) >= 128
    if not m.any():
        return Image.new('L', (hr.width // s, hr.height // s))
    d = np.where(m, edt(m) - 0.5, 0.5 - edt(~m)) / s
    d = d.reshape(d.shape[0] // s, s, d.shape[1] // s, s).mean((1, 3))
    return Image.fromarray(np.clip(np.rint(127.5 + 127.5 * d / spread), 0, 255).astype(np.uint8))


def tiles(ttf, chars, out, size, base, cell, cols, sdf):
    """render chars into out.{png,tsv,json} (cell grid); sdf>0 -> distance-field tiles rendered at SDF_SCALE x"""
    if not sdf:
        return GR.render(ttf, chars, out, size=size, cell_w=cell, cell_h=cell, baseline=base, pad=0, cols=cols)
    s = SDF_SCALE
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        m = GR.render(ttf, chars, Path(d) / 'hr', size=size * s, cell_w=cell * s, cell_h=cell * s, baseline=base * s,
                      pad=0, cols=cols)
        hr = Image.open(Path(d) / 'hr.png')
        at = Image.new('L', (cols * cell, -(-len(chars) // cols) * cell))
        for k in range(len(chars)):
            at.paste(to_sdf(hr.crop(cell_box(k, cell * s, cols)), s, sdf), cell_box(k, cell, cols)[:2])
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        at.save(f'{out}.png')
        Path(f'{out}.tsv').write_bytes((Path(d) / 'hr.tsv').read_bytes())  # ink/advance columns are in hi-res px
        m.update(size_px=size, baseline=base, cell_w=cell, cell_h=cell, sdf_spread=sdf, sdf_scale=s)
        Path(f'{out}.json').write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding='utf-8')
    return m


def cell_box(i, cell, cols):
    x, y = i % cols * cell, i // cols * cell
    return x, y, x + cell, y + cell


def ref_metrics(atlas, idx, cell, cols):
    """mean ink height and ink centre y (alpha>=128) of REF in the atlas"""
    hs, cs = [], []
    for c in REF:
        b = atlas.crop(cell_box(idx[c], cell, cols)).point(lambda v: 255 if v >= 128 else 0).getbbox()
        hs.append(b[3] - b[1]); cs.append((b[1] + b[3]) / 2)
    return sum(hs) / len(hs), sum(cs) / len(cs)


def kr_centre(raw, size):
    """mean ink centre y of REF relative to the baseline, Korean font at size"""
    f, n, cs = GR.load(raw, size), int(size) * 3 + 8, []
    for c in REF:
        im = Image.new('L', (n, n))
        ImageDraw.Draw(im).text((n // 3, 2 * n // 3), c, font=f, fill=255, anchor='ls')
        b = im.point(lambda v: 255 if v >= 128 else 0).getbbox()
        cs.append((b[1] + b[3]) / 2 - 2 * n // 3)
    return sum(cs) / len(cs)


def border_clear(im, cell, ks):
    """every tile k in ks has an all-zero outer row/column"""
    for k in ks:
        t = im.crop(cell_box(k, cell, im.width // cell))
        if any(t.crop(b).getbbox() for b in ((0, 0, cell, 1), (0, cell - 1, cell, cell), (0, 0, 1, cell),
                                              (cell - 1, 0, cell, cell))):
            return False
    return True


def fit(ttf, chars, h, cy, cell, cols, sdf=0):
    """-> (ref_size, size, baseline): REF-matched size, shrunk in 2 % steps (whole set at once) until every glyph
    keeps a 1 px margin inside the cell (sdf: until no Hangul tile's outer ramp touches the cell border; symbols such as
    box drawing are designed to reach the cell edge and must not shrink the whole set - they only must not clip)"""
    raw = Path(ttf).read_bytes()
    size = ref = round(100 * h / GR.ink_height(raw, REF, 100), 4)
    ks = [k for k, c in enumerate(chars) if HANGUL.fullmatch(c)] or range(len(chars))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        for k in range(30):
            base = round(cy - kr_centre(raw, size))
            m = tiles(ttf, chars, Path(d) / str(k), size, base, cell, cols, sdf)
            if not m['clipped_px_total'] and (border_clear(Image.open(Path(d) / f'{k}.png'), cell, ks) if sdf
                                              else all(r['ink_x0'] == '' or (
                                                  min(int(r['ink_x0']), int(r['ink_y0'])) >= 1
                                                  and max(int(r['ink_x1']), int(r['ink_y1'])) <= cell - 1)
                                                  for r in GR.read_tsv(Path(d) / f'{k}.tsv'))):
                return ref, size, base
            size = round(size * 0.98, 4)
    raise SystemExit(f'{ttf}: no size down to {size} fits the {cell}px cell')


def read_widths(p):
    d = Path(p).read_bytes()
    return list(struct.unpack(f'>{len(d) // 2}H', d))


def build(a):
    cs = read_charset(a.charset)
    have = {}
    for i, (c, m) in sorted(cs.items()):
        if c and m != 'unknown':
            have.setdefault(c, i)
    need_text = manifest_chars(a.manifest)
    needed = sorted((need_text - set(have)) | (set(KS + JAMO) - set(have) if a.ks else set()))
    used, bad = used_cells(a.romfs, a.mes_dir, a.mes_module)
    # method '' = a plain index<TAB>char charset (no OCR method column)
    first = min(i for i, (c, m) in cs.items() if CJK.fullmatch(c or '') and m in ('seq', 'fix', 'ovr', ''))
    pngs = [f.split('=', 1) for f in a.font]
    im0 = Image.open(Path(a.romfs, 'system', pngs[0][0]))
    cols, ncell = im0.width // a.cell, (im0.width // a.cell) * (im0.height // a.cell)
    free = [i for i in range(ncell - 1, first - 1, -1)
            if i not in used and i in cs and cs[i][1] != 'unknown' and cs[i][0] not in need_text]
    if len(free) < len(needed):
        raise SystemExit(f'only {len(free)} free cells for {len(needed)} chars')
    cells = dict(zip(needed, free))
    fits = {}
    for png, ttf in pngs:  # fit every font before writing anything
        atlas = Image.open(Path(a.romfs, 'system', png))
        assert atlas.mode == 'L' and atlas.size == im0.size, (png, atlas.mode, atlas.size)
        h, cy = ref_metrics(atlas, have, a.cell, cols)
        fits[png] = (h, cy, *fit(ttf, needed, h, cy, a.cell, cols, a.sdf))
    ev, out = Path(a.evidence), Path(a.out, 'system')
    ev.mkdir(parents=True, exist_ok=True); out.mkdir(parents=True, exist_ok=True)
    info = {'needed': len(needed), 'needed_text': len(need_text - set(have)), 'free_cells': len(free),
            'used_cells': len(used), 'scx_unparsed_strings': bad, 'first_cjk_cell': first, 'cell': a.cell,
            'lowest_new_cell': min(cells.values()) if cells else None, 'sdf_spread': a.sdf, 'fonts': {}, 'widths': {}}
    for png, ttf in pngs:
        src = Path(a.romfs, 'system', png)
        atlas = Image.open(src)
        h, cy, ref_size, size, base = fits[png]
        m = tiles(ttf, needed, ev / png[:-4], size, base, a.cell, cols, a.sdf)
        tl = Image.open(ev / f'{png[:-4]}.png')
        for k, c in enumerate(needed):
            atlas.paste(tl.crop(cell_box(k, a.cell, cols)), cell_box(cells[c], a.cell, cols)[:2])
        atlas.save(out / png, dpi=atlas.info.get('dpi', (72, 72)))
        info['fonts'][png] = {'ttf': str(ttf), 'ttf_sha256': m['font_sha256'], 'ref_size_px': ref_size,
                              'size_px': size, 'baseline': base,
                              'atlas_ref_h': h, 'atlas_ref_cy': cy,
                              'source_sha256': hashlib.sha256(src.read_bytes()).hexdigest(),
                              'target_sha256': hashlib.sha256((out / png).read_bytes()).hexdigest()}
    for png, bn in (w.split('=', 1) for w in a.widths or []):
        w = read_widths(Path(a.romfs, 'system', bn))
        full = {w[have[c]] for c in REF}
        assert len(full) == 1, (bn, full)
        full = full.pop()
        n = sum(w[i] != full for i in cells.values())
        for i in cells.values():
            w[i] = full
        if n:
            (out / bn).write_bytes(struct.pack(f'>{len(w)}H', *w))
        info['widths'][bn] = {'atlas': png, 'full': full, 'entries_changed': n, 'written': bool(n)}
    Path(a.charset_ko).parent.mkdir(parents=True, exist_ok=True)
    Path(a.charset_ko).write_text('index\tchar\tscore\tmethod\talt\n' + ''.join(
        f'{i}\t{c}\t1.000\tko\t\n' for c, i in sorted(cells.items(), key=lambda x: x[1])), encoding='utf-8', newline='\n')
    (ev / 'build.json').write_text(json.dumps({**info, 'cells': cells}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(info, ensure_ascii=False))


def verify(a):
    b = json.loads(Path(a.evidence, 'build.json').read_text(encoding='utf-8'))
    cell, new = b['cell'], {int(i) for i in b['cells'].values()}
    ko = read_charset(a.charset_ko)
    assert {i for i in ko} == new and all(ko[i][0] == c for c, i in ((c, int(i)) for c, i in b['cells'].items()))
    issues, stats = [], {}
    for png in b['fonts']:
        o, n = Image.open(Path(a.romfs, 'system', png)), Image.open(Path(a.out, 'system', png))
        cols = o.width // cell
        tiles, rows = Image.open(Path(a.evidence, png[:-4] + '.png')), GR.read_tsv(Path(a.evidence, png[:-4] + '.tsv'))
        if (o.mode, o.size) != (n.mode, n.size):
            issues.append(f'{png}: mode/size changed')
            continue
        changed = sum(o.crop(cell_box(i, cell, cols)).tobytes() != n.crop(cell_box(i, cell, cols)).tobytes()
                      for i in range((o.width // cell) * (o.height // cell)) if i not in new)
        if changed:
            issues.append(f'{png}: {changed} original cells changed')
        blank = mism = 0
        for k, r in enumerate(rows):
            c = chr(int(r['cp'][2:], 16))
            t = n.crop(cell_box(int(b['cells'][c]), cell, cols))
            mism += t.tobytes() != tiles.crop(cell_box(k, cell, cols)).tobytes()
            blank += not c.isspace() and t.getbbox() is None
        if mism or blank:
            issues.append(f'{png}: {mism} new cells differ from evidence tiles, {blank} blank')
        stats[png] = {'original_cells_changed': changed, 'new_cells': len(rows), 'tile_mismatch': mism, 'blank': blank}
    for bn, wi in b.get('widths', {}).items():
        o = read_widths(Path(a.romfs, 'system', bn))
        n = read_widths(Path(a.out, 'system', bn)) if wi['written'] else o
        bad = sum(x != y for i, (x, y) in enumerate(zip(o, n)) if i not in new) + (len(o) != len(n))
        notfull = sum(n[i] != wi['full'] for i in new)
        if bad or notfull:
            issues.append(f'{bn}: {bad} original entries changed, {notfull} new cells not full width')
        stats[bn] = {'original_entries_changed': bad, 'new_cells_not_full': notfull, 'full': wi['full']}
    cs = read_charset(a.charset, a.charset_ko)
    enc = {}
    for i, (c, m) in sorted(cs.items(), key=lambda x: (x[1][1] in ('ocr', 'fixlow'), x[0])):
        if c:
            enc.setdefault(c, i)
    need = sorted(manifest_chars(a.manifest))
    miss = [c for c in need if c not in enc]
    if miss:
        issues.append(f'{len(miss)} manifest chars without a glyph: {"".join(miss[:40])}')
    pngs = list(b['fonts'])
    if a.coverage:
        Path(a.coverage).write_text('codepoint\tchar\tcell\tsource\tstatus\n' + ''.join(
            f'U+{ord(c):04X}\t{c if c.isprintable() and not c.isspace() else ""}\t{enc.get(c, "")}\t'
            f'{"ko" if enc.get(c) in new else "original"}\t{"verified" if c in enc else "missing"}\n' for c in need),
            encoding='utf-8', newline='\n')
    if a.atlas_manifest:
        f0 = b['fonts'][pngs[0]]
        o = Image.open(Path(a.romfs, 'system', pngs[0]))
        cols = o.width // cell
        hdr = ('codepoint character glyph_id atlas_page atlas_width atlas_height x y width height bearing_x bearing_y '
               'advance_x line_height padding uv_origin source_sha256 target_sha256 roundtrip_status '
               'render_probe_status status notes').split()
        lines = ['\t'.join(hdr)]
        for c in need:
            if c not in enc:
                continue
            i = enc[c]
            x, y, _, _ = cell_box(i, cell, cols)
            is_new = i in new
            lines.append('\t'.join(map(str, (
                f'U+{ord(c):04X}', c if c.isprintable() and not c.isspace() else '', i, 0, o.width, o.height, x, y,
                cell, cell, 0, cell, cell, cell, 0, 'top-left', f0['source_sha256'], f0['target_sha256'],
                'pass' if is_new else 'no-op', 'pass' if is_new else 'no-op', 'verified' if is_new else 'no-op',
                ('new ko cell in ' if is_new else 'original cell, unchanged in ') + '+'.join(pngs)))))
        Path(a.atlas_manifest).write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(json.dumps({'fonts': stats, 'manifest_chars': len(need), 'missing': len(miss), 'issues': issues},
                     ensure_ascii=False))
    return 1 if issues else 0


def selftest():
    """synthetic 4x4-cell atlas: free-cell choice skips used / low / needed-kanji cells; verify catches a changed cell."""
    malgun = Path(r'C:\Windows\Fonts\malgun.ttf')
    if not malgun.exists():
        return print('selftest SKIPPED: no malgun.ttf')
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        d = Path(d)
        (d / 'r/system').mkdir(parents=True); (d / 'r/script/mes00').mkdir(parents=True)
        (d / 'mes').mkdir()
        (d / 'mes/mages_mes.py').write_text(
            'def read_mes(b):\n    return [(0, [("g", 5), ("g", 15)], 0)], 0\ndef tokenize(b):\n    return [], 0\n')
        (d / 'r/script/mes00/a.msb').write_bytes(b'x')
        atlas = Image.new('L', (192, 192), 7)
        dr = ImageDraw.Draw(atlas)
        cs = ['index\tchar\tscore\tmethod\talt']
        f = GR.load(malgun.read_bytes(), 40)
        for i, c in enumerate('あいう' + REF + 'ア水火木金土日'):
            x, y, _, _ = cell_box(i, 48, 4)
            dr.text((x + 24, y + 40), c, font=f, fill=255, anchor='ms')
            cs.append(f'{i}\t{c}\t1\tseq\t')
        atlas.save(d / 'r/system/font.png')
        (d / 'cs.tsv').write_text('\n'.join(cs) + '\n', encoding='utf-8')
        (d / 'm.tsv').write_text('id\tja\ttarget_ko\nY1\tあ\t가<c03>\\n日\n', encoding='utf-8')
        ns = argparse.Namespace(romfs=d / 'r', mes_dir=d / 'mes', charset=d / 'cs.tsv', manifest=d / 'm.tsv',
                                font=[f'font.png={malgun}'], out=d / 'o', charset_ko=d / 'ko.tsv', evidence=d / 'e',
                                ks=False, cell=48, coverage=d / 'cov.tsv', atlas_manifest=d / 'am.tsv',
                                mes_module='mages_mes', sdf=0, widths=None)
        build(ns)
        cells = json.loads((d / 'e/build.json').read_text(encoding='utf-8'))['cells']
        assert cells == {'가': 13}, cells  # 15 = used by MES, 14 = 日 still needed by the Korean text
        assert verify(ns) == 0
        o = Image.open(d / 'o/system/font.png'); o.paste(0, (0, 0, 4, 4)); o.save(d / 'o/system/font.png')
        assert verify(ns) == 1
        # distance-field atlas + width table: new cell gets the REF width, its outer ramp stays inside the cell
        (d / 'r/system/font_.bin').write_bytes(struct.pack('>16H', *[7] * 3 + [34] * 5 + [7] * 5 + [3, 34, 34]))
        ns2 = argparse.Namespace(**{**vars(ns), 'out': d / 'o2', 'charset_ko': d / 'ko2.tsv', 'evidence': d / 'e2',
                                    'sdf': 3, 'widths': ['font.png=font_.bin']})
        build(ns2)
        assert verify(ns2) == 0
        w = read_widths(d / 'o2/system/font_.bin')
        assert w[13] == 34 and w[:13] == read_widths(d / 'r/system/font_.bin')[:13], w
        t = Image.open(d / 'o2/system/font.png').crop(cell_box(13, 48, 4))
        assert border_clear(t, 48, [0]) and t.getextrema()[1] > 128, t.getextrema()
    print('selftest ok')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('build', 'verify'):
        p = sub.add_parser(name)
        for k in ('--romfs', '--charset', '--charset-ko', '--manifest', '--out', '--evidence'):
            p.add_argument(k, required=True)
        if name == 'build':
            p.add_argument('--mes-dir', required=True, help='dir holding mages_mes.py (MES/SC3 tokenizer)')
            p.add_argument('--font', action='append', required=True, help='<png in system/>=<ttf>, repeat per atlas')
            p.add_argument('--ks', action='store_true')
            p.add_argument('--cell', type=int, default=48)
            p.add_argument('--mes-module', default='mages_mes', help='module in --mes-dir (mages_mes | mages_msb API)')
            p.add_argument('--sdf', type=float, default=0, help='distance-field atlas: outer ramp in cell px (0 = off)')
            p.add_argument('--widths', action='append', help='<png>=<u16 BE width table in system/>, repeatable')
        else:
            p.add_argument('--coverage'); p.add_argument('--atlas-manifest')
    sub.add_parser('selftest')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        return selftest()
    if a.cmd == 'build':
        if Path(a.out).exists() or Path(a.charset_ko).exists():
            raise SystemExit(f'refuse: {a.out} or {a.charset_ko} exists')
        return build(a)
    sys.exit(verify(a))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
