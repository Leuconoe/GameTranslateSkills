#!/usr/bin/env python3
"""tid_image.py - Compile Heart / Idea Factory / Otomate '.tid' textures (GameTranslateSkills shared tool).

Header (0x80 B, little endian): 'TID' + flag byte, +0x04 file size, +0x08 header size (0x80), +0x20 name[32],
  +0x44 width, +0x48 height, +0x4C bpp (raw only), +0x58 data size, +0x5C data offset, +0x60 compression id,
  +0x64 fourcc ('DXT1' / 'DXT3' / 'DXT5'; zero = raw 32 bpp).
Pixel data is stored linearly (row-major 4x4 blocks for DXT; the Switch builds checked so far are not block-linear:
data size == w*h*bpp exactly). Raw 32 bpp is read as RGBA, or BGRA when flag bit 0x02 is clear. The flag does not
always tell: Variable Barricade SYSTEM/GLOBAL/MENU.tid (flag 0x82) stores ARGB, so `--order rgba|bgra|argb|abgr`
(or order= in to_rgba/put_rgba) overrides; check a known-coloured sprite after decoding a new raw TID.

  python -I tid_image.py info <file.tid...>
  python -I tid_image.py png  <file.tid> <out.png>
  python -I tid_image.py put  <file.tid> <edited.png> <out.tid>   only 4x4 blocks whose pixels differ from the
                                                                  decoded source are re-encoded (DXT1/DXT5 via etcpak);
                                                                  header and every untouched block stay byte-identical
  python -I tid_image.py scan <container...>                      TIDs embedded in a container (e.g. Otomate .CL3)
                                                                  printed as file@offset; info/png/put accept
                                                                  file@offset and keep every other byte identical
  python -I tid_image.py selftest
  (png/put take an optional trailing `--order <byte order>` for raw TIDs)
Needs numpy, texture2ddecoder (decode), etcpak (encode), Pillow (png); $GT_PYLIB (default E:\\NSW\\_tools\\python)
is a fallback import path for them.
"""
import os
import struct
import sys

import numpy as np

_PYLIB = os.environ.get('GT_PYLIB', r'E:\NSW\_tools\python')
if os.path.isdir(_PYLIB) and _PYLIB not in sys.path:
    sys.path.append(_PYLIB)  # fallback only: installed packages win

BPB = {b'DXT1': 8, b'DXT3': 16, b'DXT5': 16}
ORDER = {'rgba': [0, 1, 2, 3], 'bgra': [2, 1, 0, 3], 'argb': [1, 2, 3, 0], 'abgr': [3, 2, 1, 0]}  # stored -> RGBA


def _order(hd, bgra, order):
    if order:
        return order
    return 'bgra' if (bgra if bgra is not None else not hd['flag'] & 2) else 'rgba'


def header(b):
    assert b[:3] == b'TID', b[:4]
    w, h, bpp = struct.unpack_from('<3I', b, 0x44)
    size, off = struct.unpack_from('<2I', b, 0x58)
    fcc = bytes(b[0x64:0x68])
    fmt = fcc if fcc in BPB else 'raw'
    if fmt == 'raw':
        assert bpp == 32, f'raw bpp {bpp} unsupported'
        need = w * h * 4
    else:
        need = -(-w // 4) * -(-h // 4) * BPB[fmt]
    assert size == need and off + size <= len(b), f'data size {size} != {need} (block-linear or mips?)'
    nm = bytes(b[0x20:0x40]).split(b'\0')[0]
    try:
        nm = nm.decode()
    except UnicodeDecodeError:  # Sullyland GAME TIDs carry cp932 names
        nm = nm.decode('cp932', 'replace')
    return dict(flag=b[3], w=w, h=h, fmt=fmt, off=off, size=size, name=nm)


def alpha_pos(b):
    """raw TID: stored byte position (0-3) that looks like alpha (clearly the most values in {0, 255}), else None.
    A heuristic for a wrong byte order (e.g. ARGB read as RGBA); it cannot tell R/B swaps apart."""
    hd = header(b)
    if hd['fmt'] != 'raw':
        return None
    a = np.frombuffer(bytes(b[hd['off']:hd['off'] + hd['size']]), np.uint8).reshape(-1, 4)
    e = (a == 0) | (a == 255)
    e = e[~e.all(1)]  # pixels made only of 0/255 bytes (empty, white, black) say nothing about the order
    if not len(e):
        return None
    f = e.mean(0)
    k = int(f.argmax())
    return k if f[k] >= 0.6 and f[k] - np.sort(f)[-2] >= 0.3 else None


def to_rgba(b, bgra=None, order=None):
    hd = header(b)
    w, h, o = hd['w'], hd['h'], hd['off']
    d = bytes(b[o:o + hd['size']])
    if hd['fmt'] == 'raw':
        a = np.frombuffer(d, np.uint8).reshape(h, w, 4)
        return a[..., ORDER[_order(hd, bgra, order)]].copy()
    import texture2ddecoder
    wb, hb = -(-w // 4), -(-h // 4)
    fn = {b'DXT1': texture2ddecoder.decode_bc1, b'DXT5': texture2ddecoder.decode_bc3}.get(hd['fmt'])
    assert fn, f'decode not supported for {hd["fmt"]}'
    a = np.frombuffer(fn(d, wb * 4, hb * 4), np.uint8).reshape(hb * 4, wb * 4, 4)[..., [2, 1, 0, 3]]
    return a[:h, :w].copy()


def put_rgba(b, rgba, orig=None, bgra=None, order=None):
    """new file bytes with the pixels replaced; DXT: only changed 4x4 blocks are re-encoded."""
    hd = header(b)
    w, h, o = hd['w'], hd['h'], hd['off']
    rgba = np.ascontiguousarray(rgba, np.uint8)
    assert rgba.shape == (h, w, 4), (rgba.shape, (h, w))
    out = bytearray(b)
    if hd['fmt'] == 'raw':
        a = rgba[..., np.argsort(ORDER[_order(hd, bgra, order)])]
        out[o:o + hd['size']] = np.ascontiguousarray(a).tobytes()
        return bytes(out)
    import etcpak
    enc_fn = {b'DXT1': etcpak.compress_bc1, b'DXT5': etcpak.compress_bc3}.get(hd['fmt'])
    assert enc_fn, f'encode not supported for {hd["fmt"]}'
    bpb = BPB[hd['fmt']]
    if orig is None:
        orig = to_rgba(b)
    wb, hb = -(-w // 4), -(-h // 4)
    diff = np.zeros((hb * 4, wb * 4), bool)
    diff[:h, :w] = (rgba != orig).any(2)
    ch = diff.reshape(hb, 4, wb, 4).any((1, 3))
    if not ch.any():
        return bytes(b)
    full = np.zeros((hb * 4, wb * 4, 4), np.uint8)
    full[:h, :w] = rgba
    ys, xs = np.nonzero(ch)
    tiles = full.reshape(hb, 4, wb, 4, 4).transpose(0, 2, 1, 3, 4)[ys, xs]  # (n, 4, 4, 4) RGBA
    strip = np.ascontiguousarray(tiles.reshape(-1, 4, 4))  # one 4 px wide column of the changed blocks
    enc = np.frombuffer(enc_fn(strip.tobytes(), 4, strip.shape[0]), np.uint8).reshape(-1, bpb).copy()
    blk = np.frombuffer(bytes(out[o:o + hd['size']]), np.uint8).reshape(hb, wb, bpb).copy()
    # a new block whose pixels equal some untouched original block's decode reuses that block's bytes: flat
    # backgrounds restored by an erase then match their neighbours exactly (a fresh encode can drift by one
    # RGB565 step, which shows as a faint ghost of the erased glyph's block footprint)
    ofull = np.zeros((hb * 4, wb * 4, 4), np.uint8)
    ofull[:h, :w] = orig
    otiles = ofull.reshape(hb, 4, wb, 4, 4).transpose(0, 2, 1, 3, 4)
    keep = ~ch
    lut = dict(zip(map(bytes, otiles[keep].reshape(-1, 64)), map(bytes, blk[keep])))
    for i, t in enumerate(tiles.reshape(-1, 64)):
        hit = lut.get(bytes(t))
        if hit is not None:
            enc[i] = np.frombuffer(hit, np.uint8)
    blk[ys, xs] = enc
    out[o:o + hd['size']] = blk.tobytes()
    return bytes(out)


def _make(w, h, fmt, rgba=None):
    """synthetic TID (selftest)."""
    hdr = bytearray(0x80)
    hdr[:4] = b'TID' + bytes([0x90 if fmt != 'raw' else 0x82])
    size = w * h * 4 if fmt == 'raw' else -(-w // 4) * -(-h // 4) * BPB[fmt]
    struct.pack_into('<3I', hdr, 4, 0x80 + size, 0x80, 1)
    hdr[0x20:0x28] = b'test.tid'
    struct.pack_into('<4I', hdr, 0x40, 0x60, w, h, 32 if fmt == 'raw' else 0)
    struct.pack_into('<2I', hdr, 0x58, size, 0x80)
    if fmt != 'raw':
        struct.pack_into('<I', hdr, 0x60, 4)
        hdr[0x64:0x68] = fmt
    b = bytes(hdr) + bytes(size)
    if rgba is not None:
        if fmt == 'raw':
            return put_rgba(b, rgba)
        import etcpak
        enc = {b'DXT1': etcpak.compress_bc1, b'DXT5': etcpak.compress_bc3}[fmt]
        ws, hs = -(-w // 4) * 4, -(-h // 4) * 4
        full = np.zeros((hs, ws, 4), np.uint8)
        full[:h, :w] = rgba
        # etcpak emits blocks row-major for a full image
        b = bytes(hdr) + enc(np.ascontiguousarray(full).tobytes(), ws, hs)
    return b


def selftest():
    rng = np.random.default_rng(1)
    for fmt in (b'DXT5', b'DXT1', 'raw'):
        w, h = 64, 32
        img = np.zeros((h, w, 4), np.uint8)
        img[..., 0], img[..., 1], img[..., 2], img[..., 3] = 200, 40, 10, 255  # red: channel order check
        img[:, 32:] = (10, 40, 200, 255)
        b = _make(w, h, fmt, img)
        a = to_rgba(b)
        assert a.shape == (h, w, 4) and abs(int(a[5, 5, 0]) - 200) < 12 and abs(int(a[5, 40, 2]) - 200) < 12, (fmt, a[5, 5])
        e = a.copy()
        e[4:8, 8:12] = (255, 255, 255, 255)  # one block changed
        nb = put_rgba(b, e)
        assert len(nb) == len(b) and nb[:0x80] == b[:0x80]
        r = to_rgba(nb)
        assert (r[4:8, 8:12, :3] > 240).all(), fmt
        if fmt != 'raw':
            hd = header(b)
            bpb = BPB[fmt]
            ob = np.frombuffer(b[0x80:], np.uint8).reshape(h // 4, w // 4, bpb)
            nbk = np.frombuffer(nb[0x80:], np.uint8).reshape(h // 4, w // 4, bpb)
            chg = (ob != nbk).any(2)
            assert chg.sum() == 1 and chg[1, 2], (fmt, np.argwhere(chg))
            assert put_rgba(b, a) == b and hd['fmt'] == fmt
            e2 = a.copy()
            e2[4:8, 8:12] = a[4:8, 40:44]  # block (1,2) := the pixels of untouched block (1,10)
            nb2 = put_rgba(b, e2)
            nk = np.frombuffer(nb2[0x80:], np.uint8).reshape(h // 4, w // 4, bpb)
            assert (nk[1, 2] == ob[1, 10]).all(), 'identical block must reuse the original bytes'
        else:
            assert np.array_equal(r, e)
            for od in ORDER:  # explicit byte order round-trips and decodes the stored bytes in that order
                ob_ = put_rgba(b, e, order=od)
                assert np.array_equal(to_rgba(ob_, order=od), e), od
            argb = put_rgba(b, e, order='argb')
            assert list(argb[0x80:0x84]) == [255, 200, 40, 10], list(argb[0x80:0x84])  # A,R,G,B of the red pixel
            assert alpha_pos(nb) == 3 and alpha_pos(argb) == 0 and alpha_pos(_make(4, 4, 'raw')) is None
    # embedded TIDs: a container holding two textures behind a junk prefix
    t1, t2 = _make(8, 8, b'DXT5', np.full((8, 8, 4), 255, np.uint8)), _make(4, 4, 'raw', np.zeros((4, 4, 4), np.uint8))
    cont = b'CL3L' + bytes(12) + t1 + b'TIDx' + t2
    assert scan(cont) == [16, 16 + len(t1) + 4], scan(cont)
    assert _split('a@b@123') == ('a@b', 123) and _split('x.tid') == ('x.tid', 0)
    try:
        header(b'TID\x90' + bytes(0x7c))
    except AssertionError:
        pass
    else:
        raise AssertionError('empty header accepted')
    _ = rng
    print('tid_image selftest OK')


def scan(b):
    """offsets of every parseable TID embedded in a container (e.g. Otomate CL3 'CL3L' FILE_COLLECTION)."""
    res, o = [], b.find(b'TID')
    while o >= 0:
        try:
            header(memoryview(b)[o:])
            res.append(o)
        except (AssertionError, struct.error):
            pass
        o = b.find(b'TID', o + 1)
    return res


def _split(p):
    """'file' -> (file, 0); 'file@1234' -> (file, 1234): a TID embedded at a byte offset (see `scan`)."""
    f, _, o = p.rpartition('@') if '@' in p and p.rpartition('@')[2].isdigit() else (p, '', '0')
    return f, int(o)


def main(a):
    if not a or a[0] == 'selftest':
        return selftest()
    if a[0] == 'info':
        for f in a[1:]:
            f, o = _split(f)
            print(f, o, header(open(f, 'rb').read()[o:]))
        return
    if a[0] == 'scan':  # scan <container...>: embedded TIDs as file@offset
        for f in a[1:]:
            b = open(f, 'rb').read()
            for o in scan(b):
                hd = header(b[o:])
                print(f'{f}@{o}\t{hd["w"]}x{hd["h"]}\t{hd["fmt"]}\t{hd["name"]}')
        return
    from PIL import Image
    order = None
    if '--order' in a:
        i = a.index('--order')
        order, a = a[i + 1], a[:i] + a[i + 2:]
        assert order in ORDER, order
    if a[0] == 'png':
        f, o = _split(a[1])
        Image.fromarray(to_rgba(open(f, 'rb').read()[o:], order=order), 'RGBA').save(a[2])
    elif a[0] == 'put':  # put <file[@off]> <png> <out>: container bytes outside that TID stay identical
        f, o = _split(a[1])
        b = open(f, 'rb').read()
        nb = b[:o] + put_rgba(b[o:], np.array(Image.open(a[2]).convert('RGBA')), order=order)
        assert len(nb) == len(b)
        open(a[3], 'xb').write(nb)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
