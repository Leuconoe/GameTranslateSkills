#!/usr/bin/env python3
"""raster_typeset.py - generic baked-text replacement for flat / pixel-art UI sprites (GameTranslateSkills shared).

Arrays are RGBA uint8 numpy (H, W, 4); boxes are (x0, y0, x1, y1), end-exclusive, in array coordinates.

Detect (-> bool mask of the source text inside roi):
  detect(a, roi, 'dev'  [, thr])   pixel differs from its row median (flat bars, stripes, wood grain, parchment)
  detect(a, roi, 'edge' [, thr])   pixel differs from the row interpolated between the roi edge columns (text-dense bars)
  detect(a, roi, 'light'[, thr])   min(R,G) >= thr (white / light text on a coloured, textured panel)
  detect(a, roi, 'dark' [, thr])   luminance < thr (dark text on a light box)
  detect(a, roi, 'alpha')          any visible pixel (stand-alone text sprite on transparency)
Erase (in place, only inside roi):
  erase(a, mask, roi, 'rowfill' [, pad])  every row of bbox(mask)+pad is re-interpolated between the pixels just left and
                                         right of it (keeps horizontal stripes / gradients exactly)
  erase(a, mask, roi, 'runfill' [, pad])  only the masked runs (mask grown by pad) of each row are interpolated
                                         between their own left/right neighbours (keeps grain between letters)
  erase(a, mask, roi, 'inpaint' [, pad])  cv2 Telea over mask dilated by pad (textured backgrounds)
  erase(a, mask, roi, 'clear')            alpha 0 over the whole roi
  erase(a, mask, roi, 'rowmedian' [, pad]) masked pixels (mask grown by pad) of each row = median RGBA of the unmasked
                                          pixels of the same row inside roi (horizontal bands / vertical gradients;
                                          give a roi wider than the mask so every row has clean samples)
  erase(a, mask, roi, 'rowclone' [, pad])  as rowmedian, but the masked run is tiled with the row's own clean pixels
                                          (those within 60 of the row median) so paper grain / noise is kept
Render (-> RGBA image, ink-tight + style margin):
  render_px(lines, font, size=12, k=2, fill, outline, bold, shadow, pitch, align)  crisp pixel font: drawn at `size`,
      thresholded at 128, 1-unit 8-neighbour outline, then NEAREST-scaled by integer k (outline = k px, like 2x art).
      fill may be a colour or a list of per-row colours (gradient sampled from the source text, stretched to each line).
  render_aa(lines, font, size, fill, stroke, stroke_w, shadow, pitch, align)  anti-aliased vector font.
  render_layers(lines, font, size, fill, outline, outline_w, glow, glow_r, glow_gain, pitch, align, tracking, vertical,
      sx, hollow)  AA text + solid outline + blurred glow halo; vertical columns (R->L); contour-only (hollow) labels.
Style sampling: sample_colors(a, mask) -> (fill, outline): mode colour of the eroded mask core / of its rim.
Row gradient:   row_colors(a, mask) -> per-row mode colour of the mask core (top -> bottom).
Place:          place(a, img, roi, anchor_box, align) -> (x, y) or raises Overflow when img does not fit in roi.

  python -I raster_typeset.py selftest
"""
import sys
from collections import Counter

import numpy as np


class Overflow(Exception):
    pass


def _roi(a, roi):
    return (0, 0, a.shape[1], a.shape[0]) if roi is None else tuple(int(v) for v in roi)


def detect(a, roi=None, how='dev', thr=None):
    x0, y0, x1, y1 = _roi(a, roi)
    s = a[y0:y1, x0:x1].astype(int)
    if how == 'dev':
        med = np.median(s, axis=1, keepdims=True)
        m = np.abs(s - med).max(2) > (thr or 40)
    elif how == 'edge':  # deviation from the row interpolated between the two roi edge columns (must be clean)
        t = np.linspace(0, 1, s.shape[1])[None, :, None]
        ref = s[:, :1] * (1 - t) + s[:, -1:] * t
        m = np.abs(s - ref).max(2) > (thr or 40)
    elif how == 'light':
        m = np.minimum(s[..., 0], s[..., 1]) >= (thr or 150)
    elif how == 'dark':
        m = (s[..., :3] @ np.array([.299, .587, .114])) < (thr or 200)
    elif how == 'alpha':
        m = s[..., 3] > 0
    else:
        raise ValueError(how)
    out = np.zeros(a.shape[:2], bool)
    out[y0:y1, x0:x1] = m
    return out


def bbox(mask):
    ys, xs = np.nonzero(mask)
    return None if len(xs) == 0 else (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def erase(a, mask, roi=None, how='rowfill', pad=2):
    import cv2
    x0, y0, x1, y1 = _roi(a, roi)
    if how == 'clear':
        a[y0:y1, x0:x1] = 0
        return
    b = bbox(mask)
    if b is None:
        return
    if how == 'rowfill':
        # the roi edge columns are the reference (caller keeps them free of text)
        bx0, by0 = max(x0 + 1, b[0] - pad), max(y0, b[1] - pad)
        bx1, by1 = min(x1 - 1, b[2] + pad), min(y1, b[3] + pad)
        n = bx1 - bx0
        for y in range(by0, by1):
            left = a[y, bx0 - 1].astype(float)
            right = a[y, bx1].astype(float)
            t = (np.arange(n) + 1) / (n + 1)
            a[y, bx0:bx1] = np.rint(left[None] * (1 - t[:, None]) + right[None] * t[:, None]).astype(np.uint8)
    elif how == 'runfill':  # 1-D inpaint: each masked run of a row (mask dilated by pad) interpolates its neighbours
        m = mask.copy()
        for _ in range(pad):
            m[:, 1:] |= m[:, :-1].copy()
            m[:, :-1] |= m[:, 1:].copy()
            m[1:] |= m[:-1].copy()
            m[:-1] |= m[1:].copy()
        for y in range(y0, y1):
            row = m[y, x0:x1]
            xs = np.flatnonzero(row)
            if not len(xs):
                continue
            starts = xs[np.r_[True, np.diff(xs) > 1]] + x0
            ends = xs[np.r_[np.diff(xs) > 1, True]] + x0 + 1
            for s, e in zip(starts, ends):
                left = a[y, s - 1].astype(float) if s > x0 else None
                right = a[y, e].astype(float) if e < x1 else None
                left = right if left is None else left
                right = left if right is None else right
                if left is None:
                    raise Overflow(f'runfill: masked row {y} spans the whole roi')
                t = (np.arange(e - s) + 1) / (e - s + 1)
                a[y, s:e] = np.rint(left[None] * (1 - t[:, None]) + right[None] * t[:, None]).astype(np.uint8)
    elif how in ('rowmedian', 'rowclone'):
        m = cv2.dilate(mask.astype(np.uint8), np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)).astype(bool) if pad else mask
        for y in range(max(y0, b[1] - pad), min(y1, b[3] + pad)):
            row = m[y, x0:x1]
            if not row.any():
                continue
            ref = a[y, x0:x1][~row]
            if not len(ref):
                raise Overflow(f'rowmedian: masked row {y} spans the whole roi')
            med = np.median(ref, 0)
            if how == 'rowclone':  # keep the grain: tile the row's own near-median pixels
                ok = ref[np.abs(ref.astype(int) - med).sum(-1) < 60]
                ref = ok if len(ok) else ref
                a[y, x0:x1][row] = ref[np.arange(int(row.sum())) % len(ref)]
            else:
                a[y, x0:x1][row] = med.round().astype(np.uint8)
    elif how == 'inpaint':
        m = cv2.dilate(mask.astype(np.uint8), np.ones((2 * pad + 1, 2 * pad + 1), np.uint8))
        lim = np.zeros_like(m)
        lim[y0:y1, x0:x1] = 1
        m &= lim
        rgb = cv2.inpaint(np.ascontiguousarray(a[..., :3]), m, 4, cv2.INPAINT_TELEA)
        al = cv2.inpaint(np.ascontiguousarray(a[..., 3]), m, 4, cv2.INPAINT_TELEA)
        sel = m.astype(bool)
        a[sel, :3] = rgb[sel]
        a[sel, 3] = al[sel]
    else:
        raise ValueError(how)


def _mode(px):
    return Counter(map(tuple, px.tolist())).most_common(1)[0][0] if len(px) else None


def sample_colors(a, mask):
    import cv2
    core = cv2.erode(mask.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    rim = mask & ~core
    fill = _mode(a[core]) or _mode(a[mask])
    rim_px = a[rim]
    rim_px = rim_px[np.abs(rim_px.astype(int) - np.array(fill)).max(1) > 30] if fill is not None else rim_px
    return fill, _mode(rim_px)


def row_colors(a, mask, fill_like=None, tol=60):
    """per-row mode colour of mask pixels (optionally only those near fill_like), top -> bottom; empty rows skipped"""
    out = []
    for y in range(a.shape[0]):
        px = a[y][mask[y]]
        if fill_like is not None and len(px):
            px = px[np.abs(px[:, :3].astype(int) - np.array(fill_like[:3])).max(1) <= tol]
        if len(px):
            out.append(_mode(px))
    return out


def _font(path, size):
    """path or 'path#Bold' (named instance) / 'path#700' (axis values, comma-separated) for variable fonts"""
    from PIL import ImageFont
    path, _, var = str(path).partition('#')
    f = ImageFont.truetype(path, size)
    if var:
        if var.replace(',', '').replace('.', '').isdigit():
            f.set_variation_by_axes([float(v) for v in var.split(',')])
        else:
            f.set_variation_by_name(var)
    return f


def _line_mask(font, text, size):
    from PIL import Image, ImageDraw
    w = int(font.getlength(text)) + size
    im = Image.new('L', (max(w, 1), size * 2))
    ImageDraw.Draw(im).text((size // 2, size // 2), text, font=font, fill=255)
    return np.array(im) >= 128, size // 2


def _apply_fill(rgba, m, fill, top, h):
    if isinstance(fill, list):
        for i in range(h):
            rows = m[top + i]
            if rows.any():
                rgba[top + i][rows] = fill[min(len(fill) - 1, i * len(fill) // max(h, 1))]
    else:
        rgba[m] = fill


def render_px(lines, font, size=12, k=2, fill=(255, 255, 255, 255), outline=None, bold=0, shadow=None, pitch=None,
              align='c'):
    """pixel text; returns RGBA (ink-tight incl. outline/shadow). pitch is in output pixels (default glyph+outline)."""
    import cv2
    f = _font(font, size)
    masks = []
    for t in lines:
        m, _ = _line_mask(f, t, size) if t else (np.zeros((size * 2, size), bool), 0)
        for _ in range(bold):
            m = m | np.roll(m, 1, axis=1)
        masks.append(m)
    asc = min((bbox(m)[1] for m in masks if m.any()), default=0)
    desc = max((bbox(m)[3] for m in masks if m.any()), default=1)
    gh = desc - asc
    o = 1 if outline else 0
    sx, sy = (shadow[0], shadow[1]) if shadow else (0, 0)
    step = max(1, round(pitch / k)) if pitch else gh + 2 * o
    widths = [(bbox(m)[2] - bbox(m)[0]) if m.any() else 0 for m in masks]
    W = max(widths) + 2 * o + abs(sx)
    H = step * (len(lines) - 1) + gh + 2 * o + abs(sy)
    fm = np.zeros((H, W), bool)
    for i, m in enumerate(masks):
        if not m.any():
            continue
        b = bbox(m)
        x = {'c': (max(widths) - widths[i]) // 2, 'l': 0, 'r': max(widths) - widths[i]}[align] + o
        y = i * step + o
        fm[y:y + gh, x:x + widths[i]] |= m[asc:desc, b[0]:b[2]]
    om = cv2.dilate(fm.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) if o else fm
    rgba = np.zeros((H, W, 4), np.uint8)
    if shadow:
        sm = np.roll(np.roll(om, sy, 0), sx, 1)
        rgba[sm] = shadow[2]
    if outline:
        rgba[om & ~fm] = outline
    per_line = isinstance(fill, list) and fill and isinstance(fill[0], list)
    for i in range(len(lines)):
        _apply_fill(rgba, fm, fill[min(i, len(fill) - 1)] if per_line else fill, i * step + o, gh)
    return np.repeat(np.repeat(rgba, k, 0), k, 1)


def render_aa(lines, font, size, fill=(255, 255, 255, 255), stroke=None, stroke_w=0, shadow=None, pitch=None,
              align='l'):
    from PIL import Image, ImageDraw
    f = _font(font, size)
    pitch = pitch or round(size * 1.45)
    sw = stroke_w if stroke else 0
    sx, sy = (shadow[0], shadow[1]) if shadow else (0, 0)
    W = int(max(f.getlength(t) for t in lines)) + 2 * sw + abs(sx) + 4
    H = pitch * (len(lines) - 1) + size * 2 + 2 * sw + abs(sy)
    im = Image.new('RGBA', (W, H))
    d = ImageDraw.Draw(im)
    for i, t in enumerate(lines):
        x = {'l': 0, 'c': (W - 4 - 2 * sw - abs(sx) - f.getlength(t)) / 2}[align] + sw
        y = i * pitch + sw
        if shadow:
            d.text((x + sx, y + sy), t, font=f, fill=shadow[2], stroke_width=sw, stroke_fill=shadow[2])
        d.text((x, y), t, font=f, fill=fill, stroke_width=sw, stroke_fill=stroke)
    a = np.array(im)
    b = bbox(a[..., 3] > 0)
    return a[b[1]:b[3], b[0]:b[2]] if b else a[:1, :1]


def render_layers(lines, font, size, fill=(255, 255, 255, 255), outline=None, outline_w=0, glow=None, glow_r=0,
                  glow_gain=1.0, pitch=None, align='c', tracking=0, vertical=False, sx=1.0, hollow=False):
    """anti-aliased text with a solid soft-edged outline and an optional blurred glow beyond it (halo labels).
    tracking = extra px between glyphs; vertical = one glyph per row, columns right-to-left (lines = columns);
    sx = horizontal squeeze applied to the glyph run; hollow = outline only (glyph body knocked out, e.g. inactive
    menu labels drawn as contours).  Returns ink-tight RGBA."""
    import cv2
    from PIL import Image, ImageDraw
    f = _font(font, size)
    pitch = pitch or round(size * (1.15 if vertical else 1.45))
    pad = outline_w + 3 * glow_r + 4
    if vertical:  # each line is a column; glyphs centred horizontally on the column axis
        step = size + tracking

        def col_h(t):  # a space advances half a cell
            return sum(step // 2 if c == ' ' else step for c in t)
        W, H = pitch * (len(lines) - 1) + size + 2 * pad, max(col_h(t) for t in lines) + size // 2 + 2 * pad
        im = Image.new('L', (W, H))
        d = ImageDraw.Draw(im)
        for i, t in enumerate(lines):
            cx = W - pad - size / 2 - i * pitch
            y = pad
            for ch in t:
                if ch != ' ':
                    d.text((cx - f.getlength(ch) / 2, y), ch, font=f, fill=255)
                y += step // 2 if ch == ' ' else step
    else:
        def run_w(t):
            return sum(f.getlength(c) for c in t) + tracking * max(len(t) - 1, 0)
        Wt = max(run_w(t) for t in lines)
        W, H = int(Wt) + 2 * pad + 2, pitch * (len(lines) - 1) + size * 2 + 2 * pad
        im = Image.new('L', (W, H))
        d = ImageDraw.Draw(im)
        for i, t in enumerate(lines):
            x = pad + {'l': 0, 'c': (Wt - run_w(t)) / 2, 'r': Wt - run_w(t)}[align]
            for c in t:
                d.text((x, pad + i * pitch), c, font=f, fill=255)
                x += f.getlength(c) + tracking
    m = np.array(im).astype(np.float32) / 255
    if sx != 1.0:
        m = cv2.resize(m, (max(1, round(m.shape[1] * sx)), m.shape[0]), interpolation=cv2.INTER_AREA)
    o = m
    if outline is not None and outline_w > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * outline_w + 1, 2 * outline_w + 1))
        o = np.maximum(cv2.dilate(m, k), m)
    g = None
    if glow is not None and glow_r > 0:
        g = np.clip(cv2.GaussianBlur(o, (0, 0), glow_r) * glow_gain, 0, 1)
    out = np.zeros(m.shape + (4,), np.float32)

    def over(col, a):
        col = np.array(col, np.float32)
        sa = a * col[3] / 255
        da = out[..., 3:4] / 255
        oa = sa[..., None] + da * (1 - sa[..., None])
        out[..., :3] = (col[:3] * sa[..., None] + out[..., :3] * da * (1 - sa[..., None])) / np.maximum(oa, 1e-6)
        out[..., 3:4] = oa * 255
    if g is not None:
        over(glow, g)
    if outline is not None and outline_w > 0:
        over(outline, o)
    if hollow:
        out[..., 3] *= 1 - m
    else:
        over(fill, m)
    a = np.rint(out).astype(np.uint8)
    b = bbox(a[..., 3] > 0)
    return a[b[1]:b[3], b[0]:b[2]] if b else a[:1, :1]


def place(a, img, roi, anchor, align='c', valign='c'):
    """alpha-composite img into a so it is centred (or left/right-aligned) on anchor box; must stay inside roi"""
    x0, y0, x1, y1 = _roi(a, roi)
    h, w = img.shape[:2]
    ax0, ay0, ax1, ay1 = anchor
    x = {'c': (ax0 + ax1 - w) // 2, 'l': ax0, 'r': ax1 - w}[align]
    y = {'c': (ay0 + ay1 - h) // 2, 't': ay0, 'b': ay1 - h}[valign]
    x = min(max(x, x0), x1 - w)
    y = min(max(y, y0), y1 - h)
    if x < x0 or y < y0 or w > x1 - x0 or h > y1 - y0:
        raise Overflow(f'{w}x{h} does not fit roi {(x0, y0, x1, y1)}')
    dst = a[y:y + h, x:x + w].astype(float)
    sa = img[..., 3:4].astype(float) / 255
    da = dst[..., 3:4] / 255
    oa = sa + da * (1 - sa)
    rgb = (img[..., :3] * sa + dst[..., :3] * da * (1 - sa)) / np.maximum(oa, 1e-6)
    rgb = np.where(oa > 0, rgb, dst[..., :3])  # fully transparent stays as it was (no black fringe under filtering)
    a[y:y + h, x:x + w] = np.dstack([np.rint(rgb), np.rint(oa * 255)]).astype(np.uint8)
    return x, y


def selftest():
    a = np.zeros((20, 60, 4), np.uint8)
    a[:, :, :3] = np.arange(20, dtype=np.uint8)[:, None, None] * 10
    a[..., 3] = 255
    src = a.copy()
    a[5:15, 20:40] = (255, 255, 255, 255)
    m = detect(a, (2, 2, 58, 18), 'dev')
    assert bbox(m) == (20, 5, 40, 15), bbox(m)
    erase(a, m, (2, 2, 58, 18), 'rowfill')
    assert (a == src).all(), 'rowfill must restore horizontal stripes exactly'
    a[5:15, 20:40] = (255, 255, 255, 255); a[7, 50] = (0, 0, 0, 255)  # one outlier sample must not leak in
    erase(a, m, (2, 2, 58, 18), 'rowmedian', 0)
    a[7, 50] = src[7, 50]
    assert (a == src).all(), 'rowmedian must restore horizontal stripes exactly'
    a[5:15, 20:40] = (255, 255, 255, 255); a[7, 50] = (0, 0, 0, 255)
    erase(a, m, (2, 2, 58, 18), 'rowclone', 0)
    a[7, 50] = src[7, 50]
    assert (a == src).all(), 'rowclone must restore flat rows exactly (outlier samples skipped)'
    t = np.zeros((4, 4, 4), np.uint8)
    t[..., :3] = 255  # white RGB under alpha 0 (sprite padding) must survive compositing an empty patch
    place(t, np.zeros((2, 2, 4), np.uint8), None, (0, 0, 4, 4))
    assert (t[..., :3] == 255).all()
    import os
    fonts = [p for p in (os.environ.get('GT_TEST_FONT'), 'E:/NSW/_tools/_fonts/Galmuri11.ttf') if p and os.path.exists(p)]
    if fonts:
        img = render_px(['가'], fonts[0], 12, 2, outline=(0, 0, 0, 255))
        assert img.shape[0] % 2 == 0 and set(np.unique(img[..., 3])) <= {0, 255}
        b = np.zeros((40, 40, 4), np.uint8)
        place(b, img, None, (0, 0, 40, 40))
        try:
            place(b, img, (0, 0, 10, 10), (0, 0, 10, 10))
            raise AssertionError('overflow not raised')
        except Overflow:
            pass
        lay = render_layers(['가나'], fonts[0], 24, (20, 20, 20, 255), (240, 240, 240, 255), 3, (0, 255, 255, 255), 3)
        plain = render_layers(['가나'], fonts[0], 24)
        assert lay.shape[0] > plain.shape[0] and lay.shape[1] > plain.shape[1]  # outline + glow widen the ink box
        assert lay[..., 3].max() == 255 and (lay[..., 3] < 255).any()
        vert = render_layers(['가나다'], fonts[0], 24, vertical=True)
        assert vert.shape[0] > 2 * vert.shape[1], vert.shape  # one column of three glyphs
        hol = render_layers(['가'], fonts[0], 24, outline=(20, 20, 20, 255), outline_w=2, hollow=True)
        sol = render_layers(['가'], fonts[0], 24, outline=(20, 20, 20, 255), outline_w=2)
        assert hol.shape == sol.shape and hol[..., 3].sum() < sol[..., 3].sum()  # body knocked out
    vf = 'E:/NSW/_tools/_fonts/NotoSerifKR[wght].ttf'
    if os.path.exists(vf):  # variable-font instance selection: Bold carries more ink than the default ExtraLight
        ink = [int(render_aa(['가나'], vf + v, 40)[..., 3].sum()) for v in ('', '#Bold', '#700')]
        assert ink[1] > ink[0] * 1.3 and ink[1] == ink[2], ink
    print('selftest ok')


if __name__ == '__main__':
    {'selftest': selftest}[sys.argv[1]]()
