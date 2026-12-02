#!/usr/bin/env python3
"""typeset_spec.py - spec-driven baked-text replacement on a decoded RGBA texture (GameTranslateSkills shared tool).

  python -I typeset_spec.py run <src.png> <spec.tsv> <out.png> [--proof proof.png] [--report report.json] [--force]
                                                  (--force overwrites an existing out.png; default refuses)
  python -I typeset_spec.py grid <src.png> <out.jpg> [step=50] [x0,y0,x1,y1] [scale]   coordinate grid view for authoring
  python -I typeset_spec.py clusters <src.png> x0,y0,x1,y1 [detect] [thr|-] [gap]  ink clusters (word boxes) in a box
  python -I typeset_spec.py batch <IT> [key ...]   every <IT>/typeset/specs/<key>.tsv on <IT>/source_png/<key>.png ->
                                                  typeset/{out,reports,proofs}; old outputs -> typeset/superseded/
  python -I typeset_spec.py selftest

Spec TSV (header row required; `#` lines ignored). One row = one source-text region, applied in order:
  x0 y0 x1 y1   roi in source pixels (end-exclusive). Must contain the whole source glyph run (incl. outline/glow)
                and nothing else that the detector would pick up; its edge columns must be clean background for rowfill.
  ko            Korean text; `|` separates lines; empty = erase only. Inline runs inside a line:
                `{#rrggbb}word{/}` (other colour), `{*1.3}word{/}` (size factor), `{#rrggbb*1.3}word{/}` (both),
                baseline-aligned (highlighted keywords in tutorial text); `{_}word{/}` / `{=#888888}word{/}` underlines a run
                once / twice (own colour optional: pencil marks on puzzle sheets).
  font          TTF/OTF path ({FONTS} expands to $GT_FONTS or E:/NSW/_tools/_fonts); variable font: path#Bold or path#700
  size          max px size; auto-fit squeezes width down to `squeeze` then shrinks the size (min 7) to fit the roi
  fill stroke   '#rrggbb[aa]' | 'auto' (mode colour of the detected glyph core / rim) | '-' (none, stroke only)
  stroke_w      stroke px (0 = none)
  detect        dev | edge | light | dark | alpha | alpha:N | all | rgb:#rrggbb:tol, joined with '+' for a union
                (raster_typeset.detect; all = the whole roi; rgb = pixels within tol of that colour, e.g. a coloured outline;
                alpha:N = alpha >= N, e.g. an opaque text outline on a translucent plate);
                suffix '@inner' keeps only connected components not touching the roi edge (plate borders crossing it drop out);
                suffix '@vis' keeps only pixels with alpha > 0 (light/dark RGB stored in transparent areas); combinable;
                ref:<png>:tol = pixels differing from a clean twin texture of the same size (pencil marks on a copy)
  thr           detector threshold ('-' = default)
  erase         rowfill | runfill | inpaint | clear | maskclear (alpha 0 on the mask) | flat:#rrggbbaa | none
                | copy:<png> (masked pixels restored from the clean twin texture) | inpaintx[:N] (inpaint that also masks detector hits up to N px (default 2*pad+6) outside the roi, so
                text continuing past the roi edge - a neighbouring row's run, a tilted line - is never sampled as fill;
                only pixels inside the roi are written)
                | colfill (per-column interpolation from clean pixels above/below: vertical gradients/stripes)
                | period[:DX] (copy from the same row at x +- k*DX: horizontally repeating button patterns that rowfill
                flattens; DX omitted = estimated); both fall back to inpaint where no clean source exists
  pad           erase/mask growth px (covers AA, outline, glow)
  align valign  c|l|r  c|t|b   relative to the detected source-text bbox (anchor); text always stays inside the roi
  squeeze       min horizontal scale (default 0.8)
  dx dy         optional extra offset of the rendered text (px)
  pitch         optional line pitch as a multiple of the size (default 1.45)
  rot           optional counter-clockwise rotation in degrees (text on a tilted plate); +-90 sets a vertical column
                (-90 reads top-down) and fits it to the roi with width/height swapped
  lalign        optional alignment of the lines of a multi-line block: c (default) | l | r
  box           optional 'x0,y0,x1,y1' virtual text box: the text is fitted/aligned in it and drawn clipped to
                the roi (a plate sliding across an animation-frame edge shows the same partly cut-off text)
  glow          optional soft halo under the text: '#rrggbb[aa]:sigma[:gain]' (gain default 2) | auto (image_fx.fit_glow
                measures colour/sigma/gain on the source around the detected core before erasing: alpha falloff on a
                transparent roi, colour falloff on an opaque one; `detect` must catch the glyph core only, e.g. alpha:250,
                and `pad` must cover the halo) | '-'. The halo is drawn only inside the roi
  fill2         optional second fill colour for the lower half of the text block (two-tone header lettering)
  shadow        optional offset copy under the text: '#rrggbb[aa]:dx:dy' (drop shadow / offset highlight)
  residue       optional residual-check relaxations joined by '+': N (allowed residual px), x0,y0,x1,y1 (exclude
                box: a button highlight or art overlapping the roi that the detector also hits), <png> (exclude mask,
                texture-sized, non-black opaque = excluded). The report keeps residual_px and adds residual_counted/_tol
Report: per row the detected bbox, erase box, residual (detector hits left inside the erased box), font size used,
squeeze, colours, fit; the run fails (exit 1) on overflow or residual > 0 unless the row has detect=all / erase=none.
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[3] / 'scripts' / 'image'))
import raster_typeset as R  # noqa: E402
import image_fx  # noqa: E402

COLS = ['x0', 'y0', 'x1', 'y1', 'ko', 'font', 'size', 'fill', 'stroke', 'stroke_w', 'detect', 'thr', 'erase', 'pad',
        'align', 'valign', 'squeeze', 'dx', 'dy']


def _col(s):
    s = s.strip()
    if s in ('', '-'):
        return None
    s = s.lstrip('#')
    v = [int(s[i:i + 2], 16) for i in range(0, len(s), 2)]
    return tuple(v + [255] * (4 - len(v)))


def _font(p):
    return p.replace('{FONTS}', os.environ.get('GT_FONTS', 'E:/NSW/_tools/_fonts'))


def load_spec(path):
    rows = []
    lines = [l.rstrip('\r\n') for l in Path(path).read_text(encoding='utf-8-sig').split('\n')]
    lines = [l for l in lines if l.strip() and not l.startswith('#')]
    hdr = lines[0].split('\t')
    for i, l in enumerate(lines[1:], 2):
        g = dict(zip(hdr, l.split('\t')))
        miss = [c for c in COLS[:16] if c not in g]
        if miss:
            raise SystemExit(f'{path}:{i}: missing columns {miss}')
        rows.append(g)
    return rows


_REFS = {}


def _ref(path):
    """reference texture for ref:/copy: (cached, RGBA uint8)"""
    if path not in _REFS:
        from PIL import Image
        _REFS[path] = np.array(Image.open(_font(path)).convert('RGBA'))
    return _REFS[path]


def _detect(a, roi, how, thr):
    """raster_typeset detector, 'all', or 'rgb:#rrggbb:tol' (max channel distance <= tol, alpha > 0); 'a+b' = union."""
    x0, y0, x1, y1 = roi
    m = np.zeros(a.shape[:2], bool)
    how, *suf = how.split('@')  # suffixes: @inner (components not touching the roi edge), @vis (alpha > 0 only)
    inner = 'inner' in suf  # keep only components that do not touch the roi edge (drops plate borders)
    for t in how.split('+'):
        if t == 'all':
            m[y0:y1, x0:x1] = True
        elif t.startswith('alpha:'):  # alpha >= N (e.g. an opaque outline on a translucent plate)
            m[y0:y1, x0:x1] |= a[y0:y1, x0:x1, 3] >= int(t[6:])
        elif t.startswith('ref:'):  # differs from a clean twin texture (same size) by more than tol in any channel
            path, tol = t[4:].rsplit(':', 1)
            m[y0:y1, x0:x1] |= (np.abs(a[y0:y1, x0:x1].astype(int) - _ref(path)[y0:y1, x0:x1]).max(2) > float(tol))
        elif t.startswith('rgb:'):
            _, c, tol = t.split(':')
            s = a[y0:y1, x0:x1].astype(int)
            m[y0:y1, x0:x1] |= (np.abs(s[..., :3] - np.array(_col(c)[:3])).max(2) <= float(tol)) & (s[..., 3] > 0)
        else:
            m |= R.detect(a, roi, t, thr)
    if 'vis' in suf:  # drop fully transparent pixels (white/light RGB left in alpha-0 areas of sprites)
        m &= a[..., 3] > 0
    if inner:
        import cv2
        n, lab = cv2.connectedComponents(m[y0:y1, x0:x1].astype(np.uint8), connectivity=8)
        edge = set(np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]]).tolist())
        keep = np.isin(lab, [i for i in range(1, n) if i not in edge])
        m[:] = False
        m[y0:y1, x0:x1] = keep
    return m


def _mask(a, roi, how, thr, pad):
    import cv2
    x0, y0, x1, y1 = roi
    m = _detect(a, roi, how, thr)
    if pad:
        m = cv2.dilate(m.astype(np.uint8), np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)).astype(bool)
        lim = np.zeros_like(m)
        lim[y0:y1, x0:x1] = True
        m &= lim
    return m


def _inpaint_ext(a, roi, how, thr, pad, margin):
    """cv2 Telea inpaint of the detector mask of roi grown by margin (so ink just outside the roi is masked too and never
    used as a fill source); only pixels inside the roi are written back"""
    import cv2
    x0, y0, x1, y1 = roi
    ext = (max(0, x0 - margin), max(0, y0 - margin), min(a.shape[1], x1 + margin), min(a.shape[0], y1 + margin))
    inside = np.zeros(a.shape[:2], bool)
    inside[y0:y1, x0:x1] = True
    # inside the roi the row's own detection (so '@inner' still refers to the roi edge); outside, every hit in the band
    k = np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)
    grow = (lambda v: cv2.dilate(v.astype(np.uint8), k).astype(bool)) if pad else (lambda v: v)
    sel = grow(_detect(a, roi, how, thr)) & inside  # the pixels written
    m = (sel | (grow(_detect(a, ext, how.split('@')[0], thr) & ~inside) & ~inside)).astype(np.uint8)
    rgb = cv2.inpaint(np.ascontiguousarray(a[..., :3]), m, 4, cv2.INPAINT_TELEA)
    al = cv2.inpaint(np.ascontiguousarray(a[..., 3]), m, 4, cv2.INPAINT_TELEA)
    a[sel, :3] = rgb[sel]
    a[sel, 3] = al[sel]


def _pattern_erase(a, roi, m, how):
    """pattern-preserving fills of mask m inside roi (both keep a button's background structure that rowfill flattens):
    colfill        per column, interpolate between the clean pixels above/below (vertical gradients, vertical stripes)
    period[:DX]    copy each masked pixel from the nearest clean pixel of the same row at x +- k*DX (horizontally
                   repeating hatching/dots/stripes); DX omitted = estimated from the clean pixels of the roi
    Pixels with no clean source (a fully masked column / no clean period copy) fall back to Telea inpaint."""
    import cv2
    x0, y0, x1, y1 = roi
    s = a[y0:y1, x0:x1]
    mm = m[y0:y1, x0:x1].copy()
    h, w = mm.shape
    out = s.astype(float)
    if how == 'colfill':
        ys = np.arange(h)
        for x in np.flatnonzero(mm.any(0)):
            ok = ~mm[:, x]
            if ok.any():
                for c in range(4):
                    out[mm[:, x], x, c] = np.interp(ys[mm[:, x]], ys[ok], out[ok, x, c])
                mm[:, x] = False
    else:
        d = int(how[7:]) if how[6:7] == ':' else _period(s, mm)
        src = mm.copy()
        for k in range(1, w // d + 1):
            for sx in (-k * d, k * d):
                ys, xs = np.nonzero(mm)
                if not len(ys):
                    break
                xx = xs + sx
                ok = (xx >= 0) & (xx < w)
                ok[ok] = ~src[ys[ok], xx[ok]]
                out[ys[ok], xs[ok]] = s[ys[ok], xx[ok]]
                mm[ys[ok], xs[ok]] = False
    a[y0:y1, x0:x1] = np.clip(out + .5, 0, 255).astype(np.uint8)
    if mm.any():  # leftovers: no clean source in the column / at any period offset
        full = np.zeros(a.shape[:2], np.uint8)
        full[y0:y1, x0:x1] = mm
        rgb = cv2.inpaint(np.ascontiguousarray(a[..., :3]), full, 4, cv2.INPAINT_TELEA)
        al = cv2.inpaint(np.ascontiguousarray(a[..., 3]), full, 4, cv2.INPAINT_TELEA)
        sel = full.astype(bool)
        a[sel, :3], a[sel, 3] = rgb[sel], al[sel]


def _period(s, m):
    """horizontal repeat (px) of the clean pixels: the smallest shift whose mean luma difference is within 10% of the
    best shift (multiples of the period score the same; a flat plate gives 2)"""
    g = s[..., :3].astype(float).mean(2)
    errs = {}
    for d in range(2, max(3, s.shape[1] // 2 + 1)):
        ok = ~m[:, :-d] & ~m[:, d:]
        if ok.sum() >= 16:
            errs[d] = np.abs(g[:, :-d] - g[:, d:])[ok].mean()
    if not errs:
        raise SystemExit('erase period: too few clean pixels to estimate the repeat; give period:DX')
    best = min(errs.values())
    return min(d for d, e in errs.items() if e <= best * 1.1 + 0.5)


def _residue(spec, shape):
    """residue column -> (tolerance px, exclude mask or None). Tokens joined by '+': an integer = allowed residual
    px; 'x0,y0,x1,y1' = exclude box (button highlight / art overlapping the roi); '<png>' = exclude mask (alpha > 0 or
    any non-black pixel, same size as the texture)."""
    tol, ex = 0, None
    for t in (spec or '').split('+'):
        t = t.strip()
        if t in ('', '-'):
            continue
        if t.isdigit():
            tol = int(t)
            continue
        ex = np.zeros(shape, bool) if ex is None else ex
        if re.fullmatch(r'\d+,\d+,\d+,\d+', t):
            bx0, by0, bx1, by1 = map(int, t.split(','))
            ex[by0:by1, bx0:bx1] = True
        else:
            r = _ref(t)
            if r.shape[:2] != shape:
                raise SystemExit(f'residue mask {t}: size {r.shape[1]}x{r.shape[0]} != texture {shape[1]}x{shape[0]}')
            ex |= (r[..., 3] > 0) & (r[..., :3].max(2) > 0)
    return tol, ex


RICH = re.compile(r'\{(#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?)?(?:\*([0-9.]+))?(?:([_=])(#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?)?)?\}'
                  r'(.*?)\{/\}')


def _segs(t, fill):
    """'a{#ff8800*1.3}b{/}c{=#888888}d{/}' -> [(a, fill, 1, None), (b, orange, 1.3, None), (c, fill, 1, None),
    (d, fill, 1, ('=', grey))]: colour, size factor, underline ('_' single / '=' double, optional own colour)"""
    out, i = [], 0
    for m in RICH.finditer(t):
        if m.start() > i:
            out.append((t[i:m.start()], fill, 1.0, None))
        c = _col(m.group(1)) if m.group(1) else fill
        ul = (m.group(3), _col(m.group(4)) if m.group(4) else c) if m.group(3) else None
        out.append((m.group(5), c, float(m.group(2) or 1), ul))
        i = m.end()
    if i < len(t):
        out.append((t[i:], fill, 1.0, None))
    return out


def _render(lines, font, s, fill, stroke, sw, pitch, lalign='c'):
    """R.render_aa (lines centred, or lalign l/r), plus inline runs `{#rrggbb}..{/}` / `{*1.3}..{/}` / `{#rrggbb*1.3}..{/}`
    (colour and/or size factor, baseline-aligned) for highlighted words inside one line; a trailing `_` / `=` in the
    braces (`{_}`, `{#rrggbb=}`, `{_#888888}`) underlines the run once / twice (pencil marks on a puzzle sheet)."""
    if lalign == 'c' and not any(RICH.search(t) for t in lines):
        return R.render_aa(lines, font, s, fill=fill, stroke=stroke, stroke_w=sw, align='c', pitch=pitch)
    from PIL import Image, ImageDraw
    segs = [[(x, c, R._font(font, max(1, round(s * k))), u) for x, c, k, u in _segs(t, fill)] for t in lines]
    width = [sum(f.getlength(x) for x, _, f, _ in L) for L in segs]
    big = max(f.size for L in segs for _, _, f, _ in L)
    W, H = int(max(width)) + 2 * sw + 8, pitch * (len(lines) - 1) + big * 3 + 2 * sw
    im = Image.new('RGBA', (W, H))
    d = ImageDraw.Draw(im)
    for p in ((0, 1) if sw and stroke else (1,)):  # strokes of every run first, so a run never covers its neighbour
        for i, (L, w) in enumerate(zip(segs, width)):
            x = {'c': (W - 8 - 2 * sw - w) / 2, 'l': 0, 'r': W - 8 - 2 * sw - w}[lalign] + sw + 4
            y = i * pitch + big * 2 + sw  # baseline
            for t, c, f, u in L:
                if p:
                    d.text((x, y), t, font=f, fill=c, anchor='ls')
                    if u:  # underline(s) a little under the baseline
                        lw = max(1, round(f.size / 18))
                        for k in range(2 if u[0] == '=' else 1):
                            yy = y + max(2, round(f.size * 0.12)) + k * (lw + max(2, round(f.size / 12)))
                            d.line([(x, yy), (x + f.getlength(t), yy)], fill=u[1], width=lw)
                else:
                    d.text((x, y), t, font=f, fill=stroke, stroke_width=sw, stroke_fill=stroke, anchor='ls')
                x += f.getlength(t)
    a = np.array(im)
    b = R.bbox(a[..., 3] > 0)
    return a[b[1]:b[3], b[0]:b[2]]


def _fit(lines, font, size, fill, stroke, sw, box_w, box_h, squeeze, pitch=1.45, lalign='c'):
    from PIL import Image
    for s in range(size, 6, -1):
        img = _render(lines, font, s, fill, stroke, sw, round(s * pitch), lalign)
        h, w = img.shape[:2]
        if h > box_h:
            continue
        if w <= box_w:
            return img, s, 1.0
        k = box_w / w
        if k >= squeeze:
            im = Image.fromarray(img, 'RGBA').resize((max(1, int(w * k)), h), Image.LANCZOS)
            return np.array(im), s, round(k, 3)
    raise R.Overflow(f'{lines} does not fit {box_w}x{box_h}')


def apply(a, rows):
    rep = []
    for n, g in enumerate(rows, 1):
        roi = tuple(int(g[c]) for c in ('x0', 'y0', 'x1', 'y1'))
        det, er = g['detect'].strip(), g['erase'].strip()
        thr = None if g['thr'].strip() in ('', '-') else float(g['thr'])
        pad = int(g['pad'] or 0)
        raw = _detect(a, roi, det, thr)
        bb = R.bbox(raw)
        r = dict(row=n, roi=roi, ko=g['ko'], detected=bb, detected_px=int(raw.sum()))
        if bb is None:
            raise SystemExit(f'row {n}: detector {det} found no source text in {roi}')
        fill, stroke = g['fill'].strip(), g['stroke'].strip()
        sf, so = R.sample_colors(a, raw) if 'auto' in (fill, stroke) else (None, None)
        fill = (tuple(sf) if sf else (255, 255, 255, 255)) if fill == 'auto' else _col(fill)
        stroke = (tuple(so) if so else None) if stroke == 'auto' else _col(stroke)
        gs, glow = (g.get('glow') or '-').strip(), None
        if gs == 'auto':  # measure the source halo around the detected core before it is erased
            sub, ink = a[roi[1]:roi[3], roi[0]:roi[2]].copy(), raw[roi[1]:roi[3], roi[0]:roi[2]]
            plate = None if (sub[..., 3] < 250).any() else np.median(
                np.r_[sub[0], sub[-1], sub[:, 0], sub[:, -1]][:, :3], axis=0)
            fg = image_fx.fit_glow(sub, ink & (sub[..., 3] >= 250) if plate is None else ink, np.ones(ink.shape, bool), plate)
            r['glow_fit'] = fg and dict(glow=image_fx.fmt_glow(fg['glow']), err=fg['err'], soft=fg['soft'])
            glow = fg['glow'] if fg and fg['soft'] else None
        elif gs not in ('', '-', 'none'):
            glow = image_fx.parse_glow(gs)
        if er.startswith('flat:'):
            m = _mask(a, roi, det, thr, pad)
            a[m] = _col(er[5:])
        elif er.startswith('copy:'):  # restore the masked pixels from a clean twin texture (annotated / state variants)
            m = _mask(a, roi, det, thr, pad)
            a[m] = _ref(er[5:])[m]
        elif er == 'maskclear':
            m = _mask(a, roi, det, thr, pad)
            a[m] = 0
        elif er.startswith('inpaintx'):
            _inpaint_ext(a, roi, det, thr, pad, int(er[9:]) if er[8:9] == ':' else 2 * pad + 6)
        elif er == 'colfill' or er == 'period' or er.startswith('period:'):
            _pattern_erase(a, roi, _mask(a, roi, det, thr, pad), er)
        elif er != 'none':
            R.erase(a, raw, roi, er, pad)
        if er not in ('none', 'clear') and 'all' not in det.split('+'):
            left = _detect(a, roi, det, thr)
            if 'inner' in det.split('@')[1:]:  # erasing can split an edge-touching shape (burnt / torn paper border)
                import cv2  # into new inner pieces: only hits inside the erased mask are residual text
                left &= cv2.dilate(raw.astype(np.uint8), np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)).astype(bool)
            if er == 'maskclear' and det == 'alpha':
                left &= _mask(a, roi, 'all', None, 0)
            r['residual_px'] = int(left.sum())
            if (g.get('residue') or '-').strip() != '-':  # tolerance / exclude areas (highlights, overlapping art)
                tol, ex = _residue(g['residue'], a.shape[:2])
                cnt = int((left & ~ex).sum()) if ex is not None else r['residual_px']
                r.update(residual_counted=cnt, residual_tol=tol, residual_fail=cnt > tol)
        else:
            r['residual_px'] = 0
        ko = g['ko']
        if ko:
            lines = ko.split('|')
            sw = int(g['stroke_w'] or 0)
            vb = tuple(int(v) for v in g['box'].split(',')) if (g.get('box') or '-').strip() != '-' else None
            fb = vb or roi
            rot = float(g.get('rot') or 0)
            bw, bh = fb[2] - fb[0], fb[3] - fb[1]
            if rot % 180 == 90:  # +-90: vertical text (a column read top-down / bottom-up) -> fit in the swapped box
                bw, bh = bh, bw
            pitch, lal = float(g.get('pitch') or 1.45), (g.get('lalign') or 'c').strip()
            img, size, k = _fit(lines, _font(g['font']), int(g['size']), fill or (0, 0, 0, 0), stroke, sw,
                                bw, bh, float(g.get('squeeze') or 0.8), pitch, lal)
            f2 = _col(g.get('fill2') or '-')
            if f2:  # two-tone: the same render in fill2 replaces the lower half of the block
                from PIL import Image
                img2 = _render(lines, _font(g['font']), size, f2, stroke, sw, round(size * pitch), lal)
                if img2.shape != img.shape:  # the squeezed fit: same resize as _fit
                    img2 = np.array(Image.fromarray(img2, 'RGBA').resize((img.shape[1], img.shape[0]), Image.LANCZOS))
                img = img.copy()
                img[img.shape[0] // 2:] = img2[img.shape[0] // 2:]  # split at the block middle (one-line headers)
            if rot:  # counter-clockwise degrees, for text on a tilted plate (fit is checked before rotation)
                from PIL import Image
                img = np.array(Image.fromarray(img, 'RGBA').rotate(rot, Image.BICUBIC, expand=True))
                b = R.bbox(img[..., 3] > 0)
                img = img[b[1]:b[3], b[0]:b[2]]
                # the rotated bbox is wider/taller than the fitted text: scale it back into the roi
                k2 = min(1.0, (roi[2] - roi[0]) / img.shape[1], (roi[3] - roi[1]) / img.shape[0])
                if k2 < 1.0:
                    img = np.array(Image.fromarray(img, 'RGBA').resize(
                        (max(1, int(img.shape[1] * k2)), max(1, int(img.shape[0] * k2))), Image.LANCZOS))
                    k = round(k * k2, 3)
            dx, dy = int(g.get('dx') or 0), int(g.get('dy') or 0)
            sh = (g.get('shadow') or '-').strip()
            fx, ox, oy = None, 0, 0
            if glow or sh not in ('', '-'):  # the core keeps its aligned position; halo/shadow are clipped to the roi
                fx, (ox, oy) = _fx(img, glow, None if sh in ('', '-') else sh)
                r.update(glow=glow and image_fx.fmt_glow(glow), shadow=sh)
            al, va = g['align'] or 'c', g['valign'] or 'c'
            if vb:  # virtual text box (may lie partly outside roi / the image): fit + align in vb, draw only inside roi
                if fx is None:
                    r['placed'] = _place_clip(a, img, roi, (vb[0] + dx, vb[1] + dy, vb[2] + dx, vb[3] + dy), al, va)
                else:  # the box grown by the fx margins aligns fx exactly where the core alone would be
                    mr, mb = fx.shape[1] - img.shape[1] - ox, fx.shape[0] - img.shape[0] - oy
                    px, py = _place_clip(a, fx, roi, (vb[0] + dx - ox, vb[1] + dy - oy, vb[2] + dx + mr, vb[3] + dy + mb),
                                         al, va)
                    r['placed'] = (px + ox, py + oy)
            else:
                anchor = (bb[0] + dx, bb[1] + dy, bb[2] + dx, bb[3] + dy)
                if fx is None:
                    r['placed'] = R.place(a, img, roi, anchor, al, va)
                else:
                    px, py = _pos(a, img, roi, anchor, al, va)
                    _place_clip(a, fx, roi, (px - ox, py - oy, px - ox + fx.shape[1], py - oy + fx.shape[0]), 'l', 't')
                    r['placed'] = (px, py)
            r.update(size=size, squeeze=k, ink=list(img.shape[1::-1]), fill=fill, stroke=stroke)
        rep.append(r)
    return rep


def _fx(img, glow=None, shadow=None):
    """text RGBA -> (RGBA with an offset shadow copy and/or a glow under it, (ox, oy) of the text inside it)"""
    from PIL import Image
    h, w = img.shape[:2]
    sc, sx, sy = None, 0, 0
    if shadow:
        c, sx, sy = shadow.split(':')
        sc, sx, sy = _col(c), int(sx), int(sy)
    p = int(3 * glow[1]) + 1 if glow else 0
    ox, oy = p + max(0, -sx), p + max(0, -sy)
    out = Image.new('RGBA', (w + 2 * p + abs(sx), h + 2 * p + abs(sy)))
    if sc:
        s = np.zeros((h, w, 4), np.uint8)
        s[..., :3] = sc[:3]
        s[..., 3] = img[..., 3].astype(int) * sc[3] // 255
        out.alpha_composite(Image.fromarray(s, 'RGBA'), (ox + sx, oy + sy))
    out.alpha_composite(Image.fromarray(np.ascontiguousarray(img), 'RGBA'), (ox, oy))
    o = np.array(out)
    if glow:
        gl = Image.fromarray(image_fx.glow_layer(o[..., 3] / 255.0, glow), 'RGBA')
        gl.alpha_composite(Image.fromarray(o, 'RGBA'))
        o = np.array(gl)
    return o, (ox, oy)


def _pos(a, img, roi, anchor, align='c', valign='c'):
    """the position R.place would give img (clamped into roi; Overflow when it does not fit), without drawing"""
    x0, y0, x1, y1 = R._roi(a, roi)
    h, w = img.shape[:2]
    x = min(max({'c': (anchor[0] + anchor[2] - w) // 2, 'l': anchor[0], 'r': anchor[2] - w}[align], x0), x1 - w)
    y = min(max({'c': (anchor[1] + anchor[3] - h) // 2, 't': anchor[1], 'b': anchor[3] - h}[valign], y0), y1 - h)
    if x < x0 or y < y0:
        raise R.Overflow(f'{w}x{h} does not fit roi {(x0, y0, x1, y1)}')
    return x, y


def _place_clip(a, img, roi, box, align='c', valign='c'):
    """composite img aligned in box (no clamping); only the part inside roi is drawn (animation frames where the
    plate slides across the frame edge: every frame gets the same text at the same plate-relative position)"""
    h, w = img.shape[:2]
    x = {'c': (box[0] + box[2] - w) // 2, 'l': box[0], 'r': box[2] - w}[align]
    y = {'c': (box[1] + box[3] - h) // 2, 't': box[1], 'b': box[3] - h}[valign]
    cx0, cy0, cx1, cy1 = max(x, roi[0]), max(y, roi[1]), min(x + w, roi[2]), min(y + h, roi[3])
    if cx0 < cx1 and cy0 < cy1:
        part = np.ascontiguousarray(img[cy0 - y:cy1 - y, cx0 - x:cx1 - x])
        R.place(a, part, roi, (cx0, cy0, cx1, cy1), 'l', 't')
    return x, y


def run(src, spec, out, proof=None, report=None, force=False):
    from PIL import Image
    if Path(out).exists() and not force:  # before the work: a re-run without --force fails fast
        raise SystemExit(f'refuse: {out} exists (use --force to overwrite)')
    a0 = np.array(Image.open(src).convert('RGBA'))
    a = a0.copy()
    rows = load_spec(spec)
    rep = apply(a, rows)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(a, 'RGBA').save(out)
    fonts = {g['font']: hashlib.sha256(Path(_font(g['font']).partition('#')[0]).read_bytes()).hexdigest() for g in rows if g['ko']}
    union = np.zeros(a.shape[:2], bool)
    for g in rows:
        union[int(g['y0']):int(g['y1']), int(g['x0']):int(g['x1'])] = True
    outside = int(((a != a0).any(2) & ~union).sum())
    bad = [r for r in rep if r.get('residual_fail', r['residual_px'])]
    res = dict(src=str(src), spec=str(spec), out=str(out), rows=rep, fonts=fonts, changed_outside_roi_px=outside,
               residual_rows=[r['row'] for r in bad], src_sha256=hashlib.sha256(Path(src).read_bytes()).hexdigest(),
               out_sha256=hashlib.sha256(Path(out).read_bytes()).hexdigest())
    if proof:
        _proof(a0, a, rows, proof)
    if report:
        Path(report).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(f'typeset rows={len(rep)} residual_rows={res["residual_rows"]} changed_outside_roi={outside} -> {out}')
    return 1 if bad or outside else 0


def batch(it, keys=()):
    """IT/source_png/<key>.png + IT/typeset/specs/<key>.tsv -> IT/typeset/{out/<key>.png, reports/<key>.json,
    proofs/<key>.png}; earlier outputs of a re-run key move to IT/typeset/superseded/<stamp>/. Returns failures."""
    import time
    it = Path(it)
    ts, stamp, fail = it / 'typeset', time.strftime('%Y%m%d_%H%M%S'), []
    keys = list(keys) or sorted(p.relative_to(ts / 'specs').as_posix()[:-4] for p in (ts / 'specs').rglob('*.tsv'))
    for k in keys:
        outs = [ts / 'out' / f'{k}.png', ts / 'proofs' / f'{k}.png', ts / 'reports' / f'{k}.json']  # run() order
        for f in outs:
            if f.exists():
                q, n = ts / 'superseded' / stamp / f.relative_to(ts), 1
                while q.exists():  # two re-runs within one second
                    q, n = ts / 'superseded' / f'{stamp}_{n}' / f.relative_to(ts), n + 1
                q.parent.mkdir(parents=True, exist_ok=True)
                f.rename(q)
            f.parent.mkdir(parents=True, exist_ok=True)
        try:
            if run(it / 'source_png' / f'{k}.png', ts / 'specs' / f'{k}.tsv', *outs):
                fail.append(k)
        except (SystemExit, Exception) as e:  # noqa: BLE001 - one bad spec must not stop the batch
            print(f'FAIL {k}: {e}')
            fail.append(k)
    print(f'batch {len(keys)} keys, fail {len(fail)} {fail[:20]}')
    return 1 if fail else 0


def _proof(a0, a, rows, path):
    """before | after crops of every roi (+8 px context) on a checker background, stacked vertically."""
    from PIL import Image, ImageDraw
    tiles = []
    for g in rows:
        x0, y0, x1, y1 = (int(g[c]) for c in ('x0', 'y0', 'x1', 'y1'))
        x0, y0 = max(0, x0 - 8), max(0, y0 - 8)
        x1, y1 = min(a.shape[1], x1 + 8), min(a.shape[0], y1 + 8)
        pair = [Image.fromarray(np.ascontiguousarray(v[y0:y1, x0:x1]), 'RGBA') for v in (a0, a)]
        w, h = pair[0].size
        t = Image.new('RGBA', (w * 2 + 6, h), (40, 40, 40, 255))
        for i, im in enumerate(pair):
            bg = Image.new('RGBA', im.size, (110, 110, 110, 255))
            d = ImageDraw.Draw(bg)
            for yy in range(0, h, 8):
                for xx in range(0, w, 8):
                    if (xx // 8 + yy // 8) % 2:
                        d.rectangle([xx, yy, xx + 7, yy + 7], fill=(150, 150, 150, 255))
            bg.alpha_composite(im)
            t.paste(bg, (i * (w + 6), 0))
        tiles.append(t)
    W = max(t.width for t in tiles)
    sheet = Image.new('RGBA', (W, sum(t.height + 4 for t in tiles)), (0, 0, 0, 255))
    y = 0
    for t in tiles:
        sheet.paste(t, (0, y))
        y += t.height + 4
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)


def grid(src, out, step=50, box=None, scale=None):
    from PIL import Image, ImageDraw
    im = Image.open(src).convert('RGBA')
    x0, y0, x1, y1 = box or (0, 0, im.width, im.height)
    im = im.crop((x0, y0, x1, y1))
    bg = Image.new('RGBA', im.size, (100, 100, 100, 255))
    bg.alpha_composite(im)
    k = scale or min(1.0, 1400 / max(im.size))
    bg = bg.resize((int(im.width * k), int(im.height * k)))
    d = ImageDraw.Draw(bg)
    for gx in range((x0 // step + 1) * step, x1, step):
        X = (gx - x0) * k
        d.line([(X, 0), (X, bg.height)], fill=(0, 255, 255, 140) if gx % (step * 2) else (255, 255, 0, 200))
        d.text((X + 2, 2), str(gx), fill=(255, 255, 0, 255))
    for gy in range((y0 // step + 1) * step, y1, step):
        Y = (gy - y0) * k
        d.line([(0, Y), (bg.width, Y)], fill=(0, 255, 255, 140) if gy % (step * 2) else (255, 255, 0, 200))
        d.text((2, Y + 2), str(gy), fill=(255, 255, 0, 255))
    bg.convert('RGB').save(out, quality=90)


def clusters(a, box, how='light', thr=None, gap=6):
    """ink clusters inside box: column runs separated by >= gap empty columns -> [(x0, y0, x1, y1)] (authoring aid)"""
    m = _detect(a, box, how, thr)
    cols = np.flatnonzero(m.any(0))
    out = []
    if not len(cols):
        return out
    runs = np.split(cols, np.flatnonzero(np.diff(cols) >= gap) + 1)
    for r in runs:
        sub = m[:, r[0]:r[-1] + 1]
        ys = np.flatnonzero(sub.any(1))
        out.append((int(r[0]), int(ys[0]), int(r[-1]) + 1, int(ys[-1]) + 1))
    return out


def selftest():
    import tempfile
    fonts = [p for p in (os.environ.get('GT_TEST_FONT'), 'E:/NSW/_tools/_fonts/NotoSansKR-Bold.ttf',
                         'C:/Windows/Fonts/malgunbd.ttf') if p and os.path.exists(p)]
    assert fonts, 'selftest needs a Korean TTF (GT_TEST_FONT)'
    from PIL import Image, ImageDraw, ImageFont
    t = np.zeros((10, 10, 4), np.uint8)
    t[..., 3] = 255
    t[2:4, 2:4], t[6, 6] = (240, 100, 150, 255), (255, 255, 255, 255)
    assert _detect(t, (0, 0, 10, 10), 'rgb:#f0689a:20+light', 200).sum() == 5  # colour term + light term union
    t[1, 1, 3] = 200
    assert _detect(t, (0, 0, 10, 10), 'alpha:255', None).sum() == 99  # one translucent pixel left out
    t[0, :] = (255, 255, 255, 255)  # a border line crossing the roi edge
    assert _detect(t, (0, 0, 10, 10), 'light@inner', 200).sum() == 1  # only the enclosed dot survives
    t[6, 6, 3] = 0  # the dot becomes transparent (white RGB under alpha 0)
    assert _detect(t, (0, 0, 10, 10), 'light@inner@vis', 200).sum() == 0 and _detect(t, (0, 0, 10, 10), 'light@vis', 200).sum() == 10
    st = np.full((20, 40, 4), 230, np.uint8)  # dark bar crossing the roi edge at x=20: plain inpaint drags it inside
    st[8:12, 5:35, :3] = 20
    px, pi = st.copy(), st.copy()
    R.erase(pi, _detect(pi, (0, 0, 20, 20), 'dark', None), (0, 0, 20, 20), 'inpaint', 1)
    _inpaint_ext(px, (0, 0, 20, 20), 'dark', None, 1, 8)
    assert _detect(px, (0, 0, 20, 20), 'dark', None).sum() == 0 and (px[:, 20:] == st[:, 20:]).all()
    assert _detect(pi, (0, 0, 20, 20), 'dark', None).sum() > 0  # the case inpaintx exists for
    pn = st.copy()
    pn[2:5, 8:12, :3] = 20  # an enclosed blob: '@inner' (relative to the roi) erases it, the bar touching the edge stays
    _inpaint_ext(pn, (0, 0, 20, 20), 'dark@inner', None, 1, 8)
    assert (pn[2:5, 8:12, 0] > 100).all() and (pn[8:12, 5:20, 0] == 20).all()
    bt = np.full((20, 24, 4), 230, np.uint8)  # an edge-touching border line + an inner blob whose erase cuts the line:
    bt[10, 0:18, :3] = 20                     # the cut-off tail becomes an inner piece but is not residual text
    bt[12:15, 4:8, :3] = 20
    rr = apply(bt, [dict(zip(COLS, ['0', '0', '24', '20', '', fonts[0], '10', '-', '-', '0', 'dark@inner', '120', 'inpaint',
                                    '2', 'c', 'c', '0.8', '0', '0']))])
    assert rr[0]['residual_px'] == 0 and (bt[12:15, 4:8, 0] > 100).all() and (bt[10, 12:18, 0] == 20).all()
    with tempfile.TemporaryDirectory() as d:  # ref:/copy: a pencil mark on a twin texture is restored exactly
        clean = np.full((10, 10, 4), 200, np.uint8)
        Image.fromarray(clean).save(Path(d) / 'clean.png')
        marked = clean.copy()
        marked[4, 2:8, :3] = 120
        rp = (Path(d) / 'clean.png').as_posix()
        rr = apply(marked, [dict(zip(COLS, ['0', '0', '10', '10', '', fonts[0], '10', '-', '-', '0', f'ref:{rp}:20', '-',
                                            f'copy:{rp}', '1', 'c', 'c', '0.8', '0', '0']))])
        assert rr[0]['detected_px'] == 6 and rr[0]['residual_px'] == 0 and (marked == clean).all()
    rich = _render(['가{#ff8000*1.5}나다{/}라'], fonts[0], 20, (255, 255, 255, 255), None, 0, 29)
    plain = _render(['가나다라'], fonts[0], 20, (255, 255, 255, 255), None, 0, 29)
    org = (np.abs(rich[..., :3].astype(int) - (255, 128, 0)).max(-1) < 40) & (rich[..., 3] > 200)
    assert org.sum() > 50 and rich.shape[0] > plain.shape[0] and rich.shape[1] > plain.shape[1]
    assert _segs('a{*2}b{/}', 1) == [('a', 1, 1.0, None), ('b', 1, 2.0, None)]
    assert _segs('{=#808080}12{/}x', 1) == [('12', 1, 1.0, ('=', (128, 128, 128, 255))), ('x', 1, 1.0, None)]
    ul = _render(['{_#00ff00}가나{/}다'], fonts[0], 20, (255, 255, 255, 255), None, 0, 29, 'l')
    assert ((ul[..., 1] > 200) & (ul[..., 0] < 60) & (ul[..., 3] > 200)).sum() >= 15  # a green line under 가나
    two = [_render(['가나다라마', '가'], fonts[0], 20, (255, 255, 255, 255), None, 0, 29, la) for la in 'lr']
    lo = [int(np.flatnonzero(t[-12:, :, 3].max(0) > 0)[0]) for t in two]  # 2nd-line ink starts left / right
    assert lo[0] < 5 < lo[1], lo
    c = np.zeros((20, 40, 4), np.uint8)
    t = _render(['가나다라'], fonts[0], 16, (255, 255, 255, 255), None, 0, 23)
    _place_clip(c, t, (0, 0, 20, 20), (-30, 0, 30, 20), 'c', 'c')  # half of the text falls left of the image
    assert c[:, :20, 3].any() and not c[:, 20:, 3].any()
    im = Image.new('RGBA', (200, 60), (230, 80, 140, 255))
    ImageDraw.Draw(im).text((40, 15), 'ABCD', font=ImageFont.truetype(fonts[0], 24), fill=(255, 255, 255, 255))
    a0 = np.array(im)
    with tempfile.TemporaryDirectory() as d:
        sp = Path(d) / 's.tsv'
        sp.write_text('\t'.join(COLS[:16]) + '\n' + '\t'.join(
            ['20', '5', '180', '55', '가나다', fonts[0], '24', 'auto', '-', '0', 'light', '200', 'rowfill', '2', 'c', 'c'])
            + '\n', encoding='utf-8')
        src, out = Path(d) / 'a.png', Path(d) / 'b.png'
        Image.fromarray(a0).save(src)
        assert run(src, sp, out, Path(d) / 'p.png', Path(d) / 'r.json') == 0
        b = np.array(Image.open(out))
        rep = json.loads((Path(d) / 'r.json').read_text(encoding='utf-8'))
        assert rep['rows'][0]['residual_px'] == 0 and rep['changed_outside_roi_px'] == 0
        assert (b[:5] == a0[:5]).all() and (b[..., :20, :] == a0[..., :20, :]).all()
        assert (b[5:55, 20:180, :3] > 240).all(-1).sum() > 50  # Korean ink rendered (white, auto fill)
        try:
            run(src, sp, out)
            raise AssertionError('overwrite not refused')
        except SystemExit:
            pass
        it = Path(d) / 'it'
        for f, b_ in (('source_png/G/x.tid.png', src.read_bytes()), ('typeset/specs/G/x.tid.tsv', sp.read_bytes())):
            (it / f).parent.mkdir(parents=True, exist_ok=True)
            (it / f).write_bytes(b_)
        assert batch(it) == 0 and batch(it, ['G/x.tid']) == 0  # re-run: previous outputs moved, not overwritten
        assert (it / 'typeset/out/G/x.tid.png').read_bytes() == out.read_bytes()
        assert len(list((it / 'typeset/superseded').rglob('*.*'))) == 3
        sp.write_text('\t'.join(COLS[:16]) + '\n' + '\t'.join(
            ['30', '5', '60', '55', '가나다라마바사아자차카타파하', fonts[0], '24', '#ffffff', '-', '0', 'light', '200', 'rowfill', '2',
             'c', 'c']) + '\n', encoding='utf-8')
        try:
            run(src, sp, Path(d) / 'c.png')
            raise AssertionError('overflow not raised')
        except R.Overflow:
            pass
        tall = np.zeros((120, 30, 4), np.uint8)  # a narrow column: '가나다' only fits rotated, in the swapped box
        tall[..., 3] = 255
        rows = [dict(zip(COLS + ['rot'], ['2', '2', '28', '118', '가나다', fonts[0], '20', '#ffffff', '-', '0', 'all', '-',
                                          'none', '0', 'c', 'c', '0.8', '0', '0', '-90']))]
        rep = apply(tall, rows)
        assert rep[0]['size'] >= 16 and (tall[..., 0] > 200).any(1).sum() > 40  # ink runs down the column
        # glow=auto: dark lettering with a soft white alpha halo (sigma 3, gain 1.5) on a transparent sprite
        import cv2
        lab = Image.new('L', (200, 60))
        ImageDraw.Draw(lab).text((30, 12), 'ABCD', font=ImageFont.truetype(fonts[0], 30), fill=255)
        cm = np.array(lab) > 127
        gs = np.zeros((60, 200, 4), np.uint8)
        gs[..., :3] = 255
        gs[..., 3] = np.rint(np.clip(1.5 * cv2.GaussianBlur(cm.astype(np.float32), (0, 0), 3), 0, 1) * 255)
        gs[cm] = (10, 10, 10, 255)
        gcols = COLS + ['glow']
        rep = apply(gs, [dict(zip(gcols, ['0', '0', '200', '60', '가나다', fonts[0], '30', '#0a0a0a', '-', '0', 'alpha:250', '-',
                                         'clear', '0', 'c', 'c', '0.8', '0', '0', 'auto']))])
        gf = rep[0]['glow_fit']
        assert gf['soft'] and gf['glow'].startswith('#ffffff:3:') and rep[0]['glow'] == gf['glow'], rep[0]
        assert ((gs[..., 3] > 20) & (gs[..., 3] < 200) & (gs[..., :3].min(2) > 200)).sum() > 300  # halo re-rendered
        # fill2 + shadow on an opaque plate: red top half, blue bottom half, white copy offset down-right
        pl = np.full((60, 200, 4), (40, 80, 40, 255), np.uint8)
        rep = apply(pl, [dict(zip(COLS + ['fill2', 'shadow'], ['10', '5', '190', '55', '가나다', fonts[0], '36', '#ff0000', '-',
                                                               '0', 'all', '-', 'none', '0', 'c', 'c', '0.8', '0', '0',
                                                               '#0000ff', '#ffffff:3:3']))])
        red = np.nonzero(((pl[..., 0] > 200) & (pl[..., 2] < 60)).any(1))[0]
        blue = np.nonzero(((pl[..., 2] > 200) & (pl[..., 0] < 60)).any(1))[0]
        assert len(red) and len(blue) and red.mean() < blue.mean() and (pl[..., :3].min(2) > 230).sum() > 50, rep[0]
        assert (pl[:5] == (40, 80, 40, 255)).all() and (pl[55:] == (40, 80, 40, 255)).all()  # nothing outside the roi
    # pattern-preserving erase: vertical stripes (period 4) and a vertical gradient survive; rowfill would flatten them
    sp = np.full((12, 40, 4), 255, np.uint8)
    sp[:, ::4, :3] = 100
    sp[..., 1] = (np.arange(12) * 10)[:, None]  # plus a vertical gradient in G
    ink = np.zeros(sp.shape[:2], bool)
    ink[4:8, 10:22] = True
    assert _period(sp, ink) == 4
    for how in ('period', 'period:4', 'colfill'):
        pp = sp.copy()
        pp[ink, :3] = 0
        _pattern_erase(pp, (0, 0, 40, 12), ink, how)
        assert np.abs(pp.astype(int) - sp).max() <= 1, how
    row = dict(x0='0', y0='0', x1='40', y1='12', ko='', font='-', size='9', fill='-', stroke='-', stroke_w='0',
               detect='rgb:#000000:10', thr='-', erase='colfill', pad='0', align='c', valign='c')
    pp = sp.copy()
    pp[ink, :3] = 0
    pp[0, 30:33, :3] = 0  # ink on the roi's top row: colfill extrapolates from the clean pixels below
    assert apply(pp.copy(), [row])[0]['residual_px'] == 0
    pp[:, 36, :3] = 0  # a full-height dark line (overlapping art): the residue exclusions below are tested on it
    keep = pp.copy()
    r0 = apply(pp, [dict(row, erase='none', detect='rgb:#000000:10')])[0]
    assert r0['residual_px'] == 0  # erase=none is never checked
    r1 = apply(keep.copy(), [dict(row, erase='flat:#000000ff')])[0]  # an erase that leaves the ink: residual counted
    assert r1['residual_px'] > 0 and 'residual_fail' not in r1
    r2 = apply(keep.copy(), [dict(row, erase='flat:#000000ff', residue='0,0,40,12')])[0]
    assert r2['residual_counted'] == 0 and not r2['residual_fail']
    r3 = apply(keep.copy(), [dict(row, erase='flat:#000000ff', residue='3+0,0,40,8')])[0]
    assert r3['residual_tol'] == 3 and r3['residual_counted'] == 4 and r3['residual_fail']
    with tempfile.TemporaryDirectory() as d:
        src, spec, out = Path(d) / 's.png', Path(d) / 's.tsv', Path(d) / 'o.png'
        Image.fromarray(keep, 'RGBA').save(src)
        spec.write_text('\t'.join(row) + '\n' + '\t'.join(dict(row, erase='period').values()) + '\n', encoding='utf-8')
        run(src, spec, out)
        try:
            run(src, spec, out)
            raise AssertionError('existing output must be refused')
        except SystemExit:
            pass
        run(src, spec, out, force=True)
    print('typeset_spec selftest OK')


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a or a[0] == 'selftest':
        selftest()
    elif a[0] == 'run':
        kw = {}
        rest = a[1:]
        if '--force' in rest:
            rest.remove('--force')
            kw['force'] = True
        for opt in ('--proof', '--report'):
            if opt in rest:
                i = rest.index(opt)
                kw[opt[2:]] = rest[i + 1]
                del rest[i:i + 2]
        sys.exit(run(rest[0], rest[1], rest[2], **kw))
    elif a[0] == 'batch':  # batch <IT> [key ...]: every IT/typeset/specs/<key>.tsv (or the given keys)
        sys.exit(batch(a[1], a[2:]))
    elif a[0] == 'clusters':  # clusters <src.png> x0,y0,x1,y1 [detect] [thr|-] [gap]
        from PIL import Image
        arr = np.array(Image.open(a[1]).convert('RGBA'))
        thr_ = None if len(a) < 5 or a[4] == '-' else float(a[4])
        for c in clusters(arr, tuple(int(v) for v in a[2].split(',')), a[3] if len(a) > 3 else 'light', thr_,
                          int(a[5]) if len(a) > 5 else 6):
            print(*c, sep='\t')
    elif a[0] == 'grid':
        grid(a[1], a[2], int(a[3]) if len(a) > 3 else 50,
             tuple(int(v) for v in a[4].split(',')) if len(a) > 4 else None, float(a[5]) if len(a) > 5 else None)
    else:
        sys.exit(__doc__)
