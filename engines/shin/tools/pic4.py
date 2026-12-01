# pic4.py — Shin ADV picture container PIC4 (v3): decode to RGBA and re-encode edited pictures.
#   python pic4.py test
#   python pic4.py decode <in.pic> <out.png>
#   python pic4.py encode <orig.pic> <edited.png> <out.pic>   (same picture size; verifies by re-decoding)
#
# Layout (little endian), verified on a full staff-roll picture (277 chunks):
#   header 0x24 B: 'PIC4', ver u32 (3), file_size u32, origin_x,origin_y,w,h u16, ? u32, chunk_count u32, pic_id u32,
#                  ? u32
#   chunk table @0x24: chunk_count x (x u16, y u16, offset u32, size u32). Chunks are 16-aligned, the file ends right
#                  after the last chunk. Chunk pixel (i,j) = picture (x-1+i, y-1+j): a 1 px filter border surrounds
#                  the inner area, inner areas of different chunks never overlap.
#   chunk: flags u16 (2), opaque_n u16, transparent_n u16, pad_words u16, 0 u32, w u16, h u16, lz_size u32,
#          (opaque_n + transparent_n) x (x0,y0,x1,y1 u16) draw rects in INNER coordinates (opaque rects hold only
#          alpha 255 and are drawn without blending; the engine draws nothing outside the rects),
#          pad_words x u16 0 so the data starts 16-aligned, then shin LZ77 data
#          (flag byte LSB first, 1 = u16 BE backref: low 12 bits = distance-1, top 4 bits = length-3) of
#          palette 256 x RGBA + index plane h x stride + alpha plane h x stride, stride = align4(w).
#          flags 3 (opaque backgrounds): no alpha plane, alpha from the palette. lz_size 0: data stored raw.
#          The encoder writes flags-2 chunks (alpha plane) only.
# Encoding keeps every chunk outside the edited rows byte-identical and re-tiles the edited row bands into new
# chunks (inner <= 252 x 124 like the original encoder), so new strokes outside the old chunk footprints render.
import struct
import sys

import numpy as np

GRID = 4                 # rect grid seen in the original data
TILE_W, TILE_H = 252, 124  # largest inner chunk size seen in the original data


def lz_dec(src):
    o = bytearray()
    i, n = 0, len(src)
    while i < n:
        f = src[i]
        i += 1
        for b in range(8):
            if i >= n:
                break
            if f >> b & 1:
                v = src[i] << 8 | src[i + 1]
                i += 2
                dist, ln = (v & 0xFFF) + 1, (v >> 12) + 3
                s = len(o) - dist
                for k in range(ln):
                    o.append(o[s + k])
            else:
                o.append(src[i])
                i += 1
    return bytes(o)


def lz_enc(data):
    """Greedy LZ77 with a hash chain (window 4096, length 3..18); output decodes with lz_dec."""
    out = bytearray()
    n = len(data)
    head, prev = {}, [0] * n
    i, flag_pos, bit = 0, -1, 8
    while i < n:
        if bit == 8:
            flag_pos = len(out)
            out.append(0)
            bit = 0
        best_len, best_d = 0, 0
        if i + 3 <= n:
            c, tries, mx = head.get(data[i:i + 3], -1), 0, min(18, n - i)
            while c >= 0 and i - c <= 4096 and tries < 64:
                ln = 3
                while ln < mx and data[c + ln] == data[i + ln]:
                    ln += 1
                if ln > best_len:
                    best_len, best_d = ln, i - c
                    if ln == mx:
                        break
                c = prev[c]
                tries += 1
        if best_len >= 3:
            v = ((best_len - 3) << 12) | (best_d - 1)
            out[flag_pos] |= 1 << bit
            out += bytes((v >> 8, v & 0xFF))
            step = best_len
        else:
            out.append(data[i])
            step = 1
        for k in range(i, min(i + step, n - 2)):
            key = data[k:k + 3]
            prev[k] = head.get(key, -1)
            head[key] = k
        i += step
        bit += 1
    return bytes(out)


def parse(d):
    assert d[:4] == b'PIC4', d[:4]
    ver, fsize, ox, oy, w, h, u1, n, pid, u2 = struct.unpack_from('<IIHHHHIIII', d, 4)
    chunks = []
    for k in range(n):
        x, y, off, sz = struct.unpack_from('<HHII', d, 0x24 + 12 * k)
        fl, no, nt, pw, z, cw, ch, cs = struct.unpack_from('<HHHHIHHI', d, off)
        rects = np.frombuffer(d, np.uint16, (no + nt) * 4, off + 20).reshape(-1, 4)
        ds = off + 20 + 8 * (no + nt) + 2 * pw
        chunks.append(dict(x=x, y=y, off=off, size=sz, flags=fl, no=no, nt=nt, pw=pw, w=cw, h=ch, cs=cs,
                           rects=rects, data=d[ds:ds + cs] if cs else d[ds:off + sz]))  # lz_size 0 = stored
    return dict(ver=ver, w=w, h=h, ox=ox, oy=oy, n=n, chunks=chunks)


def chunk_rgba(c):
    u = lz_dec(c['data']) if c['cs'] else c['data']
    st = (c['w'] + 3) // 4 * 4
    pal = np.frombuffer(u[:1024], np.uint8).reshape(256, 4)
    if len(u) - 1024 < 2 * st * c['h']:  # opaque pictures (e.g. backgrounds): index plane only, alpha from palette
        idx = np.frombuffer(u[1024:1024 + st * c['h']], np.uint8).reshape(c['h'], st)[:, :c['w']]
        out = pal[idx].copy()
        return out, pal, idx, out[..., 3]
    pl = np.frombuffer(u[1024:1024 + 2 * st * c['h']], np.uint8).reshape(2 * c['h'], st)
    idx, al = pl[:c['h'], :c['w']], pl[c['h']:, :c['w']]
    out = pal[idx].copy()
    out[..., 3] = al
    return out, pal, idx, al


def inner(c):
    return c['x'], c['y'], c['x'] + c['w'] - 2, c['y'] + c['h'] - 2


def decode(d):
    """Picture RGBA (h x w) from the chunks' inner areas."""
    p = parse(d)
    pad = np.zeros((p['h'] + 2, p['w'] + 2, 4), np.uint8)
    for c in p['chunks']:
        rgba = chunk_rgba(c)[0]
        pad[c['y'] + 1:c['y'] + c['h'] - 1, c['x'] + 1:c['x'] + c['w'] - 1] = rgba[1:-1, 1:-1]
    return pad[1:-1, 1:-1].copy(), p


def visible(img):
    v = img.copy()
    v[v[..., 3] == 0] = 0
    return v


def rects_for(al):
    """Opaque (all 255) and transparent (other non-zero) GRID cells of an inner alpha plane, merged into row runs
    and stacked vertically while the run repeats. Returns (opaque, transparent) lists of (x0,y0,x1,y1)."""
    h, w = al.shape
    gh, gw = (h + GRID - 1) // GRID, (w + GRID - 1) // GRID
    pad = np.zeros((gh * GRID, gw * GRID), np.uint8)
    pad[:h, :w] = al
    cell = pad.reshape(gh, GRID, gw, GRID).transpose(0, 2, 1, 3).reshape(gh, gw, -1)
    kinds = np.where(cell.max(-1) > 0, np.where(cell.min(-1) == 255, 1, 2), 0)
    res, open_ = {1: [], 2: []}, {}
    for gy in range(gh + 1):
        runs, gx = [], 0
        while gy < gh and gx < gw:
            k = kinds[gy, gx]
            if k == 0:
                gx += 1
                continue
            s = gx
            while gx < gw and kinds[gy, gx] == k:
                gx += 1
            runs.append((k, s, gx))
        nxt = {r: open_.pop(r, gy) for r in runs}
        for (k, s, e), y0 in open_.items():
            res[k].append((s, y0, e, gy))
        open_ = nxt
    conv = lambda L: sorted((x0 * GRID, y0 * GRID, min(x1 * GRID, w), min(y1 * GRID, h)) for x0, y0, x1, y1 in L)
    return conv(res[1]), conv(res[2])


def quantize(rgba):
    """Exact 256-colour palette (raises if the visible colours do not fit; callers keep colours limited)."""
    cols, inv = np.unique(rgba[..., :3].reshape(-1, 3), axis=0, return_inverse=True)
    if len(cols) > 256:
        raise ValueError(f'{len(cols)} colours in one chunk (max 256)')
    pal = np.zeros((256, 4), np.uint8)
    pal[:len(cols), :3] = cols
    pal[:len(cols), 3] = 255
    return pal, inv.reshape(rgba.shape[:2]).astype(np.uint8)


def build_chunk(rgba):
    """rgba = full chunk incl. 1 px border. Returns chunk bytes (unpadded)."""
    h, w = rgba.shape[:2]
    st = (w + 3) // 4 * 4
    pal, idx = quantize(visible(rgba))
    pl = np.zeros((2 * h, st), np.uint8)
    pl[:h, :w] = idx
    pl[h:, :w] = rgba[..., 3]
    comp = lz_enc(pal.tobytes() + pl.tobytes())
    op, tr = rects_for(rgba[1:-1, 1:-1, 3])
    n = len(op) + len(tr)
    pw = (-(20 + 8 * n) % 16) // 2
    body = struct.pack('<HHHHIHHI', 2, len(op), len(tr), pw, 0, w, h, len(comp))
    body += np.array(op + tr, np.uint16).reshape(-1, 4).tobytes() + b'\0' * (2 * pw) + comp
    return body


def tiles(alpha, y0, y1):
    """Disjoint inner tiles (x0,y0,x1,y1) covering every alpha>0 pixel of rows [y0,y1)."""
    out = []
    band = alpha[y0:y1] > 0
    rows = np.nonzero(band.any(1))[0]
    if not len(rows):
        return out
    strips, s, prv = [], rows[0], rows[0]
    for r in list(rows[1:]) + [None]:
        if r is None or r - prv > 8 or r - s >= TILE_H:
            strips.append((s, prv + 1))
            s = r
        if r is not None:
            prv = r
    for a, b in strips:
        cols = band[a:b].any(0)
        xs = np.nonzero(cols)[0]
        segs, s, prv = [], xs[0], xs[0]
        for c in list(xs[1:]) + [None]:
            if c is None or c - prv > 16 or c - s >= TILE_W:
                segs.append((s, prv + 1))
                s = c
            if c is not None:
                prv = c
        for c0, c1 in segs:
            rr = np.nonzero(band[a:b, c0:c1].any(1))[0]
            out.append((int(c0), int(y0 + a + rr[0]), int(c1), int(y0 + a + rr[-1] + 1)))
    return out


def encode(orig, img):
    """Re-encode `img` (picture RGBA) against the original PIC4 bytes. Returns (bytes, report dict)."""
    p = parse(orig)
    old = decode(orig)[0]
    H, W = old.shape[:2]
    assert img.shape == old.shape, (img.shape, old.shape)
    changed = (visible(old) != visible(img)).any(-1)
    if not changed.any():
        return orig, dict(removed=0, added=0)
    # row bands of edits, grown until no kept chunk crosses a band edge
    rows = np.nonzero(changed.any(1))[0]
    bands = []
    for r in rows:
        if bands and r <= bands[-1][1] + 1:
            bands[-1][1] = r
        else:
            bands.append([r, r])
    bands = [[a, b + 1] for a, b in bands]
    while True:
        grown = False
        for c in p['chunks']:
            cx0, cy0, cx1, cy1 = inner(c)
            for bd in bands:
                if cy0 < bd[1] and cy1 > bd[0] and (cy0 < bd[0] or cy1 > bd[1]):
                    bd[0], bd[1] = min(bd[0], cy0), max(bd[1], cy1)
                    grown = True
        bands.sort()
        merged = []
        for bd in bands:
            if merged and bd[0] <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], bd[1])
            else:
                merged.append(bd)
        bands = merged
        if not grown:
            break
    in_band = lambda c: any(inner(c)[1] < b1 and inner(c)[3] > b0 for b0, b1 in bands)
    pad = np.zeros((H + 2, W + 2, 4), np.uint8)
    pad[1:-1, 1:-1] = visible(img)
    entries, removed, done = [], 0, set()
    for c in p['chunks']:
        if not in_band(c):
            entries.append((c['x'], c['y'], orig[c['off']:c['off'] + c['size']]))
            continue
        removed += 1
        bi = next(i for i, (b0, b1) in enumerate(bands) if inner(c)[1] < b1 and inner(c)[3] > b0)
        if bi in done:
            continue
        done.add(bi)
        for x0, y0, x1, y1 in tiles(img[..., 3], *bands[bi]):
            entries.append((x0, y0, build_chunk(pad[y0:y1 + 2, x0:x1 + 2])))
    for bi, bd in enumerate(bands):  # edits in rows that had no chunk at all
        if bi not in done:
            for x0, y0, x1, y1 in tiles(img[..., 3], *bd):
                entries.append((x0, y0, build_chunk(pad[y0:y1 + 2, x0:x1 + 2])))
    added =sum(len(tiles(img[..., 3], *b)) for b in bands)
    d = bytearray(orig[:0x24])
    d += b'\0' * (12 * len(entries))
    table = []
    for x, y, blob in entries:
        d += b'\0' * (-len(d) % 16)
        table.append((x, y, len(d), len(blob)))
        d += blob
    for k, t in enumerate(table):
        struct.pack_into('<HHII', d, 0x24 + 12 * k, *t)
    struct.pack_into('<I', d, 0x18, len(entries))
    struct.pack_into('<I', d, 8, len(d))
    return bytes(d), dict(removed=removed, added=added, bands=bands)


def check(out, img):
    """Re-decode equals the visible input, every visible inner pixel is inside a rect, opaque rects are opaque,
    no two chunks' inner areas overlap."""
    back, p = decode(out)
    bad = []
    if not np.array_equal(visible(back), visible(img)):
        bad.append('pixels')
    occ = np.zeros(img.shape[:2], np.uint8)
    for c in p['chunks']:
        rgba = chunk_rgba(c)[0]
        x0, y0, x1, y1 = inner(c)
        occ[y0:y1, x0:x1] += 1
        al = rgba[1:-1, 1:-1, 3]
        cov = np.zeros(al.shape, bool)
        for k, (a, b, e, f) in enumerate(c['rects'].astype(int)):
            cov[b:f, a:e] = True
            if k < c['no'] and (al[b:f, a:e] != 255).any():
                bad.append(f'opaque rect @{c["x"]},{c["y"]}')
        if not cov[al > 0].all():
            bad.append(f'uncovered @{c["x"]},{c["y"]}')
        if 2 * c['pw'] != -(20 + 8 * (c['no'] + c['nt'])) % 16:
            bad.append(f'pad words @{c["x"]},{c["y"]}')
    if (occ > 1).any():
        bad.append('overlapping chunks')
    return bad


def _selftest():
    rng = np.random.default_rng(1)
    data = bytes(rng.integers(0, 4, 5000, dtype=np.uint8)) + b'\0' * 3000 + bytes(range(256)) * 4
    assert lz_dec(lz_enc(data)) == data
    al = np.zeros((10, 13), np.uint8)
    al[0:4, 0:8] = 255
    al[5, 9] = 7
    assert rects_for(al) == ([(0, 0, 8, 4)], [(8, 4, 12, 8)]), rects_for(al)
    # synthetic picture: one chunk, then an edit that grows outside it
    img = np.zeros((300, 600, 4), np.uint8)
    img[20:60, 30:90] = (200, 200, 200, 255)
    pad = np.zeros((302, 602, 4), np.uint8)
    pad[1:-1, 1:-1] = img
    blob = build_chunk(pad[20:62, 30:92])
    hdr = struct.pack('<4sIIHHHHIIII', b'PIC4', 3, 0, 300, 0, 600, 300, 1, 1, 0, 4096)
    d = bytearray(hdr + struct.pack('<HHII', 30, 20, 0x30, len(blob)))
    d += b'\0' * (0x30 - len(d)) + blob
    struct.pack_into('<I', d, 8, len(d))
    d = bytes(d)
    assert np.array_equal(decode(d)[0], img) and not check(d, img)
    img2 = img.copy()
    img2[40:80, 80:500] = (90, 90, 90, 128)
    out, rep = encode(d, img2)
    assert not check(out, img2), check(out, img2)
    img3 = img.copy()
    img3[200:205, 10:20] = (5, 5, 5, 40)  # rows without any chunk
    assert not check(encode(d, img3)[0], img3)
    assert encode(d, img)[0] == d
    print('pic4 selftest ok', rep)


if __name__ == '__main__':
    from PIL import Image
    if len(sys.argv) < 2 or sys.argv[1] == 'test':
        _selftest()
    elif sys.argv[1] == 'decode':
        img, p = decode(open(sys.argv[2], 'rb').read())
        Image.fromarray(img, 'RGBA').save(sys.argv[3])
        print('decoded', p['w'], p['h'], 'chunks', p['n'])
    elif sys.argv[1] == 'encode':
        orig = open(sys.argv[2], 'rb').read()
        img = np.asarray(Image.open(sys.argv[3]).convert('RGBA'))
        out, rep = encode(orig, img)
        bad = check(out, img)
        assert not bad, bad[:10]
        open(sys.argv[4], 'wb').write(out)
        print('encoded', sys.argv[4], 'size', len(out), 'removed', rep['removed'], 'added', rep['added'], 'check ok')
