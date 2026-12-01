# python test_fnt4.py — synthetic checks for fnt4.py and sjis_slots.py (no game data).
import random
import struct

import fnt4
import sjis_slots as ss


def demo():
    rnd = random.Random(3)
    for raw in [b'', b'\0' * 5000, bytes(rnd.getrandbits(4) * 17 for _ in range(3000)),
                (b'\0' * 40 + b'\xff' * 9 + b'\x77') * 200]:
        assert fnt4.lz_decompress(fnt4.lz_compress(raw)) == raw, len(raw)

    # tiny font: default glyph + one mapped glyph; add one glyph for two code points
    def blob(fill, tw=8, th=8):
        data = fnt4.mip_chain(bytes([fill]) * tw * th, tw, th)
        c = fnt4.lz_compress(data)
        return fnt4.HDR.pack(0, 8, tw, th, 8, 0, tw, th, len(c)) + c
    d0, g1 = blob(0), blob(255)
    base = 0x10 + 4 * 0x10000
    table = [base] * 0x10000
    table[0x41] = base + len(d0)
    body = d0 + g1
    raw = b'FNT4' + struct.pack('<IIHH', 1, base + len(body), 7, 1) + struct.pack('<65536I', *table) + body
    f = fnt4.Font(raw)
    assert f.has(0x41) and not f.has(0xAC00) and f.glyph(0x41)[1] == b'\xff' * 64
    f.add_glyph([0xAC00, 0x4E02], (0, 8, 8, 8, 8, 0, 8, 8), bytes(range(0, 256, 4)))
    out = fnt4.Font(f.to_bytes())
    assert out.raw[:len(raw)][0x40010:] == raw[0x40010:]  # original glyph bytes untouched
    assert out.glyph(0xAC00)[1] == bytes(range(0, 256, 4)) and out.table[0x4E02] == out.table[0xAC00]
    try:
        f.add_glyph([0x41], (0, 8, 8, 8, 8, 0, 8, 8), b'\0' * 64)
        raise AssertionError('replaced an existing glyph')
    except AssertionError as e:
        assert 'already' in str(e)

    # SJIS address mapping is a bijection over the decode table
    assert all(ss.sjis_to_addr(ss.addr_to_sjis(a)) == a for a in range(ss.N_REACHABLE))
    assert ss.addr_to_sjis(0) == 0x8140 and ss.sjis_to_addr(0x889F) == 15 * 94  # JIS row 16 col 1

    # synthetic runtime tables: decode all filler except row 1 and 亜; encode blocks for ASCII and U+4E80..9F
    dec = [ss.FILLER] * ss.N_DECODE
    for i, ch in enumerate(ss.ROW1):
        dec[i] = ord(ch)
    dec[ss.sjis_to_addr(0x889F)] = 0x4E9C
    coarse = [-1] * ss.N_COARSE
    coarse[0x40 >> 5], coarse[0x4E80 >> 5], coarse[ss.FILLER >> 5] = 0, 1, 2
    fine = [0] * 96
    fine[0x41 & 31] = 0x41
    fine[32 + (0x4E9C & 31)] = 0x889F
    fine[64 + (ss.FILLER & 31)] = 0x8145
    img = bytearray(b'pad!' + struct.pack(f'<{ss.N_DECODE}H', *dec) + struct.pack(f'<{ss.N_COARSE}h', *coarse)
                    + struct.pack('<96H', *fine))
    t = ss.Tables(bytes(img))
    slots = t.free_slots()
    assert slots[0] == 0x8540 and 0x8145 not in slots
    st = t.standins(lambda cp: False, avoid={'亀'}, lo=0x4E80, hi=0x4E9F)
    assert st[0] == 0x4E81 and 0x4E9C not in st
    cmap = ss.build_map('나가', slots, st)
    assert [c for _, c, _ in cmap] == ['가', '나']
    t.patch(img, cmap)
    t2 = ss.Tables(bytes(img))
    for s, c, u in cmap:
        assert t2.decode[ss.sjis_to_addr(s)] == ord(u) and t2.encode(ord(u)) == s
    assert ss.from_standin(ss.to_standin('가나 A', cmap), cmap) == '가나 A'
    print('fnt4 / sjis_slots ok')


if __name__ == '__main__':
    demo()
