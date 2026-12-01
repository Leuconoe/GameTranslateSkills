#!/usr/bin/env python3
"""typewriter.py - Korean typewriter-animation frames for baked-text strips (GameTranslateSkills shared tool).

A typing animation stored as N textures (one per frame, e.g. the TIDs of one container) shows a growing prefix of
one or more text lines on a flat background (IME composition underlines may appear under the line being typed).
Every frame is rebuilt with the Korean prefix whose rendered width fraction matches the source frame's ink-width
fraction of that line: monotonic over the frames, >= 1 character once the source line shows ink, the full line
once the source line is (nearly) complete. All frames share one baseline / left anchor per line.

  python -I -X utf8 typewriter.py run <IT> <spec.tsv> [--root <dir>]
  python -I -X utf8 typewriter.py selftest

Spec TSV (header row; '#' lines ignored), one row per text line of a frame group:
  frames  key prefix: the frames are <IT>/source_png/<frames>@<offset>.png in offset order
  line    1-based text band, top to bottom (bands = rows of ink over the union of all frames; a thin band such as
          a composition underline merges into the band above it)
  ko      full Korean line ('' = erase only)
  font size fill   TTF path ({FONTS} = $GT_FONTS or E:/NSW/_tools/_fonts; variable font path#700), px size, #rrggbb
  dx dy   optional offsets (default 0): Korean ink left = source ink left, ink centres aligned (last frame)
Outputs per frame key: <root>/out/<key>.png, <root>/reports/<key>.json (typeset_spec-compatible: rows,
residual_rows, changed_outside_roi_px) and one proof sheet per group <root>/proofs/<frames>.typewriter.png;
<root> defaults to <IT>/typeset, earlier outputs move to <root>/superseded/<stamp>/.
Ink = alpha >= 128 and mean RGB < INK (dark text on a light background). The erase box of a line is the union ink
box of its band over all frames plus the Korean ink box, grown by PAD, filled with the mode colour of its border.
Exit 1 on a band-count mismatch, Korean outside the canvas, overlapping boxes, residual ink or a change outside.
"""
import hashlib
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import raster_typeset as R  # noqa: E402

INK, PAD, GAP = 200, 6, 2


def _fontpath(p):
    return p.replace('{FONTS}', os.environ.get('GT_FONTS', 'E:/NSW/_tools/_fonts'))


def ink(a):
    return (a[..., 3] >= 128) & (a[..., :3].astype(int).mean(2) < INK)


def bands(m):
    rows = np.flatnonzero(m.any(1))
    if not len(rows):
        return []
    b = [[int(r[0]), int(r[-1]) + 1] for r in np.split(rows, np.flatnonzero(np.diff(rows) > GAP) + 1)]
    hmax = max(y1 - y0 for y0, y1 in b)
    out = []
    for y0, y1 in b:
        if out and y1 - y0 < 0.3 * hmax:  # underline / dots below the line
            out[-1][1] = y1
        else:
            out.append([y0, y1])
    return out


def load(spec):
    lines = [l.rstrip('\r\n') for l in Path(spec).read_text(encoding='utf-8-sig').split('\n')]
    lines = [l for l in lines if l.strip() and not l.startswith('#')]
    hdr = lines[0].split('\t')
    groups = {}
    for l in lines[1:]:
        g = dict(zip(hdr, l.split('\t')))
        groups.setdefault(g['frames'], []).append(g)
    return groups


def prefix_len(frac, adv):
    """chars of the Korean line for a source ink-width fraction (adv[n] = advance of the first n chars)"""
    n_all = len(adv) - 1
    if frac <= 0 or not n_all:
        return 0
    if frac >= 0.98:
        return n_all
    return max(1, min(range(n_all + 1), key=lambda n: abs(adv[n] - frac * adv[-1])))


def _plan(A, M, lines):
    H, W = A[0].shape[:2]
    U = np.logical_or.reduce(M)
    bd = bands(U)
    if len(bd) != len(lines):
        raise SystemExit(f'{len(bd)} ink bands {bd} but {len(lines)} spec lines')
    plan = []
    for L in sorted(lines, key=lambda g: int(g['line'])):
        y0, y1 = bd[int(L['line']) - 1]
        ub, last = R.bbox(U[y0:y1]), R.bbox(M[-1][y0:y1])
        if last is None:
            raise SystemExit(f'line {L["line"]}: last frame has no ink in band {y0}-{y1}')
        ko, size = L['ko'], int(L['size'])
        f = R._font(_fontpath(L['font']), size)
        p = dict(line=int(L['line']), band=(y0, y1), jl=last[0], jr=last[2], ko=ko, font=L['font'], size=size, f=f,
                 fill=tuple(int(L['fill'].lstrip('#')[i:i + 2], 16) for i in (0, 2, 4)),
                 adv=[f.getlength(ko[:n]) for n in range(len(ko) + 1)])
        kb = (last[0], y0 + ub[1], last[0], y0 + ub[1])
        if ko:
            fb = f.getbbox(ko, anchor='ls')
            ox = last[0] + int(L.get('dx') or 0) - fb[0]
            oy = round(y0 + (last[1] + last[3]) / 2 - (fb[1] + fb[3]) / 2) + int(L.get('dy') or 0)
            p['origin'] = (ox, oy)
            kb = (ox + fb[0], oy + fb[1], ox + fb[2], oy + fb[3])
            if kb[0] < 0 or kb[1] < 0 or kb[2] > W or kb[3] > H:
                raise R.Overflow(f'line {L["line"]}: Korean ink {kb} outside the {W}x{H} canvas')
        p['roi'] = (max(0, min(ub[0], kb[0]) - PAD), max(0, min(y0 + ub[1], kb[1]) - PAD),
                    min(W, max(ub[2], kb[2]) + PAD), min(H, max(y0 + ub[3], kb[3]) + PAD))
        plan.append(p)
    for p, q in zip(plan, plan[1:]):
        if p['roi'][3] > q['roi'][1]:
            raise R.Overflow(f'erase boxes of lines {p["line"]} and {q["line"]} overlap: {p["roi"]} {q["roi"]}')
    return plan


def _frame(a, m, plan, state):
    from PIL import Image, ImageDraw
    b, rows = a.copy(), []
    H, W = a.shape[:2]
    for p in plan:
        x0, y0, x1, y1 = p['roi']
        edge = np.concatenate([a[y0, x0:x1], a[y1 - 1, x0:x1], a[y0:y1, x0], a[y0:y1, x1 - 1]])
        b[y0:y1, x0:x1] = Counter(map(tuple, edge.tolist())).most_common(1)[0][0]
    left = ink(b)
    for j, p in enumerate(plan):
        xs = np.flatnonzero(m[p['band'][0]:p['band'][1]].any(0))
        fr = 0.0 if not len(xs) else max(1e-6, (xs[-1] + 1 - p['jl']) / max(1, p['jr'] - p['jl']))
        fr = state[j][0] = max(fr, state[j][0])
        n = state[j][1] = max(prefix_len(fr, p['adv']), state[j][1])
        if n:
            lay = Image.new('L', (W, H))
            ImageDraw.Draw(lay).text(p['origin'], p['ko'][:n], font=p['f'], fill=255, anchor='ls')
            al = np.array(lay).astype(float)[..., None] / 255
            x0, y0, x1, y1 = p['roi']
            if al[:y0].any() or al[y1:].any() or al[:, :x0].any() or al[:, x1:].any():
                raise R.Overflow(f'line {p["line"]}: prefix ink leaves its erase box')
            b[..., :3] = np.rint(b[..., :3] * (1 - al) + np.array(p['fill']) * al).astype(np.uint8)
            b[..., 3] = np.rint(b[..., 3] * (1 - al[..., 0]) + 255 * al[..., 0]).astype(np.uint8)
        rows.append(dict(row=j + 1, line=p['line'], roi=p['roi'], ko=p['ko'][:n], ko_full=p['ko'], chars=n,
                         frac=round(fr, 4), size=p['size'], font=p['font'],
                         residual_px=int(left[p['band'][0]:p['band'][1]].sum())))
    return b, rows


def _proof(pairs, path, scale=0.4):
    from PIL import Image
    tiles = []
    for a, b, roi in pairs:
        x0, y0, x1, y1 = roi
        t = np.concatenate([a[y0:y1, x0:x1], np.full((y1 - y0, 6, 4), (255, 0, 0, 255), np.uint8), b[y0:y1, x0:x1]], 1)
        im = Image.fromarray(np.ascontiguousarray(t), 'RGBA')
        tiles.append(im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS))
    sheet = Image.new('RGBA', (max(t.width for t in tiles), sum(t.height + 3 for t in tiles)), (60, 60, 60, 255))
    y = 0
    for t in tiles:
        sheet.paste(t, (0, y))
        y += t.height + 3
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)


def run(it, spec, root=None):
    from PIL import Image
    it = Path(it)
    root = Path(root) if root else it / 'typeset'
    stamp, fail = time.strftime('%Y%m%d_%H%M%S'), []
    for g, lines in load(spec).items():
        keys = sorted((p.relative_to(it / 'source_png').as_posix()[:-4] for p in (it / 'source_png').glob(f'{g}@*.png')),
                      key=lambda k: int(k.rsplit('@', 1)[1]))
        try:
            if not keys:
                raise SystemExit(f'no frames {g}@*')
            A = [np.array(Image.open(it / 'source_png' / f'{k}.png').convert('RGBA')) for k in keys]
            M = [ink(a) for a in A]
            plan = _plan(A, M, lines)
        except (SystemExit, Exception) as e:  # noqa: BLE001 - one bad group must not stop the others
            print(f'FAIL {g}: {e}')
            fail.append(g)
            continue
        fonts = {p['font']: hashlib.sha256(Path(_fontpath(p['font']).partition('#')[0]).read_bytes()).hexdigest()
                 for p in plan if p['ko']}
        state, pairs = [[0.0, 0] for _ in plan], []
        union = np.zeros(A[0].shape[:2], bool)
        for p in plan:
            union[p['roi'][1]:p['roi'][3], p['roi'][0]:p['roi'][2]] = True
        box = R.bbox(union)
        for i, (k, a, m) in enumerate(zip(keys, A, M)):
            b, rows = _frame(a, m, plan, state)
            outside = int(((b != a).any(2) & ~union).sum())
            out, rp = root / 'out' / f'{k}.png', root / 'reports' / f'{k}.json'
            for f in (out, rp):
                if f.exists():
                    q = root / 'superseded' / stamp / f.relative_to(root)
                    q.parent.mkdir(parents=True, exist_ok=True)
                    f.rename(q)
                f.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(b, 'RGBA').save(out)
            bad = [r['row'] for r in rows if r['residual_px']]
            res = dict(tool='typewriter', frames=g, frame=i + 1, of=len(keys), src=str(it / 'source_png' / f'{k}.png'),
                       spec=str(spec), out=str(out), rows=rows, fonts=fonts, changed_outside_roi_px=outside,
                       residual_rows=bad,
                       src_sha256=hashlib.sha256((it / 'source_png' / f'{k}.png').read_bytes()).hexdigest(),
                       out_sha256=hashlib.sha256(out.read_bytes()).hexdigest())
            rp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
            if bad or outside:
                fail.append(k)
            pairs.append((a, b, box))
        pp = root / 'proofs' / f'{g}.typewriter.png'
        if pp.exists():
            q = root / 'superseded' / stamp / pp.relative_to(root)
            q.parent.mkdir(parents=True, exist_ok=True)
            pp.rename(q)
        _proof(pairs, pp)
        print(f'{g}: {len(keys)} frames, chars per line ' +
              ' '.join(f'L{p["line"]}={s[1]}/{len(p["ko"])}' for p, s in zip(plan, state)))
    print(f'typewriter fail {len(fail)} {fail[:20]}')
    return 1 if fail else 0


def selftest():
    import tempfile
    from PIL import Image, ImageDraw
    fonts = [p for p in (os.environ.get('GT_TEST_FONT'), 'E:/NSW/_tools/_fonts/NotoSansKR-Regular.ttf',
                         'C:/Windows/Fonts/malgun.ttf') if p and os.path.exists(p)]
    assert fonts, 'selftest needs a Korean TTF (GT_TEST_FONT)'
    assert bands(np.array([[0], [1], [1], [1], [1], [1], [1], [0], [0], [0], [1], [0], [0], [0], [1], [1], [1], [1],
                           [1], [1]], bool)) == [[1, 11], [14, 20]]  # thin underline row merged into line 1
    assert prefix_len(0, [0, 10, 20]) == 0 and prefix_len(0.01, [0, 10, 20]) == 1 and prefix_len(0.99, [0, 10, 20]) == 2
    f = R._font(fonts[0], 30)
    with tempfile.TemporaryDirectory() as d:
        it = Path(d)
        src = 'ABCDEF'
        for i in range(len(src) + 1):  # frame 0 is empty
            im = Image.new('RGBA', (400, 100), (255, 255, 255, 255))
            dr = ImageDraw.Draw(im)
            dr.text((20, 50), src[:i], font=f, fill=(0, 0, 0, 255), anchor='ls')
            if 0 < i < len(src):
                dr.line([(20, 58), (20 + f.getlength(src[:i]), 58)], fill=(0, 0, 0, 255))  # composition underline
            im.putpixel((399, 99), (230, 230, 180, 255))  # a light mark outside every box must stay untouched
            p = it / 'source_png' / f'G/x.CL3@{1000 + i * 64}.png'
            p.parent.mkdir(parents=True, exist_ok=True)
            im.save(p)
        sp = it / 's.tsv'
        sp.write_text('frames\tline\tko\tfont\tsize\tfill\n' + f'G/x.CL3\t1\t가나다\t{fonts[0]}\t30\t#000000\n',
                      encoding='utf-8')
        assert run(it, sp) == 0
        reps = [json.loads(p.read_text(encoding='utf-8')) for p in
                sorted((it / 'typeset/reports/G').glob('*.json'), key=lambda p: int(p.stem.split('@')[1]))]
        n = [r['rows'][0]['chars'] for r in reps]
        assert n[0] == 0 and n[1] >= 1 and n[-1] == 3 and n == sorted(n), n
        assert all(r['changed_outside_roi_px'] == 0 and not r['residual_rows'] for r in reps)
        last = np.array(Image.open(it / 'typeset/out/G/x.CL3@1384.png'))
        assert ink(last).sum() > 100 and tuple(last[99, 399]) == (230, 230, 180, 255)
        assert run(it, sp) == 0 and len(list((it / 'typeset/superseded').rglob('*.*'))) == 2 * 7 + 1
        sp.write_text('frames\tline\tko\tfont\tsize\tfill\n' + f'G/x.CL3\t1\t{"가" * 40}\t{fonts[0]}\t30\t#000000\n',
                      encoding='utf-8')
        assert run(it, sp) == 1  # wider than the canvas
    print('typewriter selftest OK')


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a or a[0] == 'selftest':
        selftest()
    elif a[0] == 'run':
        root = None
        if '--root' in a:
            i = a.index('--root')
            root = a[i + 1]
            del a[i:i + 2]
        sys.exit(run(a[1], a[2], root))
    else:
        sys.exit(__doc__)
