#!/usr/bin/env python3
"""mages_image.py - typeset Korean into loose MAGES. RomFS images (system/*.png, manual/*.png, bg/*.webp).

  python -I mages_image.py render -p <_work/TID> [--spec TSV] [--out DIR]   spec rows -> DIR/romfs/<rel> (+compare/)
  python -I mages_image.py verify -p <_work/TID> [--spec TSV] [--out DIR]   re-decode: canvas/mode same, pixels outside
                                                                            the row boxes (+ stroke margin) exact
  python -I mages_image.py noop   -p <_work/TID> [--spec TSV]               codec gate: decode -> encode -> decode
                                                                            pixel-identical, same mode, per target file
  python -I mages_image.py selftest

MAGES. images are plain files registered by name in `<dir>.cls` (no archive, no atlas table): replacing a file with the
same name, canvas and mode is the whole import. PNG keeps its mode (RGBA/RGB); a lossy `.webp` is re-encoded lossless
(VP8L) so untouched pixels stay exact.

Spec (default 30_translation/image_translation/IMAGE_TEXT_INVENTORY.tsv), one row per text region; only rows whose
`status` starts with `typeset` or equals `patch` are rendered, the rest is inventory:
  key file box mode ja ko font size fill bands tbox align sx thr dilate erase donor status notes
  file = romfs-relative path; box = x,y,w,h; font = path relative to <P>/20_reference/fonts.
  mode badge|page|rect|sticker|patch|recomp = the shared Unity typesetter (engines/unity/tools/unity_image.apply_row);
  mode clone = text on a horizontally repeating plate (gradient + hatch guide bars, ruled paper): the lettering mask
  (plate-colour difference > thr, grown by dilate) is refilled from the same rows `donor` px to the side (the offset
  is refined +-16 px by the SSD of the unmasked pixels), then `ko` is drawn with `fill`/`bands` (fitted when empty).
  donor `pN` = periodic plate inside the box (hatch, dotted paper): each masked pixel takes the nearest unmasked pixel
  k*N columns away in the same row (N refined +-3); leftovers are inpainted.
  Large `size` (e.g. 2x box height) lets the fit pick the size whose ink fills the box height.
  Optional `rot` = degrees counter-clockwise for tilted labels (stickers, tape): the text is fitted into the unrotated
  frame `tbox` (w x h, centred on the tbox centre; default = box), rotated, and clipped to `box`.
  mode tilt = label on a level or turned plate: `tbox` = cx,cy,w,h of the plate-interior frame (absolute coords),
  `rot` = degrees ccw, `box` = frame_box() of that frame. Only pixels inside the turned frame change (erase by the
  frame-rim plate colour, flat fill or inpaint; text fitted, turned and clipped to the frame). erase=opaque = brush or
  tape plate on transparency: only pixels with alpha >= 128 are erased, filled with the median RGBA of the opaque rim
  pixels (inpainting would pull the transparent surround in), so the ragged edge and surround are never repainted.
  Inline runs (clone/tilt `ko`, one line): '{#rrggbb|text}' recolours a run, '{#rrggbb*1.3|text}' also scales it;
  runs share one baseline and the row's outline `bands` (coloured names / larger key words inside a body line).
  align=vertical (any drawing mode, also tilt/rot): `ko` is set top->bottom in columns right->left (draw_vflow:
  word-wrapped, largest size <= `size` that fits; brackets/dashes/ellipsis turned, 、。,. to the cell's upper right).
  mode grid = one column/row of manuscript-paper cells (genkō-yōshi/원고지): `tbox` = 'v,cx,y0,pitch' (or
  'h,x0,cy,pitch'), `ko` = one unit per cell ('[..]' = one cell, ' ' = empty); only untinted ink is erased, so the
  ruled grid survives; cells may lie outside the canvas (crops of a larger sheet share one layout).
  Archive entries: `file` = `<archive>.mpk/<entry>` (e.g. manual.mpk/sw1_oreg_dlm1.png) reads the entry from the RomFS
  archive; render writes the rebuilt archive (tools/mages_mpk.replace: same keys, order, alignment) to romfs/<archive>.
"""
import argparse
import csv
import functools
import hashlib
import io
import json
import os
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'unity' / 'tools'))
import unity_image as UI  # noqa: E402  (apply_row / draw_text / fit_bands / badge_mask / hexc / parse_bands)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mages_mpk as MPK  # noqa: E402

COLS = 'key file box mode ja ko font size fill bands tbox align sx thr dilate erase donor status notes'.split()  # + rot
MARGIN = 2  # px allowed around a box beyond the stroke width (text pad of draw_text)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def rows(spec):
    with open(spec, encoding='utf-8', newline='') as f:
        return [{k: (v or '').strip() for k, v in r.items()} for r in csv.DictReader(f, delimiter='\t')]


def active(r):
    return r['status'].startswith('typeset') or r['status'] == 'patch'


def split_arc(rel):
    """'manual.mpk/x.png' -> ('manual.mpk', 'x.png'); loose file -> (None, rel)"""
    i = rel.lower().find('.mpk/')
    return (rel[:i + 4], rel[i + 5:]) if i >= 0 else (None, rel)


def src_bytes(root, rel):
    arc, ent = split_arc(rel)
    return MPK.read((Path(root) / arc).read_bytes(), ent) if arc else (Path(root) / rel).read_bytes()


def load(path):
    if not isinstance(path, (bytes, bytearray)):
        path = Path(path).read_bytes()
    return decode(path)


SPAN = re.compile(r'\{(#[0-9a-fA-F]{6})(?:\*([0-9.]+))?\|([^}]*)\}')


def spans(text, fill):
    """`ko` inline runs: '{#rrggbb|text}' recolours a run, '{#rrggbb*1.3|text}' also scales it; plain text = fill"""
    out, i = [], 0
    for m in SPAN.finditer(text):
        if m.start() > i:
            out.append((text[i:m.start()], fill, 1.0))
        out.append((m.group(3), UI.hexc(m.group(1)), float(m.group(2) or 1)))
        i = m.end()
    if i < len(text):
        out.append((text[i:], fill, 1.0))
    return out


def draw_rich(canvas, box, text, font_path, fill, bands, size0=None, align='center', sx=1.0):
    """one-line UI.draw_text with coloured/scaled runs on a common baseline (same fit, ink centring and paste)"""
    from PIL import ImageDraw, ImageFont
    x, y, w, h = box
    SS = 4
    sw = sum(b[1] for b in bands)
    runs = spans(text, fill)
    for s in range((size0 or h) * SS, 5 * SS, -1):
        fs = [ImageFont.truetype(font_path, max(6, round(s * k))) for _, _, k in runs]
        bbs = [f.getbbox(t, stroke_width=sw * SS, anchor='ls') for f, (t, _, _) in zip(fs, runs)]
        adv = [f.getlength(t) for f, (t, _, _) in zip(fs, runs)]
        width = sum(adv) + 2 * sw * SS
        top, bot = min(b[1] for b in bbs), max(b[3] for b in bbs)
        if width <= (w - 2) * SS / sx and bot - top <= (h - 2) * SS:
            break
    pad = sw
    L = Image.new('RGBA', (int(w * SS / sx) + 2 * pad * SS, h * SS + 2 * pad * SS), (0, 0, 0, 0))
    dr = ImageDraw.Draw(L)
    x0 = (L.width - width) / 2 + sw * SS if align == 'center' else 2 * sw * SS
    base = (L.height - (bot - top)) / 2 - top
    for layer in range(len(bands) + 1):  # all outlines first, then all fills: a run never covers its neighbour
        cx = x0
        for f, (t, col, _), a in zip(fs, runs, adv):
            if layer < len(bands):
                c, rem = bands[layer][0], sum(b[1] for b in bands[layer:])
                dr.text((cx, base), t, font=f, fill=c + (255,), anchor='ls', stroke_width=rem * SS,
                        stroke_fill=c + (255,))
            else:
                dr.text((cx, base), t, font=f, fill=col + (255,), anchor='ls')
            cx += a
    al = np.asarray(L)[:, :, 3]
    ys = np.where(al.max(axis=1) > 0)[0]
    if len(ys):
        L = Image.fromarray(np.roll(np.asarray(L), (L.height - (ys[-1] + ys[0])) // 2, axis=0))
    L = L.resize((max(1, round(L.width / SS * sx)), L.height // SS), Image.LANCZOS)
    tmp = Image.new('RGBA', (canvas.shape[1], canvas.shape[0]), (0, 0, 0, 0))
    tmp.paste(L, (x + (w - L.width) // 2, y - pad))
    canvas[:] = np.asarray(Image.alpha_composite(Image.fromarray(canvas), tmp))


def draw_any(canvas, box, text, font_path, fill, bands, size0=None, align='center', sx=1.0):
    f = draw_rich if SPAN.search(text) else UI.draw_text
    f(canvas, box, text, font_path, fill, bands, size0, align, sx)


def draw_rot(orig_draw, clip, rot):
    """draw_text replacement for a `rot` row: fit into the unrotated frame tb, rotate ccw, alpha-over clipped to clip"""
    def draw(canvas, tb, text, font, fill, bands, size0=None, align='center', sx=1.0):
        x, y, w, h = tb
        m = sum(b[1] for b in bands) + 4
        L = np.zeros((h + 2 * m, w + 2 * m, 4), np.uint8)
        orig_draw(L, (m, m, w, h), text, font, fill, bands, size0, align, sx)
        R = Image.fromarray(L).rotate(rot, resample=Image.BICUBIC, expand=True)
        cx, cy = x + w / 2, y + h / 2
        px, py = int(round(cx - R.width / 2)), int(round(cy - R.height / 2))
        lay = Image.new('RGBA', (canvas.shape[1], canvas.shape[0]), (0, 0, 0, 0))
        lay.paste(R, (px, py))
        la = np.asarray(lay).copy()
        if isinstance(clip, np.ndarray):
            keep = clip
        else:
            bx, by, bw, bh = clip
            keep = np.zeros(la.shape[:2], bool)
            keep[by:by + bh, bx:bx + bw] = True
        la[~keep] = 0
        canvas[:] = np.asarray(Image.alpha_composite(Image.fromarray(canvas), Image.fromarray(la)))
    return draw


def frame_poly(cx, cy, w, h, rot):
    """corners of a w x h frame centred on (cx, cy), turned `rot` degrees counter-clockwise (image y down)"""
    t = np.radians(rot)
    c, s = np.cos(t), np.sin(t)
    pts = []
    for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        pts.append((cx + dx * c + dy * s, cy - dx * s + dy * c))
    return np.array(pts)


def frame_box(cx, cy, w, h, rot, pad=2):
    """axis-aligned box (x, y, w, h) holding the turned frame (+pad) - the spec `box` of a tilt row"""
    p = frame_poly(cx, cy, w, h, rot)
    x0, y0 = np.floor(p.min(axis=0)).astype(int) - pad
    x1, y1 = np.ceil(p.max(axis=0)).astype(int) + pad
    return int(x0), int(y0), int(x1 - x0), int(y1 - y0)


def tilt(a, r, box, font):
    """mode tilt: a label on a plate, level or turned. `tbox` = cx,cy,w,h of the plate-interior frame (absolute),
    `rot` = degrees ccw. Only pixels inside the turned frame are touched: lettering = frame pixels differing from the
    frame-rim plate colour by > thr (grown by dilate, kept inside the frame); flat plate -> plate colour, textured
    plate (or erase=inpaint) -> inpaint; `ko` is fitted into the frame, turned and clipped to the frame."""
    import cv2
    cx, cy, fw, fh = (float(v) for v in r['tbox'].split(','))
    rot = float(r.get('rot') or 0)
    F = np.zeros(a.shape[:2], np.uint8)
    cv2.fillPoly(F, [np.round(frame_poly(cx, cy, fw, fh, rot)).astype(np.int32)], 1)
    rim = F.astype(bool) & ~cv2.erode(F, np.ones((3, 3), np.uint8)).astype(bool)
    Fb = F.astype(bool)
    op = r.get('erase') == 'opaque'  # brush/tape plate on transparency: touch opaque pixels only, keep alpha
    solid = a[:, :, 3] >= 128 if op else np.ones(a.shape[:2], bool)
    plate = np.median(a[rim & solid].astype(int), axis=0)
    d = np.abs(a.astype(int) - plate).max(axis=2)
    m = ((d > int(r['thr'] or 48)) & Fb & solid).astype(np.uint8)
    dl = int(r['dilate'] or 1)
    M = cv2.dilate(m, np.ones((2 * dl + 1, 2 * dl + 1), np.uint8)).astype(bool) & Fb & solid
    x, y, w, h = box
    sub = a[y:y + h, x:x + w]
    Ms = M[y:y + h, x:x + w]
    fill, bands = UI.fit_bands(sub, Ms)
    flat = (d[Fb & ~M & solid] < 24).mean() > 0.97 if (Fb & ~M & solid).any() else True
    if op or (r.get('erase') != 'inpaint' and flat):
        sub[Ms] = plate.astype(np.uint8)
    else:
        m8 = Ms.astype(np.uint8)
        for c in range(4):  # alpha too: lettering is often more opaque than a translucent brush plate
            ch = cv2.inpaint(np.ascontiguousarray(sub[:, :, c]), m8, 3, cv2.INPAINT_TELEA)
            sub[:, :, c][Ms] = ch[Ms]
    if r['fill']:
        fill = UI.hexc(r['fill'])
    if r['bands']:
        bands = UI.parse_bands(r['bands'])
    if r['ko']:
        tw, th = int(round(fw)), int(round(fh))
        draw_rot(draw_vflow if r.get('align') == 'vertical' else draw_any, Fb, rot)(a,(int(round(cx - tw / 2)), int(round(cy - th / 2)), tw, th), r['ko'], font,
                                        fill, bands, int(r['size']) if r['size'] else None, r['align'] or 'center',
                                        float(r['sx'] or 1.0))
    return dict(fill='#%02x%02x%02x' % fill, bands=UI.fmt_bands(bands), cleared=int(M.sum()), plate='#%02x%02x%02x'
                % tuple(int(v) for v in plate[:3]), flat=bool(flat))


VROT = set('「」『』（）()【】〈〉《》［］[]～~ー―─…‥-=＝<>')  # vertical text: turned 90° clockwise
VPUNCT = set('、。，．,.')  # vertical text: upper right of the cell
SMALL = VPUNCT  # half-height units in a vertical flow


def vunits(text):
    """vertical-text units: one character each; '[..]' = several characters in one cell ('[10]', '[다.]')"""
    out, i = [], 0
    while i < len(text):
        if text[i] == '[' and ']' in text[i + 1:]:
            j = text.index(']', i + 1)
            out.append(text[i + 1:j])
            i = j + 1
        else:
            out.append(text[i])
            i += 1
    return out


@functools.lru_cache(maxsize=4096)
def _vglyph(unit, font_path, size, fill, cell):
    return vglyph_(unit, font_path, size, fill, cell)


def vglyph(unit, font_path, size, fill, cell=None):
    """cached vglyph_ (crops of one sheet repeat every glyph)"""
    t = _vglyph(unit, font_path, float(size), tuple(int(v) for v in fill), None if cell is None else float(cell))
    return t


def vglyph_(unit, font_path, size, fill, cell=None):
    """one vertical-text cell as an RGBA ndarray (cell x cell, default 1.25 x size): upright glyph centred by ink,
    VROT characters turned 90° cw, VPUNCT moved to the upper right, an ASCII group ('10', 'OK') set side by side
    (tate-chu-yoko, squeezed to the cell), other groups ('다.') = each character by its own rule in the same cell."""
    from PIL import ImageDraw, ImageFont
    SS = 4
    c = int(round((cell or size * 1.25) * SS))
    paths = font_path.split('|')  # 'hand.ttf|fallback.ttf': fallbacks (same folder) for glyphs the first font lacks
    fonts = [ImageFont.truetype(p if i == 0 or os.path.isabs(p) else os.path.join(os.path.dirname(paths[0]), p),
                                max(6, int(round(size * SS)))) for i, p in enumerate(paths)]
    out = Image.new('RGBA', (c, c), (0, 0, 0, 0))

    def ink(t):
        f = next((g for g in fonts if g.getmask(t).getbbox()), fonts[0])
        L = Image.new('RGBA', (c * 2, c * 2), (0, 0, 0, 0))
        ImageDraw.Draw(L).text((c, c), t, font=f, fill=tuple(fill) + (255,), anchor='mm')
        bb = L.getbbox()
        return L.crop(bb) if bb else None

    parts = [unit] if (len(unit) > 1 and unit.isascii() and unit.strip()) else list(unit)
    for t in parts:
        if not t.strip():
            continue
        g = ink(t)
        if g is None:
            continue
        if t in VROT:
            g = g.rotate(-90, expand=True)
        if len(t) > 1 and g.width > c * 0.9:  # tate-chu-yoko group squeezed into the cell
            g = g.resize((int(c * 0.9), g.height), Image.LANCZOS)
        if t in VPUNCT:
            x, y = int(c * 0.72 - g.width / 2), int(c * 0.22 - g.height / 2)
        else:
            x, y = (c - g.width) // 2, (c - g.height) // 2
        out.alpha_composite(g, (max(0, x), max(0, y)))
    o = out.resize((c // SS, c // SS), Image.LANCZOS)
    return np.asarray(o)


def paste_clip(canvas, tile, x, y, clip):
    """alpha-over an RGBA tile at (x, y) onto canvas, only inside the clip box (x, y, w, h) (works on the overlap)"""
    H, W = canvas.shape[:2]
    th, tw = tile.shape[:2]
    bx, by, bw, bh = clip
    x0, y0 = max(0, x, bx), max(0, y, by)
    x1, y1 = min(W, x + tw, bx + bw), min(H, y + th, by + bh)
    if x1 <= x0 or y1 <= y0:
        return
    dst = Image.fromarray(np.ascontiguousarray(canvas[y0:y1, x0:x1]))
    src = Image.fromarray(np.ascontiguousarray(tile[y0 - y:y1 - y, x0 - x:x1 - x]))
    canvas[y0:y1, x0:x1] = np.asarray(Image.alpha_composite(dst, src))


def grid(a, r, box, font):
    """mode grid: one column (or row) of manuscript-paper cells (genkō-yōshi / 원고지): one unit per cell.
    `tbox` = 'v,cx,y0,pitch' (vertical: cell centre x, top of the first cell, cell pitch; absolute, may lie outside the
    canvas, e.g. a crop of a larger sheet) or 'h,x0,cy,pitch'. `ko` = vunits ('[..]' = one cell, ' ' = empty cell).
    Erase: ink = pixels differing from white paper by > thr that are not tinted grid lines (g/r/b excess <= 15),
    grown by `dilate` (grid-line pixels never), refilled with the paper colour. Units are drawn by vglyph, `size` =
    glyph px (default 0.6 x pitch), centred on the cell, clipped to `box`."""
    import cv2
    x, y, w, h = box
    sub = a[y:y + h, x:x + w]
    rgb = sub[:, :, :3].astype(int)
    tint = (rgb.max(axis=2) - np.sort(rgb, axis=2)[:, :, 1]) > 15  # grid lines (green/red/blue rulings)
    ink = ((255 - rgb).max(axis=2) > int(r['thr'] or 48)) & ~tint
    dl = int(r['dilate'] or 1)
    M = cv2.dilate(ink.astype(np.uint8), np.ones((2 * dl + 1, 2 * dl + 1), np.uint8)).astype(bool) & ~tint
    paper = np.median(sub[~M & ~tint].astype(int), axis=0) if (~M & ~tint).any() else np.array([255] * 4)
    fill, _ = UI.fit_bands(sub, ink) if ink.any() else ((0, 0, 0), [])
    sub[M] = paper.astype(np.uint8)
    if r['fill']:
        fill = UI.hexc(r['fill'])
    d, p0, p1, pitch = r['tbox'].split(',')
    p0, p1, pitch = float(p0), float(p1), float(pitch)
    size = float(r['size']) if r['size'] else pitch * 0.6
    for k, u in enumerate(vunits(r['ko'])):
        if not u.strip():
            continue
        t = vglyph(u, font, size, fill, cell=pitch)
        cx, cy = (p0, p1 + (k + 0.5) * pitch) if d == 'v' else (p0 + (k + 0.5) * pitch, p1)
        paste_clip(a, t, int(round(cx - t.shape[1] / 2)), int(round(cy - t.shape[0] / 2)), box)
    return dict(fill='#%02x%02x%02x' % tuple(fill), bands='none', cleared=int(M.sum()),
                plate='#%02x%02x%02x' % tuple(int(v) for v in paper[:3]))


def vflow(text, size, h):
    """word-wrapped vertical columns for draw_vflow: [[(unit, y_offset_in_cells)]], or None when a word is taller
    than a column (caller shrinks). Space = half cell; VPUNCT = half-height unit; a word that does not fit moves to
    the next column."""
    rows = h / size
    cols, cur, y = [], [], 0.0
    for wd in text.split(' '):
        us = vunits(wd)
        hs = [0.5 if u in SMALL else 1.0 for u in us]
        need = sum(hs)
        if need > rows:
            return None
        if cur and y + (0.5 if cur else 0) + need > rows + 1e-6:
            cols.append(cur)
            cur, y = [], 0.0
        elif cur:
            y += 0.5
        for u, hh in zip(us, hs):
            cur.append((u, y, hh))
            y += hh
    if cur:
        cols.append(cur)
    return cols


def draw_vflow(canvas, box, text, font_path, fill, bands, size0=None, align='vertical', sx=1.0):
    """vertical text block in box: columns right->left, top aligned; the largest size <= size0 (default w/2) whose
    word-wrapped columns fit (column pitch 1.3 x size). Same signature as draw_text, so a `rot` row can turn it."""
    x, y, w, h = box
    s = float(size0 or w / 2)
    while s >= 6:
        cols = vflow(text, s, h)
        if cols and len(cols) * 1.3 * s - 0.3 * s <= w:
            break
        s -= 0.5
    else:
        raise SystemExit(f'vertical text does not fit {box}: {text}')
    for ci, col in enumerate(cols):
        cx = x + w - 0.5 * s - ci * 1.3 * s
        for u, yo, hh in col:
            t = vglyph(u, font_path, s, fill, cell=s * 1.25)
            cy = y + (yo + hh / 2) * s if hh == 1.0 else y + yo * s + 0.25 * s * 1.25
            paste_clip(canvas, t, int(round(cx - t.shape[1] / 2)), int(round(cy - t.shape[0] / 2)), box)


def encode(a, mode, rel):
    im = Image.fromarray(a)
    im = im if mode == 'RGBA' else im.convert(mode)
    b = io.BytesIO()
    if rel.lower().endswith('.webp'):
        im.save(b, 'WEBP', lossless=True, quality=100, method=4)
    else:
        im.save(b, 'PNG', compress_level=9)
    return b.getvalue()


def decode(b):
    im = Image.open(io.BytesIO(b))
    return im.mode, np.array(im.convert('RGBA'))


def box_of(s):
    return tuple(int(v) for v in s.split(','))


def stroke(r, fitted):
    if r.get('mode') in ('patch', 'logo', 'recomp'):  # pasted/recomposited art: no outline bands (log holds fit info)
        return 0
    b = r['bands'] or fitted
    return sum(int(c.split(':')[1]) for c in b.split(';')) if b and b not in ('none', '-') else 0


def periodic_fill(sub, mask, p0):
    """refill masked pixels of a horizontally periodic plate (hatch, dotted paper) from the nearest unmasked pixel
    k*p columns away in the same row (k = 1, -1, 2, -2 ...); p refined in p0+-3 by the SSD of the unmasked overlap.
    Leftovers (no unmasked partner inside the box) are inpainted. Returns (rmse, period)."""
    import cv2
    h, w = mask.shape
    s = sub.astype(int)
    best = None
    for p in range(max(2, p0 - 3), p0 + 4):
        if p >= w:
            continue
        ok = ~mask[:, p:] & ~mask[:, :-p]
        if ok.sum() < 20:
            continue
        v = float(((s[:, p:] - s[:, :-p]) ** 2)[ok].mean())
        if best is None or v < best[0]:
            best = (v, p)
    assert best, 'periodic plate: no unmasked overlap'
    p = best[1]
    left = mask.copy()
    orig = sub.copy()
    for k in [d * m for m in range(1, w // p + 1) for d in (1, -1)]:
        if not left.any():
            break
        xs = np.arange(w) + k * p
        valid = (xs >= 0) & (xs < w)
        xi = np.clip(xs, 0, w - 1)
        take = left & valid[None, :] & ~mask[:, xi]
        sub[take] = orig[:, xi][take]
        left &= ~take
    if left.any():
        m8 = left.astype(np.uint8)
        for c in range(4):
            ch = cv2.inpaint(np.ascontiguousarray(sub[:, :, c]), m8, 3, cv2.INPAINT_TELEA)
            sub[:, :, c][left] = ch[left]
    return best[0], p


def clone(a, src, r, box, font):
    x, y, w, h = box
    sub = a[y:y + h, x:x + w]
    bd = np.concatenate([sub[0], sub[-1], sub[:, 0], sub[:, -1]]).astype(int)
    bgc = np.median(bd, axis=0)
    mask = UI.badge_mask(sub, bgc, int(r['thr'] or 48), int(r['dilate'] or 2))
    fill, bands = UI.fit_bands(sub, mask)
    if r['donor'].startswith('p'):
        best = periodic_fill(sub, mask, int(r['donor'][1:]))
    else:
        dx0 = int(r['donor'])
        best = None
        for dx in range(dx0 - 16, dx0 + 17):
            if x + dx < 0 or x + dx + w > a.shape[1]:
                continue
            d = src[y:y + h, x + dx:x + dx + w].astype(int)
            v = float(((d - sub.astype(int)) ** 2)[~mask].mean())
            if best is None or v < best[0]:
                best = (v, dx)
        assert best, ('donor out of canvas', r['key'])
        sub[mask] = src[y:y + h, x + best[1]:x + best[1] + w][mask]
    if r['fill']:
        fill = UI.hexc(r['fill'])
    if r['bands']:
        bands = UI.parse_bands(r['bands'])
    tb = box
    if r['tbox']:
        dx, dy, dw, dh = box_of(r['tbox'])
        tb = (x + dx, y + dy, dw, dh)
    draw_any(a, tb, r['ko'], font, fill, bands, int(r['size']) if r['size'] else None,
             r['align'] or 'center', float(r['sx'] or 1.0))
    return dict(fill='#%02x%02x%02x' % fill, bands=UI.fmt_bands(bands), cleared=int(mask.sum()),
                donor=best[1], donor_rmse=round(best[0] ** 0.5, 2))


def ctx(a):
    p = Path(a.p).resolve()
    it = p / '30_translation' / 'image_translation'
    spec = Path(a.spec) if a.spec else it / 'IMAGE_TEXT_INVENTORY.tsv'
    out = Path(a.out) if getattr(a, 'out', None) else p / '40_build' / 'image_r1'
    return p, it, spec, out, p / '10_extract' / 'romfs_original'


def by_file(rs):
    d = {}
    for r in rs:
        if active(r):
            d.setdefault(r['file'], []).append(r)
    return d


def render(a):
    p, it, spec, out, src_root = ctx(a)
    fonts = p / '20_reference' / 'fonts'
    log = []
    arcs = {}  # archive rel -> {entry: new bytes}
    for rel, rr in by_file(rows(spec)).items():
        mode, src = load(src_bytes(src_root, rel))
        arr = src.copy()
        for r in rr:
            box = box_of(r['box'])
            orig_draw = UI.draw_text
            base_draw = draw_vflow if r.get('align') == 'vertical' else orig_draw
            UI.draw_text = base_draw
            if r.get('rot') and float(r['rot']):
                UI.draw_text = draw_rot(base_draw, box, float(r['rot']))
            try:
                if r['mode'] == 'clone':
                    res = clone(arr, src, r, box, str(fonts / r['font']))
                elif r['mode'] == 'grid':
                    res = grid(arr, r, box, str(fonts / r['font']))
                elif r['mode'] == 'tilt':
                    UI.draw_text = orig_draw  # tilt turns its own text
                    res = tilt(arr, r, box, str(fonts / r['font']))
                else:
                    rd = dict(r)
                    res = UI.apply_row(arr, rd, box, str(it), {r['font'] or 'NSR-EB': str(fonts / (r['font'] or 'x'))})
            finally:
                UI.draw_text = orig_draw
            log.append(dict(key=r['key'], file=rel, **res))
        b = encode(arr, mode, rel)
        arc, ent = split_arc(rel)
        if arc:
            arcs.setdefault(arc, {})[ent] = b
        else:
            dst = out / 'romfs' / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(b)
        cmp_dir = out / 'compare'
        cmp_dir.mkdir(parents=True, exist_ok=True)
        for r in rr:  # before/after strip per row
            x, y, w, h = box_of(r['box'])
            g = 12
            x0, y0, x1, y1 = max(0, x - g), max(0, y - g), min(src.shape[1], x + w + g), min(src.shape[0], y + h + g)
            pair = np.concatenate([src[y0:y1, x0:x1], np.full((4, x1 - x0, 4), (255, 0, 255, 255), np.uint8),
                                   arr[y0:y1, x0:x1]], axis=0)
            Image.fromarray(pair).save(cmp_dir / (r['key'] + '.png'))
        print(rel, len(rr), sha(b)[:16])
    for arc, new in arcs.items():
        ab = MPK.replace((src_root / arc).read_bytes(), new)
        dst = out / 'romfs' / arc
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(ab)
        print(arc, 'entries replaced', len(new), sha(ab)[:16])
    (out / 'render_log.json').write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding='utf-8')


def verify(a):
    p, it, spec, out, src_root = ctx(a)
    rs = rows(spec)
    log = {d['key']: d for d in json.loads((out / 'render_log.json').read_text(encoding='utf-8'))}
    bad, report = 0, []
    files = by_file(rs)
    for arc in sorted({split_arc(rel)[0] for rel in files} - {None}):  # archive: same keys/order, others exact
        sb, ob = (src_root / arc).read_bytes(), (out / 'romfs' / arc).read_bytes()
        se, oe = MPK.parse(sb), MPK.parse(ob)
        tgt = {split_arc(rel)[1] for rel in files if split_arc(rel)[0] == arc}
        keys_ok = [(e['name'], e['id'], e['comp']) for e in se] == [(e['name'], e['id'], e['comp']) for e in oe]
        others = all(MPK.data(sb, e) == MPK.data(ob, f) for e, f in zip(se, oe) if e['name'] not in tgt)
        head = sb[:4 + 12] == ob[:4 + 12]
        ok = keys_ok and others and head and all(f['off'] % MPK.ALIGN == 0 for f in oe)
        bad += not ok
        report.append(f"{'OK ' if ok else 'BAD'} {arc} entries={len(se)} replaced={len(tgt)} keys/order={keys_ok} "
                      f"untouched_entries_exact={others}")
    for rel, rr in files.items():
        sm, s = load(src_bytes(src_root, rel))
        ob = src_bytes(out / 'romfs', rel)
        om, o = decode(ob)
        allow = np.zeros(s.shape[:2], bool)
        for r in rr:
            x, y, w, h = box_of(r['box'])
            g = stroke(r, log.get(r['key'], {}).get('bands', '')) + MARGIN
            allow[max(0, y - g):y + h + g, max(0, x - g):x + w + g] = True
            if r['mode'] in ('patch', 'logo', 'recomp'):
                allow[y:y + h, x:x + w] = True
        diff = (s != o).any(axis=2)
        outside = int((diff & ~allow).sum())
        per_row = []
        for r in rr:
            x, y, w, h = box_of(r['box'])
            per_row.append(int(diff[y:y + h, x:x + w].sum()))
        ok = sm == om and s.shape == o.shape and outside == 0 and all(per_row)
        bad += not ok
        report.append(f"{'OK ' if ok else 'BAD'} {rel} mode={sm}->{om} {s.shape[1]}x{s.shape[0]} rows={len(rr)} "
                      f"changed={int(diff.sum())} outside={outside} min_row_changed={min(per_row)}")
    print('\n'.join(report))
    print(f'files={len(report)} bad={bad}')
    return 1 if bad else 0


def noop(a):
    p, it, spec, out, src_root = ctx(a)
    bad = 0
    files = by_file(rows(spec))
    for arc in sorted({split_arc(rel)[0] for rel in files} - {None}):
        ab = (src_root / arc).read_bytes()
        ok = MPK.replace(ab, {}) == ab
        bad += not ok
        print('OK ' if ok else 'BAD', arc, sha(ab)[:16], 'container=mpk rebuild=byte-identical' if ok else 'DIFF')
    for rel in files:
        b = src_bytes(src_root, rel)
        mode, arr = decode(b)
        m2, a2 = decode(encode(arr, mode, rel))
        ok = m2 == mode and np.array_equal(arr, a2)
        bad += not ok
        print('OK ' if ok else 'BAD', rel, mode, sha(b)[:16],
              'container=' + (split_arc(rel)[0] or 'none (loose file)'),
              'reencode=pixel-identical' if ok else 'DIFF')
    print('noop bad=%d' % bad)
    return 1 if bad else 0


def selftest():
    a = np.zeros((40, 200, 4), np.uint8)
    a[:, :, :3] = np.linspace(40, 200, 40, dtype=np.uint8)[:, None, None]
    a[:, :, 3] = 255
    src = a.copy()
    a[12:28, 120:150, :3] = 250  # "lettering"
    src2 = a.copy()
    r = dict(key='t', thr='30', dilate='1', donor='-90', fill='#202040', bands='#e0e0ff:2', tbox='', ko='가',
             size='', align='', sx='')
    font = str(Path(r'C:\Windows\Fonts\malgun.ttf'))
    res = clone(a, src2, r, (110, 4, 50, 32), font)
    assert abs(res['donor'] + 90) <= 16, res
    assert (a[:2] == src[:2]).all() and (a[:, :100] == src[:, :100]).all()
    st = np.zeros((20, 120, 4), np.uint8)  # 13 px stripes: periodic refill restores them exactly
    st[:, :, 3] = 255
    st[:, :, 0] = ((np.arange(120) % 13) < 6)[None, :] * 200
    hole = st.copy()
    m = np.zeros((20, 120), bool)
    m[5:15, 40:70] = True
    hole[m] = 255
    assert periodic_fill(hole, m, 12)[1] == 13 and np.array_equal(hole, st)
    assert split_arc('manual.mpk/a.png') == ('manual.mpk', 'a.png') and split_arc('system/a.png') == (None, 'system/a.png')
    cv = np.zeros((80, 120, 4), np.uint8)  # rotated draw stays inside the clip box
    draw_rot(UI.draw_text, (20, 10, 80, 60), 20)(cv, (10, 25, 100, 30), '가나다', font, (255, 0, 0), [], 30)
    ink = cv[:, :, 3] > 0
    assert ink[10:70, 20:100].any() and not ink[:10].any() and not ink[:, :20].any() and not ink[:, 100:].any()
    tp = np.zeros((100, 160, 4), np.uint8)  # tilt: dark ink on a white plate is erased only inside the frame
    tp[:, :, 3] = 255
    tp[20:80, 20:140, :3] = 255
    tp[45:55, 60:100, :3] = 0
    tp[5:10, 5:10, :3] = 0  # ink outside the frame stays
    ref = tp.copy()
    rr = dict(tbox='80,50,100,40', rot='5', thr='48', dilate='1', erase='', fill='', bands='', ko='', size='',
              align='', sx='')
    res = tilt(tp, rr, frame_box(80, 50, 100, 40, 5), font)
    assert res['flat'] and (tp[45:55, 60:100, :3] == 255).all() and (tp[5:10, 5:10] == ref[5:10, 5:10]).all(), res
    assert ((tp != ref).any(axis=2)[:15]).sum() == 0
    assert spans('a{#ff0000*1.5|b}c', (0, 0, 0)) == [('a', (0, 0, 0), 1.0), ('b', (255, 0, 0), 1.5), ('c', (0, 0, 0), 1.0)]
    rc = np.zeros((40, 200, 4), np.uint8)  # rich line: both colours inked, nothing outside box + outline
    draw_rich(rc, (10, 5, 180, 30), '{#ff0000|가나}다{#0000ff*1.3|라}', font, (0, 0, 0), [((255, 255, 255), 2)], 30, 'left')
    ink = rc[:, :, 3] > 0
    red = (rc[:, :, 0] > 200) & (rc[:, :, 2] < 60) & ink
    blue = (rc[:, :, 2] > 200) & (rc[:, :, 0] < 60) & ink
    assert red.any() and blue.any() and red.nonzero()[1].max() < blue.nonzero()[1].min()
    assert not ink[:, :6].any() and not ink[:, 194:].any()
    assert vunits('가[10][다.] 나') == ['가', '10', '다.', ' ', '나']
    cols = vflow('가나다 라마', 10, 40)  # 4 cells per column: '라마' does not fit after the gap -> next column
    assert [[u for u, _, _ in c] for c in cols] == [['가', '나', '다'], ['라', '마']], cols
    gp = np.full((60, 40, 4), 255, np.uint8)  # grid: green rulings stay, black ink goes, new glyphs inside the box
    gp[:, 5:7, :3] = (40, 180, 60)
    gp[20:22, :, :3] = (40, 180, 60)
    gp[8:14, 15:25, :3] = 0
    rows_g = dict(thr='48', dilate='1', fill='#202020', tbox='v,20,0,20', ko=' 가', size='12')
    res = grid(gp, rows_g, (8, 0, 30, 60), font)
    assert (gp[:, 5:7, :3] == (40, 180, 60)).all() and (gp[20:22, :8, :3] == (40, 180, 60)).all(), res
    assert (gp[8:14, 15:25, :3] == 255).all() and (gp[25:38, 10:30, :3] < 128).any()
    vc = np.zeros((80, 60, 4), np.uint8)
    draw_vflow(vc, (5, 5, 50, 70), '가나 다라, 마', font, (0, 0, 0), [], 20)
    ink = vc[:, :, 3] > 0
    assert ink.any() and not ink[:5].any() and not ink[:, :5].any() and not ink[:, 55:].any()
    for rel in ('x.png', 'x.webp'):
        m, b2 = decode(encode(src, 'RGBA', rel))
        assert np.array_equal(b2, src), rel
    print('selftest OK')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['render', 'verify', 'noop', 'selftest'])
    ap.add_argument('-p')
    ap.add_argument('--spec')
    ap.add_argument('--out')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        return selftest()
    return {'render': render, 'verify': verify, 'noop': noop}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main() or 0)
