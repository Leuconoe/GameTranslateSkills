#!/usr/bin/env python3
"""tlg.py - KiriKiri TLG5 image codec (pixel-exact round trip) + uipsd `*.pbd` layout reader.

  python -I tlg.py decode <in.tlg> <out.png>
  python -I tlg.py encode <in.png> <out.tlg> [--like <orig.tlg>] [--colors 3|4] [--block-height N]
        --like copies colours, block height and a TLG0.0 `sds` wrapper (its tag chunk) from the original
  python -I tlg.py roundtrip <in.tlg> ...   decode -> encode -> decode must be pixel-identical; prints sizes
  python -I tlg.py pbd <x.pbd> ...          uipsd layout parts -> TSV (pack/bg storage rect per ui state), for
                                            locating a label inside a `*__pack.tlg` sheet
  python -I tlg.py selftest

TLG5 (krkr tvpgl TLG5): "TLG5.0\\0raw\\x1a", colours u8 (3|4), width, height, block height (u32 LE), u32 size per
block, then per block per channel: mark u8 (0 = LZSS, else stored), size u32, data. One 4096-byte LZSS ring (zero
filled, r = 0) is shared by every LZSS record in the file; stored records do not touch it. Planes B,G,R,A get
b -= g, r -= g, then horizontal and vertical deltas. TLG6 is not supported (decode refuses it).
The encoder is greedy LZSS over the whole 4096-byte ring (longest match, closest on ties, length 3..273), so output
is close to krkr's own encoder; a record that does not shrink is stored raw.
"""
import struct
import sys

import numpy as np
from PIL import Image

MAGIC = b'TLG5.0\x00raw\x1a'
SDS = b'TLG0.0\x00sds\x1a'
RING, MAXLEN = 4096, 18 + 255


def lzss_decode(data, n, text, r):
    out = bytearray(n)
    o = i = flags = 0
    ln = len(data)
    while i < ln:
        flags >>= 1
        if not flags & 256:
            flags = data[i] | 0xff00
            i += 1
        if flags & 1:
            mpos = data[i] | ((data[i + 1] & 0xf) << 8)
            mlen = (data[i + 1] >> 4) + 3
            i += 2
            if mlen == 18:
                mlen += data[i]
                i += 1
            for _ in range(mlen):
                c = text[mpos]
                out[o] = text[r] = c
                o += 1
                r = (r + 1) & 4095
                mpos = (mpos + 1) & 4095
        else:
            out[o] = text[r] = data[i]
            i += 1
            o += 1
            r = (r + 1) & 4095
    return bytes(out[:o]), r


def lzss_encode(hist, start):
    """encode hist[start:] against the ring. hist = 4096 zero bytes (the initial ring) + every byte written to the
    ring so far, so ring position of hist index k is k & 4095. Greedy: longest match within the last 4095 bytes."""
    out = bytearray()
    end = len(hist)
    cur = start
    flagpos, bit = 0, 8
    while cur < end:
        if bit == 8:
            flagpos = len(out)
            out.append(0)
            bit = 0
        maxl = min(MAXLEN, end - cur)
        best, bpos = 0, -1
        if maxl >= 3:
            lo, need = cur - (RING - 1), 3
            while need <= maxl:
                p = hist.rfind(hist[cur:cur + need], lo, cur + need - 1)
                if p < 0:
                    break
                n = need
                while n < maxl and hist[p + n] == hist[cur + n]:
                    n += 1
                best, bpos, need = n, p, n + 1
        if best >= 3:
            mpos = bpos & 4095
            out[flagpos] |= 1 << bit
            if best >= 18:
                out += bytes((mpos & 0xff, (mpos >> 8) | 0xf0, best - 18))
            else:
                out += bytes((mpos & 0xff, (mpos >> 8) | ((best - 3) << 4)))
            cur += best
        else:
            out.append(hist[cur])
            cur += 1
        bit += 1
    return bytes(out)


def unwrap(d, path='<bytes>'):
    """(TLG5 bytes, sds tail or None): TLG0.0 sds = magic + u32 raw length + raw TLG + tag chunks"""
    if d.startswith(SDS):
        n = struct.unpack_from('<I', d, 11)[0]
        return d[15:15 + n], d[15 + n:]
    if d.startswith(b'TLG6.0'):
        raise SystemExit(f'TLG6 not supported: {path}')
    if not d.startswith(MAGIC):
        raise SystemExit(f'not TLG5: {path} {d[:11]!r}')
    return d, None


def decode_bytes(d, path='<bytes>'):
    """-> (rgba top-down, colours, block height, sds tail or None)"""
    d, tail = unwrap(d, path)
    colors = d[11]
    w, h, bh = struct.unpack_from('<III', d, 12)
    p = 24 + 4 * ((h - 1) // bh + 1)
    text, r = bytearray(RING), 0
    planes = np.zeros((colors, h, w), np.uint8)
    for y0 in range(0, h, bh):
        rows = min(bh, h - y0)
        for c in range(colors):
            mark, size = d[p], struct.unpack_from('<I', d, p + 1)[0]
            chunk = d[p + 5:p + 5 + size]
            p += 5 + size
            raw = lzss_decode(chunk, bh * w, text, r) if mark == 0 else (chunk, r)
            raw, r = raw
            planes[c, y0:y0 + rows] = np.frombuffer(raw[:rows * w], np.uint8).reshape(rows, w)
    pl = planes.astype(np.int64)
    pl[0] += pl[1]
    pl[2] += pl[1]
    bgra = (np.cumsum(np.cumsum(pl, axis=2), axis=1) & 0xff).astype(np.uint8)
    rgba = np.empty((h, w, 4), np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = bgra[2], bgra[1], bgra[0]
    rgba[..., 3] = bgra[3] if colors == 4 else 255
    return rgba, colors, bh, tail


def encode(rgba, colors=4, bh=4, tail=None):
    """top-down RGBA -> TLG5 bytes (wrapped in TLG0.0 sds with `tail` tag chunks when tail is not None)"""
    assert colors in (3, 4), colors
    if colors == 3:
        assert (rgba[..., 3] == 255).all(), 'colours=3 cannot store transparency; use --colors 4'
    h, w = rgba.shape[:2]
    pl = np.stack([rgba[..., 2], rgba[..., 1], rgba[..., 0], rgba[..., 3]])[:colors].astype(np.int16)
    pl = np.diff(np.diff(pl, axis=1, prepend=0), axis=2, prepend=0)
    pl[0] -= pl[1]
    pl[2] -= pl[1]
    pl = (pl & 0xff).astype(np.uint8)
    hist = bytearray(RING)
    blocks = []
    for y0 in range(0, h, bh):
        blk = bytearray()
        for c in range(colors):
            raw = pl[c, y0:y0 + bh].tobytes()
            start = len(hist)
            hist += raw
            comp = lzss_encode(hist, start)
            if len(comp) < len(raw):
                blk += b'\x00' + struct.pack('<I', len(comp)) + comp
            else:  # stored records never enter the ring
                del hist[start:]
                blk += b'\x01' + struct.pack('<I', len(raw)) + raw
        blocks.append(bytes(blk))
    out = MAGIC + bytes([colors]) + struct.pack('<III', w, h, bh) + \
        b''.join(struct.pack('<I', len(b)) for b in blocks) + b''.join(blocks)
    return out if tail is None else SDS + struct.pack('<I', len(out)) + out + tail


def roundtrip(path):
    d = open(path, 'rb').read()
    a, colors, bh, tail = decode_bytes(d, path)
    enc = encode(a, colors, bh, tail)
    ok = np.array_equal(a, decode_bytes(enc)[0])
    print(f'{"ok  " if ok else "FAIL"} {path} {a.shape[1]}x{a.shape[0]} colors={colors} bh={bh} sds={tail is not None} '
          f'orig={len(d)} reenc={len(enc)} ratio={len(enc) / max(1, len(d)):.3f}', flush=True)
    return ok


def pbd_load(path):
    """krkr binary dict 'TJS/ns0' (uipsd *.pbd): tag u8 + 1 pad byte; 0 void, 2 str, 4 int64, 5 double,
    0x81 array(u32 n), 0xc1 dict(u32 n; keys = u32 len + UTF-16LE)"""
    d = open(path, 'rb').read()
    if not d.startswith(b'TJS/ns0\x00'):
        raise SystemExit(f'not TJS/ns0: {path}')
    pos = 16

    def s():
        nonlocal pos
        n = struct.unpack_from('<I', d, pos)[0]
        v = d[pos + 4:pos + 4 + 2 * n].decode('utf-16le')
        pos += 4 + 2 * n
        return v

    def val():
        nonlocal pos
        t = d[pos]
        if t == 0:
            pos += 2
            return None
        if t == 2:
            pos += 2
            return s()
        if t in (4, 5):
            v = struct.unpack_from('<q' if t == 4 else '<d', d, pos + 2)[0]
            pos += 10
            return v
        if t in (0x81, 0xc1):
            n = struct.unpack_from('<I', d, pos + 2)[0]
            pos += 6
            return [val() for _ in range(n)] if t == 0x81 else {s(): val() for _ in range(n)}
        raise SystemExit(f'pbd: unknown tag {t:#x} at {pos:#x} in {path}')

    return val()


def pbd_parts(path):
    """rows: name, class, state, storage, cx, cy, cw, ch, x, y (one per ui state that reads a pack/bg storage)"""
    res = pbd_load(path).get('result', {})
    for name, p in sorted(res.items()):
        for st, u in sorted((p.get('uistates') or {}).items()):
            if isinstance(u, dict) and u.get('storage'):
                yield (name, p.get('class'), st, u['storage'], u.get('cx', 0), u.get('cy', 0),
                       u.get('cw', u.get('w')), u.get('ch', u.get('h')), p.get('x'), p.get('y'))
        if p.get('storage'):
            yield (name, p.get('class'), '-', p['storage'], p.get('storagex', 0), p.get('storagey', 0),
                   p.get('width'), p.get('height'), p.get('x'), p.get('y'))


def selftest():
    rng = np.random.default_rng(1)
    gy, gx = np.mgrid[0:61, 0:77]
    a = np.dstack([gx * 3, gy * 4, (gx + gy) * 2, np.full_like(gx, 255)]).astype(np.uint8)
    a[5:30, 3:50] = rng.integers(0, 256, (25, 47, 4), dtype=np.uint8)  # noise: stored records
    a[40:50, 10:70, 3] = 0  # transparent band
    a[52:58] = np.tile(a[52:53, :8], (6, 10, 1))[:, :77]  # repeats: far matches
    for colors, bh in ((3, 4), (4, 4), (4, 7)):
        x = a.copy()
        if colors == 3:
            x[..., 3] = 255
        enc = encode(x, colors, bh)
        y, c2, b2, tail = decode_bytes(enc)
        assert (c2, b2, tail) == (colors, bh, None) and np.array_equal(x, y), (colors, bh)
    # sds wrapper and its tag chunk survive; long runs use the 273-byte match
    tag = b'TAG\x00\x05\x00\x00\x00hello'
    enc = encode(a, 4, 4, tag)
    y, _, _, tail = decode_bytes(enc)
    assert enc.startswith(SDS) and tail == tag and np.array_equal(a, y)
    flat = np.zeros((8, 600, 4), np.uint8)
    flat[..., 3] = 255
    assert len(encode(flat, 4, 8)) < 320 and np.array_equal(decode_bytes(encode(flat, 4, 8))[0], flat)
    # LZSS: matches reach back across records through the shared ring, and beat runs-only on repeated content
    hist = bytearray(RING) + bytes(range(256)) * 3
    comp = lzss_encode(hist, RING)
    assert len(comp) < 300 and lzss_decode(comp, 768, bytearray(RING), 0)[0] == bytes(range(256)) * 3
    print('tlg selftest ok')
    return 0


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    cmd, args = argv[0], argv[1:]
    if cmd == 'selftest':
        return selftest()
    if cmd == 'pbd':
        print('pbd\tname\tclass\tstate\tstorage\tcx\tcy\tcw\tch\tx\ty')
        for f in args:
            for row in pbd_parts(f):
                print('\t'.join([f.replace('\\', '/').rsplit('/', 1)[-1]] + [str(c) for c in row]))
    elif cmd == 'decode':
        Image.fromarray(decode_bytes(open(args[0], 'rb').read(), args[0])[0], 'RGBA').save(args[1])
    elif cmd == 'encode':
        colors, bh, tail = 4, 4, None
        if '--like' in args:
            _, colors, bh, tail = decode_bytes(open(args[args.index('--like') + 1], 'rb').read())
        if '--colors' in args:
            colors = int(args[args.index('--colors') + 1])
        if '--block-height' in args:
            bh = int(args[args.index('--block-height') + 1])
        data = encode(np.asarray(Image.open(args[0]).convert('RGBA')), colors, bh, tail)
        assert np.array_equal(decode_bytes(data)[0], np.asarray(Image.open(args[0]).convert('RGBA'))), 'round trip'
        with open(args[1] + '.tmp', 'wb') as h:
            h.write(data)
        import os
        os.replace(args[1] + '.tmp', args[1])
        print(f'{args[1]} bytes={len(data)} colors={colors} bh={bh} sds={tail is not None}')
    elif cmd == 'roundtrip':
        return 0 if all([roundtrip(p) for p in args]) else 1
    else:
        raise SystemExit(__doc__)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
