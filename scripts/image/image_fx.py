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
  python -I image_fx.py selftest
Library: fit_glow(rgba, ink, region, plate) measures a soft halo (colour, gaussian sigma, gain) around hard lettering;
glow_layer(alpha01, glow) renders one; parse_glow / fmt_glow read and write the spec form '#rrggbb[aa]:sigma[:gain]'.
"""
import argparse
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


def selftest():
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
    ap.add_argument('cmd', choices=['twinclean', 'logomask', 'selftest'])
    ap.add_argument('args', nargs='*')
    ap.add_argument('--grow', type=int, default=1)
    ap.add_argument('--diff', type=int, default=24)
    ap.add_argument('--gain', type=float, default=3.0)
    a = ap.parse_args(argv)
    if a.cmd == 'selftest':
        return selftest()
    from PIL import Image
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
