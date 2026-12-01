#!/usr/bin/env python3
"""bg_unmix.py - put an imagegen edit made over a solid background back onto a transparent texture (shared tool).

imagegen returns opaque images, so a transparent logo crop is composited over a known solid colour before the edit.
This recovers straight RGBA from the result with the minimum-alpha unmix (per pixel the smallest alpha that explains
the colour over that background; the matching ink colour follows) and pastes it into the source inside one box.

  python -I bg_unmix.py <src.png> <gen.png> <out.png> --bg #rrggbb --at x,y --box x0,y0,x1,y1 [--floor 0.06]
      src   full source texture (RGBA); gen = edited crop (same size as the crop that was sent); --at = crop origin in src
      box   region of src replaced by the unmixed crop (source text area + margin); everything else stays byte-identical
      floor alpha below this is cleared (imagegen background noise); --bg auto = median of the gen border pixels
  python -I bg_unmix.py selftest
"""
import sys

import numpy as np
from PIL import Image


def unmix(rgb, bg, floor=0.06):
    """rgb HxWx3 float 0..255 over solid bg -> (HxWx4 uint8 straight RGBA)."""
    bg = np.asarray(bg, float)
    hi = np.where(rgb > bg, (rgb - bg) / np.maximum(255 - bg, 1), 0)
    lo = np.where(rgb < bg, (bg - rgb) / np.maximum(bg, 1), 0)
    a = np.clip(np.maximum(hi, lo).max(-1), 0, 1)
    a[a < floor] = 0
    ink = np.where(a[..., None] > 0, (rgb - (1 - a[..., None]) * bg) / np.maximum(a[..., None], 1e-6), 0)
    return np.dstack([np.clip(ink, 0, 255), a * 255]).round().astype(np.uint8)


def paste(src, gen, bg, at, box, floor=0.06):
    """src HxWx4 uint8; gen crop RGB(A); at crop origin; box x0,y0,x1,y1 in src coords -> new src array."""
    g = np.asarray(gen, float)[..., :3]
    if isinstance(bg, str) and bg == 'auto':
        edge = np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]])
        bg = np.median(edge, 0)
    u = unmix(g, bg, floor)
    out = src.copy()
    x0, y0, x1, y1 = box
    ax, ay = at
    out[y0:y1, x0:x1] = u[y0 - ay:y1 - ay, x0 - ax:x1 - ax]
    return out, [float(v) for v in np.ravel(bg)]


def selftest():
    bg = (90, 90, 90)
    src = np.zeros((20, 30, 4), np.uint8)
    src[2:4, 2:4] = (200, 30, 30, 255)  # protected pixel outside the box
    ink = np.zeros((10, 20, 4), float)
    ink[3:7, 5:15] = (0, 0, 0, 255)
    ink[3:7, 15:17] = (230, 40, 40, 128)
    a = ink[..., 3:] / 255
    gen = ink[..., :3] * a + np.array(bg) * (1 - a)
    out, b = paste(src, gen, 'auto', (8, 6), (10, 8, 28, 16))
    assert b == [90.0, 90.0, 90.0]
    assert (out[2:4, 2:4] == src[2:4, 2:4]).all() and (out[:8] == src[:8]).all()
    blk = out[6 + 3:6 + 7, 8 + 5:8 + 15]
    assert (blk[..., 3] == 255).all() and (blk[..., :3] <= 1).all()
    red = out[9, 8 + 15].astype(float)  # min-alpha unmix: re-composited over bg it must give the gen colour back
    assert red[3] > 0 and red[0] > 200
    assert np.abs(red[:3] * red[3] / 255 + np.array(bg) * (1 - red[3] / 255) - gen[3, 15]).max() <= 2
    assert (out[6:16, 10:12, 3] == 0).all()  # background -> transparent
    print('bg_unmix selftest ok: ink + half-alpha colour recovered, outside box untouched')


def main(a):
    if a[:1] == ['selftest']:
        return selftest()
    opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
    src = np.array(Image.open(a[0]).convert('RGBA'))
    gen = np.array(Image.open(a[1]).convert('RGB'))
    bg = opt('--bg', 'auto')
    bg = bg if bg == 'auto' else tuple(int(bg.lstrip('#')[i:i + 2], 16) for i in (0, 2, 4))
    out, b = paste(src, gen, bg, tuple(map(int, opt('--at').split(','))), tuple(map(int, opt('--box').split(','))),
                   float(opt('--floor', 0.06)))
    Image.fromarray(out, 'RGBA').save(a[2])
    print(f'unmixed over bg {b} -> {a[2]}; changed px {int((out != src).any(2).sum())}')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
