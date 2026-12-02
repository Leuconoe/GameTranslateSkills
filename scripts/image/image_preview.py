#!/usr/bin/env python3
"""image_preview.py - look at textures without per-title scratch scripts (shared tool).

  python -I image_preview.py sheet <out.png> [--cell 360] [--width 1800] <png...>
        contact sheet: alpha composited on grey, each cell labelled with its file name (before/after rows: pass the
        files in pairs)
  python -I image_preview.py view <out.png> <in.png...> [--box x0,y0,x1,y1] [--max 1600] [--step N] [--zoom Z]
        one texture (or a box of it) on grey with a labelled coordinate grid (default step 100, 20 below 400 px), for
        reading spec boxes; --zoom Z enlarges Z x with nearest neighbour (grid labels stay source pixels; no --max
        downscale unless --max is given). Several inputs: the same box of each, stacked and labelled with the file name
        (e.g. one face band across every portrait variant)
  python -I image_preview.py selftest
Outputs are review aids only (RGB, downscaled), never inputs to a build.
"""
import argparse
import os
import sys

from PIL import Image, ImageDraw

GREY, BG = (90, 90, 110, 255), (30, 30, 30)


def on_grey(im):
    bg = Image.new('RGBA', im.size, GREY)
    bg.alpha_composite(im.convert('RGBA'))
    return bg


def sheet(files, cell=360, width=1800):
    cells = []
    for f in files:
        im = Image.open(f).convert('RGBA')
        s = min(1.0, cell / im.width)
        im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))))
        c = Image.new('RGBA', (cell, im.height + 14), GREY)
        c.alpha_composite(im, (0, 14))
        ImageDraw.Draw(c).text((2, 1), os.path.basename(f)[-60:], fill=(255, 255, 0, 255))
        cells.append(c)
    cols = max(1, width // (cell + 4))
    rows = [cells[i:i + cols] for i in range(0, len(cells), cols)]
    out = Image.new('RGB', (cols * (cell + 4), sum(max(c.height for c in r) + 4 for r in rows) or 1), BG)
    y = 0
    for r in rows:
        for i, c in enumerate(r):
            out.paste(c.convert('RGB'), (i * (cell + 4), y))
        y += max(c.height for c in r) + 4
    return out


def view(src, box=None, maxw=1600, step=None, zoom=1):
    im = Image.open(src).convert('RGBA')
    x0 = y0 = 0
    if box:
        x0, y0, x1, y1 = box
        im = im.crop((x0, y0, x1, y1))
    step = step or (100 if max(im.size) > 400 else 20)
    if zoom > 1:
        im = im.resize((im.width * zoom, im.height * zoom), Image.NEAREST)
    bg = on_grey(im)
    d = ImageDraw.Draw(bg)
    for x in range((-x0) % step, im.width // zoom, step):
        d.line([(x * zoom, 0), (x * zoom, im.height)], fill=(0, 255, 0, 120))
        d.text((x * zoom + 2, 2), str(x + x0), fill=(0, 255, 0, 255))
    for y in range((-y0) % step, im.height // zoom, step):
        d.line([(0, y * zoom), (im.width, y * zoom)], fill=(255, 0, 255, 120))
        d.text((2, y * zoom + 2), str(y + y0), fill=(255, 0, 255, 255))
    s = min(1.0, maxw / im.width)
    return bg.convert('RGB').resize((max(1, int(im.width * s)), max(1, int(im.height * s))))


def views(files, box=None, maxw=1600, step=None, zoom=1):
    """view of each file (same box), stacked with a file-name strip above each"""
    tiles = [view(f, box, maxw, step, zoom) for f in files]
    out = Image.new('RGB', (max(t.width for t in tiles), sum(t.height + 16 for t in tiles)), BG)
    y = 0
    for f, t in zip(files, tiles):
        ImageDraw.Draw(out).text((2, y + 2), os.path.basename(f)[-80:], fill=(255, 255, 0))
        out.paste(t, (0, y + 16))
        y += t.height + 16
    return out


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        a, b = os.path.join(t, 'a.png'), os.path.join(t, 'b.png')
        Image.new('RGBA', (800, 100), (255, 0, 0, 128)).save(a)
        Image.new('RGBA', (50, 50), (0, 0, 255, 0)).save(b)
        s = sheet([a, b, a], cell=300, width=700)
        assert s.size == (2 * 304, (50 + 14 + 4) + (37 + 14 + 4)), s.size  # row 1: tallest = b; row 2: a scaled
        assert s.getpixel((10, 30)) != BG  # red over grey in the first cell
        v = view(a, box=(100, 0, 500, 100), maxw=200)
        assert v.size == (200, 50)
        assert view(b).getpixel((25, 25)) == GREY[:3]  # transparent -> grey
        z = view(a, box=(100, 0, 140, 20), maxw=10 ** 6, step=10, zoom=4)
        assert z.size == (160, 80) and z.getpixel((40, 60))[1] > 200 and z.getpixel((42, 60))[1] < 200  # x=110 line
        st = views([a, b], box=(0, 0, 40, 40), zoom=2, maxw=10 ** 6)
        assert st.size == (80, 2 * (16 + 80)), st.size
    print('image_preview selftest OK')


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['sheet', 'view', 'selftest'])
    ap.add_argument('out', nargs='?')
    ap.add_argument('inputs', nargs='*')
    ap.add_argument('--cell', type=int, default=360)
    ap.add_argument('--width', type=int, default=1800)
    ap.add_argument('--box')
    ap.add_argument('--max', type=int)
    ap.add_argument('--step', type=int)
    ap.add_argument('--zoom', type=int, default=1)
    a = ap.parse_args(argv)
    if a.cmd == 'selftest':
        return selftest()
    if not a.out or not a.inputs:
        sys.exit(__doc__)
    if a.cmd == 'sheet':
        im = sheet(a.inputs, a.cell, a.width)
    else:
        mx = a.max or (10 ** 6 if a.zoom > 1 else 1600)
        box = tuple(map(int, a.box.split(','))) if a.box else None
        im = view(a.inputs[0], box, mx, a.step, a.zoom) if len(a.inputs) == 1 else views(a.inputs, box, mx, a.step, a.zoom)
    im.save(a.out)
    print(f'{a.cmd} -> {a.out} {im.size[0]}x{im.size[1]}')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
