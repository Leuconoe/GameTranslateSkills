# nvtex.py — Shin-engine CROSS '.tex' pages (NVN texture, Tegra X1 block-linear) inside TXPL pools or standalone.
#
# '.tex' header (256 B, u32 LE): +4 nvn format (37 = RGBA8, 77 = BC7 unorm), +8 ?, +12 width, +16 height,
#   +20 depth, +24 mip levels, +28 data offset (256), +32 data size; data = mip chain, each level block-linear.
# TXPL pool: 'TXPL' u32 table_off u32 table_size, (u32 page_off, u32 page_size)* ending with size 0; pages are '.tex'.
# BC7 needs texture2ddecoder (decode) and etcpak (encode); both live in E:/NSW/_tools/python.
#
#   python nvtex.py png <file> <out_prefix>     page/mip-0 PNGs (decodes LZLR first when needed)
#   python nvtex.py test <file...>              swizzle(deswizzle(x)) == x for mip 0 of every page
import struct
import sys

import numpy as np

FMT = {37: ('rgba8', 1, 4), 77: ('bc7', 4, 16),  # name, block dim, bytes per block
       66: ('bc1', 4, 8), 67: ('bc1', 4, 8), 68: ('bc2', 4, 16), 69: ('bc3', 4, 16)}  # BCn: decode only


def _gob_order(wb, hb, bpb, bh):
    """Linear block index (y*wb + x) for each swizzled block slot, Tegra X1 block-linear, GOB = 64 B x 8 rows."""
    x = np.arange(wb)[None, :]
    y = np.arange(hb)[:, None]
    xb = x * bpb
    gobs_w = -(-wb * bpb // 64)
    addr = ((y // (8 * bh)) * 512 * bh * gobs_w + (xb // 64) * 512 * bh + (y % (8 * bh) // 8) * 512
            + (xb % 64) // 32 * 256 + (y % 8) // 2 * 64 + (xb % 32) // 16 * 32 + (y % 2) * 16 + xb % 16)
    return addr  # byte address of block (y, x)


def block_height(hb):
    bh = 1
    while bh < 16 and bh * 8 < hb:
        bh *= 2
    return bh


def _level(hdr):
    fmt, w, h = hdr['fmt'], hdr['w'], hdr['h']
    _, bd, bpb = FMT[fmt]
    wb, hb = -(-w // bd), -(-h // bd)
    bh = block_height(hb)
    gw = -(-wb * bpb // 64) * 64 // bpb  # blocks per row padded to GOB width
    gh = -(-hb // (8 * bh)) * 8 * bh
    return wb, hb, bpb, bh, gw, gh


def header(t):
    assert t[:4] == b'.tex', t[:4]
    fmt, _, w, h, d, mips, off, size = struct.unpack_from('<8I', t, 4)
    return dict(fmt=fmt, w=w, h=h, mips=mips, off=off, size=size)


def blocks(t):
    """Mip-0 blocks as (hb, wb, bpb) uint8 array, plus the byte addresses used (for writing back)."""
    hd = header(t)
    wb, hb, bpb, bh, gw, gh = _level(hd)
    addr = _gob_order(wb, hb, bpb, bh) + hd['off']
    idx = addr[..., None] + np.arange(bpb)
    return np.frombuffer(t, np.uint8)[idx], idx


def to_rgba(t):
    hd = header(t)
    name, bd, bpb = FMT[hd['fmt']]
    bl, _ = blocks(t)
    if name == 'rgba8':
        return bl.reshape(hd['h'], hd['w'], 4).copy()
    import texture2ddecoder
    hb, wb = bl.shape[:2]
    if name == 'bc2':  # texture2ddecoder has no BC2: BC1 colour half + explicit 4-bit alpha half
        raw = texture2ddecoder.decode_bc1(bl[..., 8:].tobytes(), wb * 4, hb * 4)
        a4 = np.unpackbits(bl[..., :8], axis=-1, bitorder='little').reshape(hb, wb, 16, 4)
        alpha = (a4 * (1 << np.arange(4))).sum(-1).astype(np.uint8) * 17  # (hb, wb, 16) row-major 4x4
        a = np.frombuffer(raw, np.uint8).reshape(hb * 4, wb * 4, 4)[..., [2, 1, 0, 3]].copy()
        a[..., 3] = alpha.reshape(hb, wb, 4, 4).transpose(0, 2, 1, 3).reshape(hb * 4, wb * 4)
        return a[:hd['h'], :hd['w']].copy()
    raw = getattr(texture2ddecoder, 'decode_' + name)(bl.tobytes(), wb * 4, hb * 4)  # BGRA
    a = np.frombuffer(raw, np.uint8).reshape(hb * 4, wb * 4, 4)[..., [2, 1, 0, 3]]
    return a[:hd['h'], :hd['w']].copy()


def put_rgba(t, rgba, orig=None):
    """New page bytes with mip 0 replaced. BC7: only 4x4 blocks whose pixels differ from `orig` are re-encoded;
    every other block keeps its original bytes. Lower mips (if any) are left untouched."""
    hd = header(t)
    name, bd, bpb = FMT[hd['fmt']]
    out = bytearray(t)
    bl, idx = blocks(t)
    hb, wb = bl.shape[:2]
    if name == 'rgba8':
        new = np.ascontiguousarray(rgba, np.uint8).reshape(hb, wb, 4)
        flat = np.frombuffer(out, np.uint8).copy()
        flat[idx] = new
        return bytes(flat.tobytes())
    assert name == 'bc7', f'encode not supported for {name}'
    import etcpak
    if orig is None:
        orig = to_rgba(t)
    diff = (rgba != orig).any(2)
    pad = np.zeros((hb * 4, wb * 4), bool)
    pad[:diff.shape[0], :diff.shape[1]] = diff
    ch = pad.reshape(hb, 4, wb, 4).any((1, 3))
    if not ch.any():
        return bytes(t)
    full = np.zeros((hb * 4, wb * 4, 4), np.uint8)
    full[:rgba.shape[0], :rgba.shape[1]] = rgba
    ys, xs = np.nonzero(ch)
    tiles = full.reshape(hb, 4, wb, 4, 4).transpose(0, 2, 1, 3, 4)[ys, xs]  # (n, 4, 4, 4) RGBA
    # etcpak 0.9.x takes RGBA rows (older docs said BGRA; test_nvtex checks the channel order);
    # encode the changed blocks as one 4 px wide, n*4 rows tall strip
    strip = np.ascontiguousarray(tiles.reshape(-1, 4, 4))  # (n*4 rows, 4 px, 4)
    enc = np.frombuffer(etcpak.compress_bc7(strip.tobytes(), 4, strip.shape[0]), np.uint8).reshape(-1, 16)
    flat = np.frombuffer(out, np.uint8).copy()
    flat[idx[ys, xs]] = enc
    return bytes(flat.tobytes())


def _dds(t):
    """Uncompressed linear DDS page (32-bit BGRA or 8-bit single channel): (header dict, pixel offset, bytes/px)."""
    assert t[:4] == b'DDS ', t[:4]
    h, w = struct.unpack_from('<2I', t, 12)
    pf_flags, _, bits = struct.unpack_from('<3I', t, 80)
    assert bits in (32, 8) and not pf_flags & 4, f'DDS pf flags {pf_flags:#x} bits {bits}'
    return dict(fmt=f'dds{bits}', w=w, h=h, mips=1, off=128), 128, bits // 8


def page_header(t):
    return _dds(t)[0] if t[:4] == b'DDS ' else header(t)


def page_rgba(t):
    """RGBA mip-0 pixels of a '.tex' or uncompressed DDS page."""
    if t[:4] != b'DDS ':
        return to_rgba(t)
    hd, off, bpp = _dds(t)
    a = np.frombuffer(t, np.uint8, hd['w'] * hd['h'] * bpp, off).reshape(hd['h'], hd['w'], bpp)
    if bpp == 1:
        return np.dstack([a, a, a, np.full_like(a, 255)])
    return a[..., [2, 1, 0, 3]].copy()


def page_put(t, rgba, orig=None):
    """Page bytes with mip-0 replaced ('.tex' via put_rgba; DDS 32-bit BGRA rewritten in place)."""
    if t[:4] != b'DDS ':
        return put_rgba(t, rgba, orig)
    hd, off, bpp = _dds(t)
    assert bpp == 4, 'only 32-bit DDS pages are writable'
    px = np.ascontiguousarray(rgba[..., [2, 1, 0, 3]], np.uint8).tobytes()
    return t[:off] + px + t[off + len(px):]


def pool_replace(b, pages):
    """Pool bytes with page i replaced by pages[i] (None = keep). Sizes must match: offsets/tables never move."""
    out = bytearray(b)
    for (o, s), new in zip(pool_pages(b), pages):
        if new is not None:
            assert len(new) == s, (len(new), s)
            out[o:o + s] = new
    return bytes(out)


def pool_pages(b):
    """[(offset, size)] of '.tex' pages: TXPL pool or a single standalone page."""
    if b[:4] != b'TXPL':
        return [(0, len(b))]
    res, k = [], 0
    while True:
        off, size = struct.unpack_from('<2I', b, 0x0c + 8 * k)
        if size == 0:
            return res
        res.append((off, size))
        k += 1


def _load(path):
    b = open(path, 'rb').read()
    if b[:4] == b'LZLR':
        import lzlr
        b = lzlr.decompress(b)[0]
    return b


def main():
    cmd = sys.argv[1]
    if cmd == 'png':
        from PIL import Image
        b = _load(sys.argv[2])
        for i, (o, s) in enumerate(pool_pages(b)):
            Image.fromarray(page_rgba(b[o:o + s]), 'RGBA').save(f'{sys.argv[3]}_{i}.png')
    elif cmd == 'test':
        bad = 0
        for f in sys.argv[2:]:
            b = _load(f)
            for i, (o, s) in enumerate(pool_pages(b)):
                t = b[o:o + s]
                rgba = page_rgba(t)
                same = page_put(t, rgba, rgba) == t if page_header(t)['fmt'] in (37, 77, 'dds32') else None
                bad += same is False
                hd = page_header(t)
                print(f'{f}\tpage={i}\t{hd["w"]}x{hd["h"]}\tfmt={hd["fmt"]}\tnoop_identical={same}')
        sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
