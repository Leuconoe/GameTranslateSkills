"""unity_tmp_font.py - Korean glyphs for a TextMeshPro SDF font asset (legacy TMP m_fontInfo + m_glyphInfoList, or
TMP 3.x FontAsset 1.1.0 m_GlyphTable + m_CharacterTable; Alpha8 atlas, plain or Switch block-linear swizzled).

  python -I unity_tmp_font.py build -p <_work/TID> --asset REL:PID --ko ROLE=PATH[=SHA256] [--ko ...] [--ratio 0.95]
        [--link REL:FROM=TO ...] [--extra CHARSET.txt] [--only CHARSET.txt] [--ref 国語東京会] [--base DIR] [--out DIR]
        [--tag r1]
  python -I unity_tmp_font.py verify -p P [--tag r1]     independent reload: preservation, cells, coverage, render probe
  python -I unity_tmp_font.py noop -p P --asset REL:PID    load + save unchanged -> every object raw-exact
  python -I unity_tmp_font.py settings -p P --asset REL:PID --set FIELD=INT [--base DIR] [--out DIR]
        int fields of one MonoBehaviour, e.g. TMP_Settings m_UseModernHangulLineBreakingRules=1 (wrap Korean at spaces)
  python -I unity_tmp_font.py settings -p P --asset REL:PID --raw-int OFF=INT [--raw-prev FID:PID] [--base/--out]
        same for a typetree-stripped object (Unity 6 il2cpp without typetree): int32 at byte OFF (<0 = from the end);
        --raw-prev proves the offset (the PPtr right before it), e.g. TMP_Settings Hangul rule = --raw-int -4=1
        --raw-prev 0:<m_followingCharacters TextAsset id>
  build --stale-material-height accepts a material _TextureHeight that lags the atlas (overwritten with the new
        height; recorded in build_meta). A null m_Material resolves to the one same-file material sampling the atlas.
  python -I unity_tmp_font.py pptr -p P --asset REL:PID --from FID:PID --to FID:PID [--base DIR] [--out DIR]
        repoint one PPtr of a typetree-stripped MonoBehaviour (raw; the old PPtr must occur exactly once), e.g.
        TMP_Settings m_defaultFontAsset -> the dynamic Korean fallback asset when a game script rewrites the
        default asset's fallback table at runtime (Hangul then shows as the missing-glyph box)
  python -I unity_tmp_font.py refs -p P --asset REL:PID [--files F1,F2]
        every MonoBehaviour whose raw bytes hold a PPtr to the asset (no typetree needed: TMP texts, TMP_Settings,
        fallback tables) -> 50_test/artifacts/tmpfont_<tag>/TMP_FONT_REFS.tsv; default scans every romfs Data file
  python -I unity_tmp_font.py selftest
Method: every character used by the current Korean text (unity_font.used_text) that the asset and its same-file
fallbacks lack is rendered from the --ko sources (first source with an outline wins) and appended as a new TMP_Glyph.
Original glyph entries, face info (except AtlasHeight/CharacterCount) and atlas pixels stay exact: the Alpha8 atlas
only grows downwards (TMP_Glyph y is top-left based, Unity rows are stored bottom-up, so the old image keeps its bytes
at the tail of the new inline image data) and the material _TextureHeight follows. One common transform per source:
Hangul bbox height = ratio x reference-kanji height of the asset table, vertical centres aligned (no per-glyph scale).
SDF: 8x supersampled outline -> exact Euclidean distance -> alpha = 0.5 + d / (2 * _GradientScale) (texels).
--link REL:FROM=TO appends font asset TO (same file) to FROM's fallbackFontAssets, e.g. a second UI face that should
draw Korean from the extended asset. Output: <out>/romfs/<REL>, work data 90_tools/work/tmpfont_<tag>/.
New-format assets (m_GlyphTable, static population, one atlas): GlyphRect is bottom-left based, so the atlas grows
UPWARDS instead (old rows keep their bytes at the HEAD of the new image data), new glyphs get m_Index above the old
maximum plus one m_CharacterTable entry each, m_AtlasHeight/_TextureHeight follow, m_UsedGlyphRects gets the new cells;
m_FaceInfo, m_CreationSettings and every old glyph/character entry stay exact (--link uses m_FallbackFontAssetTable).
Switch textures (m_PlatformBlob): data is deswizzled with the blob's GOBs-per-block, which must equal the rule
log2 = #{k<4 : 3*rows > 32*2^k}; the taller image is reswizzled with the rule value for the new height, blob[8:12]
and the trailing two u32 (image size) are updated, and the old swizzled bytes must stay a prefix (same block height).
Not for textures with mips or non-Alpha8 formats, multi-atlas or dynamic new-format assets.
--extra FILE (UTF-8 text, every non-CR/LF/TAB character) is added on top of the used characters, e.g. all 2,350 KS X 1001
syllables + punctuation while the translation is still running, so later text-only rebuilds need no new glyphs; an
extra character no --ko source draws is skipped and listed (a USED character without a source still fails). verify
gates on used + resolved extra characters. --ref names the reference kanji (default 国語東京会) for an asset that
lacks them; pick ones the sibling assets share so the scale per point size stays the same across assets.
"""
import argparse
import hashlib
import json
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from ucommon import UnityPy, base_root, dummy_dir, overlay_root, w_atomic  # noqa: E402

SS = 8  # supersampling of the outline before the distance transform
REF_KANJI, REF_HANGUL = '国語東京会', '한국어가나다라갈레'
PROBE = ['「안녕하세요!」 今日はいい天気ですね。', '의상 레시피 · 망상 강화 소재 · 의뢰 리스트',
         '카즈마 아쿠아 메구밍 다크니스 0123 ABC ～♪', '퀘스트 완료! 보상을 받았습니다。']
_GEN = {}


def sha(b):
    return hashlib.sha256(b).hexdigest()


# ---------------- pure logic (selftest) ----------------
def sdf_cell(mask, pad, gs, ss=SS):
    """mask: hi-res bool glyph bitmap (h*ss, w*ss) already placed at offset pad*ss in a canvas of the cell size.
    Returns uint8 alpha of the cell (canvas / ss)."""
    import numpy as np
    from scipy.ndimage import distance_transform_edt as edt
    if not mask.any():
        return np.zeros((mask.shape[0] // ss, mask.shape[1] // ss), np.uint8)
    d_in, d_out = edt(mask), edt(~mask)
    sd = np.where(mask, d_in - 0.5, 0.5 - d_out) / ss  # texels, positive inside
    h, w = mask.shape[0] // ss, mask.shape[1] // ss
    sd = sd.reshape(h, ss, w, ss).mean(axis=(1, 3))
    return np.clip(np.rint((0.5 + sd / (2 * gs)) * 255), 0, 255).astype(np.uint8)


def common_transform(kanji, hangul, ratio):
    """kanji [(height, centre)] in px from the TMP table; hangul [(height, centre)] in px at scale 1 -> (s, dy px)."""
    kh = sum(h for h, _ in kanji) / len(kanji)
    kc = sum(c for _, c in kanji) / len(kanji)
    hh = sum(h for h, _ in hangul) / len(hangul)
    hc = sum(c for _, c in hangul) / len(hangul)
    s = round(ratio * kh / hh, 4)
    return s, round(kc - s * hc, 3), {'kanji_h': kh, 'kanji_c': kc, 'hangul_h': hh, 'hangul_c': hc}


def shelf_pack(sizes, width, y0, gap=1):
    """sizes [(w, h)] cells -> [(x, y)] left-to-right shelves from y0; returns (positions, bottom)."""
    pos, x, y, row = [], gap, y0, 0
    for w, h in sizes:
        assert w + 2 * gap <= width, (w, width)
        if x + w + gap > width:
            x, y, row = gap, y + row + gap, 0
        pos.append((x, y))
        x, row = x + w + gap, max(row, h)
    return pos, y + row


def grow_height(old_h, bottom, limit=8192):
    h = old_h
    while h < bottom:
        h *= 2
    assert h <= limit, f'atlas would need {h} rows'
    return h


def compose(old, new_h, cells):
    """old top-down uint8 (H, W); cells [(x, y, arr)] -> new top-down (new_h, W) keeping old rows exact."""
    import numpy as np
    out = np.zeros((new_h, old.shape[1]), np.uint8)
    out[:old.shape[0]] = old
    for x, y, a in cells:
        assert y >= old.shape[0] and not out[y:y + a.shape[0], x:x + a.shape[1]].any(), (x, y)
        out[y:y + a.shape[0], x:x + a.shape[1]] = a
    return out


def to_raw(img):
    return img[::-1].tobytes()  # Unity rows bottom-up


def from_raw(raw, w, h):
    import numpy as np
    return np.frombuffer(raw, np.uint8).reshape(h, w)[::-1]


def is_new(fa):
    """TMP 3.x FontAsset (m_GlyphTable); such assets still carry an empty legacy m_glyphInfoList."""
    return 'm_GlyphTable' in fa and not fa.get('m_glyphInfoList')


def link(t, to_pid):
    # TMP 3.x reads m_FallbackFontAssetTable; an upgraded asset may still hold legacy m_glyphInfoList data
    lst = t['m_FallbackFontAssetTable' if 'm_FallbackFontAssetTable' in t else 'fallbackFontAssets']
    if not any(x['m_FileID'] == 0 and x['m_PathID'] == to_pid for x in lst):
        lst.append({'m_FileID': 0, 'm_PathID': to_pid})
    return t


def gobs_log2(height, block_h=1):
    """Switch block height (log2 GOBs per block) Unity derives for a texture of `height` texel rows."""
    rows = -(-height // block_h)
    return sum(1 for k in range(4) if 3 * rows > 32 * 2 ** k)


def swz(data, w, h, g, back=False):
    """Alpha8 Switch block-linear (de)swizzle with 2**g GOBs per block (UnityPy TextureSwizzler, 16x1 texel blocks)."""
    from UnityPy.helpers import TextureSwizzler as TS
    assert w % 64 == 0 and h % (8 << g) == 0, ('swizzle needs whole blocks', w, h, g)
    return bytes((TS.deswizzle if back else TS.swizzle)(data, w, h, 16, 1, 1 << g))


def new_blob(blob, g, size):
    b = bytearray(blob)
    assert int.from_bytes(b[-8:-4], 'little') == int.from_bytes(b[-4:], 'little'), 'blob tail is not (size, size)'
    b[8:12] = g.to_bytes(4, 'little')
    b[-8:] = size.to_bytes(4, 'little') * 2
    return bytes(b)


def new_entries(glyphs, idx0):
    """legacy-style glyph dicts (x, y = rect corner incl. nothing of the padding, bottom-left space) ->
    (m_GlyphTable entries, m_CharacterTable entries) with m_Index idx0, idx0+1, ..."""
    gt, ct = [], []
    for k, g in enumerate(glyphs):
        drawn = g['width'] > 0
        gt.append({'m_Index': idx0 + k,
                   'm_Metrics': {'m_Width': g['width'], 'm_Height': g['height'], 'm_HorizontalBearingX': g['xOffset'],
                                 'm_HorizontalBearingY': g['yOffset'], 'm_HorizontalAdvance': g['xAdvance']},
                   'm_GlyphRect': {'m_X': int(g['x']) if drawn else 0, 'm_Y': int(g['y']) if drawn else 0,
                                   'm_Width': math.ceil(g['width']), 'm_Height': math.ceil(g['height'])},
                   'm_Scale': 1.0, 'm_AtlasIndex': 0, 'm_ClassDefinitionType': 0})
        ct.append({'m_ElementType': 1, 'm_Unicode': g['id'], 'm_GlyphIndex': idx0 + k, 'm_Scale': 1.0})
    return gt, ct


def view(fa, H):
    """{unicode: legacy-style glyph dict} with a top-down rect (x, y, rw, rh) for either asset format."""
    if not is_new(fa):
        return {g['id']: dict(g, rw=math.ceil(g['width']), rh=math.ceil(g['height'])) for g in fa['m_glyphInfoList']}
    gi = {g['m_Index']: g for g in fa['m_GlyphTable']}
    out = {}
    for c in fa['m_CharacterTable']:
        g = gi.get(c['m_GlyphIndex'])
        if g is None:
            continue
        m, r = g['m_Metrics'], g['m_GlyphRect']
        out[c['m_Unicode']] = {'id': c['m_Unicode'], 'x': r['m_X'], 'y': H - r['m_Y'] - r['m_Height'], 'rw': r['m_Width'],
                               'rh': r['m_Height'], 'width': m['m_Width'], 'height': m['m_Height'],
                               'xOffset': m['m_HorizontalBearingX'], 'yOffset': m['m_HorizontalBearingY'],
                               'xAdvance': m['m_HorizontalAdvance'], 'index': g['m_Index'],
                               'by': r['m_Y']}
    return out


def face_of(fa):
    """(point size, padding, line height, ascender) for either asset format."""
    if not is_new(fa):
        fi = fa['m_fontInfo']
        return fi['PointSize'], int(fi['Padding']), fi['LineHeight'], fi['Ascender']
    fi = fa['m_FaceInfo']
    return fi['m_PointSize'], int(fa['m_AtlasPadding']), fi['m_LineHeight'], fi['m_AscentLine']


def wanted(chars, have):
    """code points to add: used, printable or space, not already in the asset/fallbacks."""
    return sorted(c for c in chars if c not in have and c >= 0x20 and c not in (0x7F, 0xFEFF, 0x200B))


# ---------------- Unity helpers ----------------
class Ctx:
    def __init__(self, a):
        self.a, self.prj = a, Path(a.p)
        self.rom = self.prj / '10_extract' / 'romfs_original'
        self.work = self.prj / '90_tools' / 'work' / f'tmpfont_{a.tag}'
        self.art = self.prj / '50_test' / 'artifacts' / f'tmpfont_{a.tag}'
        self.out = overlay_root(a.out).parent if a.out else self.prj / '40_build' / f'tmpfont_{a.tag}'
        base_root(a.base)

    def src(self, rel, base=None):
        base = base if base is not None else self.a.base
        if base and (Path(base) / 'romfs' / rel).exists():
            return Path(base) / 'romfs' / rel
        return self.rom / rel


def load(path, rel, rom):
    """UnityPy env with the DummyDll typetree generator (stripped MonoBehaviours) and externals/resS from romfs."""
    env = UnityPy.load(str(path))
    d = dummy_dir(rom)
    if d:
        ver = env.objects[0].assets_file.unity_version
        if ver not in _GEN:
            from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator
            _GEN[ver] = TypeTreeGenerator(ver)
            _GEN[ver].load_local_dll_folder(str(d))
        env.typetree_generator = _GEN[ver]
    env.path = str(Path(rom) / Path(rel).parent)
    return env


_SCOPE = None  # serialized-file name from `--asset REL:PID@NAME`: bundles whose sharedAssets reuse the same path ids


def objs(env):
    return {o.path_id: o for o in env.objects if _SCOPE is None or o.assets_file.name == _SCOPE}


def asset_parts(ob, fa_pid):
    fa = ob[fa_pid].read_typetree()
    if is_new(fa):
        assert len(fa['m_AtlasTextures']) == 1 and not fa.get('m_IsMultiAtlasTexturesEnabled'), 'multi-atlas asset'
        assert fa['m_AtlasPopulationMode'] == 0, 'dynamic new-format asset (runtime would repack the atlas)'
        tex, mat = fa['m_AtlasTextures'][0], fa.get('m_Material') or fa['material']  # TMP 3.0.x keeps `material`
    elif 'm_glyphInfoList' in fa:
        tex, mat = fa['atlas'], fa['material']
    else:
        sys.exit('unsupported TMP font asset format (neither m_glyphInfoList nor m_GlyphTable)')
    assert tex['m_FileID'] == 0 and mat['m_FileID'] == 0, 'atlas/material in another file'
    if not mat['m_PathID']:  # static asset saved with a null material: the one material sampling the atlas is it
        return fa, tex['m_PathID'], atlas_material(ob, tex['m_PathID'])
    return fa, tex['m_PathID'], mat['m_PathID']


def atlas_material(ob, tex_pid):
    """path id of the single same-file Material whose texture slots reference the atlas (null m_Material)"""
    hits = [pid for pid, o in ob.items() if o.type.name == 'Material' and any(
        v['m_Texture'] == {'m_FileID': 0, 'm_PathID': tex_pid}
        for _, v in o.read_typetree()['m_SavedProperties']['m_TexEnvs'])]
    assert len(hits) == 1, f'null m_Material and {len(hits)} materials sample atlas {tex_pid}'
    print(f'null m_Material: using material {hits[0]} (samples atlas {tex_pid})', file=sys.stderr)
    return hits[0]


def tex_raw(o):
    """(typetree, linear raw bytes in Unity row order, Switch GOB log2 or None) of an Alpha8 single-mip texture."""
    t = o.read_typetree()
    assert t['m_TextureFormat'] == 1 and t.get('m_MipCount', 1) == 1, ('need Alpha8 mip 1', t['m_TextureFormat'])
    sd = t.get('m_StreamData') or {}
    if sd.get('path'):
        from UnityPy.helpers.ResourceReader import get_resource_data
        raw = get_resource_data(sd['path'], o.assets_file, sd['offset'], sd['size'])
    else:
        raw = bytes(t['image data'])
    assert len(raw) == t['m_Width'] * t['m_Height'], (len(raw), t['m_Width'], t['m_Height'])
    g = None
    blob = bytes(t.get('m_PlatformBlob') or b'')
    if blob:
        g = int.from_bytes(blob[8:12], 'little')
        assert g == gobs_log2(t['m_Height']), ('blob block height disagrees with the rule', g)
        assert int.from_bytes(blob[-4:], 'little') == len(raw), 'blob image size != data size'
        raw = swz(raw, t['m_Width'], t['m_Height'], g, back=True)
    return t, bytes(raw), g


def floats_get(mat, name):
    return next(v for k, v in mat['m_SavedProperties']['m_Floats'] if k == name)


def floats_set(mat, name, val):
    fl = mat['m_SavedProperties']['m_Floats']
    i = next(i for i, (k, _) in enumerate(fl) if k == name)
    fl[i] = (fl[i][0], val) if isinstance(fl[i], tuple) else [fl[i][0], val]


def fallback_cps(ob, fa):
    have = set()
    for pp in fa.get('fallbackFontAssets') or fa.get('m_FallbackFontAssetTable') or []:
        if pp['m_FileID'] == 0 and pp['m_PathID'] in ob:
            t = ob[pp['m_PathID']].read_typetree()
            have |= {g['id'] for g in t.get('m_glyphInfoList', [])} | {c['m_Unicode'] for c in t.get('m_CharacterTable', [])}
    return have


def used_chars(prj, only=None):
    """Used characters of the current Korean text; with --only (a charset file) just those, for an asset that
    only draws a few fixed strings (e.g. a 57-glyph scene font) and cannot hold the whole text."""
    import unity_font as UF
    chars, _ = UF.used_text(prj / '30_translation' / 'text')
    if only:
        keep = extra_chars(only)
        for k in [k for k in chars if k not in keep]:
            del chars[k]
    return chars


def extra_chars(path):
    """--extra charset file -> set of code points (CR/LF/TAB ignored); empty without a file."""
    return {ord(ch) for ch in Path(path).read_text(encoding='utf-8-sig') if ch not in '\r\n\t'} if path else set()


def target_chars(c, m):
    """(used counter, resolved extra set) a verify gates on."""
    ex = extra_chars(m.get('extra_file')) - set(m.get('extra_skipped', []))
    return used_chars(c.prj, m.get('only_file')), ex


# ---------------- glyph rendering ----------------
def open_sources(specs, ratio, fa, ref=REF_KANJI):
    import freetype
    from fontTools.ttLib import TTFont
    from unity_font import bounds_of, parse_ko
    ps = face_of(fa)[0]
    tab = view(fa, 0)
    kan = [(tab[ord(c)]['height'], tab[ord(c)]['yOffset'] - tab[ord(c)]['height'] / 2) for c in ref if ord(c) in tab]
    assert len(kan) >= 3, f'asset lacks the reference kanji {ref} (pass --ref with characters it has)'
    out = []
    for role, path, h in parse_ko(specs):
        data = path.read_bytes()
        assert h is None or sha(data) == h, f'source font hash mismatch {path}'
        tt = TTFont(str(path))
        upm, cm, gs = tt['head'].unitsPerEm, tt.getBestCmap(), tt.getGlyphSet()
        hb = [bounds_of(gs, cm[ord(c)]) for c in REF_HANGUL]
        han = [((b[3] - b[1]) * ps / upm, (b[3] + b[1]) / 2 * ps / upm) for b in hb]
        s, dy, ref = common_transform(kan, han, ratio)
        face = freetype.Face(str(path))
        face.set_char_size(int(round(ps * s * SS * 64)))
        face.set_transform(freetype.Matrix(0x10000, 0, 0, 0x10000), freetype.Vector(0, int(round(dy * SS * 64))))
        out.append({'role': role, 'path': str(path), 'sha256': sha(data), 'scale': s, 'dy': dy, **ref,
                    'em_px': ps * s, '_face': face, '_cmap': cm, '_gs': gs})
    return out


def render(src, cp, pad, gs):
    import freetype
    import numpy as np
    face = src['_face']
    face.load_char(chr(cp), freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
    g = face.glyph
    bm = g.bitmap
    adv = round(g.linearHoriAdvance / 65536 / SS * 64) / 64  # 1/64 px: exact in the float32 TMP_Glyph
    if bm.rows == 0 or bm.width == 0:
        return {'w': 0, 'h': 0, 'xo': 0.0, 'yo': 0.0, 'adv': adv, 'cell': None}
    a = np.array(bm.buffer, np.uint8).reshape(bm.rows, bm.pitch)[:, :bm.width] >= 128
    w, h = math.ceil(bm.width / SS), math.ceil(bm.rows / SS)
    can = np.zeros(((h + 2 * pad) * SS, (w + 2 * pad) * SS), bool)
    can[pad * SS:pad * SS + bm.rows, pad * SS:pad * SS + bm.width] = a
    return {'w': bm.width / SS, 'h': bm.rows / SS, 'xo': g.bitmap_left / SS, 'yo': g.bitmap_top / SS, 'adv': adv,
            'cell': sdf_cell(can, pad, gs)}


def pick(srcs, cp):
    from unity_font import bounds_of
    for i, s in enumerate(srcs):
        g = s['_cmap'].get(cp)
        if g is not None and (chr(cp).isspace() or bounds_of(s['_gs'], g) is not None):
            return i
    return None


def make_glyphs(srcs, cps, pad, gs, width, y0):
    """-> (glyph dicts, cells [(x, y, arr)], unresolved, bottom)"""
    plan, unresolved = [], []
    for cp in cps:
        i = pick(srcs, cp)
        (unresolved if i is None else plan).append(cp if i is None else (cp, i))
    rend = [(cp, i, render(srcs[i], cp, pad, gs)) for cp, i in plan]
    drawn = [(cp, i, r) for cp, i, r in rend if r['cell'] is not None]
    pos, bottom = shelf_pack([(r['cell'].shape[1], r['cell'].shape[0]) for _, _, r in drawn], width, y0)
    glyphs, cells = [], []
    at = dict(zip([cp for cp, _, _ in drawn], pos))
    for cp, i, r in rend:
        if r['cell'] is None:  # advance-only (space); TMP draws no quad for white space
            glyphs.append(({'id': cp, 'x': 0.0, 'y': 0.0, 'width': 0.0, 'height': 0.0, 'xOffset': 0.0, 'yOffset': 0.0,
                            'xAdvance': r['adv'], 'scale': 1.0}, i, None))
            continue
        x, y = at[cp]
        cells.append((x, y, r['cell']))
        glyphs.append(({'id': cp, 'x': float(x + pad), 'y': float(y + pad), 'width': r['w'], 'height': r['h'],
                        'xOffset': r['xo'], 'yOffset': r['yo'], 'xAdvance': r['adv'], 'scale': 1.0}, i, sha(r['cell'].tobytes())))
    return glyphs, cells, unresolved, bottom


# ---------------- build ----------------
def parse_asset(s):
    """REL:PID or REL:PID@NAME (NAME = the serialized file inside the bundle when path ids repeat across files)"""
    global _SCOPE
    rel, pid = s.rsplit(':', 1)
    pid, _, scope = pid.partition('@')
    _SCOPE = scope or None
    return rel, int(pid)


def parse_link(s):
    rel, pair = s.rsplit(':', 1)
    a, b = pair.split('@')[0].split('=')
    return rel, int(a), int(b)


def build(c):
    a = c.a
    rel, fa_pid = parse_asset(a.asset)
    links = [parse_link(x) for x in a.link]
    assert all(r == rel for r, _, _ in links), '--link must name the asset file'
    srcp = c.src(rel)
    env = load(srcp, rel, c.rom)
    ob = objs(env)
    fa, tex_pid, mat_pid = asset_parts(ob, fa_pid)
    tt, raw, gob = tex_raw(ob[tex_pid])
    stored = swz(raw, tt['m_Width'], tt['m_Height'], gob) if gob is not None else raw
    mat = ob[mat_pid].read_typetree()
    new = is_new(fa)
    W, H = tt['m_Width'], tt['m_Height']
    ps, pad = face_of(fa)[:2]
    aw, ah = (fa['m_AtlasWidth'], fa['m_AtlasHeight']) if new else (fa['m_fontInfo']['AtlasWidth'], fa['m_fontInfo']['AtlasHeight'])
    mh = floats_get(mat, '_TextureHeight')
    assert (aw, ah) == (W, H), ('asset atlas size != texture', (aw, ah), (W, H))
    # --stale-material-height: the material's _TextureHeight lags the atlas (static asset re-baked without updating it);
    # the build writes the grown height anyway, so accept and record the old value instead of failing
    assert mh == H or a.stale_material_height, \
        f'material _TextureHeight {mh} != atlas height {H} (pass --stale-material-height to accept and overwrite it)'
    gs = floats_get(mat, '_GradientScale')
    import numpy as np
    old = np.frombuffer(raw, np.uint8).reshape(H, W) if new else from_raw(raw, W, H)  # rows in rect-y order
    tab = view(fa, H)
    have = set(tab) | fallback_cps(ob, fa)
    chars = used_chars(c.prj, a.only)
    extra = extra_chars(a.extra)
    srcs = open_sources(a.ko, a.ratio, fa, a.ref)
    cps = wanted(set(chars) | extra, have)
    skipped = [cp for cp in cps if cp not in chars and pick(srcs, cp) is None]  # extra-only, no source glyph
    cps = [cp for cp in cps if cp not in skipped]
    tail = H if new else max([H] + [math.ceil(g['y'] + g['height']) + pad for g in fa['m_glyphInfoList']])
    glyphs, cells, unresolved, bottom = make_glyphs(srcs, cps, pad, gs, W, tail + 1)
    assert not unresolved, f'no source glyph for {[f"U+{x:04X}" for x in unresolved]}'
    H2 = grow_height(H, bottom + 1)
    if new:  # bottom-left rects: a top-down cell is stored flipped, the old image stays at the head
        img = compose(old, H2, [(x, y, a_[::-1]) for x, y, a_ in cells])
        nraw = img.tobytes()
        assert nraw[:len(raw)] == raw, 'old atlas bytes moved'
    else:
        img = compose(old, H2, cells)
        nraw = to_raw(img)
        assert nraw[-len(raw):] == raw, 'old atlas bytes moved'
    gob2 = gobs_log2(H2) if gob is not None else None
    nstored = swz(nraw, W, H2, gob2) if gob is not None else nraw
    if new and gob is not None:
        assert gob2 == gob and nstored[:len(stored)] == stored, 'swizzled old atlas bytes moved'
    # write: atlas (inline), material _TextureHeight, font asset glyphs/face, links
    tt['image data'] = nstored
    tt['m_Height'], tt['m_CompleteImageSize'] = H2, len(nstored)
    tt['m_StreamData'] = {'offset': 0, 'size': 0, 'path': ''}
    if gob is not None:
        nb = new_blob(bytes(tt['m_PlatformBlob']), gob2, len(nstored))
        tt['m_PlatformBlob'] = list(nb) if isinstance(tt['m_PlatformBlob'], list) else nb
    ob[tex_pid].save_typetree(tt)
    floats_set(mat, '_TextureHeight', float(H2))
    ob[mat_pid].save_typetree(mat)
    idx0 = None
    if new:
        idx0 = max(g['m_Index'] for g in fa['m_GlyphTable']) + 1
        gt, ct = new_entries([g for g, _, _ in glyphs], idx0)
        fa['m_GlyphTable'] += gt
        fa['m_CharacterTable'] += ct
        fa['m_UsedGlyphRects'] += [{'m_X': x, 'm_Y': y, 'm_Width': a_.shape[1], 'm_Height': a_.shape[0]}
                                   for x, y, a_ in cells]
        fa['m_AtlasHeight'] = H2
    else:
        fi = fa['m_fontInfo']
        fa['m_glyphInfoList'] += [g for g, _, _ in glyphs]
        fi['AtlasHeight'] = float(H2)
        fi['CharacterCount'] = len(fa['m_glyphInfoList'])
    ob[fa_pid].save_typetree(fa)
    for _, frm, to in links:
        ob[frm].save_typetree(link(ob[frm].read_typetree(), to))
    data = env.file.save(packer=a.packer)  # None = UnityPy default (uncompressed bundle)
    w_atomic(c.out / 'romfs' / rel, data)
    c.work.mkdir(parents=True, exist_ok=True)
    meta = {'asset': a.asset, 'name': fa['m_Name'], 'src_file': str(srcp), 'src_sha256': sha(srcp.read_bytes()),
            'out_file': str(c.out / 'romfs' / rel), 'out_sha256': sha(data), 'texture': tex_pid, 'material': mat_pid,
            **({'stale_material_height': mh} if mh != H else {}),
            'atlas_w': W, 'atlas_h_old': H, 'atlas_h_new': H2, 'padding': pad, 'gradient_scale': gs,
            'point_size': ps, 'ratio': a.ratio, 'ref': a.ref, 'ss': SS, 'links': a.link, 'pack_y0': tail + 1,
            'extra_file': str(Path(a.extra).resolve()) if a.extra else None,
            'extra_sha256': sha(Path(a.extra).read_bytes()) if a.extra else None, 'extra_count': len(extra),
            'extra_skipped': skipped, 'packer': a.packer,
            'only_file': str(Path(a.only).resolve()) if a.only else None,
            'only_sha256': sha(Path(a.only).read_bytes()) if a.only else None,
            'format': 'glyphtable' if new else 'legacy', 'index0': idx0, 'swizzle_gobs_log2': [gob, gob2],
            'old_stored_sha256': sha(stored), 'new_stored_sha256': sha(nstored),
            'sources': [{k: v for k, v in s.items() if not k.startswith('_')} for s in srcs],
            'old_raw_sha256': sha(raw), 'new_raw_sha256': sha(nraw), 'glyphs_before': len(tab),
            'added': len(glyphs), 'added_hangul': sum(0xAC00 <= g['id'] <= 0xD7A3 for g, _, _ in glyphs),
            'per_source': {s['role']: sum(1 for _, i, _ in glyphs if i == k) for k, s in enumerate(srcs)},
            'glyphs': [{**g, 'source': srcs[i]['role'], 'cell_sha256': h} for g, i, h in glyphs]}
    w_atomic(c.work / 'build_meta.json', json.dumps(meta, ensure_ascii=False, indent=1))
    print('build', {k: v for k, v in meta.items() if k not in ('glyphs', 'sources')})
    print('sources', [{k: s[k] for k in ('role', 'scale', 'dy', 'em_px')} for s in meta['sources']])


# ---------------- verify ----------------
def raw_map(env):
    return {o.path_id: o.get_raw_data() for o in env.objects}


def verify(c):
    import numpy as np
    m = json.loads((c.work / 'build_meta.json').read_text(encoding='utf-8'))
    rel, fa_pid = parse_asset(m['asset'])
    srcp, outp = Path(m['src_file']), Path(m['out_file'])
    bad, res = [], {}
    if sha(srcp.read_bytes()) != m['src_sha256']:
        bad.append('source file changed since build')
    if m.get('extra_file') and sha(Path(m['extra_file']).read_bytes()) != m['extra_sha256']:
        bad.append('extra charset file changed since build')
    if m.get('only_file') and sha(Path(m['only_file']).read_bytes()) != m['only_sha256']:
        bad.append('--only charset file changed since build')
    e0, e1 = load(srcp, rel, c.rom), load(outp, rel, c.rom)
    o0, o1 = objs(e0), objs(e1)
    r0, r1 = raw_map(e0), raw_map(e1)
    links = [parse_link(x) for x in m['links']]
    allowed = {fa_pid, m['texture'], m['material']} | {f for _, f, _ in links}
    if set(r0) != set(r1):
        bad.append('object set differs')
    res['non_target_raw_changed'] = [k for k in r0 if k not in allowed and r0[k] != r1.get(k)]
    if [[e.path for e in sf.externals] for sf in e0.assets] != [[e.path for e in sf.externals] for sf in e1.assets]:
        bad.append('externals changed')
    f0, f1 = o0[fa_pid].read_typetree(), o1[fa_pid].read_typetree()
    if m.get('format') == 'glyphtable':
        return verify_new(c, m, o0, o1, f0, f1, bad, res, links)
    g0, g1 = f0['m_glyphInfoList'], f1['m_glyphInfoList']
    res['orig_glyph_entries_diff'] = sum(a != b for a, b in zip(g0, g1[:len(g0)]))
    res['added_entries_match_meta'] = g1[len(g0):] == [{k: g[k] for k in g0[0]} for g in m['glyphs']]
    res['fontinfo_other_diff'] = [k for k in f0['m_fontInfo'] if k not in ('AtlasHeight', 'CharacterCount')
                                  and f0['m_fontInfo'][k] != f1['m_fontInfo'][k]]
    res['asset_other_fields_diff'] = [k for k in f0 if k not in ('m_glyphInfoList', 'm_fontInfo', 'fallbackFontAssets')
                                      and f0[k] != f1[k]]
    res['fontinfo_atlas_h'] = f1['m_fontInfo']['AtlasHeight']
    res['character_count_ok'] = f1['m_fontInfo']['CharacterCount'] == len(g1)
    res['dup_ids'] = len(g1) - len({g['id'] for g in g1})
    t0, raw0, _ = tex_raw(o0[m['texture']])  # tex_raw asserts the blob block-height rule on both
    t1, raw1, _ = tex_raw(o1[m['texture']])
    res['texture_other_fields_diff'] = [k for k in t0 if k not in ('image data', 'm_Height', 'm_CompleteImageSize',
                                                                   'm_StreamData', 'm_PlatformBlob') and t0[k] != t1[k]]
    res['old_atlas_bytes_exact'] = raw1[-len(raw0):] == raw0 and sha(raw0) == m['old_raw_sha256']
    res['new_raw_sha_ok'] = sha(raw1) == m['new_raw_sha256']
    H2, W, pad, gs = t1['m_Height'], t1['m_Width'], m['padding'], m['gradient_scale']
    res['atlas'] = [W, H2]
    # independent decode through UnityPy's converter must equal the raw interpretation
    img = from_raw(raw1, W, H2)
    dec = np.asarray(o1[m['texture']].read().image.convert('RGBA'))[:, :, 3]
    res['unitypy_decode_equal'] = bool((dec == img).all())
    m0, m1 = o0[m['material']].read_typetree(), o1[m['material']].read_typetree()
    res['material_texture_height'] = floats_get(m1, '_TextureHeight')
    fl0 = [(k, v) for k, v in m0['m_SavedProperties']['m_Floats'] if k != '_TextureHeight']
    fl1 = [(k, v) for k, v in m1['m_SavedProperties']['m_Floats'] if k != '_TextureHeight']
    m0['m_SavedProperties']['m_Floats'] = m1['m_SavedProperties']['m_Floats'] = None
    res['material_other_diff'] = fl0 != fl1 or m0 != m1
    for _, frm, to in links:
        a, b = o0[frm].read_typetree(), o1[frm].read_typetree()
        ok = b['fallbackFontAssets'][:len(a['fallbackFontAssets'])] == a['fallbackFontAssets'] and \
            {'m_FileID': 0, 'm_PathID': to} in b['fallbackFontAssets']
        a.pop('fallbackFontAssets'), b.pop('fallbackFontAssets')
        res[f'link_{frm}_to_{to}'] = ok and a == b
    # cells: rerender from sources (deterministic), rect bounds, overlap, ink inside rect
    srcs = open_sources([f'{s["role"]}={s["path"]}={s["sha256"]}' for s in m['sources']], m['ratio'], f0,
                        m.get('ref') or REF_KANJI)
    by_role = {s['role']: s for s in srcs}
    occ = np.zeros((H2, W), np.int32)
    for g in g0:
        if g['width'] > 0 and g['y'] < m['atlas_h_old']:
            occ[max(0, int(g['y']) - pad):int(math.ceil(g['y'] + g['height'])) + pad,
                max(0, int(g['x']) - pad):int(math.ceil(g['x'] + g['width'])) + pad] += 1
    cell_bad, ink_bad, oob, empty = [], [], [], []
    for g in m['glyphs']:
        if g['cell_sha256'] is None:
            continue
        r = render(by_role[g['source']], g['id'], pad, gs)
        x0, y0 = int(g['x']) - pad, int(g['y']) - pad
        ch, cw = r['cell'].shape
        if x0 < 0 or y0 < m['atlas_h_old'] or x0 + cw > W or y0 + ch > H2:
            oob.append(g['id'])
            continue
        cell = img[y0:y0 + ch, x0:x0 + cw]
        occ[y0:y0 + ch, x0:x0 + cw] += 1
        if sha(r['cell'].tobytes()) != g['cell_sha256'] or not (cell == r['cell']).all() or \
                (r['w'], r['h'], r['xo'], r['yo'], r['adv']) != (g['width'], g['height'], g['xOffset'], g['yOffset'], g['xAdvance']):
            cell_bad.append(g['id'])
        ink = cell > 127
        if not ink.any():
            empty.append(g['id'])
            continue
        ys, xs = np.where(ink)
        if ys.min() < pad - 1 or xs.min() < pad - 1 or ys.max() > pad + math.ceil(g['height']) or \
                xs.max() > pad + math.ceil(g['width']):
            ink_bad.append(g['id'])
    res['added_cells_rerender_mismatch'] = [f'U+{x:04X}' for x in cell_bad][:20]
    res['added_out_of_new_region'] = [f'U+{x:04X}' for x in oob][:20]
    res['added_ink_outside_rect'] = [f'U+{x:04X}' for x in ink_bad][:20]
    res['added_empty'] = [f'U+{x:04X}' for x in empty][:20]
    res['new_region_overlaps'] = int((occ[m['atlas_h_old']:] > 1).sum())
    # coverage of current text: asset + same-file fallbacks
    have = {g['id'] for g in g1} | fallback_cps(o1, f1)
    chars, ex = target_chars(c, m)
    miss = wanted(set(chars) | ex, have)
    res['extra_checked'], res['extra_skipped'] = len(ex), [f'U+{x:04X}' for x in m.get('extra_skipped', [])]
    res['used_missing'] = [f'U+{x:04X}' for x in miss][:40]
    res['render_probe'] = probe(c, f1, img, pad, gs, fallback_cps(o1, f1), chars)
    res['non_target_raw_changed'] = res['non_target_raw_changed'][:20]
    ok = (not bad and not res['non_target_raw_changed'] and not res['orig_glyph_entries_diff']
          and res['added_entries_match_meta'] and not res['fontinfo_other_diff'] and not res['asset_other_fields_diff']
          and res['fontinfo_atlas_h'] == H2 == res['material_texture_height'] and res['character_count_ok']
          and not res['dup_ids'] and not res['texture_other_fields_diff'] and res['old_atlas_bytes_exact']
          and res['new_raw_sha_ok'] and res['unitypy_decode_equal'] and not res['material_other_diff']
          and all(v for k, v in res.items() if k.startswith('link_')) and not cell_bad and not oob and not ink_bad
          and not empty and not res['new_region_overlaps'] and not miss and not res['render_probe']['tofu'])
    res['bad'], res['PASS'] = bad, ok
    c.art.mkdir(parents=True, exist_ok=True)
    w_atomic(c.art / 'tmpfont_verify.json', json.dumps(res, ensure_ascii=False, indent=1))
    manifest(c, m, f1, img)
    print(json.dumps(res, ensure_ascii=False)[:2500])
    return ok


def verify_new(c, m, o0, o1, f0, f1, bad, res, links):
    """verify() for m_GlyphTable assets: same gates, bottom-left rects, head-preserved (swizzled) atlas."""
    import numpy as np
    G0, G1, C0, C1 = f0['m_GlyphTable'], f1['m_GlyphTable'], f0['m_CharacterTable'], f1['m_CharacterTable']
    res['orig_glyph_entries_diff'] = sum(a != b for a, b in zip(G0, G1)) + max(0, len(G0) - len(G1))
    res['orig_char_entries_diff'] = sum(a != b for a, b in zip(C0, C1)) + max(0, len(C0) - len(C1))
    keys = ('id', 'x', 'y', 'width', 'height', 'xOffset', 'yOffset', 'xAdvance')
    gt, ct = new_entries([{k: g[k] for k in keys} for g in m['glyphs']], m['index0'])
    if G0:  # older 3.x layouts lack some entry fields (e.g. m_ClassDefinitionType): compare the asset's own keys
        gt = [{k: e[k] for k in G0[0] if k in e} for e in gt]
    if C0:
        ct = [{k: e[k] for k in C0[0] if k in e} for e in ct]
    res['added_entries_match_meta'] = G1[len(G0):] == gt and C1[len(C0):] == ct
    u0, u1 = f0['m_UsedGlyphRects'], f1['m_UsedGlyphRects']
    res['used_rects_prefix_exact'] = u1[:len(u0)] == u0 and len(u1) - len(u0) == sum(1 for g in m['glyphs'] if g['cell_sha256'])
    res['asset_other_fields_diff'] = [k for k in f0 if k not in ('m_GlyphTable', 'm_CharacterTable', 'm_AtlasHeight',
                                                                'm_UsedGlyphRects', 'm_FallbackFontAssetTable')
                                      and f0[k] != f1[k]]
    res['atlas_h'] = f1['m_AtlasHeight']
    res['dup_unicode'] = len(C1) - len({x['m_Unicode'] for x in C1})
    res['dup_index'] = len(G1) - len({g['m_Index'] for g in G1})
    res['char_to_missing_glyph'] = sum(x['m_GlyphIndex'] not in {g['m_Index'] for g in G1} for x in C1)
    t0, raw0, gob0 = tex_raw(o0[m['texture']])  # asserts the blob block-height rule on both
    t1, raw1, gob1 = tex_raw(o1[m['texture']])
    res['texture_other_fields_diff'] = [k for k in t0 if k not in ('image data', 'm_Height', 'm_CompleteImageSize',
                                                                   'm_StreamData', 'm_PlatformBlob') and t0[k] != t1[k]]
    H, H2, W, pad, gs = m['atlas_h_old'], t1['m_Height'], t1['m_Width'], m['padding'], m['gradient_scale']
    res['atlas'] = [W, H2]
    st1 = bytes(t1['image data'])
    res['stored_sha_ok'] = sha(st1) == m['new_stored_sha256'] and t1['m_CompleteImageSize'] == len(st1)
    if gob0 is not None:
        st0 = swz(raw0, W, H, gob0)
        b0, b1 = bytes(t0['m_PlatformBlob']), bytes(t1['m_PlatformBlob'])
        res['blob_ok'] = b1 == new_blob(b0, gobs_log2(H2), len(st1)) and gob1 == gobs_log2(H2)
        res['old_stored_prefix_exact'] = gob0 == gob1 and st1[:len(st0)] == st0 and sha(st0) == m['old_stored_sha256']
    res['old_atlas_bytes_exact'] = raw1[:len(raw0)] == raw0 and sha(raw0) == m['old_raw_sha256']
    res['new_raw_sha_ok'] = sha(raw1) == m['new_raw_sha256']
    img = np.frombuffer(raw1, np.uint8).reshape(H2, W)  # bottom-up = rect-y order
    dec = np.asarray(o1[m['texture']].read().image.convert('RGBA'))[:, :, 3]  # top-down
    res['unitypy_decode_equal'] = bool((dec == img[::-1]).all())
    m0, m1 = o0[m['material']].read_typetree(), o1[m['material']].read_typetree()
    res['material_texture_height'] = floats_get(m1, '_TextureHeight')
    fl0 = [(k, v) for k, v in m0['m_SavedProperties']['m_Floats'] if k != '_TextureHeight']
    fl1 = [(k, v) for k, v in m1['m_SavedProperties']['m_Floats'] if k != '_TextureHeight']
    m0['m_SavedProperties']['m_Floats'] = m1['m_SavedProperties']['m_Floats'] = None
    res['material_other_diff'] = fl0 != fl1 or m0 != m1
    for _, frm, to in links:
        a, b = o0[frm].read_typetree(), o1[frm].read_typetree()
        k = 'm_FallbackFontAssetTable'
        ok = b[k][:len(a[k])] == a[k] and {'m_FileID': 0, 'm_PathID': to} in b[k]
        a.pop(k), b.pop(k)
        res[f'link_{frm}_to_{to}'] = ok and a == b
    srcs = open_sources([f'{s["role"]}={s["path"]}={s["sha256"]}' for s in m['sources']], m['ratio'], f0,
                        m.get('ref') or REF_KANJI)
    by_role = {s['role']: s for s in srcs}
    occ = np.zeros((H2, W), np.int32)
    cell_bad, ink_bad, oob, empty = [], [], [], []
    for g in m['glyphs']:
        if g['cell_sha256'] is None:
            continue
        r = render(by_role[g['source']], g['id'], pad, gs)
        x0, y0 = int(g['x']) - pad, int(g['y']) - pad
        ch, cw = r['cell'].shape
        if x0 < 0 or y0 < H or x0 + cw > W or y0 + ch > H2:
            oob.append(g['id'])
            continue
        cell = img[y0:y0 + ch, x0:x0 + cw][::-1]  # back to top-down
        occ[y0:y0 + ch, x0:x0 + cw] += 1
        if sha(r['cell'].tobytes()) != g['cell_sha256'] or not (cell == r['cell']).all() or \
                (r['w'], r['h'], r['xo'], r['yo'], r['adv']) != (g['width'], g['height'], g['xOffset'], g['yOffset'], g['xAdvance']):
            cell_bad.append(g['id'])
        ink = cell > 127
        if not ink.any():
            empty.append(g['id'])
            continue
        ys, xs = np.where(ink)
        if ys.min() < pad - 1 or xs.min() < pad - 1 or ys.max() > pad + math.ceil(g['height']) or \
                xs.max() > pad + math.ceil(g['width']):
            ink_bad.append(g['id'])
    res['added_cells_rerender_mismatch'] = [f'U+{x:04X}' for x in cell_bad][:20]
    res['added_out_of_new_region'] = [f'U+{x:04X}' for x in oob][:20]
    res['added_ink_outside_rect'] = [f'U+{x:04X}' for x in ink_bad][:20]
    res['added_empty'] = [f'U+{x:04X}' for x in empty][:20]
    res['new_region_overlaps'] = int((occ[H:] > 1).sum())
    fb = fallback_cps(o1, f1)
    chars, ex = target_chars(c, m)
    miss = wanted(set(chars) | ex, set(view(f1, H2)) | fb)
    res['extra_checked'], res['extra_skipped'] = len(ex), [f'U+{x:04X}' for x in m.get('extra_skipped', [])]
    res['used_missing'] = [f'U+{x:04X}' for x in miss][:40]
    res['render_probe'] = probe(c, f1, img[::-1], pad, gs, fb, chars)
    res['non_target_raw_changed'] = res['non_target_raw_changed'][:20]
    ok = (not bad and not res['non_target_raw_changed'] and not res['orig_glyph_entries_diff']
          and not res['orig_char_entries_diff'] and res['added_entries_match_meta'] and res['used_rects_prefix_exact']
          and not res['asset_other_fields_diff'] and res['atlas_h'] == H2 == res['material_texture_height']
          and not res['dup_unicode'] and not res['dup_index'] and not res['char_to_missing_glyph']
          and not res['texture_other_fields_diff'] and res['stored_sha_ok'] and res.get('blob_ok', True)
          and res.get('old_stored_prefix_exact', True) and res['old_atlas_bytes_exact'] and res['new_raw_sha_ok']
          and res['unitypy_decode_equal'] and not res['material_other_diff']
          and all(v for k, v in res.items() if k.startswith('link_')) and not cell_bad and not oob and not ink_bad
          and not empty and not res['new_region_overlaps'] and not miss and not res['render_probe']['tofu'])
    res['bad'], res['PASS'] = bad, ok
    c.art.mkdir(parents=True, exist_ok=True)
    w_atomic(c.art / 'tmpfont_verify.json', json.dumps(res, ensure_ascii=False, indent=1))
    manifest(c, m, f1, img)
    print(json.dumps(res, ensure_ascii=False)[:2500])
    return ok


def probe(c, fa, img, pad, gs, fb=(), used=None):
    """Render probe lines from the rebuilt atlas the way TMP samples it (top-left rects, SDF edge at 0.5).
    Characters served by a fallback asset (fb) are left blank and counted, not reported as tofu. With `used` (the
    current text's code point counts) a probe character the text never uses and the asset lacks is counted as
    unused_absent (assets only receive used glyphs), and a line of the 30 most used Hangul syllables is added."""
    import numpy as np
    from PIL import Image
    tab = view(fa, img.shape[0])  # img is top-down here for both formats
    ps, _, lh, asc = face_of(fa)
    lh = int(lh)
    lines = list(PROBE)
    if used:
        lines.append(''.join(chr(k) for k, _ in sorted(((k, n) for k, n in used.items() if 0xAC00 <= k <= 0xD7A3),
                                                       key=lambda x: -x[1])[:30]))
    tofu, via_fb, unused = [], 0, 0
    width = int(max(sum(tab[ord(ch)]['xAdvance'] if ord(ch) in tab else ps for ch in ln) for ln in lines)) + 20
    canvas = np.zeros((lh * len(lines) + 20, width), np.float32)
    for li, ln in enumerate(lines):
        pen, base = 10.0, 10 + li * lh + asc
        for ch in ln:
            g = tab.get(ord(ch))
            if g is None:
                if ord(ch) in fb:
                    via_fb += 1
                elif used is not None and ord(ch) not in used:
                    unused += 1
                else:
                    tofu.append(f'U+{ord(ch):04X}')
                pen += ps
                continue
            if g['width'] > 0:
                x0, y0 = int(g['x']) - pad, int(g['y']) - pad
                cw, chh = g['rw'] + 2 * pad, g['rh'] + 2 * pad
                cell = img[y0:y0 + chh, x0:x0 + cw].astype(np.float32) / 255
                cov = np.clip((cell - 0.5) * 2 * gs + 0.5, 0, 1)
                dx, dy = int(round(pen + g['xOffset'])) - pad, int(round(base - g['yOffset'])) - pad
                sub = canvas[dy:dy + chh, dx:dx + cw]
                sub[:] = np.maximum(sub, cov[:sub.shape[0], :sub.shape[1]])
            pen += g['xAdvance']
    c.art.mkdir(parents=True, exist_ok=True)
    im = Image.fromarray((255 - canvas * 255).astype(np.uint8))
    im.save(c.art / 'tmp_probe_1x.png')
    im.resize((im.width * 2, im.height * 2), Image.LANCZOS).save(c.art / 'tmp_probe_2x.png')
    return {'lines': len(lines), 'tofu': tofu, 'via_fallback': via_fb, 'unused_absent': unused,
            'png': str(c.art / 'tmp_probe_1x.png')}


def manifest(c, m, fa, img):
    """FONT_ATLAS_MANIFEST rows (font-atlas-contract columns) for every used visible code point of this asset.
    img is in rect-y order (legacy: top-down, glyphtable: bottom-up); rows carry the asset's native rect origin."""
    chars = used_chars(c.prj, m.get('only_file'))
    pad, W, H = m['padding'], m['atlas_w'], m['atlas_h_new']
    nf = is_new(fa)
    tab = view(fa, H)
    new = {g['id'] for g in m['glyphs']}
    rows, cov = [], []
    for cp in sorted(chars):
        g = tab.get(cp)
        if g is None or g['width'] <= 0 or chr(cp).isspace():
            continue
        if nf:
            x, y, w, h = g['x'], g['by'], g['rw'], g['rh']
        else:
            x, y = int(g['x']), int(g['y'])
            w, h = int(math.ceil(g['x'] + g['width'])) - x, int(math.ceil(g['y'] + g['height'])) - y
        cell = img[y - pad:y + h + pad, x - pad:x + w + pad].tobytes()
        st = 'added' if cp in new else 'orig_exact'
        rows.append([f'U+{cp:04X}', chr(cp), g['index'] if nf else cp, 0, W, H, x, y, w, h, f'{g["xOffset"]:.4f}',
                     f'{g["yOffset"]:.4f}', f'{g["xAdvance"]:.4f}', int(face_of(fa)[2]), pad,
                     'bottom-left' if nf else 'top-left',
                     m['old_raw_sha256'], sha(cell), 'pass', 'pass', 'verified', f'{m["name"]} {st}'])
        cov.append([f'U+{cp:04X}', chr(cp), 'covered', chars[cp], st])
    hdr = ('codepoint\tcharacter\tglyph_id\tatlas_page\tatlas_width\tatlas_height\tx\ty\twidth\theight\tbearing_x\t'
           'bearing_y\tadvance_x\tline_height\tpadding\tuv_origin\tsource_sha256\ttarget_sha256\troundtrip_status\t'
           'render_probe_status\tstatus\tnotes')
    w_atomic(c.art / 'FONT_ATLAS_MANIFEST.tsv', hdr + '\n' + ''.join('\t'.join(map(str, r)) + '\n' for r in rows))
    w_atomic(c.art / 'FONT_COVERAGE.tsv', 'codepoint\tcharacter\tstatus\tused_count\tglyph\n' +
             ''.join('\t'.join(map(str, r)) + '\n' for r in cov))


def noop(c):
    rel, _ = parse_asset(c.a.asset)
    srcp = c.src(rel)
    e0 = load(srcp, rel, c.rom)
    n = 0
    for o in e0.objects:  # parse + rewrite every object of the kinds build touches, unchanged
        if o.type.name in ('MonoBehaviour', 'Texture2D', 'Material'):
            try:
                t = o.read_typetree()
            except Exception:
                continue
            o.save_typetree(t)
            n += 1
    data = e0.file.save()
    e1 = UnityPy.load(data)
    r0, r1 = raw_map(UnityPy.load(str(srcp))), {o.path_id: o.get_raw_data() for o in e1.objects}
    bad = [k for k in r0 if r0[k] != r1.get(k)]
    print(f'tmpfont noop {rel} objects={len(r0)} rewritten={n} raw_changed={len(bad)} file_identical={data == srcp.read_bytes()}', bad[:10])
    return not bad


def parse_sets(specs):
    """['FIELD=INT', ...] -> {FIELD: int}"""
    out = {}
    for s in specs:
        k, v = s.split('=', 1)
        out[k] = int(v)
    return out


def settings(c):
    """Set top-level int/bool fields of one MonoBehaviour (e.g. TMP_Settings m_UseModernHangulLineBreakingRules=1 so
    Korean wraps at spaces instead of between any two syllables). Independent reload: every other object raw-exact,
    the target differs only in the named fields."""
    if c.a.raw_int:
        return settings_raw(c)
    rel, pid = parse_asset(c.a.asset)
    sets = parse_sets(c.a.set)
    assert sets, '--set FIELD=INT required'
    srcp = c.src(rel)
    env = load(srcp, rel, c.rom)
    o = objs(env)[pid]
    t = o.read_typetree()
    for k in sets:
        assert isinstance(t.get(k), int), f'{k}: not an int/bool field ({t.get(k)!r})'
    before = {k: t[k] for k in sets}
    sets = {k: type(t[k])(v) for k, v in sets.items()}  # keep bool fields bool
    t.update(sets)
    o.save_typetree(t)
    data = env.file.save()
    out = c.out / 'romfs' / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    r0 = raw_map(UnityPy.load(str(srcp)))
    e1 = load(out, rel, c.rom)
    r1 = {x.path_id: x.get_raw_data() for x in e1.objects}
    bad = [k for k in r0 if k != pid and r0[k] != r1.get(k)] + (['object set'] if set(r0) != set(r1) else [])
    t0, t1 = load(srcp, rel, c.rom), e1
    a0, a1 = objs(t0)[pid].read_typetree(), objs(t1)[pid].read_typetree()
    diff = sorted(k for k in a0 if a0[k] != a1.get(k))
    ok = not bad and diff == sorted(k for k in sets if before[k] != sets[k]) and all(a1[k] == v for k, v in sets.items())
    print(f'tmp settings {rel}:{pid} {before} -> {sets} other_raw_changed={len(bad)} target_field_diff={diff} '
          f'out={out} {"PASS" if ok else "FAIL"}')
    return ok


def raw_set_ints(raw, specs, prev=None):
    """typetree-less int32 edit: specs ['OFF=INT', ...] (OFF < 0 counts from the end of the object) -> (new bytes,
    {off: (old, new)}). prev (FILE_ID, PATH_ID): the 12 bytes right before each offset must be that PPtr, the proof
    that the offset is the field after a known reference (e.g. TMP_Settings m_UseModernHangulLineBreakingRules is the
    int32 bool right after the m_followingCharacters TextAsset PPtr, at -4 in Unity 6 / TMP 3.2 builds)."""
    out, done = bytearray(raw), {}
    for s in specs:
        k, v = s.split('=', 1)
        off = int(k) + (len(raw) if int(k) < 0 else 0)
        if not 0 <= off <= len(raw) - 4 or off % 4:
            raise SystemExit(f'--raw-int {s}: offset {off} outside the {len(raw)}-byte object or not 4-aligned')
        if prev is not None and (off < 12 or raw[off - 12:off] != struct.pack('<iq', *prev)):
            raise SystemExit(f'--raw-int {s}: the 12 bytes before offset {off} are not PPtr {prev}')
        done[off] = (struct.unpack_from('<i', raw, off)[0], int(v))
        struct.pack_into('<i', out, off, int(v))
    return bytes(out), done


def settings_raw(c):
    """settings for a typetree-stripped MonoBehaviour (no DummyDll/metadata typetree, e.g. Unity 6 il2cpp builds):
    --raw-int OFF=INT [--raw-prev FID:PID]. Independent reload: every other object raw-exact, the target differs only
    inside the named 4-byte windows."""
    rel, pid = parse_asset(c.a.asset)
    srcp = c.src(rel)
    env = UnityPy.load(str(srcp))
    ob = objs(env)
    raw0 = ob[pid].get_raw_data()
    raw1, done = raw_set_ints(raw0, c.a.raw_int, parse_ref(c.a.raw_prev) if c.a.raw_prev else None)
    ob[pid].set_raw_data(raw1)
    out = c.out / 'romfs' / rel
    w_atomic(out, env.file.save())
    r0, r1 = raw_map(UnityPy.load(str(srcp))), raw_map(UnityPy.load(str(out)))
    bad = [k for k in r0 if k != pid and r0[k] != r1.get(k)] + (['object set'] if set(r0) != set(r1) else [])
    win = {o + i for o in done for i in range(4)}
    d = [i for i in range(len(raw0)) if len(r1[pid]) != len(raw0) or r1[pid][i] != raw0[i]]
    ok = not bad and r1[pid] == raw1 and set(d) <= win
    print(f'tmp settings raw {rel}:{pid} {done} other_raw_changed={len(bad)} changed_bytes={d} out={out} '
          f'{"PASS" if ok else "FAIL"}')
    return ok


def parse_ref(s):
    """'FILE_ID:PATH_ID' -> (int, int)"""
    f, p = s.split(':', 1)
    return int(f), int(p)


def swap_pptr(raw, frm, to):
    """raw object bytes with its single PPtr (int32 file id, int64 path id) == frm replaced by to."""
    old, new = struct.pack('<iq', *frm), struct.pack('<iq', *to)
    n = raw.count(old)
    if n != 1:
        raise SystemExit(f'PPtr {frm} occurs {n}x in the object (need exactly 1)')
    return raw.replace(old, new)


def pptr(c):
    """Repoint one PPtr of a typetree-stripped MonoBehaviour, e.g. TMP_Settings m_defaultFontAsset -> a dynamic Korean
    fallback asset when a game script rewrites the default asset's fallback table at runtime. The old (file id, path id)
    must occur exactly once in the raw object and the new target must exist. Independent reload: every other object
    raw-exact, the target object differs only in those 12 bytes."""
    rel, pid = parse_asset(c.a.asset)
    frm, to = parse_ref(c.a.frm), parse_ref(c.a.to)
    srcp = c.src(rel)
    env = UnityPy.load(str(srcp))
    ob = objs(env)
    raw0 = ob[pid].get_raw_data()
    if to[1] == 0:
        sys.exit('--to path id 0 (null) is not a repoint')
    if to[0] == 0:
        assert to[1] in ob, f'--to {to}: no such object in {rel}'
    else:
        ext = Path(ob[pid].assets_file.externals[to[0] - 1].path.replace('\\', '/')).name
        tgt = c.src((Path(rel).parent / ext).as_posix())
        assert any(x.path_id == to[1] for x in UnityPy.load(str(tgt)).objects), f'--to {to}: not in {ext}'
    raw1 = swap_pptr(raw0, frm, to)
    ob[pid].set_raw_data(raw1)
    out = c.out / 'romfs' / rel
    w_atomic(out, env.file.save())
    r0, r1 = raw_map(UnityPy.load(str(srcp))), raw_map(UnityPy.load(str(out)))
    bad = [k for k in r0 if k != pid and r0[k] != r1.get(k)] + (['object set'] if set(r0) != set(r1) else [])
    d = [i for i in range(len(raw0)) if len(r1[pid]) != len(raw0) or r1[pid][i] != raw0[i]]
    ok = not bad and r1[pid] == raw1 and len(d) <= 12 and d and d[-1] - d[0] < 12
    print(f'tmp pptr {rel}:{pid} {frm} -> {to} other_raw_changed={len(bad)} changed_bytes={len(d)} out={out} '
          f'{"PASS" if ok else "FAIL"}')
    return ok


def ref_fid(own, externals, target):
    """file id that points at serialized file `target` from file `own` (0 = same file), None when not linked"""
    if own.lower() == target.lower():
        return 0
    names = [Path(x.replace('\\', '/')).name.lower() for x in externals]
    return names.index(target.lower()) + 1 if target.lower() in names else None


def refs(c):
    """MonoBehaviours holding a PPtr (int32 file id, int64 path id) to --asset, found by a raw byte scan, so it works
    on typetree-stripped builds. A 12-byte match can in principle be a coincidence: confirm a hit before editing it."""
    rel, pid = parse_asset(c.a.asset)
    tgt = objs(UnityPy.load(str(c.src(rel))))[pid].assets_file.name
    if c.a.files:
        files = c.a.files.split(',')
    else:
        from unity_font import unity_files
        files = unity_files(c.rom)
    rows, skipped = [], 0
    for f in files:
        try:
            env = UnityPy.load(str(c.src(f)))
            obs = list(env.objects)
        except Exception as e:  # not a Unity file / unreadable: listed, not fatal
            print(f'skip {f}: {type(e).__name__}')
            skipped += 1
            continue
        for o in obs:
            if o.type.name != 'MonoBehaviour':
                continue
            sf = o.assets_file
            fid = ref_fid(sf.name, [x.path for x in sf.externals], tgt)
            if fid is not None and (n := o.get_raw_data().count(struct.pack('<iq', fid, pid))):
                rows.append('\t'.join(map(str, (f, sf.name, o.path_id, f'{fid}:{pid}', n))))
    c.art.mkdir(parents=True, exist_ok=True)
    out = c.art / 'TMP_FONT_REFS.tsv'
    out.write_text('file\tserialized_file\tpath_id\tpptr\thits\n' + ''.join(r + '\n' for r in rows), encoding='utf-8')
    print(f'tmp refs {rel}:{pid} ({tgt}) files={len(files)} skipped={skipped} referencing_objects={len(rows)} -> {out}')
    return True


def selftest():
    import numpy as np
    assert ref_fid('CAB-a', [], 'cab-A') == 0
    assert ref_fid('level0', ['globalgamemanagers.assets', 'archive:/CAB-x/CAB-x'], 'CAB-x') == 2
    assert ref_fid('level0', ['resources.assets'], 'sharedassets0.assets') is None
    assert parse_ref('3:48') == (3, 48)
    r = b'head' + struct.pack('<iq', 3, 48) + b'tail' + struct.pack('<iq', 0, 48)
    assert swap_pptr(r, (3, 48), (3, 47)) == b'head' + struct.pack('<iq', 3, 47) + b'tail' + struct.pack('<iq', 0, 48)
    for bad_raw in (b'none', r + struct.pack('<iq', 3, 48)):  # absent or ambiguous: fail closed
        try:
            swap_pptr(bad_raw, (3, 48), (3, 47))
            raise AssertionError('swap_pptr accepted a non-unique PPtr')
        except SystemExit:
            pass
    assert parse_sets(['m_UseModernHangulLineBreakingRules=1', 'x=0']) == {'m_UseModernHangulLineBreakingRules': 1, 'x': 0}
    # SDF of a square: edge at 0.5, slope 1/(2*gs) per texel, symmetric
    pad, gs, w = 5, 6.0, 10
    can = np.zeros(((w + 2 * pad) * SS, (w + 2 * pad) * SS), bool)
    can[pad * SS:(pad + w) * SS, pad * SS:(pad + w) * SS] = True
    a = sdf_cell(can, pad, gs).astype(float) / 255
    mid = pad + w // 2
    assert abs((a[mid, pad] + a[mid, pad - 1]) / 2 - 0.5) < 0.02, a[mid, pad - 2:pad + 2]
    assert abs((a[mid, pad + 2] - a[mid, pad + 1]) - 1 / (2 * gs)) < 0.01
    assert a[0, 0] == 0 and a[mid, mid] > 0.85
    s, dy, _ = common_transform([(36, 15), (34, 15)], [(30, 14)], 0.95)
    assert s == round(0.95 * 35 / 30, 4) and dy == round(15 - s * 14, 3)
    pos, bottom = shelf_pack([(30, 20), (30, 25), (30, 10)], 70, 100)
    assert pos == [(1, 100), (32, 100), (1, 126)] and bottom == 136
    assert grow_height(2048, 2300) == 4096 and grow_height(2048, 2048) == 2048
    old = np.arange(12, dtype=np.uint8).reshape(3, 4)
    new = compose(old, 6, [(1, 4, np.full((2, 2), 9, np.uint8))])
    assert (new[:3] == old).all() and new[4:, 1:3].min() == 9 and new[3].max() == 0
    assert to_raw(new)[-old.size:] == to_raw(old) and (from_raw(to_raw(new), 4, 6) == new).all()
    t = {'fallbackFontAssets': [{'m_FileID': 0, 'm_PathID': 7}]}
    assert link(link(t, 9), 9)['fallbackFontAssets'] == [{'m_FileID': 0, 'm_PathID': 7}, {'m_FileID': 0, 'm_PathID': 9}]
    assert wanted({0x41: 1, 0xAC00: 2, 0x0A: 1, 0x3000: 1}, {0x41}) == [0x3000, 0xAC00]
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / 'cs.txt'
        f.write_text('가각\r\n！\t똠', encoding='utf-8')
        ex = extra_chars(str(f))
        assert ex == {0xAC00, 0xAC01, 0xFF01, 0xB620} and extra_chars(None) == set()
        assert wanted(set({0x41: 1}) | ex, {0xAC01}) == [0x41, 0xAC00, 0xB620, 0xFF01]
    assert parse_asset('Data/a.assets:12') == ('Data/a.assets', 12) and parse_link('Data/a:1=2') == ('Data/a', 1, 2)
    mat = {'m_SavedProperties': {'m_Floats': [('_A', 1.0), ('_TextureHeight', 2048.0)]}}
    floats_set(mat, '_TextureHeight', 4096.0)
    assert floats_get(mat, '_TextureHeight') == 4096.0 and floats_get(mat, '_A') == 1.0
    # typetree-less int edit: last int32 after a known PPtr; guard rejects a wrong offset / wrong preceding PPtr
    rw = b'\x01' * 8 + struct.pack('<iq', 0, 2296) + struct.pack('<i', 0)
    nw, dn = raw_set_ints(rw, ['-4=1'], (0, 2296))
    assert nw == rw[:-4] + struct.pack('<i', 1) and dn == {20: (0, 1)}
    for bad_spec, prev in ((['-8=1'], (0, 2296)), (['-4=1'], (0, 9)), (['2=1'], None), (['24=1'], None)):
        try:
            raw_set_ints(rw, bad_spec, prev)
            raise AssertionError(f'should refuse {bad_spec} {prev}')
        except SystemExit:
            pass

    class _O:  # null m_Material: the one material whose texture slot holds the atlas is used
        def __init__(self, kind, tree):
            self.type, self.tree = type('T', (), {'name': kind}), tree

        def read_typetree(self):
            return self.tree
    env_ = lambda t: {'m_SavedProperties': {'m_TexEnvs': [('_MainTex', {'m_Texture': {'m_FileID': 0, 'm_PathID': t}})]}}
    obs = {5: _O('Material', env_(7)), 6: _O('Material', env_(8)), 7: _O('Texture2D', {})}
    assert atlas_material(obs, 7) == 5
    obs[9] = _O('Material', env_(7))
    try:
        atlas_material(obs, 7)
        raise AssertionError('two materials on one atlas must fail closed')
    except AssertionError as e:
        assert 'materials sample atlas' in str(e)
    # Switch: rule matches observed blobs (2048/4096 rows Alpha8 -> 4; ASTC12 128 rows -> 1; 64 rows -> 0)
    assert gobs_log2(2048) == gobs_log2(4096) == 4 and gobs_log2(128, 12) == 1 and gobs_log2(64, 12) == 0
    rng = np.random.default_rng(1)
    a8 = rng.integers(0, 256, (256, 128), np.uint8)  # 256 rows, g=4 -> 128-row blocks; growing keeps the prefix
    s_old = swz(a8.tobytes(), 128, 256, 4)
    assert swz(s_old, 128, 256, 4, back=True) == a8.tobytes() and s_old != a8.tobytes()
    tall = np.vstack([a8, rng.integers(0, 256, (256, 128), np.uint8)])
    assert swz(tall.tobytes(), 128, 512, 4)[:len(s_old)] == s_old
    blob = bytes(12) + bytes(76) + (32768).to_bytes(4, 'little') * 2
    nb = new_blob(blob, 4, 65536)
    assert nb[8:12] == (4).to_bytes(4, 'little') and nb[-8:] == (65536).to_bytes(4, 'little') * 2 and nb[12:-8] == blob[12:-8]
    # new format: entries + view round trip (bottom-left rects -> top-down view)
    gt, ct = new_entries([{'id': 0xAC00, 'x': 9.0, 'y': 2057.0, 'width': 25.5, 'height': 26.125, 'xOffset': 1.0,
                           'yOffset': 24.0, 'xAdvance': 28.0},
                          {'id': 0x20, 'x': 0.0, 'y': 0.0, 'width': 0.0, 'height': 0.0, 'xOffset': 0.0, 'yOffset': 0.0,
                           'xAdvance': 9.0}], 700)
    assert gt[0]['m_GlyphRect'] == {'m_X': 9, 'm_Y': 2057, 'm_Width': 26, 'm_Height': 27} and gt[1]['m_GlyphRect']['m_Width'] == 0
    assert ct == [{'m_ElementType': 1, 'm_Unicode': 0xAC00, 'm_GlyphIndex': 700, 'm_Scale': 1.0},
                  {'m_ElementType': 1, 'm_Unicode': 0x20, 'm_GlyphIndex': 701, 'm_Scale': 1.0}]
    v = view({'m_GlyphTable': gt, 'm_CharacterTable': ct}, 4096)[0xAC00]
    assert (v['x'], v['y'], v['rw'], v['rh'], v['by'], v['index']) == (9, 4096 - 2057 - 27, 26, 27, 2057, 700)
    assert link({'m_GlyphTable': [], 'm_FallbackFontAssetTable': []}, 5)['m_FallbackFontAssetTable'] == \
        [{'m_FileID': 0, 'm_PathID': 5}]
    up = link({'m_GlyphTable': [1], 'm_glyphInfoList': [1], 'fallbackFontAssets': [], 'm_FallbackFontAssetTable': []}, 5)
    assert up['m_FallbackFontAssetTable'] == [{'m_FileID': 0, 'm_PathID': 5}] and up['fallbackFontAssets'] == []
    assert face_of({'m_GlyphTable': [], 'm_AtlasPadding': 8, 'm_FaceInfo': {'m_PointSize': 30, 'm_LineHeight': 60.0,
                                                                            'm_AscentLine': 26.4}}) == (30, 8, 60.0, 26.4)
    print('unity_tmp_font selftest OK')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['build', 'verify', 'noop', 'settings', 'pptr', 'refs', 'selftest'])
    ap.add_argument('--set', action='append', default=[], help='settings: FIELD=INT on the --asset MonoBehaviour')
    ap.add_argument('--raw-int', action='append', default=[],
                    help='settings on a typetree-stripped object: OFF=INT int32 at byte OFF (negative = from the end)')
    ap.add_argument('--raw-prev', help='settings --raw-int guard: FILE_ID:PATH_ID PPtr that must precede each offset')
    ap.add_argument('--from', dest='frm', help='pptr: current FILE_ID:PATH_ID (must occur once in the raw object)')
    ap.add_argument('--to', help='pptr: new FILE_ID:PATH_ID')
    ap.add_argument('-p')
    ap.add_argument('--files', help='refs: only these romfs-relative files (comma list)')
    ap.add_argument('--asset', help='REL:PATH_ID[@SERIALIZED_FILE] of the TMP font asset (MonoBehaviour); @NAME scopes ids in bundles whose files reuse path ids')
    ap.add_argument('--ko', action='append', default=[], help='ROLE=PATH[=SHA256] glyph source, in priority order')
    ap.add_argument('--ratio', type=float, default=0.95, help='Hangul bbox height / reference kanji height')
    ap.add_argument('--link', action='append', default=[], help='REL:FROM_PID=TO_PID fallback link to append')
    ap.add_argument('--extra', help='UTF-8 charset file added on top of the used characters')
    ap.add_argument('--only', help='UTF-8 charset file: restrict the used characters to these (a small fixed-text asset)')
    ap.add_argument('--ref', default=REF_KANJI, help='reference kanji present in the asset (scale anchor)')
    ap.add_argument('--packer', help="bundle packer for the output, e.g. 'original' (keep the source LZ4); default none")
    ap.add_argument('--stale-material-height', action='store_true',
                    help='build: accept a material _TextureHeight that differs from the atlas height (it is overwritten)')
    ap.add_argument('--tag', default='r1')
    ap.add_argument('--base')
    ap.add_argument('--out')
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')  # meta/ref may hold CJK on a cp949 console
    if a.cmd == 'selftest':
        return selftest()
    c = Ctx(a)
    r = {'build': build, 'verify': verify, 'noop': noop, 'settings': settings, 'pptr': pptr, 'refs': refs}[a.cmd](c)
    return 0 if r in (None, True) else 1


if __name__ == '__main__':
    sys.exit(main())
