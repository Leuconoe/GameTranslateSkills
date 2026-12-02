"""unity_image.py - typeset / logo-paste Korean labels into Unity Texture2D atlases and splice only the edited blocks.

  python -I -X utf8 unity_image.py <cmd> -p <_work/TID> [--round r1] [--base DIR] [--out DIR] [args]
    list <fk> [regex]          texture ids of one container (fk = alias from the config or a romfs-relative path)
    dump <fk> <regex>          decoded PNGs of matching textures -> 90_tools/work/image_<round>/dump/
    sprites <fk> [regex]       SpriteAtlas packed-sprite boxes (render-data map, top-down) -> sprites_<fk>.tsv + crops
    comps <tex_id> [min_h]     annotated alpha-component map of one texture -> 90_tools/work/image_<round>/comps/
    locate                     secondary title: template-match every primary box into this title -> LOCATE_<TID>.tsv
    render [--skip-missing]    typeset all status=typeset* rows -> image_translation/typeset_<round>/<TID>/ (+compare/);
                               --skip-missing leaves rows whose ko/ref PNG is not there yet pending (render_log.json)
    build                      changed-block splice -> <out|40_build/image_<round>>/romfs/<rel> (+IMAGE_BUILD_MANIFEST.tsv);
                               source container = <base>/romfs/<rel> when present (text/font overlay) else romfs_original;
                               a --base without romfs/ is refused; an --out ending in romfs is not nested again;
                               --crunched-to dxt5|dxt1|rgba32 re-encodes DXT1Crunched/DXT5Crunched targets (opt-in,
                               refused without it): whole texture encoded to the plain format, written inline
                               (m_StreamData cleared, old crunch bytes left unreferenced in the .resS), on Switch
                               swizzled with a recomputed m_PlatformBlob (block height [8:12], sizes) and
                               m_IsPreProcessed=1; decoded back through UnityPy and gated on premultiplied MAE <= 6
    verify                     reload: non-target objects raw-exact, resS bytes outside target ranges exact, raw blocks
                               outside the edit set exact, decoded pixels outside edit blocks exact, headers unchanged
    noop                       codec gate: deswizzle->swizzle and untouched rewrite byte-identical for every target
    halo <cand> <src> <out> [noglow]   imagegen logo candidate -> final (alpha normalised, source soft glow rebuilt)
  python -I unity_image.py selftest

Config `30_translation/image_translation/image_config.json` (all keys optional):
  files: {alias: romfs-relative path}  (a tex_id file key that is not an alias is used as the path itself)
  fonts: {key: ttf path}  (relative paths resolve against $GT_FONTS, default E:\\NSW\\_tools\\_fonts)
  spec: spec TSV or list of TSVs read in order (default IMAGE_TEXT_INVENTORY.tsv, relative to image_translation);
        `--spec a.tsv,b.tsv` overrides it, e.g. a later round = the earlier spec + its own rows in one overlay
  primary_root: _work/TID of the title whose boxes are primary; set on a sibling title that shares the spec.
tex_id = <fk>|<assets_file>|<base name>|<w>x<h>[#n]  (base name = sactx prefix and -hash suffix stripped)
Spec columns: key status mode tex_id box also tex_id_p2 ja ko font fill bands tbox size sx thr align notes [ref scale]
  [dilate] (badge/page: erase-mask growth in px, default 1; raise it for a surviving glow/anti-aliased rim)
  [erase] (badge: `inpaint` always inpaints the mask; default flat plate fill when the plate is uniform. Use it on
  gradient/textured plates such as parchment, where one flat colour leaves glyph-shaped patches; `row` fills each masked
  pixel with the median of its row's plate pixels, for horizontally striped/scanline plates where inpaint leaves blotches;
  `col` does the same per column, for a plate whose colour/alpha fades horizontally (e.g. a gradient caption strip);
  `alpha` = plate shape over transparency (hex cell, skewed tag): plate = convex hull of the box's unmasked opaque
  pixels, masked pixels inside it get RGB inpainted from it (alpha kept), masked pixels outside it become transparent,
  transparent pixels are never filled opaque)
  [fill=ink] (text modes: fill colour sampled from the source ink core (image_fx.ink_fill) instead of the ring fit,
  for small or glowing lettering) [align] center (default) | left | right
  Batch rows for many small labels: `image_fx.py snapspec` (search box -> ink bbox, size, fill; strips of several
  labels split by ink runs); `image_fx.py segments` lists ink runs on opaque plates (`comps` = alpha only)
  [plate] (badge/page: plate colour for the erase mask/fill instead of the box-border median, which is wrong when the
  text fills the box height or the border is transparent: `#rrggbb[aa]` explicit, `local` = most common opaque colour
  inside the box; empty/`-` = border median as before)
  [clip] (badge/page: `diamond[:INSET]` limits the erase mask and the plate-colour sample to the box's inscribed
  diamond shrunk by INSET px, for diamond name plates whose outline/outside must stay untouched; box = whole plate)
  [erase=ink[:#rrggbb]] (badge: lettering drawn on / cut out of ink blocks over transparency, e.g. white kana on black
  brush blocks: ink colour = the most common opaque colour (or given), mask = visible pixels differing from it by >
  `thr`, filled with the ink colour (alpha kept); the Korean is then typeset over the blocks)
  [glow] (sticker/rect/badge: `#rrggbb[aa]:sigma[:gain]` renders a gaussian halo under the text, gain default 2;
  `auto` measures it on the source (image_fx.fit_glow: alpha falloff on transparent sprites, colour falloff on an
  opaque plate) and fits fill/bands on the hard core only, so a soft glow is no longer read as a hard outline band;
  `none` = off. Empty = old behaviour; render_log then carries `glow_hint` when the source has a soft halo)
  [rot] (text modes: counter-clockwise degrees (+-90 = vertical column, fitted in the swapped box), the rotated text is
  scaled back into the box; `auto` = angle and text rect from the erase mask's min-area rect (tilted sticky notes,
  name tags), `auto:DEG` = fixed angle, rect fitted along it)
  status typeset (primary box + `also` copies; secondary uses `tex_id_p2` via LOCATE), typeset_p1 (primary only),
  typeset_p2 (secondary only, explicit box); other statuses are inventory only.
  mode sticker|rect|badge|page (erase + typeset `ko`), logo (`ko` = PNG fitted to the box content alpha bbox;
  `scale` = contain keeps the aspect: one uniform scale inside that bbox, centred),
  patch (`ko` = PNG of exactly the box size replacing the box, e.g. an imagegen edit of an opaque crop),
  recomp (logo baked into opaque art: `ref` = the JP logo RGBA, `ko` = the KO logo on the same canvas; the JP logo is
  fitted inside the box (`scale` = min,max of the fit-to-box scale, default 0.3,1.0), un-composited and replaced;
  recomp `thr` = JP alpha 0-255 above which pixels are inpainted, default 153, `dilate` = growth px, default 1 -
  lower thr / raise dilate when the baked logo is another render than `ref` and its rim/shadow leaves a ghost).
Format, size and m_PlatformBlob are kept: payload is patched in place (deswizzle -> re-encode only blocks holding
edited pixels -> swizzle). No object, key or file is added.
Loose serialized files (`sharedassetsN.assets` + sibling `.resS`, not a bundle): the payload is spliced into the external
.resS (looked up next to the loaded file, then in romfs_original when a --base overlay holds only the .assets); build
writes that .resS and re-emits the .assets only when its own bytes changed; verify checks the .resS outside target ranges.
"""
import argparse
import collections
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from ucommon import UnityPy, base_root, overlay_root  # noqa: E402  (sets sys.path for the shared site dir)
import numpy as np  # noqa: E402
import cv2  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
sys.path.insert(1, str(Path(__file__).resolve().parents[3] / 'scripts' / 'image'))
import image_fx  # noqa: E402

LOC_GATE = 0.90
BLOCK_BYTES = 16  # UnityPy TEXTURE_FORMAT_BLOCK_SIZE_MAP blocks are 16 bytes (ASTC/BC7 4x4.., RGBA32 4x1)


def block_bytes(bw, bh, s_fmt=None):
    """bytes per storage block: 16 for the UnityPy map entries, 4 for an unswizzled RGBA32 pixel (fmt_info 1x1),
    3 for an unswizzled RGB24 pixel"""
    if getattr(s_fmt, 'name', s_fmt) == 'RGB24':
        return 3
    return 4 if (bw, bh) == (1, 1) else BLOCK_BYTES
C = {}  # run context: P TID IT WORK OUT TS ART SRC SPEC FILES FONTS primary prim_root round


def spec_list(s):
    """spec setting -> list of TSV paths: a list, or one string with ',' separators"""
    return [t for t in (s if isinstance(s, list) else s.split(',')) if t]


def setup(p, rnd='r1', spec=None):
    p = os.path.abspath(p)
    it = os.path.join(p, '30_translation', 'image_translation')
    cfgp = os.path.join(it, 'image_config.json')
    cfg = json.load(open(cfgp, encoding='utf-8')) if os.path.exists(cfgp) else {}
    fd = os.environ.get('GT_FONTS', r'E:\NSW\_tools\_fonts')
    C.update(P=p, TID=os.path.basename(p), IT=it, round=rnd, SRC=os.path.join(p, '10_extract', 'romfs_original'),
             WORK=os.path.join(p, '90_tools', 'work', 'image_' + rnd), OUT=os.path.join(p, '40_build', 'image_' + rnd),
             TS=os.path.join(it, 'typeset_' + rnd), ART=os.path.join(p, '50_test', 'artifacts', 'image_' + rnd),
             SPEC=[os.path.join(it, s) for s in spec_list(spec or cfg.get('spec', 'IMAGE_TEXT_INVENTORY.tsv'))],
             FILES=cfg.get('files', {}),
             FONTS={k: os.path.join(fd, v) for k, v in cfg.get('fonts', {}).items()},
             prim_root=cfg.get('primary_root'), primary=not cfg.get('primary_root'))


def sha(b):
    return hashlib.sha256(b).hexdigest()


def base_name(n):
    return re.sub(r'-[0-9a-f]{8}$', '', re.sub(r'^sactx-\d+-\d+x\d+-[^-]+-', '', n))


def tex_id(fk, o, d):
    return f'{fk}|{o.assets_file.name}|{base_name(d.m_Name)}|{d.m_Width}x{d.m_Height}'


def safe(s):
    return re.sub(r'[^0-9A-Za-z_.-]', '_', s)


def rel_of(fk):
    return C['FILES'].get(fk, fk)


LOOSE_DIRS = {}  # id(env) -> dirs searched for a loose serialized file's external .resS (own dir first)
LOOSE_BUF = {}  # resolved loose .resS path -> bytearray holding the spliced payloads of this run


def load(fk, base=None, src=None):
    rel = rel_of(fk)
    p = os.path.join(base, 'romfs', rel) if base and os.path.exists(os.path.join(base, 'romfs', rel)) \
        else os.path.join(src or C['SRC'], rel)
    env = UnityPy.load(p)
    # a text/font overlay holds the .assets without its .resS: fall back to the clean source directory
    LOOSE_DIRS[id(env)] = [os.path.dirname(p), os.path.dirname(os.path.join(src or C['SRC'], rel))]
    return env, p


def loose_res(env, name):
    """path of the external .resS next to a loose serialized file (not inside a bundle), else None"""
    for d in LOOSE_DIRS.get(id(env)) or [getattr(env, 'path', '') or '']:
        fp = os.path.join(d, name)
        if os.path.isfile(fp):
            return fp
    return None


def textures(env, fk):
    out = {}
    for o in env.objects:
        if o.type.name == 'Texture2D':
            d = o.read()
            k0 = k = tex_id(fk, o, d)
            n = 1
            while k in out:  # duplicate names: numbered in object order
                n += 1
                k = f'{k0}#{n}'
            out[k] = (o, d)
    return out


def decode(d):
    try:
        return np.asarray(d.image.convert('RGBA')).copy()
    except FileNotFoundError:  # loose .assets from an overlay dir without its .resS: read it via LOOSE_DIRS
        from UnityPy.export.Texture2DConverter import parse_image_data
        env = d.object_reader.assets_file.environment
        raw = get_raw(env, None, d)[0]
        im = parse_image_data(raw, d.m_Width, d.m_Height, d.m_TextureFormat, d.object_reader.version,
                              d.object_reader.platform, d.m_PlatformBlob)
        return np.asarray(im.convert('RGBA')).copy()


# ---------------- spec ----------------
def specs(paths=None):
    """rows of every spec TSV in order (each file has its own header; a duplicate key is refused)"""
    rows, seen = [], set()
    for path in paths or C['SPEC']:
        with open(path, encoding='utf-8') as h:
            hdr = h.readline().rstrip('\n').split('\t')
            for ln in h:
                if ln.strip() and not ln.startswith('#'):
                    r = dict(zip(hdr, ln.rstrip('\n').split('\t')))
                    assert r['key'] not in seen, ('duplicate spec key', r['key'], path)
                    seen.add(r['key'])
                    rows.append(r)
    return rows


def lst(s):
    return [t for t in (s or '').split(';') if t and t != '-']


def box_of(s):
    return tuple(int(v) for v in s.split(','))


def located_texs(r, primary):
    """texture ids of this title whose box is found by template matching against the primary box"""
    return lst(r.get('also')) if primary else lst(r.get('tex_id_p2'))


def row_targets(r, loc, primary):
    """[(tex_id, box)] for this title; a located copy below the score gate gets box None (reported as skipped)."""
    st = r['status']
    if st == 'typeset_p2':  # secondary-only row (own art): explicit tex/box, no template locate
        return [] if primary else [(t, box_of(r['box'])) for t in lst(r['tex_id_p2'])]
    if st == 'typeset_p1':
        return [(r['tex_id'], box_of(r['box']))] if primary else []
    out = [(r['tex_id'], box_of(r['box']))] if primary else []
    for t in located_texs(r, primary):
        out.append((t, loc.get(r['key'] + '@' + t)))
    return out


# ---------------- inspection ----------------
def comps(tid, min_h=10):
    fk = tid.split('|')[0]
    env, _ = load(fk)
    o, d = textures(env, fk)[tid]
    a = decode(d)
    m = cv2.dilate((a[:, :, 3] > 24).astype(np.uint8), np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    od = os.path.join(C['WORK'], 'comps')
    os.makedirs(od, exist_ok=True)
    bg = Image.new('RGBA', (a.shape[1], a.shape[0]), (70, 70, 70, 255))
    bg.alpha_composite(Image.fromarray(a))
    S = 2 if a.shape[1] <= 1024 else 1
    bg = bg.resize((bg.width * S, bg.height * S), Image.NEAREST)
    dr = ImageDraw.Draw(bg)
    rows = []
    for i in range(1, n):
        x, y, w, h, _ = st[i]
        if h < min_h or w < 8:
            continue
        rows.append((i, x, y, w, h))
        dr.rectangle([x * S, y * S, (x + w) * S, (y + h) * S], outline=(0, 255, 255, 255))
        dr.text((x * S + 1, y * S), str(i), fill=(255, 255, 0, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
    fn = os.path.join(od, safe(tid))
    bg.convert('RGB').save(fn + '.png')
    with open(fn + '.tsv', 'w', encoding='utf-8', newline='\n') as h:
        h.write('id\tx\ty\tw\th\n' + ''.join('\t'.join(map(str, r)) + '\n' for r in rows))
    print(fn + '.png', len(rows))


def sprites(fk, rx='.'):
    """packed sprites of every SpriteAtlas in the container -> 90_tools/work/image_<round>/sprites_<fk>.tsv
    (tex_id, sprite, box = x,y,w,h in decoded top-down texture pixels from the atlas render-data map, rotation)
    + one PNG crop per sprite under sprites/<atlas>/ for review. Rotated/tight-packed sprites are listed, not cropped."""
    env, _ = load(fk)
    byid = {(o.assets_file.name, o.path_id): k for k, (o, d) in textures(env, fk).items()}
    imgs = {}
    od = os.path.join(C['WORK'], 'sprites')
    rows = ['tex_id\tsprite\tbox\trotation\tpacking']
    for o in env.objects:
        if o.type.name != 'SpriteAtlas':
            continue
        at = o.read()
        names = {}
        for pp in at.m_PackedSprites:
            s = pp.read()
            names[str(s.m_RenderDataKey)] = s.m_Name
        for k, v in at.m_RenderDataMap:
            nm = names.get(str(k), str(k))
            if not re.search(rx, nm) or not v.texture:
                continue
            tid = byid.get((o.assets_file.name, v.texture.path_id))
            tex = v.texture.read()
            r = v.textureRect
            x, w, h = int(round(r.x)), int(round(r.width)), int(round(r.height))
            y = tex.m_Height - int(round(r.y)) - h  # render-data rects are bottom-up
            rot, packing = (v.settingsRaw >> 2) & 0xF, v.settingsRaw & 3
            rows.append(f'{tid}\t{nm}\t{x},{y},{w},{h}\t{rot}\t{packing}')
            if rot == 0 and tid:
                if tid not in imgs:
                    imgs[tid] = decode(tex)
                d = os.path.join(od, safe(at.m_Name))
                os.makedirs(d, exist_ok=True)
                Image.fromarray(imgs[tid][y:y + h, x:x + w]).save(os.path.join(d, safe(nm) + '.png'))
    os.makedirs(C['WORK'], exist_ok=True)
    fn = os.path.join(C['WORK'], f'sprites_{safe(fk)}.tsv')
    with open(fn, 'w', encoding='utf-8', newline='\n') as h:
        h.write('\n'.join(rows) + '\n')
    print('sprites', fk, len(rows) - 1, fn)


def dump(fk, rx):
    od = os.path.join(C['WORK'], 'dump')
    os.makedirs(od, exist_ok=True)
    env, _ = load(fk)
    n = 0
    for k, (o, d) in sorted(textures(env, fk).items()):
        if re.search(rx, k) and d.m_Width and d.m_Height:  # 0x0 placeholders (e.g. a dynamic "Font Texture") skipped
            Image.fromarray(decode(d)).save(os.path.join(od, safe(k) + '.png'))
            n += 1
    print('dump', fk, n, od)


# ---------------- locate (secondary title) ----------------
def premul(im):
    # float32 throughout: cv2.matchTemplate rejects the float64 that `uint8 / 255.0` would promote to.
    a = im[:, :, 3:4].astype(np.float32)
    return np.ascontiguousarray(np.dstack([im[:, :, :3].astype(np.float32) * (a / np.float32(255.0)), a]))


def locate():
    assert not C['primary'], 'locate runs on the secondary title (image_config.json primary_root)'
    p1 = C['prim_root']
    p1src = os.path.join(p1, '10_extract', 'romfs_original')
    cache1, cache2 = {}, {}

    def img(src, tid, cache):
        if tid not in cache:
            fk = tid.split('|')[0]
            cache[tid] = decode(textures(load(fk, src=src)[0], fk)[tid][1])
        return cache[tid]
    out = ['key\tbox\tscore']
    for r in specs():
        if r['status'] != 'typeset':
            continue
        x, y, w, h = box_of(r['box'])
        tpl = premul(img(p1src, r['tex_id'], cache1)[y:y + h, x:x + w])
        for t2 in located_texs(r, False):
            res = cv2.matchTemplate(premul(img(C['SRC'], t2, cache2)), tpl, cv2.TM_CCOEFF_NORMED)
            _, sc, _, (mx, my) = cv2.minMaxLoc(res)
            out.append(f'{r["key"]}@{t2}\t{mx},{my},{w},{h}\t{sc:.4f}')
            print(out[-1], flush=True)
    with open(os.path.join(C['IT'], f'LOCATE_{C["TID"]}.tsv'), 'w', encoding='utf-8', newline='\n') as h:
        h.write('\n'.join(out) + '\n')


def loc_map():
    p = os.path.join(C['IT'], f'LOCATE_{C["TID"]}.tsv')
    m = {}
    if os.path.exists(p):
        for ln in open(p, encoding='utf-8').read().splitlines()[1:]:
            k, b, s = ln.split('\t')
            if float(s) >= LOC_GATE:
                m[k] = box_of(b)
    return m


# ---------------- typesetting ----------------
def hexc(s):
    s = s.lstrip('#')
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def fit_font(path, lines, maxw, maxh, sw, size0):
    for s in range(size0, 5, -1):
        f = ImageFont.truetype(path, s)
        bbs = [f.getbbox(t, stroke_width=sw) for t in lines]
        lw = max(b[2] - b[0] for b in bbs)
        lh = sum(b[3] - b[1] for b in bbs) + (len(lines) - 1) * max(1, s // 8)
        if lw <= maxw and lh <= maxh:
            return f
    return ImageFont.truetype(path, 6)


def draw_text(canvas, box, text, font_path, fill, bands, size0=None, align='center', sx=1.0, glow=None, rot=0.0,
              clip=None, rot_fit=True):
    """render text (\\n = line break) centred in box onto an RGBA ndarray canvas (in place, alpha-over).
    bands = [(colour, width)] outermost first, drawn as nested strokes under the fill.
    glow = (rgba, sigma, gain): gaussian halo of the text alpha under it, limited to clip (x, y, w, h).
    rot = counter-clockwise degrees: fitted unrotated (+-90 in the swapped box), rotated, centred on the box and, with
    rot_fit, scaled back into it."""
    x, y, w, h = box
    w0, h0 = w, h
    if rot % 180 == 90:
        w, h = h, w
    lines = text.split('\\n')
    SS = 4
    sw = sum(b[1] for b in bands)
    pad = sw
    f = fit_font(font_path, lines, int((w - 2) * SS / sx), (h - 2) * SS, sw * SS, (size0 or h) * SS)
    asc, desc = f.getmetrics()
    lh = asc + desc
    gap = max(1, f.size // 10)
    tot = lh * len(lines) + gap * (len(lines) - 1)
    L = Image.new('RGBA', (int(w * SS / sx) + 2 * pad * SS, h * SS + 2 * pad * SS), (0, 0, 0, 0))
    dr = ImageDraw.Draw(L)
    cy = (L.height - tot) // 2
    for t in lines:
        bb = f.getbbox(t, stroke_width=sw * SS)
        tw = bb[2] - bb[0]
        cx = (L.width - tw) // 2 - bb[0] if align == 'center' else pad * SS + sw * SS - bb[0]
        if align == 'right':
            cx = L.width - pad * SS - sw * SS - bb[2]
        rem = sw
        for col, bw_ in bands:
            dr.text((cx, cy), t, font=f, fill=col + (255,), stroke_width=rem * SS, stroke_fill=col + (255,))
            rem -= bw_
        dr.text((cx, cy), t, font=f, fill=fill + (255,))
        cy += lh + gap
    al = np.asarray(L)[:, :, 3]  # vertical ink centring
    ys = np.where(al.max(axis=1) > 0)[0]
    if len(ys):
        L = Image.fromarray(np.roll(np.asarray(L), (L.height - (ys[-1] + ys[0])) // 2, axis=0))
    L = L.resize((max(1, round(L.width / SS * sx)), L.height // SS), Image.LANCZOS)
    pos = (x + (w - L.width) // 2, y - pad)
    if rot:
        L = L.rotate(rot, Image.BICUBIC, expand=True)
        L = L.crop(L.getchannel('A').getbbox() or (0, 0, 1, 1))
        k = min(1.0, w0 / L.width, h0 / L.height) if rot_fit else 1.0
        if k < 1.0:
            L = L.resize((max(1, round(L.width * k)), max(1, round(L.height * k))), Image.LANCZOS)
        pos = (x + (w0 - L.width) // 2, y + (h0 - L.height) // 2)
    tmp = Image.new('RGBA', (canvas.shape[1], canvas.shape[0]), (0, 0, 0, 0))
    tmp.paste(L, pos)
    if glow:
        ta = np.asarray(tmp)[:, :, 3]
        ys, xs = np.nonzero(ta)
        cx, cy, cw, ch = clip or (0, 0, canvas.shape[1], canvas.shape[0])
        rr = int(3 * glow[1]) + 1
        if len(ys):
            gx0, gy0 = max(cx, xs.min() - rr), max(cy, ys.min() - rr)
            gx1, gy1 = min(cx + cw, xs.max() + 1 + rr), min(cy + ch, ys.max() + 1 + rr)
            if gx0 < gx1 and gy0 < gy1:
                gl = image_fx.glow_layer(ta[gy0:gy1, gx0:gx1] / 255.0, glow)
                reg = Image.fromarray(np.ascontiguousarray(canvas[gy0:gy1, gx0:gx1]))
                canvas[gy0:gy1, gx0:gx1] = np.asarray(Image.alpha_composite(reg, Image.fromarray(gl)))
    canvas[:] = np.asarray(Image.alpha_composite(Image.fromarray(canvas), tmp))


def fit_bands(a, mask):
    """Ring analysis from the lettering edge inwards: consecutive rings of similar colour form one band.
    Returns (fill, [(colour, width), ...] outermost first). The innermost band is the fill."""
    m8 = mask.astype(np.uint8)
    if m8.all():  # no outside pixel -> unbounded distances: measure from the box edge instead
        dist = cv2.distanceTransform(np.pad(m8, 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
    else:
        dist = cv2.distanceTransform(m8, cv2.DIST_L2, 3)
    rgb = a[:, :, :3].reshape(-1, 3).astype(int)
    dm = dist.reshape(-1)
    op = a[:, :, 3].reshape(-1) > 160
    rings = []
    for t in range(1, int(dm.max()) + 1):
        ring = (dm > t - 0.5) & (dm <= t + 0.5) & op
        if ring.sum() >= 8:
            rings.append(np.median(rgb[ring], axis=0))
    if not rings:
        return (255, 255, 255), []
    groups = [[rings[0], 1]]
    for c in rings[1:]:
        if np.abs(c - groups[-1][0]).sum() < 70:
            groups[-1][1] += 1
        else:
            groups.append([c, 1])
    fill = tuple(int(v) for v in groups[-1][0])
    bands = [(tuple(int(v) for v in c), w) for c, w in groups[:-1]]
    return fill, (bands if len(groups) > 1 else [])


def parse_bands(s):
    return [] if s == 'none' else [(hexc(c.split(':')[0]), int(c.split(':')[1])) for c in s.split(';')]


def fmt_bands(b):
    return ';'.join('#%02x%02x%02x:%d' % (c + (w,)) for c, w in b) or 'none'


def halo_final(cand_png, src_png, out_png, glow_on=True):
    """imagegen logo candidate -> final: candidate RGB kept; its hard alpha is normalised and the source's
    soft white outer glow is rebuilt around the new lettering (dilate + gaussian, peak alpha = source glow level)."""
    c = np.asarray(Image.open(cand_png).convert('RGBA')).astype(np.float32)
    s = np.asarray(Image.open(src_png).convert('RGBA')).astype(np.float32)
    al = np.clip(c[:, :, 3] * 255.0 / max(1.0, c[:, :, 3].max()), 0, 255)
    core = (al > 128).astype(np.uint8)
    glow = cv2.GaussianBlur(cv2.dilate(core, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31))).astype(np.float32),
                            (0, 0), 8)
    gl = s[:, :, 3][(s[:, :, 3] > 0) & (s[:, :, 3] < 255)]
    peak = float(np.percentile(gl, 90)) / 255.0 if gl.size else 0.8
    out = c.copy()
    out[:, :, :3][al < 1] = 255.0
    A = np.maximum(al, glow * peak * 255.0) if glow_on else al
    # the rebuilt glow is white: composite the candidate's edge over it so a dark/noisy low-alpha rim
    # of the candidate does not turn the glow grey (premultiplied over-white where glow alpha exceeds al)
    w = (al / np.maximum(A, 1e-3))[:, :, None]
    out[:, :, :3] = out[:, :, :3] * w + 255.0 * (1 - w)
    out[:, :, 3] = A
    Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(out_png)


def paste_logo(sub, logo, contain=False):
    """replace the box content with the logo (RGBA ndarray) fitted to the alpha bbox of the original content.
    contain=True (spec `scale` = contain): one uniform scale that fits inside that bbox, centred (no aspect stretch)."""
    al = sub[:, :, 3] > 8
    ys, xs = np.where(al)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    la = logo[:, :, 3] > 8
    lys, lxs = np.where(la)
    L = Image.fromarray(logo).crop((lxs.min(), lys.min(), lxs.max() + 1, lys.max() + 1))
    w, h = int(x1 - x0), int(y1 - y0)
    if contain:
        s = min(w / L.width, h / L.height)
        nw, nh = max(1, round(L.width * s)), max(1, round(L.height * s))
        x0, y0, w, h = x0 + (w - nw) // 2, y0 + (h - nh) // 2, nw, nh
    L = L.resize((w, h), Image.LANCZOS)
    sub[al] = 0
    sub[y0:y0 + h, x0:x0 + w] = np.asarray(L)
    return int(al.sum())


def resize_rgba(im, w, h):
    """premultiplied resize (no dark/white fringes at alpha edges); float32 RGBA 0..255"""
    f = im.astype(np.float32)
    pm = np.dstack([f[:, :, :3] * f[:, :, 3:4] / 255.0, f[:, :, 3:4]])
    r = cv2.resize(pm, (max(1, w), max(1, h)), interpolation=cv2.INTER_AREA if w < im.shape[1] else cv2.INTER_CUBIC)
    r = np.clip(r, 0, 255)
    al = r[:, :, 3:4]
    rgb = np.where(al > 0.5, r[:, :, :3] * 255.0 / np.maximum(al, 1e-3), 0)
    return np.dstack([np.clip(rgb, 0, 255), al])


def fit_logo(rgb, J, smin, smax, steps=41):
    """scale s and top-left (ox, oy) of RGBA logo J (already cropped) composited into rgb (float HxWx3).
    Masked SSD on J's opaque core: coarse search on a downsampled copy, then refine at full resolution."""
    H, W = rgb.shape[:2]
    f = min(1.0, 160.0 / (J.shape[1] * smax))
    S = cv2.resize(rgb.astype(np.float32), (max(1, round(W * f)), max(1, round(H * f))), interpolation=cv2.INTER_AREA)
    best = None
    for s in np.linspace(smin, smax, steps):
        t = resize_rgba(J, round(J.shape[1] * s * f), round(J.shape[0] * s * f))
        m = (t[:, :, 3] > 230).astype(np.float32)
        if m.sum() < 30 or t.shape[0] > S.shape[0] or t.shape[1] > S.shape[1]:
            continue
        res = cv2.matchTemplate(S, np.ascontiguousarray(t[:, :, :3]), cv2.TM_SQDIFF, mask=np.dstack([m] * 3))
        v, _, loc, _ = cv2.minMaxLoc(res)
        v /= m.sum()
        if best is None or v < best[0]:
            best = (v, s, loc[0] / f, loc[1] / f)
    assert best, 'logo does not fit in the box'
    _, s0, x0, y0 = best
    best = None
    for s in s0 * (1 + np.linspace(-0.03, 0.03, 13)):
        t = resize_rgba(J, round(J.shape[1] * s), round(J.shape[0] * s))
        m = t[:, :, 3] > 230
        th, tw = m.shape
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                ox, oy = round(x0) + dx, round(y0) + dy
                if ox < 0 or oy < 0 or ox + tw > W or oy + th > H:
                    continue
                v = float(((rgb[oy:oy + th, ox:ox + tw][m] - t[:, :, :3][m]) ** 2).mean())
                if best is None or v < best[0]:
                    best = (v, s, ox, oy)
    assert best, 'logo refine failed'
    return best[1], best[2], best[3], best[0]


def recomp(sub, J, K, smin=0.3, smax=1.0, unk_a=0.6, grow=1):
    """replace a logo baked into opaque art: fit the JP logo J, un-composite it (background recovered where its alpha
    is low, inpainted under its opaque core), then composite the KO logo K (same canvas as J) with the same transform.
    unk_a/grow (spec `thr` 0-255 / `dilate` px): pixels with JP alpha > unk_a, grown by `grow` px, are inpainted
    instead of un-composited - lower/raise them when the baked logo is a different render than `ref` (high core_rmse)
    and its outline/shadow would otherwise survive as a ghost."""
    ys, xs = np.where((J[:, :, 3] > 8) | (K[:, :, 3] > 8))
    Jc = J[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    Kc = K[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    H, W = sub.shape[:2]
    rgb = sub[:, :, :3].astype(np.float32)
    s0 = min(W / Jc.shape[1], H / Jc.shape[0])
    s, ox, oy, err = fit_logo(rgb, Jc, smin * s0, smax * s0)
    tj = resize_rgba(Jc, round(Jc.shape[1] * s), round(Jc.shape[0] * s))
    tk = resize_rgba(Kc, tj.shape[1], tj.shape[0])
    th, tw = tj.shape[:2]
    aj = np.zeros((H, W), np.float32)
    cj = np.zeros((H, W, 3), np.float32)
    ak, ck = aj.copy(), cj.copy()
    y0, x0, y1, x1 = max(0, oy), max(0, ox), min(H, oy + th), min(W, ox + tw)
    sl = (slice(y0 - oy, y1 - oy), slice(x0 - ox, x1 - ox))
    aj[y0:y1, x0:x1] = tj[sl][:, :, 3] / 255.0
    cj[y0:y1, x0:x1] = tj[sl][:, :, :3]
    ak[y0:y1, x0:x1] = tk[sl][:, :, 3] / 255.0
    ck[y0:y1, x0:x1] = tk[sl][:, :, :3]
    a3 = aj[:, :, None]
    bg = np.clip((rgb - a3 * cj) / np.maximum(1 - a3, 1e-3), 0, 255)
    unk = cv2.dilate((aj > unk_a).astype(np.uint8), np.ones((2 * grow + 1, 2 * grow + 1), np.uint8))
    bg = np.where(aj[:, :, None] > 0.004, bg, rgb)
    bg = cv2.inpaint(np.clip(bg, 0, 255).astype(np.uint8), unk, 5, cv2.INPAINT_TELEA).astype(np.float32)
    out = ak[:, :, None] * ck + (1 - ak[:, :, None]) * bg
    touched = (aj > 0.004) | (ak > 0.004) | unk.astype(bool)
    sub[:, :, :3] = np.where(touched[:, :, None], np.clip(np.rint(out), 0, 255), sub[:, :, :3]).astype(np.uint8)
    return dict(fill=f's={s:.4f}', bands=f'at={ox},{oy} core_rmse={err ** 0.5:.1f}', cleared=int(unk.sum()))


def badge_mask(sub, bgc, thr, dilate=1):
    """badge/page erase mask: pixels differing from the plate colour by > thr, grown by `dilate` px
    (spec column `dilate`, default 1 = 3x3; raise it when a soft glow/anti-aliased rim of the source survives)"""
    m = (np.abs(sub.astype(int) - bgc).max(axis=2) > thr).astype(np.uint8)
    return cv2.dilate(m, np.ones((2 * dilate + 1, 2 * dilate + 1), np.uint8)).astype(bool)


def plate_color(sub, inside, spec):
    """badge/page `plate` column -> RGBA plate colour instead of the box-border median (which fails when the text
    fills the box height or the border is transparent): `#rrggbb[aa]` explicit (alpha default 255), `local` = the most
    common opaque colour bin inside the box (median of that bin; alpha = median alpha of the bin)."""
    if spec.startswith('#'):
        s = spec.lstrip('#')
        return np.array([int(s[i:i + 2], 16) for i in range(0, len(s), 2)] + [255] * (4 - len(s) // 2), float)
    assert spec == 'local', f'plate: #rrggbb[aa] | local, got {spec!r}'
    px = sub[inside & (sub[:, :, 3] > 200)].astype(int)
    assert len(px), 'plate=local: no opaque pixel in the box'
    u, n = np.unique(px[:, :3] // 8, axis=0, return_counts=True)
    return np.median(px[(px[:, :3] // 8 == u[n.argmax()]).all(1)], axis=0)


def ink_mask(sub, thr, dilate=1, inkc=None):
    """erase=ink: ink colour = median of the most common opaque colour bin (or inkc); mask = visible pixels differing
    from it by > thr, grown by `dilate` px but kept on visible pixels. Returns (mask, ink rgb)."""
    vis = sub[:, :, 3] > 0
    if inkc is None:
        px = sub[sub[:, :, 3] > 200][:, :3].astype(int)
        assert len(px), 'erase=ink: no opaque pixel in the box'
        u, n = np.unique(px // 8, axis=0, return_counts=True)
        inkc = np.median(px[(px // 8 == u[n.argmax()]).all(1)], axis=0)
    inkc = np.rint(np.asarray(inkc, float)).astype(int)
    m = (np.abs(sub[:, :, :3].astype(int) - inkc).max(axis=2) > thr) & vis
    m = cv2.dilate(m.astype(np.uint8), np.ones((2 * dilate + 1, 2 * dilate + 1), np.uint8)).astype(bool) & vis
    return m, inkc


def text_rect(mask, ang=None):
    """a tilted text line in a mask -> ((cx, cy), (length, thickness), counter-clockwise degrees). Without ang:
    cv2.minAreaRect, long side = text direction, angle folded into [-90, 90); with ang: the rect along that angle."""
    pts = np.column_stack(np.nonzero(mask))[:, ::-1].astype(np.float32)
    if ang is None:
        (cx, cy), (rw, rh), t = cv2.minAreaRect(pts)
        if rw < rh:
            rw, rh, t = rh, rw, t - 90
        return (float(cx), float(cy)), (float(rw) + 1, float(rh) + 1), float((-t + 90) % 180 - 90)
    th = np.deg2rad(-ang)  # image y points down: a counter-clockwise text line has a negative image angle
    u, v = np.array([np.cos(th), np.sin(th)]), np.array([-np.sin(th), np.cos(th)])
    pu, pv = pts @ u, pts @ v
    c = u * (pu.min() + pu.max()) / 2 + v * (pv.min() + pv.max()) / 2
    return (float(c[0]), float(c[1])), (float(np.ptp(pu)) + 1, float(np.ptp(pv)) + 1), float(ang)


def row_fill(sub, mask, bgc):
    """erase=row: masked pixels take the per-channel median of the unmasked pixels of the same row (scanline/stripe
    plates keep their stripes; inpaint smears them into blotches). A row with no plate pixel takes the plate median
    interpolated between the nearest rows that have one (bgc only when no row has any): a border median can be the
    transparent/black outside of the plate and would leave black blocks."""
    med = {yy: np.median(sub[yy][~mask[yy]], axis=0) for yy in range(sub.shape[0]) if (~mask[yy]).any()}
    ks = sorted(med)
    for yy in range(sub.shape[0]):
        m = mask[yy]
        if not m.any():
            continue
        if yy in med:
            v = med[yy]
        elif ks:
            v = np.array([np.interp(yy, ks, [med[k][c] for k in ks]) for c in range(sub.shape[2])])
        else:
            v = bgc
        sub[yy][m] = np.asarray(v).astype(np.uint8)  # truncation, as before


def alpha_erase(sub, mask):
    """erase=alpha: the plate is the convex hull of the box's unmasked opaque pixels (hex cell, tilted tag). Masked
    pixels inside it get RGB inpainted from the plate (alpha kept); masked pixels outside it (lettering overhanging onto
    transparency) become transparent; transparent pixels are never filled."""
    op = (sub[:, :, 3] > 200) & ~mask
    hull = np.zeros(mask.shape, np.uint8)
    if op.sum() >= 3:
        cv2.fillConvexPoly(hull, cv2.convexHull(np.argwhere(op)[:, ::-1].astype(np.int32)), 1)
    hull = hull.astype(bool)
    fillm = mask & hull & (sub[:, :, 3] > 0)
    m8 = (mask | ~hull).astype(np.uint8)  # sources = unmasked plate pixels inside the hull only
    rgb = cv2.inpaint(np.ascontiguousarray(sub[:, :, :3]), m8, 3, cv2.INPAINT_TELEA)
    sub[:, :, :3] = np.where(fillm[:, :, None], rgb, sub[:, :, :3])  # alpha kept: the plate under the text
    sub[mask & ~hull] = 0


def apply_row(a, r, box, it, fonts):
    x, y, w, h = box
    mode = r['mode']
    sub = a[y:y + h, x:x + w]
    orig_a = sub[:, :, 3].copy()
    if mode == 'recomp':
        J = np.asarray(Image.open(os.path.join(it, r['ref'])).convert('RGBA'))
        K = np.asarray(Image.open(os.path.join(it, r['ko'])).convert('RGBA'))
        if K.shape != J.shape:
            K = np.asarray(Image.fromarray(K).resize((J.shape[1], J.shape[0]), Image.LANCZOS))
        sc = [float(v) for v in (r.get('scale') or '0.3,1.0').split(',')]
        return recomp(sub, J, K, *sc, unk_a=int(r.get('thr') or 153) / 255.0, grow=int(r.get('dilate') or 1))
    if mode in ('logo', 'patch'):
        im = np.asarray(Image.open(os.path.join(it, r['ko'])).convert('RGBA'))
        if mode == 'logo':
            return dict(fill='-', bands='-', cleared=paste_logo(sub, im, r.get('scale') == 'contain'))
        assert im.shape[:2] == sub.shape[:2], ('patch size', r['key'], im.shape, sub.shape)
        n = int((sub != im).any(axis=2).sum())
        sub[:] = im
        return dict(fill='-', bands='-', cleared=n)
    src, plate = sub.copy(), None  # source pixels for the glow fit; plate None = transparent sprite
    region = np.ones(sub.shape[:2], bool)
    if mode == 'sticker':
        # every alpha component whose bbox lies inside the box is the JA lettering + its effects
        m = (sub[:, :, 3] > 0).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        mask = np.zeros_like(m, bool)
        for i in range(1, n):
            cx, cy, cw, ch, _ = st[i]
            if cx >= 0 and cy >= 0 and cx + cw <= w and cy + ch <= h:
                mask |= lab == i
        fill, bands = fit_bands(sub, mask)
        sub[mask] = 0
        region = mask
    elif mode == 'rect':  # transparent lettering whose glow touches a neighbour: clear the whole declared rect
        mask = sub[:, :, 3] > 0
        fill, bands = fit_bands(sub, mask)
        sub[mask] = 0
    elif mode in ('badge', 'page'):
        bd = np.concatenate([sub[0], sub[-1], sub[:, 0], sub[:, -1]]).astype(int)
        inside = np.ones(sub.shape[:2], bool)
        if r.get('clip', '').startswith('diamond'):  # diamond plate: erase/sample only inside the inscribed diamond
            inset = int(r['clip'].split(':')[1]) if ':' in r['clip'] else 0
            yy, xx = np.mgrid[0:h, 0:w]
            dd = np.abs(xx - (w - 1) / 2) / (w / 2 - inset) + np.abs(yy - (h - 1) / 2) / (h / 2 - inset)
            inside = dd <= 1
            bd = sub[inside & (dd > 0.97)].astype(int)
        bgc = plate_color(sub, inside, (r.get('plate') or '').strip()) if (r.get('plate') or '-').strip() != '-' \
            else np.median(bd, axis=0)
        er = r.get('erase') or ''
        if er.startswith('ink'):  # lettering on ink blocks over transparency: mask = visible non-ink pixels
            mask, inkc = ink_mask(sub, int(r.get('thr') or 48), int(r.get('dilate') or 1),
                                  hexc(er[4:]) if er[3:4] == ':' else None)
            mask &= inside
        else:
            mask = badge_mask(sub, bgc, int(r.get('thr') or 48), int(r.get('dilate') or 1)) & inside
            plate = bgc[:3] if bgc[3] >= 128 else None
        region = inside
        fill, bands = fit_bands(sub, mask)
        if er.startswith('ink'):
            sub[mask, :3] = inkc
        elif r.get('erase') == 'row':  # horizontally striped plate: each masked pixel = median of its row's plate pixels
            row_fill(sub, mask, bgc)
        elif r.get('erase') == 'col':  # horizontal gradient plate: median of the column's plate pixels (incl. alpha)
            row_fill(sub.transpose(1, 0, 2), mask.T, bgc)
        elif er == 'alpha':  # plate shape over transparency (hex/skewed tag): never paint transparent pixels opaque
            alpha_erase(sub, mask)
        elif mode == 'page' or (r.get('erase') != 'inpaint' and not mask.all()
                              and (np.abs(sub.astype(int) - bgc).max(axis=2) < 24)[inside & ~mask].mean() > 0.97):
            sub[mask] = bgc.astype(np.uint8)
        else:
            m8 = mask.astype(np.uint8)
            rgb = cv2.inpaint(np.ascontiguousarray(sub[:, :, :3]), m8, 3, cv2.INPAINT_TELEA)
            al = cv2.inpaint(np.ascontiguousarray(sub[:, :, 3]), m8, 3, cv2.INPAINT_TELEA)
            sub[:, :, :3] = np.where(mask[:, :, None], rgb, sub[:, :, :3])
            sub[:, :, 3] = np.where(mask, al, sub[:, :, 3])
        if mode == 'page':
            bands = []
    else:
        raise SystemExit('bad mode ' + mode)
    info, glow, gs = {}, None, (r.get('glow') or '').strip()
    if gs not in ('', 'auto', 'none'):
        glow = image_fx.parse_glow(gs)
    elif gs != 'none' and mode != 'page' and mask.any():
        try:  # soft halo on the source: hard core = opaque ink (transparent sprite) or the fill colour (opaque plate)
            ink = mask & ((src[:, :, 3] >= 250) if plate is None else
                          (np.abs(src[:, :, :3].astype(int) - np.array(fill)).max(axis=2) < 48))
            fg = image_fx.fit_glow(src, ink, region, plate)
        except Exception as e:  # noqa: BLE001 - the hint is advisory; it must never break a render
            if gs == 'auto':
                raise
            fg, info['glow_hint'] = None, 'error: %s' % e
        if fg and fg['soft']:
            if gs == 'auto':
                glow = fg['glow']
                fill, bands = fit_bands(src, ink) if plate is None else (fill, [])
            else:
                info['glow_hint'] = image_fx.fmt_glow(fg['glow'])
        elif gs == 'auto':
            info['glow'] = 'none (no soft halo)'
    if glow:
        info['glow'] = image_fx.fmt_glow(glow)
    if r.get('fill') == 'ink':  # small/glowing lettering: colour of the source ink core, not the ring fit
        fill = hexc(image_fx.ink_fill(src, mask, bgc if mode in ('badge', 'page') else None))
    elif r.get('fill'):
        fill = hexc(r['fill'])
    if r.get('bands'):
        bands = parse_bands(r['bands'])
    tb = box
    if r.get('tbox'):
        dx, dy, dw, dh = box_of(r['tbox'])
        tb = (x + dx, y + dy, dw, dh)
    rs, rot, rot_fit = (r.get('rot') or '').strip(), 0.0, True
    if rs.startswith('auto'):  # tilted lettering: fit the text into the mask's text rect, rotated to its angle
        (cx, cy), (rw, rh), rot = text_rect(mask, float(rs[5:]) if rs[4:5] == ':' else None)
        tb = (x + int(round(cx - rw / 2)), y + int(round(cy - rh / 2)), max(1, int(round(rw))), max(1, int(round(rh))))
        rot_fit = False
        info['rot'] = round(rot, 1)
    elif rs:
        rot = float(rs)
    # translucent lettering (e.g. an inactive label = white at 50% alpha): keep the source's core opacity
    core = float(np.percentile(orig_a[mask], 95)) if mode in ('sticker', 'rect') and mask.any() else 255.0
    dst = a if core >= 230 else np.zeros_like(a)
    draw_text(dst, tb, r['ko'], fonts[r.get('font') or 'NSR-EB'], fill, bands,
              int(r['size']) if r.get('size') else None, r.get('align') or 'center', float(r.get('sx') or 1.0),
              glow=glow, rot=rot, clip=box, rot_fit=rot_fit)
    if dst is not a:
        dst[:, :, 3] = np.rint(dst[:, :, 3] * (core / 255.0)).astype(np.uint8)
        a[:] = np.asarray(Image.alpha_composite(Image.fromarray(a), Image.fromarray(dst)))
    return dict(fill='#%02x%02x%02x' % fill, bands=fmt_bands(bands), cleared=int(mask.sum()), **info)


def missing_assets(r, it):
    """PNG inputs (`ko`/`ref` of logo/patch/recomp rows) of a spec row that do not exist yet"""
    if r.get('mode') not in ('logo', 'patch', 'recomp'):
        return []
    return [r[k] for k in ('ko', 'ref') if r.get(k) and not os.path.exists(os.path.join(it, r[k]))]


def render(skip_missing=False):
    loc = loc_map()
    per = collections.defaultdict(list)
    skipped, pending = [], []
    for r in specs():
        if not r['status'].startswith('typeset') or not row_targets(r, loc, C['primary']):
            continue  # not a row of this title
        miss = missing_assets(r, C['IT'])
        if miss:
            assert skip_missing, ('missing input PNG (use --skip-missing to leave the row pending)', r['key'], miss)
            pending.append(r['key'])
            continue
        for t, b in row_targets(r, loc, C['primary']):
            if b:
                per[t].append((r, b))
            else:
                skipped.append(r['key'] + '@' + t)
    od = os.path.join(C['TS'], C['TID'])
    os.makedirs(os.path.join(od, 'compare'), exist_ok=True)
    log, envs = [], {}
    for tid, rows in sorted(per.items()):
        fk = tid.split('|')[0]
        if fk not in envs:
            envs[fk] = textures(load(fk)[0], fk)
        o, d = envs[fk][tid]
        orig = decode(d)
        a = orig.copy()
        for r, b in rows:
            log.append(dict(key=r['key'], tex=tid, box=b, ko=r['ko'], **apply_row(a, r, b, C['IT'], C['FONTS'])))
        Image.fromarray(a).save(os.path.join(od, safe(tid) + '.png'))
        Image.fromarray(orig).save(os.path.join(od, safe(tid) + '.orig.png'))
        for r, b in rows:  # compare strip per row: original | edited
            x, y, w, h = b
            x0, y0 = max(0, x - 6), max(0, y - 6)
            x1, y1 = min(a.shape[1], x + w + 6), min(a.shape[0], y + h + 6)
            A, B = Image.fromarray(orig[y0:y1, x0:x1]), Image.fromarray(a[y0:y1, x0:x1])
            S = max(1, min(4, 240 // max(1, y1 - y0)))
            cv = Image.new('RGBA', ((x1 - x0) * 2 * S + 8, (y1 - y0) * S), (80, 80, 80, 255))
            cv.alpha_composite(A.resize((A.width * S, A.height * S)), (0, 0))
            cv.alpha_composite(B.resize((B.width * S, B.height * S)), (A.width * S + 8, 0))
            cv.convert('RGB').save(os.path.join(od, 'compare', safe(r['key'] + '@' + tid) + '.png'))
    with open(os.path.join(od, 'render_log.json'), 'w', encoding='utf-8') as h:
        json.dump(dict(tid=C['TID'], rows=log, skipped=skipped, pending=pending), h, ensure_ascii=False, indent=1)
    print('render', C['TID'], 'textures', len(per), 'rows', len(log), 'skipped', len(skipped), skipped[:20],
          'pending', len(pending), pending[:20])


# ---------------- codec / splice ----------------
def fmt_info(d):
    from UnityPy.helpers import TextureSwizzler as TS
    from UnityPy.enums import TextureFormat as TF
    fmt = TF(d.m_TextureFormat)
    s_fmt = TF.RGBA32 if fmt == TF.RGB24 else fmt
    bw, bh = TS.TEXTURE_FORMAT_BLOCK_SIZE_MAP[s_fmt]
    blob = bytes(d.m_PlatformBlob or b'')
    sw = TS.is_switch_swizzled(d.object_reader.platform, list(blob))
    gobs = TS.get_switch_gobs_per_block(list(blob)) if sw else 0
    if sw:
        W, H = TS.get_padded_texture_size(d.m_Width, d.m_Height, bw, bh, gobs)
    else:
        if fmt in (TF.RGBA32, TF.RGB24):  # unswizzled RGBA32/RGB24: unpadded w*h*4 / w*h*3 -> 1x1 "blocks"
            bw = bh = 1
            s_fmt = fmt  # Switch-swizzled RGB24 is stored as RGBA32; unswizzled RGB24 keeps 3 bytes per pixel
        W, H = -(-d.m_Width // bw) * bw, -(-d.m_Height // bh) * bh
    return fmt, s_fmt, bw, bh, sw, gobs, W, H


def get_raw(env, o, d):
    sd = d.m_StreamData
    if sd and sd.path:
        name = sd.path.split('/')[-1]
        f = env.file.files[name] if hasattr(env.file, 'files') and name in env.file.files else None
        if f is None:  # loose .assets with a sibling .resS file
            fp = loose_res(env, name)
            assert fp, ('resS not in container nor next to the file', sd.path)
            buf = LOOSE_BUF.get(fp)
            if buf is None:
                with open(fp, 'rb') as h:
                    buf = h.read()
            return bytes(buf[sd.offset:sd.offset + sd.size]), ('loose', fp, sd.offset, sd.size, name)
        return bytes(f.bytes[sd.offset:sd.offset + sd.size]), ('resS', name, sd.offset, sd.size)
    return bytes(d.image_data), ('inline',)


def to_linear(raw, info):
    from UnityPy.helpers import TextureSwizzler as TS
    fmt, s_fmt, bw, bh, sw, gobs, W, H = info
    return bytearray(TS.deswizzle(raw, W, H, bw, bh, gobs)) if sw else bytearray(raw)


def from_linear(lin, info):
    from UnityPy.helpers import TextureSwizzler as TS
    fmt, s_fmt, bw, bh, sw, gobs, W, H = info
    return bytes(TS.swizzle(lin, W, H, bw, bh, gobs)) if sw else bytes(lin)


def mip_levels(d, info, n):
    """[(offset, size, w, h, W, H, gobs)] of every stored mip level of a raw payload of n bytes. One level (m_MipCount
    <= 1) = the whole payload, as before. A chain is accepted only when the computed level sizes add up to n and, on
    Switch, equal the level offsets in m_PlatformBlob (u32 from index 4); otherwise the build refuses the texture.
    Switch level rule: width padded to whole GOBs, GOBs per block halved while the level's block rows still fit."""
    from UnityPy.helpers import TextureSwizzler as TS
    fmt, s_fmt, bw, bh, sw, gobs, W, H = info
    mips = int(getattr(d, 'm_MipCount', 1) or 1)
    if mips <= 1:
        return [(0, n, d.m_Width, d.m_Height, W, H, gobs)]
    nb, out, off = block_bytes(bw, bh, s_fmt), [], 0
    for k in range(mips):
        lw, lh = max(1, d.m_Width >> k), max(1, d.m_Height >> k)
        by = -(-lh // bh)
        if sw:
            g = gobs
            while g > 1 and by <= 8 * (g // 2):
                g //= 2
            LW, LH = TS.get_padded_texture_size(lw, lh, bw, bh, g)
        else:
            g, LW, LH = 0, -(-lw // bw) * bw, by * bh
        size = (LW // bw) * (LH // bh) * nb
        out.append((off, size, lw, lh, LW, LH, g))
        off += size
    assert off == n, f'mip chain layout unproven: computed {off} bytes, payload {n}'
    blob = bytes(d.m_PlatformBlob or b'')
    if sw and len(blob) >= 16 + 4 * mips:
        offs = [int.from_bytes(blob[16 + 4 * k:20 + 4 * k], 'little') for k in range(mips)]
        assert offs == [x[0] for x in out], f'mip offsets {offs} != computed {[x[0] for x in out]}'
    return out


def mip_tail(new_img, info, levels):
    """levels 1.. re-derived from the edited level-0 image (premultiplied box downscale), encoded and swizzled"""
    fmt, s_fmt, bw, bh, sw, gobs, W, H = info
    pm = Image.fromarray(np.ascontiguousarray(new_img), 'RGBA').convert('RGBa')
    out = bytearray()
    for _, size, lw, lh, LW, LH, g in levels[1:]:
        im = np.asarray(pm.resize((lw, lh), Image.BOX).convert('RGBA'))
        B = np.pad(im[::-1], ((0, LH - lh), (0, LW - lw), (0, 0)), mode='constant')
        lvl = from_linear(bytearray(encode_crop(B, s_fmt)), (fmt, s_fmt, bw, bh, sw, g, LW, LH))
        assert len(lvl) == size, (len(lvl), size)
        out += lvl
    return bytes(out)


def encode_crop(rgba, s_fmt):
    from UnityPy.export import Texture2DConverter as TC
    from UnityPy.enums import TextureFormat as TF
    h, w = rgba.shape[:2]
    if getattr(s_fmt, 'name', s_fmt) == 'RGB24':  # alpha is not stored
        return np.ascontiguousarray(rgba[..., :3]).tobytes()
    data = np.ascontiguousarray(rgba).tobytes()
    if s_fmt.name.startswith('ASTC'):
        return TC.compress_astc(data, w, h, s_fmt)
    if s_fmt in (TF.DXT1, TF.DXT5, TF.BC7):
        return TC.compress_etcpak(data, w, h, s_fmt)
    if s_fmt == TF.RGBA32:
        return data
    raise SystemExit(f'unsupported format {s_fmt}')


CRUNCH_TO = {'dxt5': 'DXT5', 'dxt1': 'DXT1', 'rgba32': 'RGBA32'}
SWITCH_BLOB_HEAD = (0, 32, None, 0x10007)  # u32 words 0..3 of the 92-byte Switch blob; word 2 = log2 GOBs per block


def is_crunched(d):
    from UnityPy.enums import TextureFormat as TF
    return 'Crunched' in TF(d.m_TextureFormat).name


def switch_log2_gobs(h, bh):
    """Switch block height (log2 GOBs per block) the GPU derives for a level-0 height: rows = ceil(h / format block
    height), log2 = count of k in 0..3 with 3*rows > 32*2**k (matched every original texture checked so far)"""
    rows = -(-h // bh)
    return sum(3 * rows > (32 << k) for k in range(4))


def plain_texture(img, target, switch, head=SWITCH_BLOB_HEAD):
    """top-down RGBA -> (TextureFormat, raw, blob bytes, log2 gobs) for a crunched texture re-encoded to a plain format
    (one mip). Switch: block-linear swizzle + recomputed 92-byte blob [w0, w1, log2 gobs, w3, 17 mip offsets (0),
    size, size]; elsewhere linear data and an empty blob."""
    from UnityPy.helpers import TextureSwizzler as TS
    from UnityPy.enums import TextureFormat as TF
    fmt = TF[CRUNCH_TO[target]]
    h, w = img.shape[:2]
    bw, bh = TS.TEXTURE_FORMAT_BLOCK_SIZE_MAP[fmt]
    if switch:
        lg = switch_log2_gobs(h, bh)
        # ponytail: 1-GOB blocks (lg 0) read back as linear in UnityPy, so the round trip cannot be proven; refused
        assert lg, f'{w}x{h} {fmt.name}: too short for a provable Switch block height; try --crunched-to rgba32'
        W, H = TS.get_padded_texture_size(w, h, bw, bh, 1 << lg)
    else:
        lg = 0
        W, H = (w, h) if fmt == TF.RGBA32 else (-(-w // 4) * 4, -(-h // 4) * 4)
    B = np.ascontiguousarray(np.pad(img[::-1], ((0, H - h), (0, W - w), (0, 0)), mode='edge'))
    raw = bytes(encode_crop(B, fmt))
    if not switch:
        return fmt, raw, b'', 0
    raw = from_linear(bytearray(raw), (fmt, fmt, bw, bh, True, 1 << lg, W, H))
    words = [head[0], head[1], lg, head[3]] + [0] * 17 + [len(raw), len(raw)]
    return fmt, raw, b''.join(int(v).to_bytes(4, 'little') for v in words), lg


def decode_raw(raw, w, h, fmt, platform, blob, version=(2022, 3, 0, 0)):
    from UnityPy.export.Texture2DConverter import parse_image_data
    return np.asarray(parse_image_data(raw, w, h, fmt, version, platform, list(blob)).convert('RGBA'))


def premul_mae(a, b):
    def pm(x):
        return x[:, :, :3].astype(float) * x[:, :, 3:4] / 255.0
    return float(np.abs(pm(a) - pm(b)).mean())


CRUNCH_MAE = 6.0  # premultiplied mean abs error gate for the re-encoded texture vs the edited PNG


def switch_blob_head(env):
    """words 0,1,3 from a swizzled sibling texture's 92-byte blob (same build); default layout when none; another blob
    length is an unknown layout and refused"""
    for o in env.objects:
        if o.type.name == 'Texture2D':
            b = bytes(o.read().m_PlatformBlob or b'')
            if b:
                assert len(b) == 92, f'unknown Switch m_PlatformBlob layout ({len(b)} bytes); crunched conversion refused'
                w = [int.from_bytes(b[i:i + 4], 'little') for i in (0, 4, 12)]
                return (w[0], w[1], None, w[2])
    return SWITCH_BLOB_HEAD


def convert_crunched(env, o, d, tid, png, target):
    """crunched texture -> plain format written inline (m_StreamData cleared, the old crunch bytes stay unreferenced
    in the .resS so no other offset moves); decoded back through UnityPy and gated on CRUNCH_MAE"""
    from UnityPy.enums import TextureFormat as TF, BuildTarget
    src = TF(d.m_TextureFormat).name
    assert target, (f'{tid}: {src} cannot be spliced in place; rerun build with --crunched-to dxt5 (or dxt1/rgba32) '
                    'to re-encode it to a plain format')
    assert target in CRUNCH_TO, ('--crunched-to', target, sorted(CRUNCH_TO))
    assert not (target == 'dxt1' and src.startswith('DXT5')), f'{tid}: dxt1 would drop the alpha of {src}'
    assert int(getattr(d, 'm_MipCount', 1) or 1) <= 1, f'{tid}: crunched texture with mips: conversion not supported'
    new = np.asarray(Image.open(png).convert('RGBA'))
    switch = o.platform == BuildTarget.Switch
    fmt, raw, blob, lg = plain_texture(new, target, switch, switch_blob_head(env) if switch else SWITCH_BLOB_HEAD)
    back = decode_raw(raw, d.m_Width, d.m_Height, fmt, o.platform, blob)
    err = premul_mae(back, new)
    assert err <= CRUNCH_MAE, f'{tid}: re-encoded {fmt.name} differs from the edited PNG (premul MAE {err:.2f})'
    old_raw = get_raw(env, o, d)[0]
    t = o.read_typetree()
    t.update({'m_TextureFormat': int(fmt), 'm_CompleteImageSize': len(raw), 'image data': raw,
              'm_PlatformBlob': list(blob), 'm_StreamData': dict(offset=0, size=0, path='')})
    if 'm_IsPreProcessed' in t:  # set on every swizzled original (blob present), clear on crunched/linear ones
        t['m_IsPreProcessed'] = bool(blob)
    o.save_typetree(t)
    return (f'{tid}\tconverted\t{src}->{fmt.name}\tlog2_gobs={lg}\tbytes={len(raw)}\tpremul_mae={err:.2f}'
            f'\traw_sha_old={sha(old_raw)[:16]}\traw_sha_new={sha(raw)[:16]}')


def splice(lin, orig_img, new_img, info, enc=encode_crop):
    """returns (new linear bytes, changed block list). Images are top-down RGBA of the visible size;
    storage is bottom-up, padded to W x H (padding never counts as an edit)."""
    fmt, s_fmt, bw, bh, sw, gobs, W, H = info
    h, w = orig_img.shape[:2]
    nb = block_bytes(bw, bh, s_fmt)

    def prep(im):
        return np.pad(im[::-1], ((0, H - h), (0, W - w), (0, 0)), mode='constant')
    A, B = prep(orig_img), prep(new_img)
    nbx, nby = W // bw, H // bh
    ch = (A != B).any(axis=2).reshape(nby, bh, nbx, bw).any(axis=(1, 3))
    ys, xs = np.where(ch)
    if not len(ys):
        return lin, []
    by0, by1, bx0, bx1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    data = enc(B[by0 * bh:by1 * bh, bx0 * bw:bx1 * bw], s_fmt)
    cw = bx1 - bx0
    out = bytearray(lin)
    assert len(data) == cw * (by1 - by0) * nb, (len(data), cw, by1 - by0)
    for by, bx in zip(ys, xs):
        src = ((by - by0) * cw + (bx - bx0)) * nb
        dst = (by * nbx + bx) * nb
        out[dst:dst + nb] = data[src:src + nb]
    return out, list(zip(ys.tolist(), xs.tolist()))


def put_raw(env, o, d, where, new_raw):
    from UnityPy.streams import EndianBinaryReader
    if where[0] == 'loose':
        _, fp, off, size, _name = where
        assert len(new_raw) == size
        if fp not in LOOSE_BUF:
            with open(fp, 'rb') as h:
                LOOSE_BUF[fp] = bytearray(h.read())
        LOOSE_BUF[fp][off:off + size] = new_raw
    elif where[0] == 'resS':
        _, name, off, size = where
        assert len(new_raw) == size
        old = env.file.files[name]
        buf = bytearray(old.bytes)
        buf[off:off + size] = new_raw
        nr = EndianBinaryReader(bytes(buf))
        nr.flags = old.flags
        env.file.files[name] = nr
        if hasattr(env.file, 'mark_changed'):
            env.file.mark_changed()
    else:
        t = o.read_typetree()
        t['image data'] = new_raw
        o.save_typetree(t)


def targets():
    """tex_id -> edited png path for this title (from the last render)"""
    od = os.path.join(C['TS'], C['TID'])
    lg = json.load(open(os.path.join(od, 'render_log.json'), encoding='utf-8'))
    return {t: os.path.join(od, safe(t) + '.png') for t in sorted({r['tex'] for r in lg['rows']})}


def build(base=None, out=None, crunched_to=None):
    out = out or C['OUT']
    tg = targets()
    rep = []
    for fk in sorted({t.split('|')[0] for t in tg}):
        env, srcp = load(fk, base)
        tx = textures(env, fk)
        for tid, png in tg.items():
            if tid.split('|')[0] != fk:
                continue
            o, d = tx[tid]
            if is_crunched(d):  # variable-size crunch payload: re-encoded to a plain format, never spliced
                rep.append(convert_crunched(env, o, d, tid, png, crunched_to))
                print(rep[-1], flush=True)
                continue
            info = fmt_info(d)
            raw, where = get_raw(env, o, d)
            new = np.asarray(Image.open(png).convert('RGBA'))
            lv = mip_levels(d, info, len(raw))  # level 0 is spliced; lower levels are re-derived from it
            nlin, ch = splice(to_linear(raw[:lv[0][1]], info), decode(d), new, info)
            nraw = from_linear(nlin, info) + (mip_tail(new, info, lv) if len(lv) > 1 else b'')
            assert len(nraw) == len(raw)
            put_raw(env, o, d, where, nraw)
            rep.append(f'{tid}\t{where[0]}\tblocks={len(ch)}\traw_sha_old={sha(raw)[:16]}\traw_sha_new={sha(nraw)[:16]}')
            print(rep[-1], flush=True)
        data = env.file.save(packer='original')
        dst = os.path.join(out, 'romfs', rel_of(fk))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(srcp, 'rb') as h:
            same = h.read() == data
        if not same:  # only payloads in a loose .resS changed -> the serialized file itself is not re-emitted
            with open(dst + '.tmp', 'wb') as h:
                h.write(data)
            os.replace(dst + '.tmp', dst)
            rep.append(f'#file {rel_of(fk)}\tsrc={srcp}\tsha256={sha(data)}\tbytes={len(data)}')
            print(rep[-1], flush=True)
        for fp, buf in sorted(LOOSE_BUF.items()):
            if os.path.dirname(os.path.abspath(fp)) not in [os.path.abspath(d) for d in LOOSE_DIRS[id(env)]]:
                continue
            rdst = os.path.join(os.path.dirname(dst), os.path.basename(fp))
            with open(rdst + '.tmp', 'wb') as h:
                h.write(buf)
            os.replace(rdst + '.tmp', rdst)
            rep.append(f'#file {os.path.dirname(rel_of(fk))}/{os.path.basename(fp)}\tsrc={fp}\tsha256={sha(bytes(buf))}'
                       f'\tbytes={len(buf)}')
            print(rep[-1], flush=True)
    with open(os.path.join(out, 'IMAGE_BUILD_MANIFEST.tsv'), 'w', encoding='utf-8', newline='\n') as h:
        h.write('\n'.join(rep) + '\n')


def verify_converted(tid, png, o0, d0, o1, d1, stats):
    """a crunched target rebuilt by --crunched-to: plain format, inline payload, Switch blob rule, decode within
    CRUNCH_MAE of the edited PNG (inside and outside the edit: the whole texture is re-encoded)"""
    from UnityPy.helpers import TextureSwizzler as TS
    from UnityPy.enums import TextureFormat as TF, BuildTarget
    bad = []
    fmt = TF(d1.m_TextureFormat)
    if fmt.name not in CRUNCH_TO.values():
        return [f'{tid}: still {fmt.name} (build without --crunched-to?)']
    raw = bytes(d1.image_data or b'')
    blob = bytes(d1.m_PlatformBlob or b'')
    if (d1.m_StreamData and d1.m_StreamData.path) or len(raw) != d1.m_CompleteImageSize or \
            (d0.m_Width, d0.m_Height) != (d1.m_Width, d1.m_Height):
        bad.append(f'{tid}: converted header/payload inconsistent')
    if o1.platform == BuildTarget.Switch:
        w = [int.from_bytes(blob[i:i + 4], 'little') for i in range(0, len(blob), 4)]
        lg = switch_log2_gobs(d1.m_Height, TS.TEXTURE_FORMAT_BLOCK_SIZE_MAP[fmt][1])
        if len(blob) != 92 or w[2] != lg or w[-2:] != [len(raw)] * 2:
            bad.append(f'{tid}: Switch blob not recomputed (log2 gobs {w[2:3]} expected {lg})')
    a0, a1 = decode(d0), decode(d1)
    new = np.asarray(Image.open(png).convert('RGBA'))
    keep = (a0 == new).all(axis=2)
    err, out_err = premul_mae(a1, new), premul_mae(a1[keep][None], a0[keep][None]) if keep.any() else 0.0
    if err > CRUNCH_MAE or out_err > CRUNCH_MAE:
        bad.append(f'{tid}: converted decode error premul_mae={err:.2f} outside={out_err:.2f} > {CRUNCH_MAE}')
    stats.append(f'{tid}\tconverted={TF(d0.m_TextureFormat).name}->{fmt.name}\tpremul_mae={err:.2f}'
                 f'\toutside_premul_mae={out_err:.2f}')
    Image.fromarray(a1).save(os.path.join(C['TS'], C['TID'], safe(tid) + '.reloaded.png'))
    return bad


def raw_objs(env):
    return {(o.assets_file.name, o.path_id): o.get_raw_data() for o in env.objects}


def res_files(env):
    return {k: bytes(v.bytes) for k, v in env.file.files.items() if not hasattr(v, 'objects')}


def verify(base=None, out=None):
    out = out or C['OUT']
    tg = targets()
    bad, stats = [], []
    for fk in sorted({t.split('|')[0] for t in tg}):
        e0, p0 = load(fk, base)
        p1 = os.path.join(out, 'romfs', rel_of(fk))
        e1 = UnityPy.load(p1 if os.path.exists(p1) else p0)  # serialized file not re-emitted: only its .resS changed
        LOOSE_DIRS[id(e1)] = [os.path.dirname(p1)] + LOOSE_DIRS[id(e0)]
        r0, r1 = raw_objs(e0), raw_objs(e1)
        if set(r0) != set(r1):
            bad.append(f'{fk}: object set differs')
        t0, t1 = textures(e0, fk), textures(e1, fk)
        inline = {(t0[t][0].assets_file.name, t0[t][0].path_id) for t in tg if t.split('|')[0] == fk
                  and (get_raw(e0, *t0[t])[1][0] == 'inline' or is_crunched(t0[t][1]))}
        nd = sum(1 for k in r0 if r0[k] != r1.get(k) and k not in inline)
        if nd:
            bad.append(f'{fk}: {nd} non-target objects raw-changed')
        rs0, rs1 = res_files(e0), res_files(e1)
        allowed = collections.defaultdict(list)
        for tid in tg:
            if tid.split('|')[0] == fk:
                w = get_raw(e0, *t0[tid])[1]
                if w[0] == 'resS':
                    allowed[w[1]].append((w[2], w[2] + w[3]))
        for k in rs0:
            a, b = np.frombuffer(rs0[k], np.uint8), np.frombuffer(rs1.get(k, b''), np.uint8)
            if a.size != b.size:
                bad.append(f'{fk}:{k} size changed')
                continue
            m = a != b
            for s, e in allowed.get(k, []):
                m[s:e] = False
            if m.any():
                bad.append(f'{fk}:{k} {int(m.sum())} bytes changed outside target ranges')
        lallowed = collections.defaultdict(list)  # loose .resS next to the serialized file
        for tid in tg:
            if tid.split('|')[0] == fk:
                w = get_raw(e0, *t0[tid])[1]
                if w[0] == 'loose':
                    lallowed[w[4]].append((w[2], w[2] + w[3]))
        for name, rng in lallowed.items():
            f0, f1 = loose_res(e0, name), os.path.join(os.path.dirname(p1), name)
            if not os.path.exists(f1):
                bad.append(f'{fk}:{name} loose resS not written')
                continue
            a = np.fromfile(f0, np.uint8)
            b = np.fromfile(f1, np.uint8)
            if a.size != b.size:
                bad.append(f'{fk}:{name} loose resS size changed')
                continue
            m = a != b
            for s, e in rng:
                m[s:e] = False
            if m.any():
                bad.append(f'{fk}:{name} {int(m.sum())} loose bytes changed outside target ranges')
        for tid, png in tg.items():
            if tid.split('|')[0] != fk:
                continue
            (o0, d0), (o1, d1) = t0[tid], t1[tid]
            if is_crunched(d0):
                bad += verify_converted(tid, png, o0, d0, o1, d1, stats)
                continue
            info = fmt_info(d0)
            fmt, s_fmt, bw, bh, sw, gobs, W, H = info
            nb = block_bytes(bw, bh, s_fmt)
            l0 = np.frombuffer(bytes(to_linear(get_raw(e0, o0, d0)[0], info)), np.uint8).reshape(-1, nb)
            l1 = np.frombuffer(bytes(to_linear(get_raw(e1, o1, d1)[0], info)), np.uint8).reshape(-1, nb)
            chb = (l0 != l1).any(axis=1)
            a0, a1 = decode(d0), decode(d1)
            new = np.asarray(Image.open(png).convert('RGBA'))
            h, w = a0.shape[:2]
            ed = np.zeros((H, W), bool)
            ed[:h, :w] = (a0 != new).any(axis=2)[::-1]
            eb = ed.reshape(H // bh, bh, W // bw, bw).any(axis=(1, 3)).reshape(-1)
            extra = int((chb[:eb.size] & ~eb).sum()) + int(chb[eb.size:].sum())
            em = np.repeat(np.repeat(eb.reshape(H // bh, W // bw), bh, 0), bw, 1)[:h, :w][::-1]
            out_diff = int((a0 != a1).any(axis=2)[~em].sum())
            if extra or out_diff:
                bad.append(f'{tid}: raw blocks changed outside edit set {extra} / decoded pixels changed outside {out_diff}')

            def pm(a):
                return a[:, :, :3].astype(float) * a[:, :, 3:4] / 255.0
            err = np.abs(pm(a1) - pm(new))[em]
            ref = np.abs(pm(a0) - pm(new))[em]
            stats.append(f'{tid}\tedit_blocks={int(eb.sum())}\traw_changed={int(chb.sum())}'
                         f'\tunchanged_edit_blocks={int((eb & ~chb[:eb.size]).sum())}\toutside_diff={out_diff}'
                         f'\tin_premul_mae={err.mean() if err.size else 0:.2f}'
                         f'\t(orig_vs_edit_mae={ref.mean() if ref.size else 0:.2f})')
            if (d0.m_Width, d0.m_Height, d0.m_TextureFormat, bytes(d0.m_PlatformBlob or b'')) != \
                    (d1.m_Width, d1.m_Height, d1.m_TextureFormat, bytes(d1.m_PlatformBlob or b'')):
                bad.append(f'{tid}: header changed')
            Image.fromarray(a1).save(os.path.join(C['TS'], C['TID'], safe(tid) + '.reloaded.png'))
    msg = f'image verify {C["TID"]} round={C["round"]} textures={len(tg)} bad={len(bad)}'
    os.makedirs(C['ART'], exist_ok=True)
    with open(os.path.join(C['ART'], 'image_verify.txt'), 'w', encoding='utf-8', newline='\n') as h:
        h.write(msg + '\n' + ''.join(x + '\n' for x in bad) + ''.join(x + '\n' for x in stats))
    print(msg)
    print('\n'.join(bad[:20]))
    return not bad


def noop():
    tg = targets()
    bad = []
    for fk in sorted({t.split('|')[0] for t in tg}):
        env, p = load(fk)
        tx = textures(env, fk)
        for tid in tg:
            if tid.split('|')[0] == fk:
                o, d = tx[tid]
                if is_crunched(d):  # re-encoded by build --crunched-to, no in-place codec to gate
                    print(f'noop {tid}: crunched, converted by build --crunched-to (codec gate n/a)', flush=True)
                    continue
                info = fmt_info(d)
                raw, where = get_raw(env, o, d)
                orig = decode(d)
                r0 = raw[:mip_levels(d, info, len(raw))[0][1]]  # codec gate on level 0; lower levels are re-derived
                nl, ch = splice(to_linear(r0, info), orig, orig.copy(), info)
                if from_linear(to_linear(r0, info), info) != r0 or bytes(nl) != bytes(to_linear(r0, info)) or ch:
                    bad.append(tid)
                put_raw(env, o, d, where, raw)
        data = env.file.save(packer='original')
        e0, e1 = UnityPy.load(p), UnityPy.load(data)
        with open(p, 'rb') as h:  # a loose file re-read from bytes loses its file name: byte identity decides
            same_obj = h.read() == data or raw_objs(e0) == raw_objs(e1)
        same_res = res_files(e0) == res_files(e1)
        for fp, buf in LOOSE_BUF.items():
            with open(fp, 'rb') as h:
                same_res = same_res and h.read() == bytes(buf)
        if not (same_obj and same_res):
            bad.append(f'{fk}: noop rewrite not raw-identical')
        print(f'noop {fk}: objects={len(raw_objs(e0))} raw_identical={same_obj} resS_identical={same_res}', flush=True)
    msg = f'image noop {C["TID"]} round={C["round"]} textures={len(tg)} bad={len(bad)} {bad}'
    os.makedirs(C['ART'], exist_ok=True)
    with open(os.path.join(C['ART'], 'image_noop.txt'), 'w', encoding='utf-8', newline='\n') as h:
        h.write(msg + '\n')
    print(msg)
    return not bad


# ---------------- selftest ----------------
def selftest():
    assert base_name('sactx-0-2048x1024-ASTC 4x4-UiAtlas_Home-1a2b3c4d') == 'UiAtlas_Home'
    assert base_name('adv_event_logo_01') == 'adv_event_logo_01'
    b = [((10, 20, 30), 2), ((255, 255, 255), 3)]
    assert parse_bands(fmt_bands(b)) == b and parse_bands('none') == [] and fmt_bands([]) == 'none'
    st = np.zeros((4, 6, 4), np.uint8)  # erase=row keeps stripes: row 1 is a light stripe, a "glyph" sits on rows 1-2
    st[:, :] = (20, 20, 20, 255)
    st[1, :] = (90, 90, 90, 255)
    mk = np.zeros((4, 6), bool)
    mk[1:3, 2:4] = True
    st[mk] = (255, 255, 255, 255)
    row_fill(st, mk, np.array([0, 0, 0, 255]))
    assert (st[1, 2] == (90, 90, 90, 255)).all() and (st[2, 3] == (20, 20, 20, 255)).all()
    gc = np.zeros((2, 5, 4), np.uint8)  # erase=col on a horizontal gradient: fully masked column 2 interpolates
    gc[:, :, 3] = 255
    gc[:, :, 0] = [[0, 50, 255, 150, 200]] * 2
    mc = np.zeros((2, 5), bool)
    mc[:, 1:3] = True
    mc[1, 1] = False
    row_fill(gc.transpose(1, 0, 2), mc.T, np.array([0, 0, 0, 0]))
    assert gc[0, 2, 0] == 100 and gc[0, 2, 3] == 255 and gc[0, 1, 0] == 50, gc[..., 0]
    # Switch ASTC 4x4 512x256, 10 mips, 8 GOBs/block: level offsets as stored in a real m_PlatformBlob
    offs = [0, 0x20000, 0x28000, 0x2A000, 0x2A800, 0x2AC00, 0x2AE00, 0x2B000, 0x2B200, 0x2B400]
    blob = bytes(16) + b''.join(o.to_bytes(4, 'little') for o in offs)
    dd = argparse.Namespace(m_MipCount=10, m_Width=512, m_Height=256, m_PlatformBlob=blob)
    lv = mip_levels(dd, (None, None, 4, 4, True, 8, 512, 256), 0x2B600)
    assert [x[0] for x in lv] == offs and lv[1][6] == 4 and lv[4][6] == 1 and lv[0][1] == 0x20000
    dd.m_PlatformBlob = bytes(16) + b''.join((o + 16).to_bytes(4, 'little') for o in offs)
    for bad in (lambda: mip_levels(dd, (None, None, 4, 4, True, 8, 512, 256), 0x2B600),
                lambda: mip_levels(dd, (None, None, 4, 4, True, 8, 512, 256), 0x2B610)):
        try:
            bad()
            raise SystemExit('selftest: unproven mip layout accepted')
        except AssertionError:
            pass
    # several spec files: own headers, read in order, duplicate keys refused
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p1, p2 = os.path.join(td, 'a.tsv'), os.path.join(td, 'b.tsv')
        open(p1, 'w', encoding='utf-8').write('key\tstatus\tko\nk1\ttypeset\t가\n#c\n')
        open(p2, 'w', encoding='utf-8').write('key\tko\tstatus\nk2\t나\ttypeset_p1\n')
        assert spec_list('a.tsv,b.tsv') == ['a.tsv', 'b.tsv'] and spec_list(['a.tsv']) == ['a.tsv']
        rs = specs([p1, p2])
        assert [(r['key'], r['ko'], r['status']) for r in rs] == [('k1', '가', 'typeset'), ('k2', '나', 'typeset_p1')]
        try:
            specs([p1, p1])
            raise AssertionError('duplicate key accepted')
        except AssertionError as e:
            assert e.args[0][0] == 'duplicate spec key', e
        # pending inputs: only logo/patch/recomp rows, ko and ref checked relative to image_translation
        open(os.path.join(td, 'k.png'), 'wb').close()
        assert missing_assets(dict(mode='patch', ko='k.png'), td) == []
        assert missing_assets(dict(mode='recomp', ko='k.png', ref='j.png'), td) == ['j.png']
        assert missing_assets(dict(mode='badge', ko='텍스트'), td) == []
        # loose serialized file: external .resS found next to it (or in the fallback dir), spliced in LOOSE_BUF
        from types import SimpleNamespace as NS
        open(os.path.join(td, 'x.assets.resS'), 'wb').write(b'0123456789')
        env = NS(file=NS(files={}), path=os.path.join(td, 'nowhere'))
        LOOSE_DIRS[id(env)] = [os.path.join(td, 'nowhere'), td]
        d = NS(m_StreamData=NS(path='x.assets.resS', offset=4, size=3))
        raw, where = get_raw(env, None, d)
        assert raw == b'456' and where[0] == 'loose' and where[4] == 'x.assets.resS', (raw, where)
        put_raw(env, None, d, where, b'abc')
        assert get_raw(env, None, d)[0] == b'abc' and bytes(LOOSE_BUF[where[1]]) == b'0123abc789'
        assert open(os.path.join(td, 'x.assets.resS'), 'rb').read() == b'0123456789'  # source never written
        LOOSE_BUF.clear()
    # row targets: primary / secondary / title-only rows
    r = dict(key='k', status='typeset', tex_id='u3d|a|T|8x8', box='1,2,3,4', also='u3d|a|T|8x8#2', tex_id_p2='cr|b|T|8x8')
    loc = {'k@u3d|a|T|8x8#2': (5, 6, 3, 4)}
    assert row_targets(r, loc, True) == [('u3d|a|T|8x8', (1, 2, 3, 4)), ('u3d|a|T|8x8#2', (5, 6, 3, 4))]
    assert row_targets(r, {}, False) == [('cr|b|T|8x8', None)]
    assert row_targets(dict(r, status='typeset_p1'), {}, False) == []
    assert row_targets(dict(r, status='typeset_p2'), {}, False) == [('cr|b|T|8x8', (1, 2, 3, 4))]
    # ring analysis: white fill inside a 2 px dark outline
    a = np.zeros((40, 60, 4), np.uint8)
    a[5:35, 5:55] = (20, 20, 20, 255)
    a[7:33, 7:53] = (250, 250, 250, 255)
    fill, bands = fit_bands(a, a[:, :, 3] > 0)
    assert fill == (250, 250, 250) and len(bands) == 1 and bands[0][0] == (20, 20, 20), (fill, bands)
    # a mask covering the whole box (badge/rect on a full plate) terminates; the box edge counts as the outside
    fill, bands = fit_bands(a[5:35, 5:55], np.ones((30, 50), bool))
    assert fill == (250, 250, 250) and bands and bands[0][0] == (20, 20, 20), (fill, bands)
    # splice on RGBA32 (4x1 px = 16-byte blocks): only blocks with edited pixels change, rest byte-exact
    w, h = 16, 8
    orig = np.random.RandomState(1).randint(0, 255, (h, w, 4)).astype(np.uint8)
    new = orig.copy()
    new[1, 13] = (1, 2, 3, 4)  # top-down row 1 -> storage row h-2, block x 13//4
    info = (None, 'RGBA32', 4, 1, False, 0, w, h)
    lin = bytearray(orig[::-1].tobytes())
    out, ch = splice(lin, orig, new, info, enc=lambda im, f: np.ascontiguousarray(im).tobytes())
    assert ch == [(h - 2, 3)], ch
    assert bytes(out) == new[::-1].tobytes()
    # unswizzled RGBA32 with a width that is not a multiple of 4: 1x1 blocks of 4 bytes, no padding
    o5 = np.random.RandomState(2).randint(0, 255, (3, 5, 4)).astype(np.uint8)
    n5 = o5.copy()
    n5[0, 4] = (9, 9, 9, 9)
    out5, ch5 = splice(bytearray(o5[::-1].tobytes()), o5, n5, (None, 'RGBA32', 1, 1, False, 0, 5, 3),
                       enc=lambda im, f: np.ascontiguousarray(im).tobytes())
    assert ch5 == [(2, 4)] and bytes(out5) == n5[::-1].tobytes() and len(out5) == 5 * 3 * 4
    # unswizzled RGB24: 1x1 blocks of 3 bytes, alpha dropped by the encoder
    o3 = o5.copy()
    o3[..., 3] = 255
    n3 = o3.copy()
    n3[1, 2] = (7, 8, 9, 255)
    out3, ch3 = splice(bytearray(o3[::-1, :, :3].tobytes()), o3, n3, (None, 'RGB24', 1, 1, False, 0, 5, 3))
    assert ch3 == [(1, 2)] and bytes(out3) == n3[::-1, :, :3].tobytes() and block_bytes(1, 1, 'RGB24') == 3
    # 4x4 block layout with a fake 16-byte "codec" (block = its 16 alpha bytes): one block changed
    info4 = (None, 'ASTC_4x4', 4, 4, False, 0, w, h)

    def fake(im, f):
        hh, ww = im.shape[:2]
        return b''.join(im[y:y + 4, x:x + 4, 3].tobytes() for y in range(0, hh, 4) for x in range(0, ww, 4))
    lin4 = bytearray(fake(orig[::-1], None))
    out4, ch4 = splice(lin4, orig, new, info4, enc=fake)
    assert ch4 == [(1, 3)] and bytes(out4) == fake(new[::-1], None)
    assert sum(x != y for x, y in zip(out4, lin4)) <= 16
    # badge mask dilate: default grows 1 px (3x3), dilate=3 grows 3 px; a rim pixel below thr is reached only by dilate
    pl = np.full((21, 21, 4), 200, np.uint8)
    pl[10, 10] = (0, 0, 0, 255)
    bg = np.array([200, 200, 200, 200])
    assert badge_mask(pl, bg, 48).sum() == 9 and badge_mask(pl, bg, 48, 3).sum() == 49
    assert not badge_mask(pl, bg, 48)[10, 13] and badge_mask(pl, bg, 48, 3)[10, 13]
    # plate=: text filling the box height + transparent border -> the border median is wrong; local/explicit are not
    bp = np.zeros((10, 30, 4), np.uint8)
    bp[1:9, 1:29] = (30, 60, 200, 255)
    bp[1:9, 5:9] = bp[1:9, 14:18] = (255, 255, 255, 255)  # glyph strokes spanning the plate height
    ins = np.ones(bp.shape[:2], bool)
    assert list(plate_color(bp, ins, 'local')) == [30, 60, 200, 255]
    assert list(plate_color(bp, ins, '#1e3cc8')) == [30, 60, 200, 255] and plate_color(bp, ins, '#00000080')[3] == 128
    assert badge_mask(bp, plate_color(bp, ins, 'local'), 48, 0)[1:9, 1:29].sum() == 2 * 4 * 8
    # patch / logo modes
    cv = np.zeros((20, 20, 4), np.uint8)
    cv[5:15, 5:15] = (9, 9, 9, 255)
    lg = np.zeros((8, 8, 4), np.uint8)
    lg[2:6, 2:6] = (200, 0, 0, 255)
    assert paste_logo(cv[2:18, 2:18], lg) == 100 and (cv[5:15, 5:15, 0] == 200).all() and cv[:5].sum() == 0
    cv = np.zeros((20, 20, 4), np.uint8)
    cv[5:15, 2:18] = (9, 9, 9, 255)  # 16x10 content, square logo -> 10x10 centred
    assert paste_logo(cv, lg, True) == 160 and (cv[5:15, 5:15, 0] == 200).all() and cv[:, :5].sum() == 0
    assert cv[:, 15:].sum() == 0
    # recomp: JP logo baked into a gradient at scale 0.5 -> recovered background outside the core, KO logo pasted
    gy, gx = np.mgrid[0:60, 0:90]
    art = np.dstack([gx * 2, gy * 3, 100 + gx, np.full_like(gx, 255)]).astype(np.uint8)
    J = np.zeros((40, 80, 4), np.uint8)
    J[8:32, 8:72] = (250, 30, 30, 255)
    J[8:32, 8:72, 1] = np.mgrid[0:24, 0:64][1] * 3 + np.mgrid[0:24, 0:64][0] * 2  # textured core: unique fit
    J[4:36, 4:76, 3] = np.maximum(J[4:36, 4:76, 3], 120)
    J[4:36, 4:76, :3] = np.where(J[4:36, 4:76, 3:4] == 120, 255, J[4:36, 4:76, :3])
    K = np.zeros_like(J)
    K[10:30, 10:70] = (20, 200, 20, 255)
    sc = resize_rgba(J, 40, 20)
    comp = art.astype(np.float32)
    a_ = sc[:, :, 3:4] / 255.0
    comp[20:40, 30:70, :3] = a_ * sc[:, :, :3] + (1 - a_) * comp[20:40, 30:70, :3]
    comp = np.clip(np.rint(comp), 0, 255).astype(np.uint8)
    out = comp.copy()
    info = recomp(out, J, K, 0.3, 1.0)
    assert abs(float(info['fill'][2:]) - 0.5) < 0.03, info
    assert (out[:18] == comp[:18]).all() and (out[:, :28] == comp[:, :28]).all()  # untouched outside the logo
    assert out[30, 50, 1] > 150 and out[30, 50, 0] < 80, out[30, 50]  # KO core pasted
    # recomp unk_a/grow: the semi-transparent rim and a 3 px margin are inpainted instead of un-composited
    out2 = comp.copy()
    recomp(out2, J, K, 0.3, 1.0, unk_a=0.3, grow=3)
    assert (out2[:18] == comp[:18]).all() and (out2[:, :28] == comp[:, :28]).all()
    assert (out2[22:38, 29:32] != comp[22:38, 29:32]).any() and (out[22:38, 29:32] == comp[22:38, 29:32]).all()
    # text_rect: a bar rising 30 deg to the right (counter-clockwise)
    bar = np.zeros((100, 100), bool)
    for s_ in np.arange(-30, 30.5, 0.5):
        for t_ in np.arange(-5, 5.5, 0.5):
            bar[int(round(50 - s_ * 0.5 + t_ * 0.866)), int(round(50 + s_ * 0.866 + t_ * 0.5))] = True
    (cx_, cy_), (ln, tk), ang = text_rect(bar)
    assert abs(ang - 30) < 2 and abs(ln - 61) < 3 and abs(tk - 11) < 3 and abs(cx_ - 50) < 1, (ang, ln, tk, cx_)
    (_, _), (ln2, tk2), ang2 = text_rect(bar, 30)
    assert ang2 == 30 and abs(ln2 - 61) < 3 and abs(tk2 - 11) < 3, (ln2, tk2)
    # erase=ink mask: white letter + grey AA rim on a black block over transparency; never grows into transparency
    blk = np.zeros((12, 30, 4), np.uint8)
    blk[1:11, 2:28] = (0, 0, 0, 255)
    blk[4:8, 10:20] = (255, 255, 255, 255)
    blk[3, 10:20] = (128, 128, 128, 255)
    mk, inkc = ink_mask(blk, 48, 1)
    assert list(inkc) == [0, 0, 0] and mk[4:8, 10:20].all() and mk[3, 10:20].all() and not mk[0].any() and mk.sum() == 84
    # erase=alpha: white lettering on a blue diamond overhangs onto transparency -> inside inpainted, overhang cleared
    yy, xx = np.mgrid[0:40, 0:60]
    dia = np.abs(xx - 30) / 22 + np.abs(yy - 20) / 16 <= 1
    hx = np.zeros((40, 60, 4), np.uint8)
    hx[dia] = (30, 60, 200, 255)
    txt = np.zeros((40, 60), bool)
    txt[17:23, 2:58] = True  # wider than the diamond at that height
    hx[txt] = (255, 255, 255, 255)
    hm = cv2.dilate(txt.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    h0 = hx.copy()
    alpha_erase(hx, hm)
    assert (hx[~dia & ~hm, 3] == 0).all() and (hx[hm & ~dia, 3] == 0).all(), 'transparent area painted'
    assert (hx[20, 20:40, 2] > 150).all() and (hx[20, 20:40, 3] == 255).all() and (hx[~hm] == h0[~hm]).all()
    # crunched texture without --crunched-to: refused with the option named
    try:
        convert_crunched(None, None, argparse.Namespace(m_TextureFormat=29), 't', None, None)
        refused = False
    except AssertionError as e:
        refused = '--crunched-to' in str(e)
    assert refused
    if UnityPy is not None:  # --crunched-to: re-encode, Switch blob rule, decode back through UnityPy
        from UnityPy.enums import BuildTarget
        gy, gx = np.mgrid[0:56, 0:100]
        im = np.dstack([gx * 2, gy * 4, 255 - gx * 2, np.clip(gx * 5, 0, 255)]).astype(np.uint8)
        for tgt, lg_exp, tol in (('dxt5', 1, CRUNCH_MAE), ('rgba32', 3, 0), ('dxt1', 1, CRUNCH_MAE)):
            src = im.copy()
            if tgt == 'dxt1':
                src[..., 3] = 255
            fmt, raw, blob, lg = plain_texture(src, tgt, True)
            assert lg == lg_exp and blob[8:12] == lg.to_bytes(4, 'little') and len(blob) == 92, (tgt, lg)
            back = decode_raw(raw, 100, 56, fmt, BuildTarget.Switch, blob)
            assert premul_mae(back, src) <= tol, (tgt, premul_mae(back, src))
            fmt, raw, blob, lg = plain_texture(src, tgt, False)
            back = decode_raw(raw, 100, 56, fmt, BuildTarget.StandaloneWindows64, blob)
            assert blob == b'' and premul_mae(back, src) <= tol, (tgt, 'linear')
        # the recomputed blob reproduces an original Switch RGBA32 367x123 header (log2 gobs 4, size 188416)
        blob = plain_texture(np.zeros((123, 367, 4), np.uint8), 'rgba32', True)[2]
        assert blob.hex() == '00000000200000000400000007000100' + '00' * 68 + '00e0020000e00200', blob.hex()
        assert switch_log2_gobs(1152, 4) == 4 and switch_log2_gobs(40, 4) == 0
    fonts = [p for p in (os.environ.get('GT_TEST_FONT'), 'E:/NSW/_tools/_fonts/NotoSansKR-Bold.ttf',
                         'C:/Windows/Fonts/malgunbd.ttf') if p and os.path.exists(p)]
    if not fonts:
        print('unity_image selftest: no Korean TTF (GT_TEST_FONT) - glow/rot render checks skipped')
    else:
        F = {'K': fonts[0]}
        # glow: dark core with a soft white alpha halo (sigma 3, gain 1.5). The ring fit reads the halo as a hard band
        # (old behaviour kept, hint logged); glow=auto fits the core only and renders a soft halo again
        gcore = np.zeros((40, 120), bool)
        gcore[15:25, 20:100] = True
        sp = np.zeros((40, 120, 4), np.uint8)
        sp[..., :3] = 255
        sp[..., 3] = np.rint(np.clip(1.5 * cv2.GaussianBlur(gcore.astype(np.float32), (0, 0), 3), 0, 1) * 255)
        sp[gcore] = (10, 10, 10, 255)
        rw_ = dict(key='g', mode='sticker', ko='가나', font='K')
        s1, s2 = sp.copy(), sp.copy()
        i1 = apply_row(s1, dict(rw_), (0, 0, 120, 40), '.', F)
        i2 = apply_row(s2, dict(rw_, glow='auto'), (0, 0, 120, 40), '.', F)
        assert i1['bands'] != 'none' and i1['glow_hint'].startswith('#ffffff:3:'), i1
        assert i2['bands'] == 'none' and i2['fill'] == '#0a0a0a' and i2['glow'].startswith('#ffffff:3:'), i2
        n1, n2 = (int(((s_[..., 3] > 20) & (s_[..., 3] < 200) & (s_[..., :3].min(2) > 200)).sum()) for s_ in (s1, s2))
        assert n2 > 3 * n1, (n1, n2)  # soft white halo pixels vs the 1 px band's anti-aliased edge
        i3 = apply_row(sp.copy(), dict(rw_, glow='#ff0000:2:1'), (0, 0, 120, 40), '.', F)
        assert i3['glow'] == '#ff0000:2:1' and 'glow_hint' not in i3
        # rot: the rotated line is taller than the flat one and stays inside the box
        c0, c1 = np.zeros((80, 80, 4), np.uint8), np.zeros((80, 80, 4), np.uint8)
        draw_text(c0, (0, 30, 80, 20), '가나다', fonts[0], (255, 255, 255), [])
        draw_text(c1, (0, 30, 80, 20), '가나다', fonts[0], (255, 255, 255), [], rot=45, rot_fit=False)
        h0_, h1_ = (np.ptp(np.nonzero(c[..., 3].any(1))[0]) for c in (c0, c1))
        assert h1_ > h0_ + 15 and c0[:28].sum() == 0, (h0_, h1_)
        # rot=auto on a plate: the dark tilted bar is erased and the Korean is drawn along it
        pl2 = np.full((100, 100, 4), 200, np.uint8)
        pl2[bar] = (20, 20, 20, 255)
        i4 = apply_row(pl2, dict(key='r', mode='badge', ko='가나다', font='K', rot='auto', erase='inpaint', bands='none'),
                       (0, 0, 100, 100), '.', F)
        dk = np.nonzero((pl2[..., 0] < 100).any(1))[0]
        assert abs(i4['rot'] - 30) < 2 and np.ptp(dk) > 16, (i4, np.ptp(dk))
        # erase=ink through apply_row: the white letter becomes ink, the new text is typeset over the block
        b2 = blk.copy()
        i5 = apply_row(b2, dict(key='i', mode='badge', ko='가', font='K', erase='ink', fill='#ffffff', bands='none'),
                       (0, 0, 30, 12), '.', F)
        assert i5["cleared"] == 84 and (b2[5, 3] == (0, 0, 0, 255)).all() and (b2[4:8, 10:20, :3] < 250).any(), i5
        # align=right puts the ink against the box's right edge (left/center unchanged)
        xs_ = {}
        for al_ in ('left', 'center', 'right'):
            c_ = np.zeros((30, 200, 4), np.uint8)
            draw_text(c_, (0, 0, 200, 30), '가나', fonts[0], (255, 255, 255), [], 20, al_)
            xs_[al_] = np.nonzero(c_[..., 3].any(0))[0]
        assert xs_['left'][0] < 5 and xs_['right'][-1] > 194 and xs_['left'][0] < xs_['center'][0] < xs_['right'][0], xs_
        # fill=ink: glowing white text (yellow halo) on transparency -> white, not the ring-fit halo colour
        gl_ = np.zeros((20, 40, 4), np.uint8)
        gl_[4:16, 8:32] = (255, 200, 0, 60)
        gl_[8:12, 12:28] = (255, 255, 255, 255)
        i6 = apply_row(gl_, dict(key='f', mode='sticker', ko='가', font='K', fill='ink', bands='none'), (0, 0, 40, 20),
                       '.', F)
        assert i6['fill'] == '#ffffff', i6
    print('unity_image selftest OK')
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('cmd', choices=['list', 'dump', 'sprites', 'comps', 'locate', 'render', 'build', 'verify', 'noop', 'halo',
                                    'selftest'])
    ap.add_argument('args', nargs='*')
    ap.add_argument('-p', '--project')
    ap.add_argument('--round', default='r1')
    ap.add_argument('--base')
    ap.add_argument('--out')
    ap.add_argument('--spec', help='spec TSV(s) relative to image_translation, comma-separated (overrides the config)')
    ap.add_argument('--skip-missing', action='store_true',
                    help='render: leave rows whose ko/ref PNG does not exist yet pending (listed in render_log.json)')
    ap.add_argument('--crunched-to', choices=sorted(CRUNCH_TO),
                    help='build: re-encode DXT1Crunched/DXT5Crunched targets to this plain format (inline payload, '
                         'Switch swizzle + recomputed m_PlatformBlob); without it such targets are refused')
    a = ap.parse_args(argv)
    if a.cmd == 'selftest':
        return selftest()
    if a.cmd == 'halo':
        halo_final(a.args[0], a.args[1], a.args[2], not (len(a.args) > 3 and a.args[3] == 'noglow'))
        return 0
    assert a.project, '-p <_work/TID> required'
    base_root(a.base)  # an input build without romfs/ would silently fall back to romfs_original
    a.out = str(overlay_root(a.out).parent) if a.out else None  # build root; files go to <out>/romfs/<rel>
    assert UnityPy is not None, 'UnityPy not importable (set GT_PYLIB)'
    setup(a.project, a.round, a.spec)
    if a.cmd == 'list':
        env, _ = load(a.args[0])
        for k, (o, d) in sorted(textures(env, a.args[0]).items()):
            if len(a.args) < 2 or re.search(a.args[1], k):
                print(k, d.m_TextureFormat, o.path_id)
    elif a.cmd == 'dump':
        dump(a.args[0], a.args[1] if len(a.args) > 1 else '.')
    elif a.cmd == 'sprites':
        sprites(a.args[0], a.args[1] if len(a.args) > 1 else '.')
    elif a.cmd == 'comps':
        comps(a.args[0], int(a.args[1]) if len(a.args) > 1 else 10)
    elif a.cmd == 'locate':
        locate()
    elif a.cmd == 'render':
        render(a.skip_missing)
    elif a.cmd == 'build':
        build(a.base, a.out, a.crunched_to)
    elif a.cmd == 'verify':
        return 0 if verify(a.base, a.out) else 1
    elif a.cmd == 'noop':
        return 0 if noop() else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
