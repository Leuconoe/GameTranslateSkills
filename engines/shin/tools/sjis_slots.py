"""Shin Shift-JIS slot remapping for characters the engine cannot encode (e.g. Hangul).

The Shin runtime decodes double-byte SJIS through a u16 table (11468 entries = 122 JIS rows x 94; unassigned
codes hold the filler U+30FB) and encodes Unicode back through a coarse/fine pair
(i16[2048] block index per 32 code points, then u16[32] blocks). The three tables sit back to back in the
executable's .rodata and match shin-text's decode_tables.rs / encode_tables.rs.

A code map assigns each unencodable char a free (filler) SJIS slot and a stand-in code point: a CJK ideograph
that is outside JIS (fine entry 0 inside an existing block), has no font glyph and is unused in the text.
  game decode   slot -> stand-in        (patch_tables)
  game encode   stand-in -> slot        (patch_tables; keeps UTF-8 -> SJIS paths working)
  font          stand-in (+ the real char) -> new glyph
  SNR text      char -> slot            (shin-tl fork: SHIN_SJIS_OVERRIDES = the map TSV)
  UTF-8 text    char -> stand-in        (to_standin / from_standin)
"""
import struct

FILLER = 0x30FB
ROW1 = '　、。，．・：；？！'
N_DECODE, N_COARSE = 11468, 2048
N_REACHABLE = 60 * 188  # leads 81-9F, E0-FC; the table tail past FC is never indexed


def sjis_to_addr(code):
    first, second = code >> 8, code & 0xFF
    if 0x81 <= first <= 0x9F:
        lead = first - 0x81
    elif 0xE0 <= first <= 0xFC:
        lead = first - 0xE0 + 31
    else:
        raise ValueError(f'not a double-byte lead: {code:04X}')
    if 0x40 <= second <= 0x7E:
        col = second - 0x40
    elif 0x80 <= second <= 0xFC:
        col = second - 0x41
    else:
        raise ValueError(f'bad trail byte: {code:04X}')
    return lead * 188 + col


def addr_to_sjis(addr):
    lead, col = divmod(addr, 188)
    first = 0x81 + lead if lead < 31 else 0xE0 + lead - 31
    return first << 8 | (col + 0x40 if col < 0x3F else col + 0x41)


class Tables:
    """The runtime SJIS tables located inside an executable image (bytes of the flat memory image)."""

    def __init__(self, img):
        self.dec_off = img.find(ROW1.encode('utf-16-le'))
        assert self.dec_off >= 0 and img.count(ROW1.encode('utf-16-le')) == 1, 'decode table not found/unique'
        self.decode = list(struct.unpack_from(f'<{N_DECODE}H', img, self.dec_off))
        self.coarse_off = self.dec_off + 2 * N_DECODE
        self.coarse = list(struct.unpack_from(f'<{N_COARSE}h', img, self.coarse_off))
        self.fine_off = self.coarse_off + 2 * N_COARSE
        nblocks = max(self.coarse) + 1
        self.fine = list(struct.unpack_from(f'<{nblocks * 32}H', img, self.fine_off))
        # layout sanity: 亜 = 889F both ways, ASCII maps to itself
        assert self.encode(0x4E9C) == 0x889F and self.decode[sjis_to_addr(0x889F)] == 0x4E9C, 'table layout?'
        assert self.encode(0x41) == 0x41, 'encode table layout?'

    def encode(self, cp):
        if cp < 0x20:
            return cp
        if cp >= 0x10000:
            return None
        b = self.coarse[cp >> 5]
        return (self.fine[b * 32 + (cp & 31)] or None) if b >= 0 else None

    def free_slots(self, skip_leads=(0x81, 0x82, 0x83, 0x84)):
        """Filler-decoded codes, excluding the real filler char and the symbol rows by default."""
        own = self.encode(FILLER)
        return [addr_to_sjis(a) for a, c in enumerate(self.decode)
                if a < N_REACHABLE and c == FILLER and addr_to_sjis(a) != own
                and addr_to_sjis(a) >> 8 not in skip_leads]

    def standins(self, has_glyph, avoid=frozenset(), lo=0x4E00, hi=0x9FFF):
        """Non-JIS ideographs inside existing encode blocks, without a glyph and not in `avoid`."""
        return [cp for cp in range(lo, hi + 1)
                if self.coarse[cp >> 5] >= 0 and self.encode(cp) is None
                and not has_glyph(cp) and chr(cp) not in avoid]

    def patch(self, img, code_map):
        """img: bytearray. code_map: iterable of (sjis, char, standin)."""
        for sjis, _, st in code_map:
            a = sjis_to_addr(sjis)
            assert self.decode[a] == FILLER, f'{sjis:04X} is not a free slot'
            assert self.encode(ord(st)) is None, f'{st!r} already encodable'
            struct.pack_into('<H', img, self.dec_off + 2 * a, ord(st))
            b = self.coarse[ord(st) >> 5]
            struct.pack_into('<H', img, self.fine_off + 2 * (b * 32 + (ord(st) & 31)), sjis)


def build_map(chars, slots, standins):
    """Deterministic: chars sorted by code point take slots / stand-ins in order."""
    chars = sorted(set(chars))
    if len(chars) > min(len(slots), len(standins)):
        raise ValueError(f'{len(chars)} chars > {len(slots)} free slots / {len(standins)} stand-ins')
    return [(s, c, chr(u)) for c, s, u in zip(chars, slots, standins)]


def write_map(path, code_map):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('sjis\tchar\tstandin\n')
        for s, c, st in code_map:
            f.write(f'{s:04X}\t{c}\t{st}\n')


def read_map(path):
    out = []
    for line in open(path, encoding='utf-8').read().splitlines()[1:]:
        s, c, st = line.split('\t')
        out.append((int(s, 16), c, st))
    return out


def to_standin(text, code_map):
    t = {ord(c): st for _, c, st in code_map}
    return text.translate(t)


def from_standin(text, code_map):
    t = {ord(st): c for _, c, st in code_map}
    return text.translate(t)
