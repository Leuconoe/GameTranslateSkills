"""Otomate FFU bitmap font (SYSTEM.CPK WINDOW/FONT/advfont.ffu, sysfont.ffu): parse, canonical rebuild, add glyphs, render.

Format (endianness from magic: b'FU' = big-endian, b'UF' = little-endian; GHP advfont FU / sysfont UF, VB both UF):
  0x00 u16 magic 0x4655 | 0x02 u16 range_count | 0x04 u32 glyph_count | 0x08 8 bytes params (kept)
  0x10 u32 data_end | 0x14 u32 range_off (=0x428) | 0x18 u32 glyph_table_off | 0x1C u32 bitmap_off
  0x20 8 bytes (kept) | 0x28 16 palettes x 16 RGBA8 (0x400) | ranges: range_count x (u32 start, u32 end_excl, u32 base_index)
  glyph table: glyph_count x (u8 w, u8 h, u16 size, u32 offset rel. bitmap_off) | bitmaps | trailer (kept verbatim)
  Codes are UTF-8 byte strings read as big-endian ints (U+3042 -> 0xE38182). Ranges are sorted maximal runs of
  consecutive code ints; glyph index order == code order; bitmaps contiguous in index order.
  Bitmap: 4bpp palette index, high nibble = left pixel, row stride ceil(w/8)*4 bytes; w is also the advance.
Palette-less variant (Compile Heart Neptunia window/font/*.ffu, 'UF' + u16 range_count 0x5F): range_off = 0x20, no
  palette (0x00-0x1F header only; 0x08 params u8 3, u8 cell w+1, u8 h, u8 1, u16 0, u16 h), 4bpp = alpha 0..15
  (white ink; originals use 0 and 9-15), codes = Shift-JIS ints (0x8140 = U+3000). Same ranges/table/bitmaps.
usage: python -I -X utf8 ffu.py info|roundtrip <in.ffu>
       python -I -X utf8 ffu.py add <in.ffu> <out.ffu> <font.ttf|otf> [charset.txt ...]
       python -I -X utf8 ffu.py render <in.ffu> <out.png> <text>
       python -I -X utf8 ffu.py weight <in.ffu> <font.ttf>[@scale] ...   stroke proxy (2 x mean EDT of the fill):
           original kana/kanji vs each candidate's Hangul as ffu.add would draw it; keep the closest weight
       python -I -X utf8 ffu.py remap <in.ffu> <out.ffu> <font.ttf|otf> <map.tsv> [--refs 口田目日] [--shear auto|<dx/dy>]
           replace the glyph at each map code (sjis_remap TSV: char, hex code) with char rendered from the font;
           refs are looked up by their cp932 code; palette-less fonts quantise to the alpha levels the refs use
       python -I -X utf8 ffu.py selftest
"""
import struct, sys
import numpy as np


def load(b):
    e = '>' if b[:2] == b'FU' else '<'
    assert b[:2] in (b'FU', b'UF'), 'not FFU'
    nr, ng = struct.unpack_from(e + 'HI', b, 2)
    dend, roff, gt, bm = struct.unpack_from(e + '4I', b, 0x10)
    assert roff in (0x428, 0x20) and gt == roff + nr * 12 and bm == gt + ng * 8, 'layout'
    glyphs = {}
    for i in range(nr):
        s, en, base = struct.unpack_from(e + '3I', b, roff + i * 12)
        for c in range(s, en):
            w, h, sz, o = struct.unpack_from(e + 'BBHI', b, gt + (base + c - s) * 8)
            assert sz >= (w + 7) // 8 * 4 * h  # a few glyphs carry trailing pad bytes (VB U+3000: +2); kept verbatim
            glyphs[c] = (w, h, b[bm + o:bm + o + sz])
    assert len(glyphs) == ng
    return dict(e=e, head=b[:roff], glyphs=glyphs, tail=b[dend:])


def save(f):
    e, items, roff = f['e'], sorted(f['glyphs'].items()), len(f['head'])
    ranges = []
    for i, (c, _) in enumerate(items):
        if ranges and ranges[-1][1] == c:
            ranges[-1][1] += 1
        else:
            ranges.append([c, c + 1, i])
    gt = roff + len(ranges) * 12
    bm = gt + len(items) * 8
    rt = b''.join(struct.pack(e + '3I', *r) for r in ranges)
    tab, data, o = [], [], 0
    for _, (w, h, d) in items:
        tab.append(struct.pack(e + 'BBHI', w, h, len(d), o)); data.append(d); o += len(d)
    h = bytearray(f['head'])
    struct.pack_into(e + 'HI', h, 2, len(ranges), len(items))
    struct.pack_into(e + '4I', h, 0x10, bm + o, roff, gt, bm)
    return bytes(h) + rt + b''.join(tab) + b''.join(data) + f['tail']


def palette(f):
    if len(f['head']) == 0x20:  # palette-less variant: index = white ink alpha level
        return np.array([[255, 255, 255, 17 * i] for i in range(16)], np.float32)
    return np.frombuffer(f['head'][0x28:0x68], np.uint8).reshape(16, 4).astype(np.float32)


def sjis(ch):
    return int.from_bytes(ch.encode('cp932'), 'big')


def slant(m):
    """dx/dy of the per-row ink centroid (0 for an upright symmetric glyph such as 口)."""
    ys, xs = np.nonzero(m)
    rows = np.unique(ys)
    cx = np.array([xs[ys == y].mean() for y in rows])
    return float(np.polyfit(rows, cx, 1)[0])


def code(ch):
    return int.from_bytes(ch.encode('utf-8'), 'big')


def decode(w, h, d):
    raw = np.frombuffer(d[:(w + 7) // 8 * 4 * h], np.uint8)
    return np.stack([raw >> 4, raw & 15], 1).reshape(h, -1)[:, :w]


def encode(idx):
    h, w = idx.shape
    p = np.zeros((h, (w + 7) // 8 * 8), np.uint8)
    p[:, :w] = idx
    return ((p[:, 0::2] << 4) | p[:, 1::2]).astype(np.uint8).tobytes()


def white_cov(f, idx):
    """per-pixel white-ink coverage (alpha * gray) of palette indices."""
    pal = palette(f)
    return pal[idx, 3] * pal[idx, 0] / 65025.0


def bbox(m):
    ys, xs = np.nonzero(m)
    return (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)


def _draw(font, ch, w, h, x, y, shear=0.0):
    from PIL import Image, ImageDraw
    im = Image.new('L', (w, h), 0)
    ImageDraw.Draw(im).text((x, y), ch, 255, font=font, anchor='ls')
    if shear:  # oblique: x_out = x_in + shear * (y - baseline)
        im = im.transform(im.size, Image.AFFINE, (1, -shear, shear * y, 0, 1, 0), Image.BILINEAR)
    return np.asarray(im, np.float32) / 255.0


def add(f, ttf, chars, refs='国口漢一', code_of=code, ref_code=None, replace=False, shear=0.0, levels=None,
        fit_ttf=None, scale=1.0):
    """Add missing chars rendered from ttf. One common scale/origin, fitted so the ttf reference ideographs
    match the original glyphs' ink boxes; outline radius measured from the original (advfont 6 px, sysfont 0).
    fit_ttf: CJK font used for the fit when ttf has no ref ideographs (Hangul-only faces); ttf is then sized and
    centred to fit_ttf's Hangul ink box. scale: Hangul ink box multiplier about its centre (1.0 = plain fit).
    code_of: char -> target code; ref_code: ref char -> code of the original ref glyph (default code_of);
    replace: overwrite existing codes; shear: dx/dy or 'auto' (median ref centroid slant vs the ttf, |s|<0.02 -> 0);
    levels: palette indices allowed in new glyphs, or 'refs' (those the ref glyphs use)."""
    from PIL import ImageFont
    from scipy.ndimage import distance_transform_edt
    ref_code = ref_code or code_of
    pal = palette(f)
    g0 = f['glyphs'][ref_code(refs[0])]
    W, H = g0[0], g0[1]
    orig, used = {}, set()
    for r in refs:
        w, h, d = f['glyphs'][ref_code(r)]
        idx = decode(w, h, d)
        used |= set(np.unique(idx).tolist())
        # ink box = palette alpha > 0 (Sullyland advfont: idx 0 is opaque black, idx 15 transparent; idx > 0 took the
        # whole cell and fitted an 8 px outline instead of the real ~2.5 px one)
        orig[r] = (bbox(white_cov(f, idx) >= 0.45), bbox(pal[idx, 3] > 0), white_cov(f, idx) >= 0.45)
    rad = int(np.median([(fb[0] - ab[0] + ab[2] - fb[2]) / 2 for fb, ab, _ in orig.values()]))
    # the fit needs the ref ideographs; a Hangul-only face (NanumSquareRound) has none and would fit its .notdef box,
    # so it is fitted through fit_ttf (a CJK face) and then matched to fit_ttf's Hangul ink box below
    fit = fit_ttf or ttf
    from fontTools.ttLib import TTFont
    cmap = TTFont(fit, fontNumber=0).getBestCmap()
    assert all(ord(r) in cmap for r in refs), f'{fit} lacks the reference chars {refs}: pass fit_ttf=<CJK font>'
    # scale: ttf ink box at size 100 vs original fill box
    f100 = ImageFont.truetype(fit, 100)
    if shear == 'auto':
        sl = [slant(orig[r][2]) - slant(_draw(f100, r, 300, 300, 50, 200) >= 0.5) for r in refs if r != '一']
        shear = float(np.median(sl))
        shear = round(shear, 3) if abs(shear) >= 0.02 else 0.0
    ratios = []
    for r in refs:
        ib = bbox(_draw(f100, r, 300, 300, 50, 200, shear) >= 0.5)
        fb = orig[r][0]
        if r != '一':
            ratios.append((fb[3] - fb[1]) / (ib[3] - ib[1]))
        ratios.append((fb[2] - fb[0]) / (ib[2] - ib[0]))
    size = 100 * float(np.median(ratios))
    font = ImageFont.truetype(fit, size)
    dx, dy = [], []
    for r in refs:
        ib = bbox(_draw(font, r, W * 3, H * 3, W, 2 * H, shear) >= 0.5)
        fb = orig[r][0]
        dx.append(fb[0] - (ib[0] - W)); dy.append(fb[1] - (ib[1] - 2 * H))
    ox, oy = float(np.median(dx)), float(np.median(dy))
    if fit_ttf or scale != 1:
        # Hangul ink box (median size ratio, then box centre) = fit font's at the fitted size/origin, times scale
        # (Hangul fitted on ideograph boxes reads small next to kana; scale > 1 grows it about its own centre)
        box = lambda fo, ch, x, y: bbox(_draw(fo, ch, W * 3, H * 3, x + W, y + H, shear) >= 0.5)
        probe = '한글가국를했'
        t100 = ImageFont.truetype(ttf, 100)
        rs = []
        for ch in probe:
            a, b = box(font, ch, ox, oy), bbox(_draw(t100, ch, 300, 300, 50, 200, shear) >= 0.5)
            rs += [(a[2] - a[0]) / (b[2] - b[0]), (a[3] - a[1]) / (b[3] - b[1])]
        size = 100 * float(np.median(rs)) * scale
        tf = ImageFont.truetype(ttf, size)
        cx, cy = [], []
        for ch in probe:
            a, b = box(font, ch, ox, oy), box(tf, ch, ox, oy)
            cx.append((a[0] + a[2] - b[0] - b[2]) / 2); cy.append((a[1] + a[3] - b[1] - b[3]) / 2)
        ox, oy = ox + float(np.median(cx)), oy + float(np.median(cy))
        font = tf
    # palette quantisation in premultiplied RGBA
    pm = np.concatenate([pal[:, :3] * pal[:, 3:4] / 255.0, pal[:, 3:4]], 1)
    cand = np.array(sorted(used) if levels == 'refs' else (levels or range(16)), np.uint8)
    oa = 0.933 if rad else 0.0  # outline alpha 0xEE (advfont palette idx 4)
    added = []
    for ch in chars:
        c = code_of(ch)
        if c in f['glyphs'] and not replace:
            continue
        if ch.isspace() and code_of(' ') in f['glyphs']:
            # 3-byte spaces (U+2002 ...) stand in for ASCII space where an engine cuts names at fixed UTF-8 byte
            # counts (VB backlog: 15 bytes); they must keep the font's own space advance, not a full cell.
            f['glyphs'][c] = f['glyphs'][code_of(' ')]
            added.append(ch)
            continue
        # a replaced glyph keeps its own cell (Re;Birth2 sysfont: 4 of 6,355 kanji are 25 wide in a 24x36 font), so the
        # file size and table stay unchanged; the rendering origin is the common one
        gw, gh = f['glyphs'][c][:2] if replace and c in f['glyphs'] else (W, H)
        fill = _draw(font, ch, gw, gh, ox, oy, shear)
        if fill.max() == 0 and not ch.isspace():
            continue  # not in ttf
        if rad:
            dist = distance_transform_edt(fill < 0.5)
            o = np.clip(rad + 0.5 - dist, 0, 1) * oa
        else:
            o = np.zeros_like(fill)
        a = fill + (1 - fill) * o
        tgt = np.stack([fill * 255, fill * 255, fill * 255, a * 255], -1)  # premultiplied white over black
        d2 = ((tgt[:, :, None, :] - pm[cand][None, None]) ** 2).sum(-1)
        idx = cand[d2.argmin(-1)]
        f['glyphs'][c] = (gw, gh, encode(idx))
        added.append(ch)
    return added, dict(size=round(size, 3), origin=(ox, oy), outline=rad, cell=(W, H), shear=shear,
                       levels=cand.tolist(), **({'fit_ttf': fit_ttf} if fit_ttf else {}),
                       **({'scale': scale} if scale != 1 else {}))


def stroke(f, chars, code_of=code):
    """stroke-weight proxy: median over chars of 2 x mean EDT inside the white fill (ENGINE.md weight check)."""
    from scipy.ndimage import distance_transform_edt
    out = []
    for ch in chars:
        g = f['glyphs'].get(code_of(ch))
        if g:
            fill = white_cov(f, decode(*g)) >= 0.45
            if fill.any():
                out.append(2 * float(distance_transform_edt(fill)[fill].mean()))
    return float(np.median(out)) if out else 0.0


WEIGHT_ORIG = 'あいかなのをする国口漢一人的言私'
WEIGHT_HANGUL = '한글가국를했나의다이'


def render(f, text, scale=1, code_of=code):
    from PIL import Image
    pal = palette(f).astype(np.uint8)
    gl = [f['glyphs'].get(code_of(ch)) for ch in text]
    missing = [ch for ch, g in zip(text, gl) if g is None]
    gl = [g for g in gl if g]
    W, H = sum(g[0] for g in gl) + 16, max(g[1] for g in gl) + 16
    im = Image.new('RGBA', (W, H), (40, 70, 120, 255))
    x = 8
    for w, h, d in gl:
        im.alpha_composite(Image.fromarray(np.ascontiguousarray(pal[decode(w, h, d)]), 'RGBA'), (x, 8)); x += w
    if scale != 1:
        im = im.resize((W * scale, H * scale), Image.NEAREST)
    return im, missing


def load_map(p):
    """sjis_remap TSV (char, hex code, slot) -> {char: code}."""
    rows = open(p, encoding='utf-8').read().split('\n')[1:]
    return {r.split('\t')[0]: int(r.split('\t')[1], 16) for r in rows if r}


def selftest():
    """synthetic fonts of both layouts: canonical rebuild byte-exact, glyph edit re-parses."""
    for roff in (0x428, 0x20):
        head = bytearray(roff)
        head[:2] = b'UF'
        g = {0x20: (4, 2, encode(np.array([[0, 15, 9, 0], [1, 2, 3, 4]], np.uint8))),
             0x8140: (8, 2, encode(np.full((2, 8), 12, np.uint8))), 0x8141: (8, 2, encode(np.zeros((2, 8), np.uint8)))}
        b = save(dict(e='<', head=bytes(head), glyphs=g, tail=b'\0\x2a'))
        f2 = load(b)
        assert save(f2) == b and f2['glyphs'] == g and len(f2['head']) == roff
        f2['glyphs'][0x8141] = (8, 2, encode(np.full((2, 8), 15, np.uint8)))
        assert load(save(f2))['glyphs'][0x8141][2] == encode(np.full((2, 8), 15, np.uint8))
        assert (decode(4, 2, g[0x20][2]) == [[0, 15, 9, 0], [1, 2, 3, 4]]).all()
    assert palette(dict(head=bytes(0x20)))[15].tolist() == [255, 255, 255, 255] and sjis('　') == 0x8140
    bar = np.full((8, 8), 15, np.uint8)  # palette-less: idx 15 = white ink; 4 px wide bar -> EDT 1,2,2,1 -> 2*1.5
    bar[:, :2] = bar[:, 6:] = 0
    assert stroke(dict(head=bytes(0x20), glyphs={0x41: (8, 8, encode(bar))}), 'A') == 3.0
    print('selftest ok: palette + palette-less layouts round trip')


def charset_default():
    """KS X 1001: symbols/fullwidth/jamo rows A1-A4 + 2,350 Hangul syllables (B0-C8)."""
    out = []
    for hi in list(range(0xA1, 0xA5)) + list(range(0xB0, 0xC9)):
        for lo in range(0xA1, 0xFF):
            try:
                out.append(bytes([hi, lo]).decode('euc-kr'))
            except UnicodeDecodeError:
                pass
    return out


def main(a):
    if not a or a[0] == 'selftest':
        return selftest()
    b = open(a[1], 'rb').read()
    f = load(b)
    if a[0] == 'info':
        ks = [ch for ch in charset_default() if 0xAC00 <= ord(ch) <= 0xD7A3]
        print(f"endian={f['e']} glyphs={len(f['glyphs'])} hangul={sum(1 for c in ks if code(c) in f['glyphs'])}/{len(ks)}")
    elif a[0] == 'roundtrip':
        assert save(f) == b, 'roundtrip mismatch'
        print('roundtrip identical', len(b))
    elif a[0] == 'add':
        chars = charset_default()
        for p in a[4:]:
            chars += [ch for ch in open(p, encoding='utf-8').read() if ch >= ' ']
        added, params = add(f, a[3], list(dict.fromkeys(chars)))
        nb = save(f)
        open(a[2], 'wb').write(nb)
        g = load(nb)  # re-parse check
        assert len(g['glyphs']) == len(f['glyphs']) and save(g) == nb
        print(f'added {len(added)} glyphs -> {len(g["glyphs"])} total; {params}; size {len(b)} -> {len(nb)}')
    elif a[0] == 'weight':  # weight <in.ffu> <ttf>[@scale] ...: original kana/kanji vs each candidate's added Hangul
        print(f'original {stroke(f, WEIGHT_ORIG):.2f}')
        for t in a[2:]:
            ttf, _, s = t.partition('@')
            g = load(b)
            add(g, ttf, list(WEIGHT_HANGUL), scale=float(s or 1))
            print(f'{t} {stroke(g, WEIGHT_HANGUL):.2f}')
    elif a[0] == 'render':
        im, missing = render(f, a[3], int(a[4]) if len(a) > 4 else 1)
        im.save(a[2])
        print('missing', ''.join(missing) or '-')
    elif a[0] == 'remap':
        m = load_map(a[4])
        refs = a[a.index('--refs') + 1] if '--refs' in a else '口田目日'
        sh = a[a.index('--shear') + 1] if '--shear' in a else 'auto'
        added, params = add(f, a[3], list(m), refs, code_of=m.__getitem__, ref_code=sjis, replace=True,
                            shear=sh if sh == 'auto' else float(sh), levels='refs' if len(f['head']) == 0x20 else None)
        nb = save(f)
        open(a[2], 'wb').write(nb)
        g = load(nb)
        assert len(g['glyphs']) == len(f['glyphs']) and save(g) == nb
        miss = [ch for ch in m if ch not in added]
        print(f'replaced {len(added)}/{len(m)} glyphs (not in ttf: {"".join(miss) or "-"}); {params}; '
              f'size {len(b)} -> {len(nb)}')
        return 1 if miss else 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1:]) or 0)
