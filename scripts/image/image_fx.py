#!/usr/bin/env python3
"""image_fx.py - shared raster helpers for the typesetters (unity_image.py, typeset_spec.py) and two stand-alone plate
operations (shared tool; replaces per-title glow-label / twin-clean / logo-mask scratch scripts).

  python -I image_fx.py twinclean <A.png> <B.png> <out.png> <rule> [--grow 1] [--diff 24]
        two same-size language variants of one sprite sheet (identical art, different baked labels) -> text-free plate.
        Text mask per variant = pixels inside the RGB boxes of `rule` ('r0-r1,g0-g1,b0-b1|...', union, alpha > 0) that lie
        within 3 px of an A/B difference (> --diff in any channel; art of the same colour is kept), holes filled, grown by
        --grow px. Clean = A where A has no text, else B where B has none, else Telea inpaint (both texts overlap).
  python -I image_fx.py logomask <logo_on_white.png> <out.png> [--gain 3]
        opaque logo on white (no alpha) -> white lettering whose alpha = ink coverage (255 - min RGB) * gain; then
        `unity_image.py halo <out.png> <alpha source> <final.png>` rebuilds the source's soft glow around it.
  python -I image_fx.py segments <png> [x0,y0,x1,y1] [--det 60] [--gap 10] [--plate #rgb|local]
        horizontal ink runs inside a box on an opaque plate (ink = max |RGBA - plate| > det; plate = border median) or a
        transparent sprite (alpha > 20): x y w h fill-ratio and the ink-core colour per run (`comps` covers alpha only)
  python -I image_fx.py snapspec <items.tsv> <out_spec.tsv>
        batch unity_image spec rows for many small labels. items columns: key png tex_id search(x0,y0,x1,y1) ja ko
        [mode det pad ext(L,R) gap minw] + any spec column (font, thr, dilate, erase, plate, align, rot, notes...) passed
        through; png relative to the items file. Box = ink bbox + pad, mode sticker/badge from the border, size from the
        ink height, fill = ink-core colour (ink_fill) unless given. `ja`/`ko` with `|` = labels of one strip paired in
        order with its ink runs (count mismatch fails); keys get _00, _01...
  python -I image_fx.py selftest
Library: fit_glow(rgba, ink, region, plate) measures a soft halo (colour, gaussian sigma, gain) around hard lettering;
glow_layer(alpha01, glow) renders one; parse_glow / fmt_glow read and write the spec form '#rrggbb[aa]:sigma[:gain]'.
"""
import argparse
import os
import sys

import cv2
import numpy as np

SIGMAS = (1.5, 2, 3, 4, 5, 6, 8, 10, 12, 14, 16, 18, 20)


def parse_glow(s):
    """'#rrggbb[aa]:sigma[:gain]' -> ((r, g, b, a), sigma, gain); gain defaults to 2 (a thin stroke blurred by sigma
    peaks near 0.5, so 2 gives a halo that is about opaque at the glyph edge)"""
    c, *v = s.strip().split(':')
    c = c.lstrip('#')
    col = tuple([int(c[i:i + 2], 16) for i in range(0, len(c), 2)] + [255] * (4 - len(c) // 2))
    return col, float(v[0]), float(v[1]) if len(v) > 1 else 2.0


def fmt_glow(g):
    col, s, k = g
    return '#%02x%02x%02x%s:%g:%g' % (col[:3] + ('%02x' % col[3] if col[3] != 255 else '', s, k))


def fit_glow(a, ink, region, plate=None):
    """soft halo around the hard lettering `ink` (bool HxW) inside `region` -> dict(glow=(col, sigma, gain), err, soft)
    or None when there is no halo. plate None = transparent sprite: halo intensity = alpha; else the opaque plate RGB:
    intensity = projection of (pixel - plate) onto (glow colour - plate), glow colour = the strongest 10% of the halo.
    Model (least squares over the halo): intensity ~ clip(gain * gaussian(ink, sigma), 0, 1).
    soft = the halo reaches beyond 2.5 px of the ink with mostly intermediate intensity (a glow), as opposed to a hard
    outline band or a 1 px anti-aliased rim."""
    if not ink.any():
        return None
    halo = region & ~cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    rgb = a[..., :3].astype(np.float32)
    if plate is None:
        t = a[..., 3].astype(np.float32) / 255
        act = halo & (t > 0.03)
        if act.sum() < 30:
            return None
        sel = act & (t < 0.8)
        sel = sel if sel.sum() >= 10 else act
        w = t[sel][:, None]
        col = tuple(int(round(v)) for v in (rgb[sel] * w).sum(0) / w.sum())
    else:
        d = rgb - np.asarray(plate, np.float32)[:3]
        n = np.linalg.norm(d, axis=-1)
        act = halo & (n > 24)
        if act.sum() < 30:
            return None
        top = act & (n >= np.percentile(n[act], 90))
        col = tuple(int(v) for v in np.median(rgb[top], axis=0))
        g = np.asarray(col, np.float32) - np.asarray(plate, np.float32)[:3]
        t = np.clip((d @ g) / max(float(g @ g), 1e-6), 0, 1)
    inkf = ink.astype(np.float32)
    tt = t[halo]
    best = None
    for s in SIGMAS:
        b = cv2.GaussianBlur(inkf, (0, 0), s)[halo]
        k = float((b * tt).sum() / max(float((b * b).sum()), 1e-6))
        e = float(((np.clip(k * b, 0, 1) - tt) ** 2).mean())
        if best is None or e < best[0]:
            best = (e, s, k)
    e, s, k = best
    dist = cv2.distanceTransform((~ink).astype(np.uint8), cv2.DIST_L2, 3)
    far = act & (dist > 2.5)
    soft = bool(far.sum() >= 20 and (far & (t > 0.04) & (t < 0.85)).sum() >= 0.5 * far.sum())
    return dict(glow=(col + (255,), float(s), round(k, 3)), err=round(e, 5), soft=soft)


def glow_layer(alpha01, glow):
    """RGBA uint8 glow alone for a text alpha map (float 0..1, padded by >= 3 sigma): colour with alpha
    clip(gain * gaussian(alpha, sigma), 0, 1) * colour alpha; composite it under the text"""
    col, s, k = glow
    ga = np.clip(cv2.GaussianBlur(alpha01.astype(np.float32), (0, 0), s) * k, 0, 1) * (col[3] / 255.0)
    out = np.zeros(alpha01.shape + (4,), np.uint8)
    out[..., :3] = col[:3]
    out[..., 3] = np.rint(ga * 255).astype(np.uint8)
    return out


def rule_mask(a, rule):
    """union of RGB boxes 'r0-r1,g0-g1,b0-b1|...' over pixels with alpha > 0"""
    m = np.zeros(a.shape[:2], bool)
    for box in rule.split('|'):
        mm = a[..., 3] > 0
        for ch, c in enumerate(box.split(',')):
            lo, hi = (int(v) for v in c.split('-'))
            mm &= (a[..., ch] >= lo) & (a[..., ch] <= hi)
        m |= mm
    return m


def fill_holes(m):
    n, lab = cv2.connectedComponents((~m).astype(np.uint8), connectivity=4)
    edge = np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])
    return m | ((lab > 0) & ~np.isin(lab, edge))


def twinclean(a, b, rule, grow=1, diff=24):
    """text-free plate from two language twins (see module doc); returns (clean RGBA, stats)"""
    assert a.shape == b.shape, ('twin sizes differ', a.shape, b.shape)
    near = cv2.dilate((np.abs(a.astype(int) - b.astype(int)).max(2) > diff).astype(np.uint8), np.ones((7, 7), np.uint8))
    k = np.ones((2 * grow + 1, 2 * grow + 1), np.uint8)
    ta, tb = (cv2.dilate(fill_holes(rule_mask(x, rule) & near.astype(bool)).astype(np.uint8), k).astype(bool)
              for x in (a, b))
    c = a.copy()
    use_b = ta & ~tb
    c[use_b] = b[use_b]
    both = ta & tb
    if both.any():
        m8 = both.astype(np.uint8)
        c[both, :3] = cv2.inpaint(np.ascontiguousarray(c[..., :3]), m8, 5, cv2.INPAINT_TELEA)[both]
        c[both, 3] = cv2.inpaint(np.ascontiguousarray(c[..., 3]), m8, 5, cv2.INPAINT_TELEA)[both]
    return c, dict(text_a=int(ta.sum()), from_b=int(use_b.sum()), inpainted=int(both.sum()))


def logomask(rgb, gain=3.0):
    """opaque logo on white -> white RGBA, alpha = (255 - min RGB) * gain (off-white noise < 6 -> 0)"""
    ink = 255.0 - rgb.astype(np.float32).min(axis=2)
    ink[ink < 6] = 0
    out = np.full(rgb.shape[:2] + (4,), 255, np.uint8)
    out[..., 3] = np.rint(np.clip(ink * gain, 0, 255)).astype(np.uint8)
    return out


def box_ref(s, plate=None):
    """reference colour of a crop: None for a transparent sprite (border alpha median < 10), else `plate`
    (#rrggbb[aa] | local = most common colour) or the border median"""
    border = np.concatenate([s[0], s[-1], s[:, 0], s[:, -1]]).astype(int)
    if plate and plate.startswith('#'):
        c = plate.lstrip('#')
        return np.array([int(c[i:i + 2], 16) for i in range(0, len(c), 2)] + [255] * (4 - len(c) // 2))
    if plate == 'local':
        u, n = np.unique(s.reshape(-1, 4).astype(int), axis=0, return_counts=True)
        return u[n.argmax()]
    return None if np.median(border[:, 3]) < 10 else np.median(border, axis=0)


def ink_of(s, ref, det):
    """ink mask of a crop: alpha > 20 on a transparent sprite (ref None), else max |RGBA - ref| > det"""
    return s[:, :, 3] > 20 if ref is None else np.abs(s.astype(int) - ref).max(axis=2) > det


def ink_runs(ink, gap=6, minw=1):
    """horizontal ink runs of a mask: columns with ink, split where the empty gap exceeds `gap` px ->
    [(x, y, w, h, fill ratio)] in mask coordinates, runs narrower than minw dropped"""
    cols = np.flatnonzero(ink.any(axis=0))
    out = []
    if not len(cols):
        return out
    cuts = np.flatnonzero(np.diff(cols) > gap + 1)
    for s0, s1 in zip(np.r_[0, cuts + 1], np.r_[cuts, len(cols) - 1]):
        x0, x1 = cols[s0], cols[s1]
        ys = np.flatnonzero(ink[:, x0:x1 + 1].any(axis=1))
        if x1 - x0 + 1 >= minw:
            out.append((int(x0), int(ys[0]), int(x1 - x0 + 1), int(ys[-1] - ys[0] + 1),
                        float(ink[ys[0]:ys[-1] + 1, x0:x1 + 1].mean())))
    return out


def ink_fill(s, ink, ref):
    """text colour sampled from the source ink core (small or glowing lettering where ring fitting misreads the halo):
    transparent sprite -> median RGB of ink pixels with alpha in the top 20 %; plate -> of the 25 % farthest from it"""
    px = s[ink].astype(int)
    assert len(px), 'ink_fill: no ink'
    if ref is None:
        core = px[px[:, 3] >= np.percentile(px[:, 3], 80)]
    else:
        d = np.abs(px - ref).max(axis=1)
        core = px[d >= np.percentile(d, 75)]
    return '#%02x%02x%02x' % tuple(int(v) for v in np.median(core[:, :3], axis=0))


SPEC_COLS = ('key status mode tex_id box also tex_id_p2 ja ko font fill bands tbox size sx thr align notes ref scale dilate '
             'erase plate clip glow rot').split()
SNAP_KEYS = ('png', 'search', 'det', 'pad', 'ext', 'gap', 'minw')


def snap_rows(a, it):
    """one snapspec item -> unity_image spec rows. Search box x0,y0,x1,y1 is snapped to the ink bbox + pad; mode
    sticker (transparent border) or badge; size from the ink height; fill sampled from the ink core unless given.
    ja/ko with `|` = several labels in one strip: the ink runs (split at > gap px, >= minw px wide) are paired in order."""
    x0, y0, x1, y1 = (int(v) for v in it['search'].split(','))
    s = a[y0:y1, x0:x1]
    ref = box_ref(s, it.get('plate'))
    ink = ink_of(s, ref, int(it.get('det') or 45))
    ja, ko = it.get('ja', '').split('|'), it['ko'].split('|')
    if len(ko) > 1:
        runs = ink_runs(ink, int(it.get('gap') or 6), int(it.get('minw') or 1))
        assert len(runs) == len(ko) == len(ja), (it['key'], 'runs', [r[:4] for r in runs], 'labels', len(ko))
        parts = [(f"{it['key']}_{i:02d}", (rx, 0, rx + rw, ink.shape[0]), j, k)
                 for i, ((rx, _, rw, _, _), j, k) in enumerate(zip(runs, ja, ko))]
    else:
        parts = [(it['key'], (0, 0, ink.shape[1], ink.shape[0]), ja[0], ko[0])]
    pad = int(it.get('pad') or 4)
    L, R = (int(v) for v in (it.get('ext') or '0,0').split(','))
    rows = []
    for key, (px0, py0, px1, py1), j, k in parts:
        sub_ink = np.zeros_like(ink)
        sub_ink[py0:py1, px0:px1] = ink[py0:py1, px0:px1]
        ys, xs = np.nonzero(sub_ink)
        assert len(xs), (key, 'no ink in the search box')
        bx0, by0 = max(x0 + xs.min() - pad, 0), max(y0 + ys.min() - pad, 0)
        bx1, by1 = min(x0 + xs.max() + 1 + pad, a.shape[1]), min(y0 + ys.max() + 1 + pad, a.shape[0])
        w, h = bx1 - bx0, by1 - by0
        r = {c: '' for c in SPEC_COLS}
        r.update(key=key, status='typeset', mode=it.get('mode') or ('sticker' if ref is None else 'badge'),
                 box=f'{bx0},{by0},{w},{h}', ja=j, ko=k, tbox=f'{-L},0,{w + L + R},{h}',
                 size=str(max(int((h - 2 * pad) / 0.9), 12)), fill=ink_fill(s, sub_ink, ref), bands='none',
                 align='center')
        r.update({c: v for c, v in it.items() if c in SPEC_COLS and v and c not in ('key', 'ja', 'ko')})
        rows.append(r)
    return rows


def snapspec(items_path, out_path):
    """items TSV (key png tex_id search ja ko [mode det pad ext gap minw] [any spec column]) -> spec TSV"""
    from PIL import Image
    imgs, rows = {}, []
    with open(items_path, encoding='utf-8') as h:
        hdr = h.readline().rstrip('\n').split('\t')
        items = [dict(zip(hdr, ln.rstrip('\n').split('\t'))) for ln in h if ln.strip() and not ln.startswith('#')]
    base = os.path.dirname(os.path.abspath(items_path))
    for it in items:
        p = os.path.join(base, it['png'])
        if p not in imgs:
            imgs[p] = np.asarray(Image.open(p).convert('RGBA'))
        rows += snap_rows(imgs[p], it)
    with open(out_path, 'w', encoding='utf-8', newline='\n') as h:
        h.write('\t'.join(SPEC_COLS) + '\n' + ''.join('\t'.join(r[c] for c in SPEC_COLS) + '\n' for r in rows))
    return rows


def selftest():
    # segments / snapspec / ink colour on synthetic plates
    pl = np.zeros((30, 200, 4), np.uint8)
    pl[:] = (30, 40, 90, 255)
    pl[8:22, 20:50] = pl[8:22, 56:70] = (250, 240, 200, 255)  # label 1 = two glyph blocks 6 px apart
    pl[10:20, 120:160] = (250, 240, 200, 255)  # label 2
    pl[7, 20:50] = (140, 140, 140, 255)  # AA rim: not the core colour
    ref = box_ref(pl)
    assert list(ref) == [30, 40, 90, 255]
    rr = ink_runs(ink_of(pl, ref, 45), gap=6)
    assert [r[:4] for r in rr] == [(20, 7, 50, 15), (120, 10, 40, 10)], rr
    assert ink_fill(pl, ink_of(pl, ref, 45), ref) == '#faf0c8'
    rows = snap_rows(pl, dict(key='k', search='0,0,200,30', ja='a|b', ko='가|나', font='F', align='right', ext='0,10'))
    assert [r['box'] for r in rows] == ['16,3,58,23', '116,6,48,18'] and rows[0]['key'] == 'k_00' and rows[1]['ko'] == '나'
    assert rows[0]['mode'] == 'badge' and rows[0]['font'] == 'F' and rows[0]['align'] == 'right'
    assert rows[0]['tbox'] == '0,0,68,23' and rows[0]['fill'] == '#faf0c8'
    sp = np.zeros((20, 40, 4), np.uint8)  # transparent sprite: glowing text, core alpha 255, halo 60
    sp[4:16, 8:32] = (255, 200, 0, 60)
    sp[8:12, 12:28] = (255, 255, 255, 255)
    r1 = snap_rows(sp, dict(key='s', search='0,0,40,20', ko='가'))[0]
    assert r1['mode'] == 'sticker' and r1['fill'] == '#ffffff' and r1['box'] == '4,0,32,20', r1
    g = parse_glow('#ffeecc:4')
    assert g == ((255, 238, 204, 255), 4.0, 2.0) and parse_glow(fmt_glow(g)) == g
    assert parse_glow('#10203080:2.5:1.5') == ((16, 32, 48, 128), 2.5, 1.5) and fmt_glow(parse_glow('#10203080:2.5:1.5')) == '#10203080:2.5:1.5'
    # transparent sprite: black core, white soft glow alpha = clip(2 * blur(core, 4)) -> sigma/gain recovered, soft
    core = np.zeros((60, 120), bool)
    core[25:35, 20:100] = True
    a = np.zeros((60, 120, 4), np.uint8)
    a[..., :3] = 255
    a[..., 3] = np.rint(np.clip(2 * cv2.GaussianBlur(core.astype(np.float32), (0, 0), 4), 0, 1) * 255)
    a[core] = (0, 0, 0, 255)
    f = fit_glow(a, a[..., 3] >= 250, np.ones(core.shape, bool))
    assert f and f['soft'] and f['glow'][1] == 4 and abs(f['glow'][2] - 2) < 0.2 and min(f['glow'][0][:3]) >= 250, f
    # hard 2 px white outline + 1 px AA rim: no soft halo
    h = np.zeros_like(a)
    h[23:37, 18:102] = (255, 255, 255, 255)
    h[25:35, 20:100] = (0, 0, 0, 255)
    h[22, 18:102] = h[37, 18:102] = (255, 255, 255, 120)
    fh = fit_glow(h, h[..., 3] >= 250, np.ones(core.shape, bool))
    assert fh is None or not fh['soft'], fh
    # opaque plate: yellow glow fading into a blue plate around a white core
    plate = np.array([40, 40, 120], np.float32)
    t = np.clip(2 * cv2.GaussianBlur(core.astype(np.float32), (0, 0), 3), 0, 1)[..., None]
    o = np.dstack([np.rint(plate + t * (np.array([250, 230, 40], np.float32) - plate)), np.full(core.shape, 255)])
    o = o.astype(np.uint8)
    o[core] = (255, 255, 255, 255)
    fo = fit_glow(o, core, np.ones(core.shape, bool), plate)
    # the halo never shows the pure glow colour next to the core: colour = strongest halo blend, gain compensates
    gc, gs, gk = fo['glow'] if fo else (None, 0, 0)
    eff = gk * (np.array(gc[:3], np.float32) - plate) / (np.array([250, 230, 40], np.float32) - plate)
    assert fo['soft'] and gs == 3 and (np.abs(eff - 2) < 0.25).all(), (fo, eff)
    gl = glow_layer(core.astype(np.float32), ((255, 0, 0, 255), 3.0, 2.0))
    assert gl.shape == (60, 120, 4) and (gl[..., 0] == 255).all() and gl[30, 60, 3] == 255 and 0 < gl[20, 60, 3] < 255
    assert gl[0, 0, 3] == 0
    # twinclean: same gradient art, blue labels at different places (overlapping in one spot) in A and B
    art = np.dstack([np.tile(np.arange(80, dtype=np.uint8) * 3, (40, 1)), np.full((40, 80), 90, np.uint8),
                     np.full((40, 80), 60, np.uint8), np.full((40, 80), 255, np.uint8)])
    A, B = art.copy(), art.copy()
    A[10:20, 10:30] = (10, 10, 200, 255)
    B[10:20, 25:45] = (10, 10, 200, 255)
    c, st = twinclean(A, B, '0-40,0-40,120-255', grow=1)
    assert st['inpainted'] > 0 and (c[12, 12] == art[12, 12]).all() and (c[12, 40] == art[12, 40]).all(), st
    assert (np.abs(c.astype(int) - art).max(2) > 60).sum() == 0 and (c[30:] == art[30:]).all()
    w = np.full((4, 4, 3), 255, np.uint8)
    w[1, 1], w[2, 2] = (0, 0, 0), (250, 250, 250)
    m = logomask(w)
    assert m[1, 1, 3] == 255 and m[2, 2, 3] == 0 and m[0, 0, 3] == 0 and (m[..., :3] == 255).all()
    print('image_fx selftest OK')
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('cmd', choices=['twinclean', 'logomask', 'segments', 'snapspec', 'selftest'])
    ap.add_argument('args', nargs='*')
    ap.add_argument('--grow', type=int, default=1)
    ap.add_argument('--diff', type=int, default=24)
    ap.add_argument('--gain', type=float, default=3.0)
    ap.add_argument('--det', type=int, default=60)
    ap.add_argument('--gap', type=int, default=10)
    ap.add_argument('--plate', help='segments: #rrggbb[aa] | local (default: border median)')
    a = ap.parse_args(argv)
    if a.cmd == 'selftest':
        return selftest()
    from PIL import Image
    if a.cmd == 'segments':
        im = np.asarray(Image.open(a.args[0]).convert('RGBA'))
        x0, y0, x1, y1 = (int(v) for v in a.args[1].split(',')) if len(a.args) > 1 else (0, 0, im.shape[1], im.shape[0])
        s = im[y0:y1, x0:x1]
        ref = box_ref(s, a.plate)
        ink = ink_of(s, ref, a.det)
        print('plate', 'transparent' if ref is None else [int(v) for v in ref])
        print('x\ty\tw\th\tfill_ratio\tink')
        for rx, ry, rw, rh, fr in ink_runs(ink, a.gap):
            sub = np.zeros_like(ink)
            sub[ry:ry + rh, rx:rx + rw] = ink[ry:ry + rh, rx:rx + rw]
            print(f'{x0 + rx}\t{y0 + ry}\t{rw}\t{rh}\t{fr:.2f}\t{ink_fill(s, sub, ref)}')
        return 0
    if a.cmd == 'snapspec':
        print('snapspec ->', a.args[1], 'rows', len(snapspec(a.args[0], a.args[1])))
        return 0
    if a.cmd == 'twinclean':
        if len(a.args) != 4:
            sys.exit(__doc__)
        A, B = (np.array(Image.open(p).convert('RGBA')) for p in a.args[:2])
        c, st = twinclean(A, B, a.args[3], a.grow, a.diff)
        Image.fromarray(c, 'RGBA').save(a.args[2])
        print('twinclean ->', a.args[2], st)
    else:
        if len(a.args) != 2:
            sys.exit(__doc__)
        Image.fromarray(logomask(np.array(Image.open(a.args[0]).convert('RGB')), a.gain)).save(a.args[1])
        print('logomask ->', a.args[1])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
