"""Otomate advGame font (first seen NORN9 LOFN 01001A500AD6A000): exefs glyph tables + KTX RGBA8 atlas cells.

Runtime path (NORN9 exefs disassembly, 2026-11-27):
  UTF-8 char -> u16 Shift-JIS via a 65,536-entry U->SJIS table in .rodata (index = code point, 0xFFFF = unmapped;
  located by its U+3000..3002 = 8140 8141 8142 entries) -> JIS -> atlas cell (ku-1)*94 + (ten-1).
  Single-byte codes are half-width cells drawn with a halved advance: 0x2CF + b for b < 0x80 (ASCII, JIS ku 9 cells;
  0x20 = blank cell 751; 0x5C draws as yen) and 0x2AD + b for half-width kana (ku 10).
  A cell->Unicode u16 table (JIS cell order, signature 3000 3001 3002 FF0C FF0E) serves SJIS->UTF-8 conversion; in NORN9
  it directly follows 3 x 16-byte float face configs {cell, advance, 2, 2}: advance is fixed per face, no per-glyph
  widths. Lines wrap automatically at the window width.
  Atlases: KTX 1.1 RGBA8 pages, row-major cells, page = cell // cells_per_page. Channels: R = fill coverage,
  A = fill + outline coverage (outline about 2 px), G = 255 where A > 0, B = 0 (the shader tints fill and outline).

Hangul (and any char the game cannot map): spare JIS level-1/2 kanji codes, chosen and recorded by the shared
compileheart sjis_remap pool/map (code present in every face, unused by the ORIGINAL corpus = every script/exefs string,
safe trail byte, append-only map TSV `char, sjis, slot`). Scripts keep real UTF-8 Hangul; only the exefs tables
(U->SJIS[ch] = slot code, cell->U[slot cell] = ch) and the slot cells of every face change, so every original glyph used
by the game stays intact. The old kanji's U->SJIS entry is kept (unused by the corpus).
New glyphs: one common scale/origin per face fitted on reference kanji fill boxes (ffu.add method), outline radius and
channel layout measured from the original refs; recommended TTF = Noto Sans KR Medium (ink ratio 1.03-1.04 vs NORN9).

usage: python -I -X utf8 advfont.py selftest <exefs/main> <ktx page> [...]   table/cell/KTX round trips on real data
       python -I -X utf8 advfont.py info <exefs/main>                        table offsets, slot usage per JIS block
"""
import struct
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'compileheart' / 'tools'))
import sjis_remap  # noqa: E402  (slot pool, KS X 1001 set, map TSV)
from ffu import _draw, bbox  # noqa: E402
from otomate_adapter import nso_load, nso_save  # noqa: E402

NCELL = 94 * 94


# ---------- codes ----------
def cell_sjis(c):
    """JIS X 0208 cell index -> 2-byte Shift-JIS int."""
    j1, j2 = c // 94 + 0x21, c % 94 + 0x21
    s1 = ((j1 - 0x21) >> 1) + 0x81
    s1 += 0x40 if s1 > 0x9F else 0
    s2 = (j2 + 0x1F + (j2 >= 0x60)) if j1 & 1 else j2 + 0x7E
    return s1 << 8 | s2


def sjis_cell(s):
    """the game's conversion: 2-byte SJIS -> cell; single byte -> half-width cell (see module doc)."""
    if s < 0x100:
        return 0x2CF + s if s < 0x80 else 0x2AD + s
    hi, lo = s >> 8, s & 0xFF
    j1 = (hi - (0x71 if hi < 0xA0 else 0xB1)) * 2 + 1
    if lo > 0x7F:
        lo -= 1
    if lo >= 0x9E:
        j1, j2 = j1 + 1, lo - 0x7D
    else:
        j2 = lo - 0x1F
    return (j1 - 0x21) * 94 + (j2 - 0x21)


def find_tables(ro):
    """(.rodata offset of the U->SJIS table, offset of the cell->U table)."""
    ro = bytes(ro)
    hits = [i - 0x6000 for i in _all(ro, struct.pack('<3H', 0x8140, 0x8141, 0x8142))]
    u2s = [o for o in hits if o >= 0 and o + 0x20000 <= len(ro) and struct.unpack_from('<H', ro, o + 0x82)[0] == 0x41]
    c2u = _all(ro, struct.pack('<5H', 0x3000, 0x3001, 0x3002, 0xFF0C, 0xFF0E))
    assert len(u2s) == 1 and len(c2u) == 1, (u2s, c2u)
    return u2s[0], c2u[0]


def _all(b, pat):
    out, i = [], b.find(pat)
    while i >= 0:
        out.append(i)
        i = b.find(pat, i + 1)
    return out


def tables(ro):
    uo, co = find_tables(ro)
    return list(struct.unpack_from('<65536H', ro, uo)), list(struct.unpack_from(f'<{NCELL}H', ro, co)), (uo, co)


def patch_exefs(main, cmap, compress=True, header=None):
    """exefs/main bytes + {char: sjis code} -> NSO bytes with both tables patched (.text/.data untouched).
    header: NSO whose header/flags to keep (the ORIGINAL main when `main` is an uncompressed text-patched overlay).
    Fails closed unless each slot code currently decodes to its recorded kanji in both tables."""
    segs = nso_load(main)
    u2s, c2u, (uo, co) = tables(segs[1])
    for ch, code in cmap.items():
        slot = code.to_bytes(2, 'big').decode('cp932')
        c = sjis_cell(code)
        assert c2u[c] in (ord(slot), ord(ch)) and u2s[ord(slot)] == code, (ch, hex(code), slot)
        assert u2s[ord(ch)] in (0xFFFF, code), (ch, hex(u2s[ord(ch)]))
        struct.pack_into('<H', segs[1], uo + 2 * ord(ch), code)
        struct.pack_into('<H', segs[1], co + 2 * c, ord(ch))
    return nso_save(header or main, segs, compress=compress)


def resolve(ch, u2s, c2u):
    """char -> (cell, half) the game draws, or None (unmapped / empty cell). The renderer only reads U->SJIS, which also
    aliases variants onto existing glyphs (U+00B7 · -> 8145 ・), so the cell->U entry is not required to equal ch."""
    if ord(ch) > 0xFFFF:
        return None
    s = u2s[ord(ch)]
    if s == 0xFFFF:
        return None
    if s < 0x100:
        return (sjis_cell(s), True) if 0x20 <= s <= 0x7E or 0xA1 <= s <= 0xDF else None
    c = sjis_cell(s)
    return (c, False) if c < NCELL and c2u[c] else None


# ---------- KTX 1.1 RGBA8 pages ----------
def ktx_load(b):
    assert b[:12] == b'\xabKTX 11\xbb\r\n\x1a\n' and struct.unpack_from('<I', b, 0x1C)[0] == 0x8058, 'not KTX RGBA8'
    w, h, kv = struct.unpack_from('<I', b, 0x24)[0], struct.unpack_from('<I', b, 0x28)[0], struct.unpack_from('<I', b, 0x3C)[0]
    o = 0x40 + kv
    n = struct.unpack_from('<I', b, o)[0]
    assert n == w * h * 4 and len(b) == o + 4 + n, 'one mip level, no trailing data expected'
    return b[:o + 4], np.frombuffer(b, np.uint8, n, o + 4).reshape(h, w, 4).copy()


def ktx_save(head, arr):
    return head + arr.tobytes()


class Face:
    """one glyph face = KTX pages of one cell size (title config: [(name, [page bytes...], cell px), ...])."""

    def __init__(self, name, pages, cs):
        self.name, self.cs = name, cs
        self.heads, self.pages = zip(*(ktx_load(b) for b in pages))
        self.pages = list(self.pages)
        self.cols = self.pages[0].shape[1] // cs
        self.cpp = self.cols * (self.pages[0].shape[0] // cs)
        self.ncell = sum((p.shape[1] // cs) * (p.shape[0] // cs) for p in self.pages)

    def cell(self, c):
        p = self.pages[c // self.cpp]
        k = c % self.cpp
        y, x = k // self.cols * self.cs, k % self.cols * self.cs
        return p[y:y + self.cs, x:x + self.cs]

    def save(self):
        return [ktx_save(h, p) for h, p in zip(self.heads, self.pages)]


def fit(face, ttf, refs='国口漢一'):
    """common size/origin (ref fill boxes), outline radius, background RGB -> params for draw()."""
    from PIL import ImageFont
    cs, orig = face.cs, {}
    for r in refs:
        g = face.cell(sjis_cell(int.from_bytes(r.encode('cp932'), 'big'))).astype(np.float32) / 255
        orig[r] = (bbox(g[..., 0] >= 0.5), bbox(g[..., 3] >= 0.5))
    rad = int(round(np.median([(fb[0] - ab[0] + ab[2] - fb[2] + fb[1] - ab[1] + ab[3] - fb[3]) / 4
                               for fb, ab in orig.values()])))
    f100 = ImageFont.truetype(ttf, 100)
    rat = []
    for r in refs:
        ib, fb = bbox(_draw(f100, r, 300, 300, 50, 200) >= 0.5), orig[r][0]
        rat.append((fb[2] - fb[0]) / (ib[2] - ib[0]))
        if r != '一':
            rat.append((fb[3] - fb[1]) / (ib[3] - ib[1]))
    size = 100 * float(np.median(rat))
    font = ImageFont.truetype(ttf, size)
    dx, dy = [], []
    for r in refs:
        ib, fb = bbox(_draw(font, r, cs * 3, cs * 3, cs, 2 * cs) >= 0.5), orig[r][0]
        dx.append(fb[0] - (ib[0] - cs))
        dy.append(fb[1] - (ib[1] - 2 * cs))
    return dict(ttf=ttf, size=round(size, 3), origin=(float(np.median(dx)), float(np.median(dy))), outline=rad, cell=cs)


def draw(prm, ch, _cache={}):
    """RGBA8 cell for ch in the original channel layout (R fill, A fill+outline, G 255 under A, B 0)."""
    from PIL import ImageFont
    from scipy.ndimage import distance_transform_edt
    k = (prm['ttf'], prm['size'])
    if k not in _cache:
        _cache[k] = ImageFont.truetype(prm['ttf'], prm['size'])
    cs, rad = prm['cell'], prm['outline']
    fill = _draw(_cache[k], ch, cs, cs, *prm['origin'])
    o = np.clip(rad + 0.5 - distance_transform_edt(fill < 0.5), 0, 1) if rad else np.zeros_like(fill)
    a = fill + (1 - fill) * o
    out = np.zeros((cs, cs, 4), np.uint8)
    out[..., 0] = np.round(fill * 255)
    out[..., 3] = np.round(a * 255)
    out[..., 1] = np.where(out[..., 3] > 0, 255, 0)
    return out


def strings(roots, packs, exefs='exefs/main'):
    """every string the game may draw: all S operands of the packs (debug ones included) + every valid UTF-8
    NUL-terminated .rodata literal of exefs (strict decode, control chars except LF dropped).
    roots: [overlay, ..., original]; the first root holding a file wins."""
    import advscr
    pick = lambda rel: next(Path(r) / rel for r in roots if (Path(r) / rel).exists())  # noqa: E731
    out = []
    for rel in packs:
        d = advscr.dialect(rel)
        for e in advscr.pack_parse(pick(rel).read_bytes())[1]:
            out += [t for t, _ in advscr.strings(advscr.parse(e, d)).values()]
    ro = bytes(nso_load(pick(exefs).read_bytes())[1])
    for chunk in ro.split(b'\0'):
        if any(c >= 0x80 for c in chunk):
            try:
                t = chunk.decode('utf-8')
            except UnicodeDecodeError:
                continue
            out.append(''.join(ch for ch in t if ch >= ' ' or ch == '\n'))
    return out


def slot_pool(faces, c2u, corpus):
    """sjis_remap pool restricted to slot cells that hold an original glyph in every face."""
    codes = [{cell_sjis(c) for c in range(min(f.ncell, NCELL)) if c2u[c]} for f in faces]
    return sjis_remap.slot_pool(codes, corpus)


def render(faces_cells, text, u2s, c2u, adv, fillc=(255, 255, 255), linec=(70, 40, 25), bg=(40, 70, 120), lh=None):
    """mock of the game layout: fixed advance per face (half for single-byte codes), %N / \\n line breaks.
    faces_cells: Face whose cells are drawn. Returns (PIL image, missing chars)."""
    from PIL import Image
    f = faces_cells
    lines = text.replace('\\n', '%N').split('%N')
    lh = lh or f.cs + 4
    w = int(max(sum(adv / 2 if (resolve(ch, u2s, c2u) or (0, 0))[1] else adv for ch in ln) for ln in lines)) + f.cs + 16
    canvas = np.zeros((lh * len(lines) + 16, w, 3), np.float32) + np.array(bg, np.float32)
    miss = []
    for li, ln in enumerate(lines):
        x = 8.0
        for ch in ln:
            r = resolve(ch, u2s, c2u)
            if r is None or r[0] >= f.ncell:
                miss.append(ch)
                continue
            g = f.cell(r[0]).astype(np.float32) / 255
            fill, a = g[..., 0:1], g[..., 3:4]
            col = fill * np.array(fillc) + (1 - fill) * np.array(linec)
            xo = int(x) - (f.cs // 4 if r[1] else 0)  # half-width glyphs are centred in a full cell
            y0 = 8 + li * lh
            sl = canvas[y0:y0 + f.cs, max(xo, 0):xo + f.cs]
            gg = slice(max(-xo, 0), max(-xo, 0) + sl.shape[1])
            sl[:] = sl * (1 - a[:, gg]) + col[:, gg] * a[:, gg]
            x += adv / 2 if r[1] else adv
    return Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), 'RGB'), miss


# ---------- selftest / info ----------
def selftest(main_path, ktx_paths):
    assert all(sjis_cell(cell_sjis(c)) == c for c in range(NCELL))
    for c in (0, 93, 94, 1410, 4417, 7896, NCELL - 1):  # vs Python's codec on a few defined codes
        try:
            ch = cell_sjis(c).to_bytes(2, 'big').decode('cp932')
            assert ch.encode('euc-jp') == bytes([c // 94 + 0xA1, c % 94 + 0xA1]) or c >= 8000, c
        except UnicodeDecodeError:
            pass
    main = Path(main_path).read_bytes()
    segs = nso_load(main)
    u2s, c2u, offs = tables(segs[1])
    # duplicates (NEC ku 13 vs ku 2: ≒≡∫...) map to one canonical cell; every char must resolve to a cell holding it
    # (IBM extension kanji resolve to FAxx codes = cells beyond JIS X 0208: never used as slots, skipped here)
    bad = [c for c in range(NCELL) if c2u[c] and sjis_cell(u2s[c2u[c]]) < NCELL and c2u[sjis_cell(u2s[c2u[c]])] != c2u[c]]
    assert not bad, f'cell->U / U->SJIS disagree at {bad[:5]}'
    kan = [c for c in range(15 * 94, 84 * 94) if c2u[c]]
    assert all(chr(c2u[c]).encode('cp932') == cell_sjis(c).to_bytes(2, 'big') for c in kan), 'kanji code != cp932'
    assert all(u2s[b] == b for b in range(0x20, 0x7F)) and resolve('A', u2s, c2u) == (0x2CF + 0x41, True)
    assert nso_load(nso_save(main, segs, compress=True)) == segs
    some = {'가': 0x989F, '힝': 0x98A0}  # level-2 codes (selftest only, not a real assignment)
    m2 = nso_load(patch_exefs(main, some))
    u2, c2, _ = tables(m2[1])
    assert resolve('가', u2, c2) == (sjis_cell(0x989F), False) and m2[0] == segs[0] and m2[2] == segs[2]
    diff = sum(a != b for a, b in zip(m2[1], segs[1]))
    assert 0 < diff <= 8, diff
    for p in ktx_paths:
        b = Path(p).read_bytes()
        assert ktx_save(*ktx_load(b)) == b, p
    print(f'selftest ok: tables @{offs[0]:#x}/{offs[1]:#x}, {len(kan)} kanji cells consistent, cell<->sjis {NCELL}, '
          f'NSO lz4 re-save + table patch ({diff} B), KTX {len(ktx_paths)} identical')


def main(a):
    if a and a[0] == 'selftest':
        return selftest(a[1], a[2:])
    if a and a[0] == 'info':
        segs = nso_load(Path(a[1]).read_bytes())
        u2s, c2u, offs = tables(segs[1])
        print(f'U->SJIS @{offs[0]:#x} mapped {sum(v != 0xFFFF for v in u2s)}; cell->U @{offs[1]:#x}; '
              f'used cells per ku: ' + ' '.join(f'{k + 1}:{sum(1 for v in c2u[k * 94:k * 94 + 94] if v)}'
                                                for k in range(94) if any(c2u[k * 94:k * 94 + 94])))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1:]) or 0)
