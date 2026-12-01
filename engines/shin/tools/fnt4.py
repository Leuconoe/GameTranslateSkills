"""Shin FNT4 version 1 font: 0x10000-entry codepoint table -> glyph blobs.

Layout: b'FNT4' | u32 version(1) | u32 file size | u16 ascent | u16 descent | u32 offset[0x10000] | glyphs
Glyph:  i8 bearing_x | i8 bearing_y | u8 width | u8 height | u8 advance | u8 unk | u8 tex_w | u8 tex_h |
        u16 compressed size (0 = raw) | data = 4 mip levels (tex_w*tex_h, /2, /4, /8), 8-bit coverage
        quantized to 16 levels (multiples of 17), LZ77 with a 1-byte flag map and big-endian u16
        back-references (top 6 bits = length-3, low 10 bits = distance-1).
Unmapped codepoints point at the default glyph (offset[0]).

add_glyphs() appends new blobs after the original data and only rewrites table entries that pointed at the
default glyph, so every original glyph blob, metric and mapping stays byte-identical.
"""
import struct

HDR = struct.Struct('<bbBBBBBBH')


def lz_decompress(inp):
    out = bytearray()
    i, n = 0, len(inp)
    while i < n:
        m = inp[i]
        i += 1
        for k in range(8):
            if i >= n:
                break
            if not (m >> k) & 1:
                out.append(inp[i])
                i += 1
            else:
                v = inp[i] << 8 | inp[i + 1]
                i += 2
                ln, off = (v >> 10) + 3, (v & 0x3FF) + 1
                for _ in range(ln):
                    out.append(out[-off])
    return bytes(out)


def lz_compress(data):
    """Greedy hash-chain LZ77 matching lz_decompress (window 1024, length 3..66)."""
    out = bytearray()
    heads = {}
    i, n = 0, len(data)
    while i < n:
        flag_at = len(out)
        out.append(0)
        for k in range(8):
            if i >= n:
                break
            best_len = best_off = 0
            if i + 3 <= n:
                for j in reversed(heads.get(data[i:i + 3], ())):
                    if i - j > 1024:
                        break
                    ln = 3
                    while ln < 66 and i + ln < n and data[j + ln] == data[i + ln]:
                        ln += 1
                    if ln > best_len:
                        best_len, best_off = ln, i - j
                        if ln == 66:
                            break
            step = best_len if best_len >= 3 else 1
            if best_len >= 3:
                out[flag_at] |= 1 << k
                v = (best_len - 3) << 10 | (best_off - 1)
                out += bytes((v >> 8, v & 0xFF))
            else:
                out.append(data[i])
            for p in range(i, i + step):
                if p + 3 <= n:
                    lst = heads.setdefault(data[p:p + 3], [])
                    lst.append(p)
                    if len(lst) > 32:
                        del lst[:16]
            i += step
    return bytes(out)


def mip_chain(level0, w, h):
    """level0: w*h bytes. Returns all 4 levels (box-filtered, 16-level quantized) concatenated."""
    levels, cur = [bytes(level0)], level0
    for _ in range(3):
        nw, nh = w // 2, h // 2
        nxt = bytearray(nw * nh)
        for y in range(nh):
            r0, r1 = 2 * y * w, (2 * y + 1) * w
            for x in range(nw):
                s = cur[r0 + 2 * x] + cur[r0 + 2 * x + 1] + cur[r1 + 2 * x] + cur[r1 + 2 * x + 1]
                nxt[y * nw + x] = min(15, (s + 34) // 68) * 17
        levels.append(bytes(nxt))
        cur, w, h = nxt, nw, nh
    return b''.join(levels)


class Font:
    def __init__(self, raw):
        raw = bytes(raw)
        assert raw[:4] == b'FNT4', 'not FNT4'
        self.version, size, self.ascent, self.descent = struct.unpack_from('<IIHH', raw, 4)
        assert self.version == 1, f'FNT4 version {self.version} unsupported'
        assert size == len(raw), 'size field mismatch'
        self.raw = raw
        self.table = list(struct.unpack_from('<65536I', raw, 0x10))
        self.default = self.table[0]
        self.appended = bytearray()

    def has(self, cp):
        return self.table[cp] != self.default

    def glyph(self, cp):
        """-> (metrics tuple (bx, by, w, h, adv, unk, tw, th), level0 bytes tw*th)."""
        o = self.table[cp]
        src = self.raw if o < len(self.raw) else None
        blob = src[o:] if src is not None else self.appended[o - len(self.raw):]
        m = HDR.unpack_from(blob, 0)
        tw, th, cs = m[6], m[7], m[8]
        data = lz_decompress(blob[10:10 + cs]) if cs else blob[10:10 + tw * th * 85 // 64]
        return m[:8], data[:tw * th]

    def add_glyph(self, cps, metrics, level0):
        """Append one glyph and point every codepoint in cps at it. Refuses to replace an existing glyph."""
        bx, by, w, h, adv, unk, tw, th = metrics
        assert len(level0) == tw * th
        for cp in cps:
            assert not self.has(cp), f'U+{cp:04X} already has a glyph'
        comp = lz_compress(mip_chain(level0, tw, th))
        assert len(comp) < 0x10000
        off = len(self.raw) + len(self.appended)
        self.appended += HDR.pack(bx, by, w, h, adv, unk, tw, th, len(comp)) + comp
        for cp in cps:
            self.table[cp] = off
        return off

    def to_bytes(self):
        out = bytearray(self.raw) + self.appended
        struct.pack_into('<I', out, 8, len(out))
        struct.pack_into('<65536I', out, 0x10, *self.table)
        return bytes(out)
