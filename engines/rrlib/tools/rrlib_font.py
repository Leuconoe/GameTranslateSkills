#!/usr/bin/env python3
"""rrlib RSON codec + RTEX codec + rfnt2 font (`*.font.memfs`) Hangul append.  Generic for the rrlib runtime.

RSON (all verified by byte-identical re-encode in `selftest`):
  header 'RSON', u32 total, u32 root offset, u32 1; nodes from 0x10, written post-order (children first).
  Tag byte = type (bits 7-5) | size code (bits 4-3) | 3 high value bits (bits 2-0).  Size code 0/1/2/3 =
  0/1/2/4 following BE bytes; value = (tag & 7) << 8*nbytes | bytes.
    1 bool   0x20 false / 0x21 true
    2 int    signed (3 + 8*n)-bit two's complement; code 0 is special: 0->0, +p -> 2p-1, -p -> 2p (range -3..4)
    4 str    0x88 len: UTF-16LE bytes + NUL16; tag at an even offset
    5 blob   len + bytes; data 4-aligned
    6 array  count, elem type et: 1 = refs u16 LE back-distances (4-aligned), 2 = refs u24 BE (4-aligned),
             0x10 i8, 0x40 u8, 0x30 u16 LE, 0x20 u32 LE (typed, data aligned to elem size)
    7 map    count, w (bit0: value dists u32 LE, else u16 LE; payload 4-aligned), n value dists, n key dists (u16),
             n u16 key hashes = CRC-16/CCITT-FALSE(utf-16le key); entries sorted by hash; values are written
             first (in entry order), then the key strings, then the map node.  Zero padding goes BEFORE a tag.
RTEX: 'RTEX', u32 0, u16 w, h, w2, h2 (stored rows), u32 0x20, u32 zsize, u32 flags, u32 row pitch (bytes); then RZ ('RZ' u32
  BE raw size, zlib); one level, no mips.  flags low byte = layout 0x02 RGBA8, 0x14 RGB8, 0x28 L8, 0x33 LA8;
  0x80000 = block compressed (0x4000 BC3/DXT5, 0x1000 BC1/DXT1), linear block order (NO Tegra swizzle);
  0x400000 = Morton/twiddled pixel order (bit 2k = y, 2k+1 = x; leftover high bits of the longer side on top).
  Fonts are 0x84002 (BC3): alpha = glyph coverage, RGB = binary white mask (alpha>0 dilated ~2 px).  Unchanged
  textures keep their original RZ bytes (originals are not Python zlib, so a fresh deflate differs).
rfnt2 (fontdata.rson inside the font memfs): baseInfo{charWidth, charHeight, charaCount, textureCount, texture
  Width/Height, paddingBottom/Right, packMarginX/Y, renderMarginX/Y, offsetX/Y, rgb, bTrimGryph}, gryphInfo[[page,
  x, y, cellW, cellH, advance, xAdjust(i32), v7] ...], charToIndex{char: index}.  Cells: cellW = charWidth +
  renderMarginX, cellH = charHeight + renderMarginY, packed column-major with step cell + 2*packMargin.  memfs
  root {alignBytes, bin[blobs], hasSeparateBody=false, path{'/fontdata.NN.rtex'|'/fontdata.rson': bin index},
  @fileType, @version}.  `*_outline` fonts share the base layout; their alpha is a soft dilation of the base.

  python -I rrlib_font.py selftest <dir>...      every *.font.memfs: outer+inner RSON re-encode == original, Font
                                                 rebuild == original, RTEX decode->encode == original; every loose
                                                 *.rtex: pixels -> raw == original; BC3 encoder error bound
  python -I rrlib_font.py png <file> <out_dir> [--max N]    RTEX pages (font memfs / rtex / membody scan) -> PNG
  python -I rrlib_font.py charset <out.txt> <file or dir of *.tsv>...  KS X 1001 Hangul 2,350 + every non-kana/kanji char
  python -I rrlib_font.py build <plan.tsv> <font dir> <out dir> --chars <txt>
        plan columns: font, face (ttf/otf path or 'outline'), wght, shear, ratio, fallback (face for chars the
        face lacks).  Appends every missing char on new pages (original pages/glyphs/metrics untouched); outline rows derive from the base row.
  python -I rrlib_font.py render <font.memfs> <out.png> --text <utf8 file> [--outline <outline.memfs>]
  python -I rrlib_font.py repack <src.memfs> <out.memfs> </entry/path=replacement file>...   any memfs (+ .membody):
        changed entries appended to a copy of the body, index re-encoded (memfs_repack); selftest also checks every
        *.memfs in its dirs (identity repack byte-identical, one-entry mutation re-extracts exactly)
  python -I rrlib_font.py repack-tsv <src romfs> <out romfs> <map.tsv>   batch (columns container, entry, file;
        file relative to the TSV): every listed container repacked + re-extract-verified (repack_many); entries may
        change size (e.g. re-typeset textures)
"""
import argparse
import struct
import sys
import zlib
from pathlib import Path

import numpy as np


# ---------------- RSON ----------------
def crc16(s):
    h = 0xffff
    for c in s.encode('utf-16le'):
        h ^= c << 8
        for _ in range(8):
            h = ((h << 1) ^ 0x1021) & 0xffff if h & 0x8000 else (h << 1) & 0xffff
    return h


class TArr(list):
    """Typed numeric array; et = element type byte."""
    FMT = {0x10: 'b', 0x40: 'B', 0x30: 'H', 0x20: 'I'}

    def __init__(self, et, vals):
        super().__init__(vals)
        self.et = et


NB = (0, 1, 2, 4)


def _head(d, o):
    t = d[o]
    nb = NB[(t >> 3) & 3]
    return t >> 5, ((t & 7) << (8 * nb)) | int.from_bytes(d[o + 1:o + 1 + nb], 'big'), o + 1 + nb, t


def rson_decode(d):
    assert d[:4] == b'RSON', d[:4]
    tot, root, one = struct.unpack_from('<III', d, 4)
    assert tot == len(d) and one == 1, (tot, len(d), one)

    def node(o):
        typ, v, k, t = _head(d, o)
        if typ == 1:
            return bool(t & 1)
        if typ == 2:
            if (t >> 3) & 3 == 0:
                return (v + 1) // 2 if v & 1 else -(v // 2)
            bits = 3 + 8 * NB[(t >> 3) & 3]
            return v - (1 << bits) if v >> (bits - 1) else v
        if typ == 4:
            assert d[k + v:k + v + 2] == b'\0\0'
            return d[k:k + v].decode('utf-16le')
        if typ == 5:
            return bytes(d[k:k + v])
        if typ == 6:
            et = d[k]
            k += 1
            if et == 1:
                return [node(o - x) for x in struct.unpack_from('<%dH' % v, d, k)]
            if et == 2:
                return [node(o - int.from_bytes(d[k + 3 * i:k + 3 * i + 3], 'big')) for i in range(v)]
            return TArr(et, struct.unpack_from('<%d%s' % (v, TArr.FMT[et]), d, k))
        if typ == 7:
            w = d[k]
            k += 1
            vs = struct.unpack_from('<%d%s' % (v, 'I' if w & 1 else 'H'), d, k)
            k += v * (4 if w & 1 else 2)
            assert not w & ~1, w
            ks = struct.unpack_from('<%dH' % v, d, k)
            return {node(o - b): node(o - a) for a, b in zip(vs, ks)}
        raise ValueError('RSON tag %#x at %#x' % (t, o))

    return node(root)


def _cnt_tag(typ, n, minnb=1):
    for code, nb in enumerate(NB):
        if nb >= minnb and n < (1 << (3 + 8 * nb)):
            return bytes([(typ << 5) | (code << 3) | (n >> (8 * nb))]) + (n & ((1 << (8 * nb)) - 1)).to_bytes(nb, 'big')
    raise ValueError(n)


def _int_tag(v):
    if -3 <= v <= 4:
        return bytes([0x40 | (2 * v - 1 if v > 0 else -2 * v)])
    for code, nb in enumerate(NB[1:], 1):
        bits = 3 + 8 * nb
        if -(1 << (bits - 1)) <= v < (1 << (bits - 1)):
            u = v & ((1 << bits) - 1)
            return bytes([0x40 | (code << 3) | (u >> (8 * nb))]) + (u & ((1 << (8 * nb)) - 1)).to_bytes(nb, 'big')
    raise ValueError(v)


def rson_encode(root):
    out = bytearray(16)

    def pad(head_len, al):
        while (len(out) + head_len) % al:
            out.append(0)

    def enc(x):
        if isinstance(x, bool):
            o = len(out); out.append(0x21 if x else 0x20); return o
        if isinstance(x, int):
            o = len(out); out.extend(_int_tag(x)); return o
        if isinstance(x, str):
            b = x.encode('utf-16le'); h = _cnt_tag(4, len(b))
            pad(0, 2); o = len(out); out.extend(h + b + b'\0\0'); return o
        if isinstance(x, (bytes, bytearray)):
            h = _cnt_tag(5, len(x)); pad(len(h), 4); o = len(out); out.extend(h + x); return o
        if isinstance(x, TArr):
            h = _cnt_tag(6, len(x)) + bytes([x.et]); f = TArr.FMT[x.et]
            pad(len(h), struct.calcsize(f)); o = len(out); out.extend(h + struct.pack('<%d%s' % (len(x), f), *x))
            return o
        if isinstance(x, list):
            offs = [enc(e) for e in x]
            h = _cnt_tag(6, len(x))
            far = len(out) + len(h) + 2 - min(offs) if offs else 0
            if far <= 0xffff:
                pad(len(h) + 1, 4); o = len(out)
                out.extend(h + b'\x01' + struct.pack('<%dH' % len(x), *[o - a for a in offs]))
            else:
                pad(len(h) + 1, 4); o = len(out); out.extend(h + b'\x02' + b''.join((o - a).to_bytes(3, 'big') for a in offs))
            return o
        if isinstance(x, dict):
            items = sorted(x.items(), key=lambda kv: crc16(kv[0]))  # ponytail: hash ties keep insertion order
            vo = [enc(v) for _, v in items]
            ko = [enc(k) for k, _ in items]
            h = _cnt_tag(7, len(items))
            w = 1 if items and len(out) + len(h) + 8 - min(vo) > 0xffff else 0
            pad(len(h) + 1, 4); o = len(out)
            out.extend(h + bytes([w]) + struct.pack('<%d%s' % (len(vo), 'I' if w else 'H'), *[o - a for a in vo]))
            kd = [o - a for a in ko]
            if kd and max(kd) > 0xffff:
                raise ValueError('map key distance > u16 (unverified wide-key form)')
            out.extend(struct.pack('<%dH' % len(kd), *kd) + struct.pack('<%dH' % len(items), *[crc16(k) for k, _ in items]))
            return o
        raise TypeError(type(x))

    r = enc(root)
    out[:16] = b'RSON' + struct.pack('<III', len(out), r, 1)
    return bytes(out)


# ---------------- RTEX ----------------
LAYOUT = {0x02: 4, 0x14: 3, 0x28: 1, 0x33: 2}  # bytes per pixel


def rtex_split(b):
    assert b[:4] == b'RTEX', b[:4]
    w, h, w2, h2, f20, zs, fl, pitch = struct.unpack_from('<4HIIII', b, 8)
    assert len(b) == 0x20 + zs, (len(b), zs)  # payload = 'RZ' stream, or (inline effect memfs) raw pixels
    return dict(w=w, h=h, h2=h2, flags=fl, pitch=pitch, head=bytes(b[:0x20]), z=bytes(b[0x20:]))


def _is_rz(z):
    return z[:2] == b'RZ' and len(z) >= 8 and z[6] & 0x0f == 8 and ((z[6] << 8) | z[7]) % 31 == 0  # RZ + zlib header


def rtex_raw(b):
    r = rtex_split(b)
    if not _is_rz(r['z']):
        return r, r['z']  # uncompressed payload
    u = zlib.decompress(r['z'][6:])
    assert len(u) == int.from_bytes(r['z'][2:6], 'big')
    return r, u


def rtex_build(head, raw, z=None):
    """z = original payload; kept when raw is unchanged (byte-exact).  An uncompressed original stays uncompressed;
    otherwise Python zlib level 9."""
    if z is not None and not _is_rz(z):
        z = raw
    elif z is None or zlib.decompress(z[6:]) != raw:
        z = b'RZ' + len(raw).to_bytes(4, 'big') + zlib.compress(raw, 9)
    return head[:0x14] + struct.pack('<I', len(z)) + head[0x18:0x20] + z


def twiddle(w, h):
    """Linear pixel index of each (y, x) for flag 0x400000."""
    ys, xs = np.mgrid[0:h, 0:w]
    n = min(w.bit_length(), h.bit_length()) - 1
    r = np.zeros_like(xs)
    for b in range(n):
        r |= ((ys >> b) & 1) << (2 * b) | ((xs >> b) & 1) << (2 * b + 1)
    return r | ((xs >> n) if w > h else (ys >> n)) << (2 * n)


def bc3_decode(raw, w, h):
    import texture2ddecoder as t2d
    return np.frombuffer(t2d.decode_bc3(raw, w, h), np.uint8).reshape(h, w, 4)[..., [2, 1, 0, 3]]  # RGBA


def rtex_decode(b):
    """RTEX bytes -> (h, w, 4) RGBA uint8."""
    r, u = rtex_raw(b)
    w, h, fl = r['w'], r['h'], r['flags']
    if fl & 0x80000:
        import texture2ddecoder as t2d
        f = t2d.decode_bc3 if fl & 0x4000 else t2d.decode_bc1 if fl & 0x1000 else None
        assert f, 'unknown block format %#x' % fl
        return np.frombuffer(f(u, w, h), np.uint8).reshape(h, w, 4)[..., [2, 1, 0, 3]]
    bpp = LAYOUT[fl & 0xff]
    a = np.frombuffer(u, np.uint8)
    if fl & 0x400000:
        px = a.reshape(-1, bpp)[twiddle(w, h)]
    else:
        px = a.reshape(r['h2'], r['pitch'])[:h, :w * bpp].reshape(h, w, bpp)  # storage rows = h2
    if bpp == 4:
        return px.copy()
    out = np.full((h, w, 4), 255, np.uint8)
    if bpp == 3:
        out[..., :3] = px
    elif bpp == 2:
        out[..., :3] = px[..., :1]; out[..., 3] = px[..., 1]
    else:
        out[..., :3] = px
    return out


def rtex_encode(head, rgba, z=None):
    """RGBA -> RTEX with the template header; byte-exact for uncompressed layouts and unchanged pixels."""
    w, h, _, h2 = struct.unpack_from('<4H', head, 8)
    fl, pitch = struct.unpack_from('<II', head, 0x18)
    if fl & 0x80000:
        if z is not None:  # BC re-encode is lossy: keep the original blocks when the pixels are unchanged
            orig = head[:0x14] + struct.pack('<I', len(z)) + head[0x18:0x20] + z
            if np.array_equal(rtex_decode(orig), rgba):
                return orig
        if not fl & 0x4000:
            raise NotImplementedError('BC1 encode')
        raw = bc3_encode(rgba)
    else:
        bpp = LAYOUT[fl & 0xff]
        px = {4: rgba, 3: rgba[..., :3], 2: rgba[..., [0, 3]], 1: rgba[..., :1]}[bpp]
        if fl & 0x400000:
            lin = np.zeros((w * h, bpp), np.uint8)
            lin[twiddle(w, h)] = px
            raw = lin.tobytes()
        else:
            rows = np.zeros((h2, pitch), np.uint8)
            rows[:h, :w * bpp] = px.reshape(h, w * bpp)
            raw = rows.tobytes()
    return rtex_build(head, raw, z)


def webp_decode(b):
    """WebP stored as a memfs `.rtex` entry (RIFF/WEBP: lossy VP8 or VP8X+ALPH+VP8) -> (h, w, 4) RGBA uint8."""
    import io
    from PIL import Image
    assert b[:4] == b'RIFF' and b[8:12] == b'WEBP', b[:12]
    return np.asarray(Image.open(io.BytesIO(b)).convert('RGBA')).copy()


def webp_encode(rgba):
    """RGBA -> lossless WebP (VP8L, RGB under alpha 0 kept), so decode(encode(x)) == x.  A lossy source re-encoded
    this way is pixel-exact to the edited image but larger, and VP8L support of the target loader is a runtime check."""
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(rgba, 'RGBA').save(buf, 'WEBP', lossless=True, quality=100, method=6, exact=True)
    return buf.getvalue()


def bc3_encode(rgba):
    """Deterministic BC3 for font pages: alpha = 8-level min/max block, colour = grey-ramp (R channel)."""
    h, w = rgba.shape[:2]
    bl = rgba.reshape(h // 4, 4, w // 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(h // 4, w // 4, 16, 4).astype(np.int32)
    a = bl[..., 3]
    a0, a1 = a.max(-1), a.min(-1)
    rng = np.maximum(a0 - a1, 1)[..., None]
    q = np.clip(((a - a1[..., None]) * 7 + rng // 2) // rng, 0, 7)  # 0 = a1 .. 7 = a0
    idx = np.choose(q, [1, 7, 6, 5, 4, 3, 2, 0])  # BC3 8-level order: 0=a0, 1=a1, 2..7 = a0->a1
    idx = np.where((a0 == a1)[..., None], 0, idx)
    bits = (idx.astype(np.uint64) << (3 * np.arange(16, dtype=np.uint64))).sum(-1)
    ab = np.zeros(bl.shape[:2] + (8,), np.uint8)
    ab[..., 0], ab[..., 1] = a0, a1
    for i in range(6):
        ab[..., 2 + i] = (bits >> np.uint64(8 * i)) & np.uint64(0xff)
    r = bl[..., 0]
    allblack = (r == 0).all(-1)
    ci = np.choose(np.clip((r * 3 + 127) // 255, 0, 3), [1, 3, 2, 0])  # c0 white, c1 black, 2 = 2/3 w, 3 = 1/3 w
    cbits = (ci.astype(np.uint32) << (2 * np.arange(16, dtype=np.uint32))).sum(-1).astype(np.uint32)
    cb = np.zeros(bl.shape[:2] + (8,), np.uint8)
    cb[..., 0] = cb[..., 1] = 0xff
    for i in range(4):
        cb[..., 4 + i] = (cbits >> np.uint32(8 * i)) & 0xff
    cb[allblack] = 0
    return np.concatenate([ab, cb], -1).tobytes()


# ---------------- generic memfs repack ----------------
_CAP = {0x10: 0x7f, 0x40: 0xff, 0x30: 0xffff, 0x20: 0xffffffff}


def memfs_entries(memfs, body=None):
    """{path: bytes} of any rrlib memfs (separate body: path -> [offset, size] into body; inline: path -> bin index)."""
    root = rson_decode(memfs)
    if root['hasSeparateBody']:
        return {p: bytes(body[v[0]:v[0] + v[1]]) for p, v in root['path'].items()}
    return {p: bytes(root['bin'][v]) for p, v in root['path'].items()}


def memfs_repack(memfs, body, repl, compact=False):
    """Replace entries {path: bytes} -> (memfs, body).  Separate body: the original body is kept byte-for-byte and each
    changed entry is appended (aligned to alignBytes) with its [offset, size] rewritten; a typed entry array widens
    (u8/i8 -> u16 -> u32) only when a value no longer fits.  compact=True instead rewrites the body with only the
    live entries (no stale copies; smaller LayeredFS overlay).  Inline: the bin blob is replaced.  Entries equal to
    the current bytes are skipped, so an empty or no-op `repl` returns the inputs byte-identically."""
    root = rson_decode(memfs)
    unknown = set(repl) - set(root['path'])
    if unknown:
        raise KeyError(f'memfs has no entries {sorted(unknown)}')
    if not root['hasSeparateBody']:
        hit = False
        for p, data in repl.items():
            i = root['path'][p]
            if root['bin'][i] != data:
                root['bin'][i] = bytes(data); hit = True
        return (rson_encode(root) if hit else memfs), body
    nb, al, hit = bytearray(body), max(1, int(root.get('alignBytes') or 1)), False
    if compact and any(body[root['path'][p][0]:root['path'][p][0] + root['path'][p][1]] != d for p, d in repl.items()):
        # rewrite the body with only the live entries (original order, alignBytes), so replaced blobs are not
        # carried twice; every offset changes, so every entry array is rewritten (widened only when needed)
        nb = bytearray()
        for p in sorted(root['path'], key=lambda q: root['path'][q][0]):
            v = root['path'][p]
            data = repl.get(p, body[v[0]:v[0] + v[1]])
            nb += b'\0' * (-len(nb) % al)
            vals = [len(nb), len(data)]
            nb += data
            et = v.et if isinstance(v, TArr) else 0x20
            if max(vals) > _CAP[et]:
                et = 0x30 if max(vals) <= 0xffff else 0x20
            root['path'][p] = TArr(et, vals)
        return rson_encode(root), bytes(nb)
    for p, data in repl.items():
        v = root['path'][p]
        if body[v[0]:v[0] + v[1]] == data:
            continue
        nb += b'\0' * (-len(nb) % al)
        vals = [len(nb), len(data)]
        nb += data
        et = v.et if isinstance(v, TArr) else 0x20
        if max(vals) > _CAP[et]:
            et = 0x30 if max(vals) <= 0xffff else 0x20
        root['path'][p] = TArr(et, vals)
        hit = True
    return (rson_encode(root), bytes(nb)) if hit else (memfs, body)


def memfs_selftest(files):
    """identity repack == original; one entry grown by 5 bytes re-extracts exactly, every other entry unchanged."""
    n = 0
    for f in files:
        f = Path(f)
        m = f.read_bytes()
        try:
            root = rson_decode(m)
        except (AssertionError, ValueError, KeyError):  # e.g. effect.memfs (not an RSON index at offset 0): out of scope
            print('skip (not RSON)', f.name)
            continue
        if root.get('@fileType') != 'rrlib/memfs':
            continue
        b = f.with_suffix('.membody').read_bytes() if root['hasSeparateBody'] else None
        assert memfs_repack(m, b, {}) == (m, b) and rson_encode(root) == m, ('identity', f)
        ents = memfs_entries(m, b)
        assert memfs_repack(m, b, ents) == (m, b), ('no-op', f)
        p0 = next(iter(ents))
        new = ents[p0] + b'Xmut!'
        m2, b2 = memfs_repack(m, b, {p0: new})
        back = memfs_entries(m2, b2)
        assert back[p0] == new and all(back[p] == ents[p] for p in ents if p != p0), ('mutation', f)
        if b is not None:
            assert b2[:len(b)] == b, ('body prefix', f)
            m3, b3 = memfs_repack(m, b, {p0: new}, compact=True)
            back = memfs_entries(m3, b3)
            assert back[p0] == new and all(back[p] == ents[p] for p in ents if p != p0), ('compact', f)
            assert len(b3) <= len(b) + 5 + 64 * len(ents), ('compact size', f)
        n += 1
    # widening: an u8 entry array grows to u16/u32 when the appended offset no longer fits
    m = rson_encode({'alignBytes': 4, 'hasSeparateBody': True, 'path': {'/a': TArr(0x40, [0, 3])},
                     '@fileType': 'rrlib/memfs', '@version': 1})
    m2, b2 = memfs_repack(m, b'abc' + bytes(300), {'/a': b'x' * 70000})
    v = rson_decode(m2)['path']['/a']
    assert v.et == 0x20 and v[0] % 4 == 0 and memfs_entries(m2, b2)['/a'] == b'x' * 70000
    return n


def repack(src, out, pairs):
    """CLI: src.memfs (+ .membody) with entry=file replacements -> out.memfs (+ out.membody)."""
    src, out = Path(src), Path(out)
    m = src.read_bytes()
    sep = rson_decode(m)['hasSeparateBody']
    b = src.with_suffix('.membody').read_bytes() if sep else None
    repl = {}
    for pr in pairs:
        k, v = pr.split('=', 1)
        repl[k] = Path(v).read_bytes()
    m2, b2 = memfs_repack(m, b, repl)
    back = memfs_entries(m2, b2)
    assert all(back[k] == v for k, v in repl.items())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(m2)
    if sep:
        out.with_suffix('.membody').write_bytes(b2)
    return len(repl)


def repack_many(src_root, out_root, want, compact=False):
    """want {container rel path: {entry path: bytes}} -> repacked containers under out_root (fail closed).
    Each container (+ .membody) is read from src_root; after memfs_repack every entry is re-extracted and must equal
    the replacement (replaced) or the source bytes (all others), and the source body must stay a byte prefix.
    Textures may change size freely (changed entries are appended).  Returns one log line per container."""
    src_root, out_root, log = Path(src_root), Path(out_root), []
    for cont, repl in sorted(want.items()):
        src = src_root / cont
        m = src.read_bytes()
        sep = rson_decode(m)['hasSeparateBody']
        body = src.with_suffix('.membody').read_bytes() if sep else None
        orig = memfs_entries(m, body)
        m2, b2 = memfs_repack(m, body, repl, compact)
        back = memfs_entries(m2, b2)
        assert set(back) == set(orig), cont
        bad = [p for p in back if back[p] != repl.get(p, orig[p])]
        assert not bad, (cont, bad)
        assert body is None or compact or b2[:len(body)] == body, cont
        q = out_root / cont
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_bytes(m2)
        if sep:
            q.with_suffix('.membody').write_bytes(b2)
        changed = sum(repl[p] != orig[p] for p in repl)
        log.append(f'{cont}\tentries {len(orig)}\treplaced {changed}\tre-extract exact\tmemfs {len(m)}->{len(m2)}'
                   + (f'\tbody {len(body)}->{len(b2)}' if sep else ''))
    return log


def repack_tsv(src_root, out_root, tsv):
    """CLI: TSV (header container, entry, file; file relative to the TSV) -> repack_many."""
    want = {}
    lines = Path(tsv).read_text(encoding='utf-8').splitlines()
    assert lines[0].split('\t')[:3] == ['container', 'entry', 'file'], lines[0]
    for ln in lines[1:]:
        if ln.strip():
            c, e, f = ln.split('\t')[:3]
            b = (Path(tsv).parent / f).read_bytes()
            prev = want.setdefault(c, {}).get(e)
            assert prev is None or prev == b, ('conflicting rows', c, e)
            want[c][e] = b
    return repack_many(src_root, out_root, want)


# ---------------- font memfs ----------------
class Font:
    def __init__(self, data):
        self.root = rson_decode(data)
        assert self.root['@fileType'] == 'rrlib/memfs' and self.root['hasSeparateBody'] is False
        self.path = self.root['path']
        self.info = rson_decode(self.root['bin'][self.path['/fontdata.rson']])
        assert self.info['@fileType'] == 'rrlib/rfnt2', self.info['@fileType']
        b = self.info['baseInfo']
        self.pages = [self.root['bin'][self.path['/fontdata.%02d.rtex' % i]] for i in range(b['textureCount'])]
        self.cw = b['charWidth'] + b['renderMarginX']
        self.ch = b['charHeight'] + b['renderMarginY']
        self.sx = self.cw + 2 * b['packMarginX']
        self.sy = self.ch + 2 * b['packMarginY']
        self.rows = (b['textureHeight'] - self.ch) // self.sy + 1
        self.cols = (b['textureWidth'] - self.cw) // self.sx + 1
        self._pg = {}

    def page_rgba(self, i):
        if i not in self._pg:
            self._pg[i] = rtex_decode(self.pages[i])
        return self._pg[i]

    def cell(self, ch):
        p, x, y, w, h = self.info['gryphInfo'][self.info['charToIndex'][ch]][:5]
        return self.page_rgba(p)[y:y + h, x:x + w, 3]

    def encode(self):
        names = ['/fontdata.%02d.rtex' % i for i in range(len(self.pages))]
        self.info['baseInfo']['textureCount'] = len(self.pages)
        self.info['baseInfo']['charaCount'] = len(self.info['gryphInfo'])
        path = dict.fromkeys(self.path)  # original key insertion order, then new pages
        path.update({n: i for i, n in enumerate(names)})
        path['/fontdata.rson'] = len(names)
        self.root['bin'] = list(self.pages) + [rson_encode(self.info)]
        self.root['path'] = self.path = path
        return rson_encode(self.root)

    def ref_box(self):
        """Median ink box (l, t, r, b; alpha>=128) of full-width ideographs/kana in the cell, + mode of v7."""
        g, c = self.info['gryphInfo'], self.info['charToIndex']
        ks = [k for k in c if '一' <= k <= '鿿'] or [k for k in c if '぀' <= k <= 'ヿ']
        ks = ks[::max(1, len(ks) // 400)]
        boxes = []
        for k in ks:
            m = self.cell(k) >= 128
            if m.any():
                yy, xx = np.nonzero(m)
                boxes.append((xx.min(), yy.min(), xx.max() + 1, yy.max() + 1))
        v7 = max(set(g[c[k]][7] for k in ks), key=[g[c[k]][7] for k in ks].count)
        return np.median(np.array(boxes, float), 0), v7


def wide(ch):
    import unicodedata
    return unicodedata.east_asian_width(ch) in 'WF'


class Face:
    def __init__(self, path, wght=0, shear=0.0):
        import freetype
        self.ft = freetype
        self.f = freetype.Face(str(path))
        if wght:
            self.f.set_var_design_coords((float(wght),))
        self.shear = shear
        self.size = None

    def set_size(self, px):
        self.size = px
        self.f.set_char_size(int(round(px * 64)), 0, 72, 72)
        if self.shear:
            self.f.set_transform(self.ft.Matrix(0x10000, int(self.shear * 0x10000), 0, 0x10000), self.ft.Vector(0, 0))

    def has(self, ch):
        return self.f.get_char_index(ord(ch)) != 0

    def glyph(self, ch):
        """(alpha array, left, top, advance px) at the current size."""
        self.f.load_char(ch, self.ft.FT_LOAD_RENDER | self.ft.FT_LOAD_NO_HINTING)
        g = self.f.glyph
        bm = g.bitmap
        a = np.array(bm.buffer, np.uint8).reshape(bm.rows, bm.pitch)[:, :bm.width] if bm.rows else np.zeros((0, 0), np.uint8)
        return a, g.bitmap_left, g.bitmap_top, g.advance.x / 64


SAMPLE = '가나다라마바사아자차카타파하한글국어를말했던것은어떻게뭐야'


def fit(font, face, ratio):
    """Common scale + pen origin so the median Hangul ink box fits the font's median ideograph box (h and w)."""
    (l, t, r, b), v7 = font.ref_box()
    face.set_size(100)
    bx = []
    for ch in SAMPLE:
        a, left, top, _ = face.glyph(ch)
        yy, xx = np.nonzero(a >= 128)
        bx.append((left + xx.min(), -top + yy.min(), left + xx.max() + 1, -top + yy.max() + 1))
        # y relative to the baseline (down positive)
    hl, ht, hr, hb = np.median(np.array(bx, float), 0)
    size = 100 * ratio * min((b - t) / (hb - ht), (r - l) / (hr - hl))  # fit height and width
    k = size / 100
    ox = (l + r) / 2 - k * (hl + hr) / 2
    by = (t + b) / 2 - k * (ht + hb) / 2
    face.set_size(size)
    return dict(size=size, ox=ox, by=by, v7=v7, ref=(l, t, r, b))


def soft_mask(alpha):
    from scipy import ndimage as nd
    return np.where(nd.distance_transform_edt(alpha == 0) <= 2, 255, 0).astype(np.uint8)


def outline_profile(base, outl):
    """Median outline alpha by distance (px) from the base glyph (alpha>=128), measured on page 0."""
    from scipy import ndimage as nd
    a, o = base.page_rgba(0)[..., 3], outl.page_rgba(0)[..., 3]
    d = nd.distance_transform_edt(a < 128)
    prof = []
    for r in range(13):
        sel = o[(d > r - 0.5) & (d <= r + 0.5)]
        prof.append(float(np.median(sel)) if sel.size else 0.0)
    prof[0] = 255.0
    return prof


def append_glyphs(font, chars, face, ratio, fb=None):
    """Render chars with one common scale onto new pages; returns (added, skipped, fit info, new page alphas, n_fb).
    fb = fallback Face (own common scale) for chars the main face lacks."""
    have = font.info['charToIndex']
    todo = [c for c in chars if c not in have]
    fits = {id(face): fit(font, face, ratio)}
    fi = fits[id(face)]
    if fb:
        fits[id(fb)] = fit(font, fb, ratio)
    pick = {c: face if face.has(c) else fb if fb and fb.has(c) else None for c in todo}
    added = [c for c in todo if pick[c]]
    skipped = [c for c in todo if not pick[c]]
    nfb = sum(pick[c] is fb for c in added) if fb else 0
    clipped = 0
    per = font.rows * font.cols
    W, H = font.info['baseInfo']['textureWidth'], font.info['baseInfo']['textureHeight']
    alphas = []
    cwidth = font.info['baseInfo']['charWidth']
    for i, ch in enumerate(added):
        p, k = divmod(i, per)
        if k == 0:
            alphas.append(np.zeros((H, W), np.uint8))
        x, y = (k // font.rows) * font.sx, (k % font.rows) * font.sy
        f = pick[ch]
        a, left, top, adv = f.glyph(ch)
        cell = np.zeros((font.ch, font.cw), np.uint8)
        x0, y0 = int(round(fits[id(f)]['ox'])) + left, int(round(fits[id(f)]['by'])) - top
        ys, xs = max(0, -y0), max(0, -x0)
        ye, xe = min(a.shape[0], font.ch - y0), min(a.shape[1], font.cw - x0)
        if ye > ys and xe > xs:
            cell[y0 + ys:y0 + ye, x0 + xs:x0 + xe] = a[ys:ye, xs:xe]
        clipped += int(a.sum() != cell.astype(np.int64).sum())
        alphas[-1][y:y + font.ch, x:x + font.cw] = cell
        advance = cwidth if wide(ch) else max(1, min(cwidth, int(round(adv))))
        vals = [len(font.pages) + p, x, y, font.cw, font.ch, advance, 0, fi['v7']]
        font.info['gryphInfo'].append(TArr(0x40 if max(vals) < 256 else 0x30, vals))
        have[ch] = len(font.info['gryphInfo']) - 1
    fi['clipped'] = clipped
    return added, skipped, fi, alphas, nfb


def add_pages(font, alphas):
    head = rtex_split(font.pages[0])['head']
    for a in alphas:
        rgba = np.empty(a.shape + (4,), np.uint8)
        rgba[..., :3] = soft_mask(a)[..., None]
        rgba[..., 3] = a
        font.pages.append(rtex_encode(head, rgba))


def build(plan, fdir, odir, chars_file):
    import csv
    chars = Path(chars_file).read_text(encoding='utf-8')
    chars = list(dict.fromkeys(c for c in chars if (c.isprintable() or c == '　') and c != ' '))
    odir = Path(odir); odir.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(open(plan, encoding='utf-8'), delimiter='\t'))
    base_alphas, report = {}, []
    for row in rows:
        name = row['font']
        src = Path(fdir) / (name + '.font.memfs')
        font = Font(src.read_bytes())
        n0, p0 = len(font.info['gryphInfo']), len(font.pages)
        if row['face'] == 'outline':
            bname = name[:-len('_outline')]
            base = Font((Path(fdir) / (bname + '.font.memfs')).read_bytes())
            assert base.info['charToIndex'] == font.info['charToIndex'], 'outline layout differs from base'
            prof = outline_profile(base, font)
            from scipy import ndimage as nd
            balpha, badded, bglyphs = base_alphas[bname]
            todo = [c for c in chars if c not in font.info['charToIndex']]
            assert set(todo) >= set(badded) and len(base.pages) == p0, 'outline/base differ'
            for ch, g in zip(badded, bglyphs):
                font.info['gryphInfo'].append(TArr(g.et, list(g)))
                font.info['charToIndex'][ch] = len(font.info['gryphInfo']) - 1
            outs = [np.zeros_like(a) for a in balpha]
            for g in bglyphs:  # per cell, so a neighbour's outline never bleeds into this cell
                p, x, y, w, h = g[0] - p0, g[1], g[2], g[3], g[4]
                a = balpha[p][y:y + h, x:x + w]
                d = nd.distance_transform_edt(np.pad(a < 128, 8, constant_values=True))[8:-8, 8:-8]
                o = np.interp(d, np.arange(len(prof)), prof, right=0.0)
                outs[p][y:y + h, x:x + w] = np.maximum(o, a).round().astype(np.uint8)
            add_pages(font, outs)
            added, skipped, info = badded, [], 'outline profile ' + ','.join('%d' % v for v in prof[:8])
        else:
            face = Face(row['face'], float(row.get('wght') or 0), float(row.get('shear') or 0))
            fb = Face(row['fallback']) if row.get('fallback') else None
            added, skipped, fi, alphas, nfb = append_glyphs(font, chars, face, float(row.get('ratio') or 0.95), fb)
            add_pages(font, alphas)
            base_alphas[name] = (alphas, added, font.info['gryphInfo'][n0:])
            info = 'size %.2f ox %.1f by %.1f ref %s fallback %d clipped %d' % (fi['size'], fi['ox'], fi['by'],
                                                                   tuple(float(round(v, 1)) for v in fi['ref']), nfb, fi['clipped'])
        data = font.encode()
        back = Font(data)  # read-back: originals untouched, new glyphs mapped
        orig = Font(src.read_bytes())
        assert back.pages[:p0] == orig.pages and len(back.info['gryphInfo']) == n0 + len(added)
        assert back.info['gryphInfo'][:n0] == orig.info['gryphInfo']  # original glyphs/metrics untouched
        assert all(back.info['charToIndex'][k] == v for k, v in orig.info['charToIndex'].items())
        ob, nb = dict(orig.info['baseInfo']), dict(back.info['baseInfo'])
        for k in ('textureCount', 'charaCount'):
            ob.pop(k); nb.pop(k)
        assert ob == nb
        assert all(c in back.info['charToIndex'] for c in added)
        (odir / src.name).write_bytes(data)
        nh = sum('가' <= c <= '힣' for c in added)
        report.append((name, row['face'], n0, len(added), nh, len(skipped), ''.join(skipped), p0, len(back.pages), len(data), info))
        print(name, 'added', len(added), 'hangul', nh, 'skipped', len(skipped), 'pages', p0, '->', len(back.pages), info)
    with open(Path(plan).parent / 'FONT_BUILD_REPORT.tsv', 'w', encoding='utf-8', newline='') as f:
        f.write('font\tface\torig_glyphs\tadded\thangul\tskipped\tskipped_chars\torig_pages\tpages\tbytes\tfit\n')
        for r in report:
            f.write('\t'.join(map(str, r)) + '\n')


def render(fpath, out, text_file, outline=None, scale=1.0):
    from PIL import Image
    font = Font(Path(fpath).read_bytes())
    ofont = Font(Path(outline).read_bytes()) if outline else None
    b = font.info['baseInfo']
    lines = Path(text_file).read_text(encoding='utf-8').splitlines()
    lh = b['charHeight'] + b['paddingBottom'] + 6
    W = max(40 + sum(font.info['gryphInfo'][font.info['charToIndex'][c]][5] if c in font.info['charToIndex'] else b['charWidth']
                     for c in ln) for ln in lines) + font.cw
    canvas = np.zeros((lh * len(lines) + font.ch, W, 3), np.float32)
    canvas[:] = (60, 70, 90)
    missing = set()
    for li, ln in enumerate(lines):
        px = 20
        for c in ln:
            if c not in font.info['charToIndex']:
                missing.add(c); px += b['charWidth']; continue
            g = font.info['gryphInfo'][font.info['charToIndex'][c]]
            x, y = px + b['offsetX'] + (g[6] - (1 << 32) if g[6] >= 1 << 31 else g[6]), 10 + li * lh + b['offsetY'] + 10
            for f, col in ((ofont, (20, 20, 30)), (font, (255, 255, 255))):
                if f is None:
                    continue
                a = f.cell(c).astype(np.float32)[..., None] / 255
                x0, y0 = max(x, 0), max(y, 0)
                sub = a[y0 - y:, x0 - x:]
                h, w = min(sub.shape[0], canvas.shape[0] - y0), min(sub.shape[1], canvas.shape[1] - x0)
                region = canvas[y0:y0 + h, x0:x0 + w]
                region[:] = region * (1 - sub[:h, :w]) + np.array(col, np.float32) * sub[:h, :w]
            px += g[5]
    img = Image.fromarray(canvas.clip(0, 255).astype(np.uint8))
    if scale != 1.0:
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    img.save(out)
    return missing


def charset(out, files):
    ks = [bytes([a, b]).decode('euc-kr') for a in range(0xb0, 0xc9) for b in range(0xa1, 0xff)]
    assert len(ks) == 2350
    seen = dict.fromkeys(ks)
    paths = [q for f in map(Path, files) for q in (sorted(f.glob('*.tsv')) if f.is_dir() else [f])]
    for f in paths:
        for c in f.read_text(encoding='utf-8'):
            o = ord(c)
            if (c.isprintable() or c == '　') and o >= 0x20 and not (0x3040 <= o <= 0x30ff or 0x3400 <= o <= 0x9fff or 0xf900 <= o <= 0xfaff):
                seen.setdefault(c)
    Path(out).write_text(''.join(seen), encoding='utf-8')
    return len(seen)


def png(fpath, odir, maxn=4):
    from PIL import Image
    data = Path(fpath).read_bytes()
    odir = Path(odir); odir.mkdir(parents=True, exist_ok=True)
    blobs = []
    if data[:4] == b'RSON' and fpath.endswith('.font.memfs'):
        blobs = Font(data).pages
    else:
        i = 0
        while len(blobs) < maxn:
            i = data.find(b'RTEX', i)
            if i < 0:
                break
            if data[i + 4:i + 8] == b'\0\0\0\0' and data[i + 0x10:i + 0x14] == b'\x20\0\0\0':
                zs = struct.unpack_from('<I', data, i + 0x14)[0]
                blobs.append(data[i:i + 0x20 + zs]); i += 0x20 + zs
            else:
                i += 4
    for n, bl in enumerate(blobs[:maxn]):
        rgba = rtex_decode(bl)
        fl = rtex_split(bl)['flags']
        im = Image.fromarray(rgba, 'RGBA')
        bg = Image.new('RGBA', im.size, (128, 128, 128, 255)); bg.alpha_composite(im)
        bg.convert('RGB').save(odir / ('%s.%02d.flags%06x.png' % (Path(fpath).name, n, fl)))
    return len(blobs[:maxn])


def selftest(dirs):
    nfont = nrtex = 0
    for d in dirs:
        for f in sorted(Path(d).glob('*.font.memfs')):
            data = f.read_bytes()
            root = rson_decode(data)
            assert rson_encode(root) == data, ('outer', f)
            inner = root['bin'][root['path']['/fontdata.rson']]
            assert rson_encode(rson_decode(inner)) == inner, ('inner', f)
            fo = Font(data)
            assert fo.encode() == data, ('font', f)
            g = fo.info['gryphInfo']
            assert all(x[1] % fo.sx == 0 and x[2] % fo.sy == 0 and x[3] == fo.cw and x[4] == fo.ch for x in g), ('layout', f)
            for p in fo.pages:
                r, u = rtex_raw(p)
                assert rtex_build(r['head'], u, r['z']) == p  # decode -> encode byte-exact (kept RZ)
                q = rtex_split(rtex_build(r['head'], u))  # fresh zlib: same header (but zsize), same raw
                assert q['head'][:0x14] == r['head'][:0x14] and q['head'][0x18:] == r['head'][0x18:]
                assert zlib.decompress(q['z'][6:]) == u
            rgba = fo.page_rgba(0)
            assert rtex_encode(rtex_split(fo.pages[0])['head'], rgba, rtex_split(fo.pages[0])['z']) == fo.pages[0]
            back = bc3_decode(bc3_encode(rgba), rgba.shape[1], rgba.shape[0])
            err = np.abs(back.astype(int) - rgba.astype(int))
            assert err[..., 3].max() <= 20 and (err[..., 0] > 0).mean() < 0.01, (err[..., 3].max(), (err[..., 0] > 0).mean())
            nfont += 1
            print('OK', f.name, len(fo.pages), 'pages', len(g), 'glyphs', 'bc3 maxAerr', err[..., 3].max())
        for f in sorted(Path(d).glob('*.rtex')):
            b = f.read_bytes(); r, u = rtex_raw(b)
            if r['flags'] & 0x80000:
                continue
            assert rtex_encode(r['head'], rtex_decode(b), r['z']) == b, ('rtex pixels', f)  # pixels -> raw exact
            nrtex += 1
            print('OK', f.name, 'flags %#x' % r['flags'], 'pixel round-trip byte-exact')
    for w, h in ((64, 256), (256, 64), (128, 128)):  # twiddle is a permutation
        assert np.unique(twiddle(w, h)).size == w * h
    # uncompressed payload (inline effect.memfs RTEX: zsize = raw size, no 'RZ'): decode, keep raw on rebuild
    px = (np.arange(8 * 4 * 4) % 251).astype(np.uint8)
    head = b'RTEX' + bytes(4) + struct.pack('<4HIIII', 8, 4, 8, 4, 0x20, px.size, 0x02, 32)
    raw_rt = head + px.tobytes()
    r, u = rtex_raw(raw_rt)
    assert u == px.tobytes() and rtex_build(r['head'], u, r['z']) == raw_rt
    img = rtex_decode(raw_rt).copy(); img[0, 0] = (1, 2, 3, 4)
    out = rtex_encode(r['head'], img, r['z'])
    assert out[0x20:0x22] != b'RZ' and len(out) == len(raw_rt) and np.array_equal(rtex_decode(out), img)
    wp = np.random.default_rng(1).integers(0, 256, (12, 20, 4), dtype=np.uint8); wp[0, :5, 3] = 0
    assert np.array_equal(webp_decode(webp_encode(wp)), wp), 'webp lossless round-trip'
    t = {'a': -3, 'b': 4, 'c': -1024, 'd': 1023, 'e': 1024, 'f': -262144, 'g': 262143, 'h': 1 << 20, 'i': True,
         'j': TArr(0x10, [-5, 7]), 'k': [1, 'x', {'y': b'\1\2'}], 'l': 'z' * 1100}
    assert rson_decode(rson_encode(t)) == t
    nmemfs = memfs_selftest(f for d in dirs for f in sorted(Path(d).glob('*.memfs')))
    assert nfont, 'no *.font.memfs found'
    print('selftest OK fonts', nfont, 'loose rtex', nrtex, 'memfs repack', nmemfs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd')
    ap.add_argument('args', nargs='*')
    ap.add_argument('--chars')
    ap.add_argument('--text')
    ap.add_argument('--outline')
    ap.add_argument('--scale', type=float, default=1.0)
    ap.add_argument('--max', type=int, default=4)
    a = ap.parse_args()
    if a.cmd == 'selftest':
        selftest(a.args)
    elif a.cmd == 'build':
        build(*a.args, a.chars)
    elif a.cmd == 'render':
        m = render(a.args[0], a.args[1], a.text, a.outline, a.scale)
        print('missing', ''.join(sorted(m)) or 0)
    elif a.cmd == 'charset':
        print('chars', charset(a.args[0], a.args[1:]))
    elif a.cmd == 'png':
        print('pages', png(a.args[0], a.args[1], a.max))
    elif a.cmd == 'repack':
        print('replaced', repack(a.args[0], a.args[1], a.args[2:]))
    elif a.cmd == 'repack-tsv':
        print('\n'.join(repack_tsv(*a.args[:3])))
    else:
        raise SystemExit(__doc__)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
