"""ext0.py - AirVelocity engine `EXT0` raster (`*.ext`, usually gzip `*.ext.gz`) <-> PNG (shared tool).

  python -I ext0.py info   <file.ext[.gz]>
  python -I ext0.py topng  <file.ext[.gz]> <out.png>
  python -I ext0.py frompng <orig.ext[.gz]> <in.png> <out.ext[.gz]>   same header, size must match; gzip if out ends .gz
  python -I ext0.py selftest

Layout: 0x100-byte header {b'EXT0', u32 0, u32 0, u32 w, u32 h, u32 w, u32 h, i32 -9999, i32 -9999, u32 32, zero...},
then w*h*4 bytes BGRA (byte order B,G,R,A; verified visually: skin tones / blue UI theme), top row first. Asserted: total size == 0x100 + w*h*4, bpp 32. Header bytes are kept verbatim.
gzip output keeps the original member header (flags, mtime, FNAME such as `title_mes.ext`) via gzip_like(); only the
deflate stream, CRC32 and ISIZE change. Also used for font/font_00.ttf.gz.
"""
import gzip
import struct
import sys

sys.path.insert(0, r'E:\NSW\_tools\python')
HDR = 0x100


def load(path):
    d = open(path, 'rb').read()
    return gzip.decompress(d) if d[:2] == b'\x1f\x8b' else d


def parse(d):
    assert d[:4] == b'EXT0', 'not EXT0'
    w, h = struct.unpack_from('<II', d, 12)
    bpp = struct.unpack_from('<I', d, 36)[0]
    assert bpp == 32 and len(d) == HDR + w * h * 4, (w, h, bpp, len(d))
    return w, h


def gzip_like(orig_gz, payload):
    """payload gzipped with the original member's header bytes (ID..FNAME/FCOMMENT/FEXTRA); FHCRC is not supported."""
    import struct as st
    import zlib
    assert orig_gz[:3] == b'\x1f\x8b\x08', 'not gzip'
    flg, i = orig_gz[3], 10
    assert not flg & 0x02, 'FHCRC unsupported'
    if flg & 0x04:
        i += 2 + st.unpack_from('<H', orig_gz, i)[0]
    for bit in (0x08, 0x10):
        if flg & bit:
            i = orig_gz.index(b'\0', i) + 1
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    out = orig_gz[:i] + co.compress(payload) + co.flush() + st.pack('<II', zlib.crc32(payload), len(payload) & 0xFFFFFFFF)
    assert gzip.decompress(out) == payload
    return out


def topng(src, out):
    from PIL import Image
    d = load(src)
    w, h = parse(d)
    Image.frombytes('RGBA', (w, h), d[HDR:], 'raw', 'BGRA').save(out)
    return w, h


def frompng(orig, png, out):
    from PIL import Image
    d = load(orig)
    w, h = parse(d)
    im = Image.open(png).convert('RGBA')
    assert im.size == (w, h), f'size {im.size} != {(w, h)}'
    nd = d[:HDR] + im.tobytes('raw', 'BGRA')
    parse(nd)
    od = open(orig, 'rb').read()
    gz = gzip_like(od, nd) if od[:2] == b'\x1f\x8b' else gzip.compress(nd, mtime=0)
    open(out, 'wb').write(gz if out.endswith('.gz') else nd)


def selftest():
    import os, tempfile
    from PIL import Image
    w, h = 3, 2
    hdr = b'EXT0' + struct.pack('<IIIIIIiiI', 0, 0, w, h, w, h, -9999, -9999, 32)
    hdr += b'\0' * (HDR - len(hdr))
    px = bytes(range(w * h * 4))
    d = hdr + px
    assert parse(d) == (w, h)
    with tempfile.TemporaryDirectory() as t:
        src, png, out = (os.path.join(t, n) for n in ('a.ext.gz', 'a.png', 'b.ext.gz'))
        open(src, 'wb').write(gzip.compress(d))
        topng(src, png)
        assert Image.open(png).tobytes('raw', 'BGRA') == px and Image.open(png).getpixel((0, 0)) == (2, 1, 0, 3)
        frompng(src, png, out)
        assert load(out) == d
        named = gzip_like(b'\x1f\x8b\x08\x08\x01\x02\x03\x04\0\x0aa.ext\0' + gzip.compress(d)[10:], d)
        assert named[:16] == b'\x1f\x8b\x08\x08\x01\x02\x03\x04\0\x0aa.ext\0' and gzip.decompress(named) == d
    for bad in (d[:-1], b'EXT1' + d[4:]):
        try:
            parse(bad)
            raise SystemExit('selftest: accepted bad EXT0')
        except AssertionError:
            pass
    print('ext0 selftest OK')
    return 0


if __name__ == '__main__':
    a = sys.argv[1:]
    if a == ['selftest']:
        sys.exit(selftest())
    if a[:1] == ['info']:
        print(parse(load(a[1])))
    elif a[:1] == ['topng']:
        print(topng(a[1], a[2]))
    elif a[:1] == ['frompng']:
        frompng(a[1], a[2], a[3])
    else:
        sys.exit(__doc__)
