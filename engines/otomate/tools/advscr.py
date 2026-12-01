"""Otomate advGame script pack codec (scr.pack; Switch ports of PSP/Vita-era Otomate ADVs, e.g. NORN9 LOFN 2018).

Pack:   u32 count, u32 align (0x800), count x (u32 sector, u32 size); entry i at sector*align, zero padded to align.
Script: u32 h0 (header bytes) + (h0/4 - 1) u32 label offsets; code [h0, size-12) = byte-opcode instructions;
        12-byte trailer (3 u32 read-id counters) kept verbatim. All jump operands are absolute entry offsets.
        Labels = the leading run of header words that are instruction starts; the rest of the header (NORN9 entry 0:
        a config block after 29 labels) is kept verbatim, and a rebuild fails closed if one of its words equals a
        moved instruction start. Call op 02 = (entry, label index); no cross-entry byte offsets.
        Saves probably store script offsets: treat pre-patch saves as incompatible until a runtime check says otherwise.
Operands: H u16 (0x8xxx = variable ref), B u8, I u32, J u32 jump target, S NUL-terminated UTF-8.
        '*' choice list: count = u16 at op+3, items (H flag, H idx, H, J, S)
        '#' switch: u16 n, n x (H value, J)        '%' table jump: u16 n, n x (H, H, H, J)
        '6' compare: kind u8; 0x0C -> H J, 0x06 -> H H J, 0x00 -> B
        'x' message id u32, absent when the preceding window H is 0x46 (full-screen novel text has no voice/read id)
The opcode table was derived by a full linear sweep (all 208 NORN9 entries decode to the trailer exactly and every
jump/label target lands on an instruction start); extend OPS for another title and rerun `roundtrip`.
`roundtrip` fails when an 'I' operand slot is a hidden jump (>= 8 nonzero values, all instruction starts of their entry):
NORN9 op 0C was typed 'HI', left 584 jumps unrelocated and crashed Ryubing on force-skip (2026-11-27).

Dialects (same pack/header/relocation rules, own opcode numbering, no trailer), chosen by pack file name:
  'scr' scr.pack (above) | 'nq' nqscr.pack (Norn Quest 1: text op 05 S) | 'nq2' nq2scr.pack (Norn Quest 2: text op 16 S,
  op 02 = I entry index (entry 0 = switch dispatcher over entries 1..201), compare-jumps 03/06/08 = H H J).
  Both NQ tables come from a full sweep of NORN9 (nqscr 1 entry / 109 labels, nq2scr 202 entries: every entry decodes to
  its end, every jump lands on an instruction start). Text token %Def[n] = runtime number.

usage: python -I -X utf8 advscr.py roundtrip <pack> [...]   no-op byte-identical + grow-edit read-back + jump map
       python -I -X utf8 advscr.py list <pack> [entry]       TSV: entry, key, op, kind, text
"""
import struct
import sys

OPS = {
    0x00: '', 0x01: 'J', 0x02: 'HH', 0x04: 'HH', 0x05: '', 0x06: 'HHJ', 0x07: 'HHJ', 0x08: 'HHJ', 0x0A: 'HHJ',
    # 0x0C = flag-test jump (NORN9 handler 0x5ACD0 -> set_pc(base + u32)); was 'HI' = unrelocated -> crash on skip
    0x0C: 'HJ', 0x0E: 'H#', 0x10: 'HH', 0x11: 'HH', 0x12: 'HH', 0x13: 'HH', 0x14: 'H', 0x1A: 'HH', 0x1B: '',
    0x1C: '', 0x1D: 'HHH', 0x1E: 'HHHHH', 0x1F: 'HHHHHH', 0x20: 'HHH', 0x21: 'HHH', 0x22: 'HH', 0x23: 'HHHH',
    0x25: 'HH', 0x2D: 'HH', 0x2E: '', 0x2F: 'H', 0x31: 'HHHH*', 0x32: 'HHHH*', 0x34: 'HHHHH', 0x36: 'H',
    0x37: 'BI', 0x39: 'I', 0x3A: 'I', 0x3B: 'H', 0x3C: 'H', 0x43: 'HH', 0x44: 'HHHH', 0x45: 'HxS', 0x46: 'HS',
    0x47: 'HS', 0x48: 'H', 0x49: 'HH', 0x4A: 'H', 0x4B: 'HH', 0x4C: 'HHH', 0x4F: 'HH', 0x51: 'HI', 0x55: 'S',
    0x58: 'H', 0x59: '', 0x5A: '', 0x5F: 'I', 0x68: 'HHHHH', 0x69: 'H', 0x6A: 'HH', 0x6B: 'H6', 0x6C: 'HHIIHH',
    0x6F: 'HHHH', 0x71: 'HBHB', 0x72: 'HH', 0x74: 'HI', 0x75: 'HH', 0x82: 'H', 0x83: 'HH', 0x85: 'HS', 0x8D: '',
    0x97: 'H6', 0x98: 'HHH', 0x99: '', 0x9A: 'HI', 0x9B: 'HHHHH*', 0x9C: 'H', 0x9D: 'HHB', 0xA0: 'HH', 0xA1: '%',
    0xA2: 'HHHH', 0xA3: 'HHHH', 0xA4: 'HH', 0xA6: 'H', 0xA7: 'HHH', 0xA8: 'H', 0xA9: 'H', 0xAA: 'HIS',
}
# string-bearing opcodes -> row kind (S operand order inside the instruction = key index)
KIND = {0x45: 'msg', 0x46: 'text46', 0x47: 'name', 0x55: 'chapter', 0x85: 'text85', 0xAA: 'textaa',
        0x31: 'choice', 0x32: 'choice', 0x9B: 'choice'}
NQ_OPS = {0x00: '', 0x03: 'H', 0x04: '', 0x05: 'S', 0x06: 'H', 0x07: '', 0x08: 'H', 0x09: 'H', 0x0B: 'HHHHHHH',
          0x0C: '', 0x0D: 'J', 0x0E: 'J', 0x0F: ''}
NQ2_OPS = {0x00: '', 0x01: 'J', 0x02: 'I', 0x03: 'HHJ', 0x06: 'HHJ', 0x08: 'HHJ', 0x0B: 'H#', 0x0D: 'HH', 0x15: 'HHH',
           0x16: 'S', 0x17: 'H', 0x18: '', 0x19: 'H', 0x1A: 'H', 0x1B: '', 0x1C: 'HHHH', 0x1D: 'HHHH', 0x1E: 'H',
           0x1F: 'H', 0x20: 'HH', 0x21: 'H' * 13, 0x23: 'H', 0x24: 'HHBH', 0x26: 'HHHH', 0x27: ''}
# dialect -> (opcode table, string kinds, trailer bytes)
DIALECTS = {'scr': (OPS, KIND, 12), 'nq': (NQ_OPS, {0x05: 'nqmsg'}, 0), 'nq2': (NQ2_OPS, {0x16: 'nqmsg'}, 0)}
FMT = {'H': '<H', 'B': '<B', 'I': '<I', 'J': '<I'}
NOJUMP = 0xFFFFFFFF


def dialect(path):
    """pack file name -> dialect ('nqscr.pack' nq, 'nq2scr.pack' nq2, anything else scr)."""
    return {'nqscr.pack': 'nq', 'nq2scr.pack': 'nq2'}.get(str(path).replace('\\', '/').rsplit('/', 1)[-1].lower(), 'scr')


class Ins:
    __slots__ = ('addr', 'op', 'f')  # f: list of [code, value]; S values are bytes (no NUL)

    def size(self):
        return 1 + sum(len(v) + 1 if c == 'S' else struct.calcsize(FMT[c]) for c, v in self.f)

    def strings(self):
        return [v for c, v in self.f if c == 'S']


def _decode(e, pc, ops=OPS):
    op = e[pc]
    spec = ops.get(op)
    if spec is None:
        raise ValueError(f'unknown opcode {op:02x} at {pc:x}: {e[pc:pc + 16].hex(" ")}')
    f, q = [], pc + 1

    def take(c):
        nonlocal q
        if c == 'S':
            z = e.index(b'\0', q)
            f.append(['S', e[q:z]])
            q = z + 1
        else:
            v = struct.unpack_from(FMT[c], e, q)[0]
            f.append([c, v])
            q += struct.calcsize(FMT[c])
        return f[-1][1]

    for c in spec:
        if c == '*':
            for _ in range(struct.unpack_from('<H', e, pc + 3)[0]):
                for c2 in 'HHHJS':
                    take(c2)
        elif c == '#':
            for _ in range(take('H')):
                take('H'), take('J')
        elif c == '%':
            for _ in range(take('H')):
                for c2 in 'HHHJ':
                    take(c2)
        elif c == 'x':
            if f[-1][1] != 0x46:
                take('I')
        elif c == '6':
            k = take('B')
            sub = {0x0C: 'HJ', 0x06: 'HHJ', 0x00: 'B'}.get(k)
            if sub is None:
                raise ValueError(f'compare kind {k:02x} at {pc:x}')
            for c2 in sub:
                take(c2)
        else:
            take(c)
    x = Ins()
    x.addr, x.op, x.f = pc, op, f
    return x, q


def parse(e, d='scr'):
    """script entry -> dict(h0, labels, ins, trailer, hdata, d) for dialect d (see DIALECTS).

    Header = leading run of u32 words that are instruction starts (labels, relocated on rebuild) + verbatim data
    (hdata; a debug/system entry keeps a config block there). A rebuild fails closed if a data word equals a
    moved instruction start (ambiguous offset)."""
    ops, _, tr = DIALECTS[d]
    h0 = struct.unpack_from('<I', e)[0]
    ins, pc, end = [], h0, len(e) - tr
    while pc < end:
        x, pc = _decode(e, pc, ops)
        ins.append(x)
    if pc != end:
        raise ValueError(f'code overran trailer: {pc:x} != {end:x}')
    starts = {x.addr for x in ins}
    for x in ins:
        for c, v in x.f:
            if c == 'J' and v != NOJUMP and v not in starts:
                raise ValueError(f'jump {v:x} from {x.addr:x} is not an instruction start')
    words = struct.unpack_from(f'<{(h0 - 4) // 4}I', e, 4)
    n = 0
    while n < len(words) and words[n] in starts:
        n += 1
    return dict(h0=h0, labels=list(words[:n]), hdata=e[4 + 4 * n:h0], ins=ins, trailer=e[end:], d=d)


def strings(sc):
    """{key '<addr hex>+<k>': (text, kind)} for every S operand."""
    out, kind = {}, DIALECTS[sc['d']][1]
    for x in sc['ins']:
        for k, s in enumerate(x.strings()):
            out[f'{x.addr:X}+{k}'] = (s.decode('utf-8'), kind.get(x.op, f'op{x.op:02x}'))
    return out


def build(sc, repl=None):
    """repl {key: new text} -> entry bytes; jumps and header labels relocated."""
    repl = repl or {}
    new = []
    for x in sc['ins']:
        y = Ins()
        y.addr, y.op, y.f = x.addr, x.op, [list(p) for p in x.f]
        k = 0
        for p in y.f:
            if p[0] == 'S':
                t = repl.get(f'{x.addr:X}+{k}')
                if t is not None:
                    b = t.encode('utf-8')
                    if b'\0' in b:
                        raise ValueError('NUL in replacement')
                    p[1] = b
                k += 1
        new.append(y)
    amap, pc = {}, sc['h0']
    for y in new:
        amap[y.addr] = pc
        pc += y.size()
    hd = sc['hdata']
    for o in range(0, len(hd) - 3, 4):
        v = struct.unpack_from('<I', hd, o)[0]
        if v in amap and amap[v] != v:
            raise ValueError(f'header data word {v:x} equals a moved instruction start (ambiguous offset)')
    out = bytearray(struct.pack('<I', sc['h0']))
    out += struct.pack(f'<{len(sc["labels"])}I', *[amap[v] for v in sc['labels']]) + hd
    for y in new:
        out.append(y.op)
        for c, v in y.f:
            if c == 'S':
                out += v + b'\0'
            else:
                if c == 'J' and v != NOJUMP:
                    v = amap[v]
                out += struct.pack(FMT[c], v)
    return bytes(out) + sc['trailer']


# ---------- pack ----------
def pack_parse(b):
    n, al = struct.unpack_from('<II', b)
    ents = [struct.unpack_from('<II', b, 8 + i * 8) for i in range(n)]
    return al, [b[s * al:s * al + z] for s, z in ents]


def pack_build(al, entries):
    hdr = 8 + 8 * len(entries)
    sec = -(-hdr // al)
    tab, body = [], bytearray()
    for e in entries:
        tab.append((sec, len(e)))
        pad = -len(e) % al
        body += e + b'\0' * pad
        sec += (len(e) + pad) // al
    head = struct.pack('<II', len(entries), al) + b''.join(struct.pack('<II', *t) for t in tab)
    return head + b'\0' * (-len(head) % al) + bytes(body)


def read_map(orig_entry, new_entry, d='scr'):
    """original key -> text in the rebuilt entry (instructions matched by index)."""
    a, b = parse(orig_entry, d), parse(new_entry, d)
    assert len(a['ins']) == len(b['ins'])
    m = {}
    for x, y in zip(a['ins'], b['ins']):
        for k, s in enumerate(y.strings()):
            m[f'{x.addr:X}+{k}'] = s.decode('utf-8')
    return m


# ---------- selftest ----------
def roundtrip(path):
    b, d = open(path, 'rb').read(), dialect(path)
    al, ents = pack_parse(b)
    assert pack_build(al, ents) == b, 'pack no-op rebuild differs'
    nstr = nfix = 0
    grown = []
    islot = {}  # (op, n-th I operand) -> [nonzero, instruction starts]: an all-starts slot is an untyped jump
    for i, e in enumerate(ents):
        sc = parse(e, d)
        assert build(sc) == e, f'entry {i}: no-op rebuild differs'
        starts = {x.addr for x in sc['ins']}
        for x in sc['ins']:
            for n, v in enumerate(v for c, v in x.f if c == 'I'):
                s = islot.setdefault((x.op, n), [0, 0])
                s[0] += v != 0
                s[1] += v != 0 and v in starts
        ss = strings(sc)
        nstr += len(ss)
        try:
            g = build(sc, {k: '가' + t + ' 끝' for k, (t, _) in ss.items()})
        except ValueError as x:
            print(f'entry {i}: grow refused ({x})')
            nfix += 1
            grown.append(e)
            continue
        sg = parse(g, d)  # re-parse also re-validates every jump target
        rm = read_map(e, g, d)
        assert all(rm[k] == '가' + t + ' 끝' for k, (t, _) in ss.items()), f'entry {i}: grow read-back'
        idx = {x.addr: j for j, x in enumerate(sc['ins'])}
        nidx = {x.addr: j for j, x in enumerate(sg['ins'])}
        for x, y in zip(sc['ins'], sg['ins']):
            assert x.op == y.op
            for (c, v), (_, w) in zip(x.f, y.f):
                if c == 'J' and v != NOJUMP:
                    assert idx[v] == nidx[w], f'entry {i}: jump at {x.addr:x} not relocated'
        assert [idx[v] for v in sc['labels']] == [nidx[v] for v in sg['labels']] and sc['hdata'] == sg['hdata']
        grown.append(g)
    hidden = [f'op {op:02X} I#{n} ({nz})' for (op, n), (nz, st) in sorted(islot.items()) if nz >= 8 and st == nz]
    assert not hidden, f'I operands that are always instruction starts (type them J): {hidden}'
    gb = pack_build(al, grown)
    assert pack_parse(gb)[1] == grown
    print(f'{path} [{d}]: entries={len(ents)} strings={nstr} no-op identical; grow-edit read-back OK '
          f'(grow refused={nfix}); grown pack {len(b)} -> {len(gb)} B')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    a = sys.argv[1:]
    if a and a[0] == 'roundtrip':
        for p in a[1:]:
            roundtrip(p)
    elif a and a[0] == 'list':
        al, ents = pack_parse(open(a[1], 'rb').read())
        sel = [int(a[2])] if len(a) > 2 else range(len(ents))
        for i in sel:
            sc = parse(ents[i], dialect(a[1]))
            for k, (t, kind) in strings(sc).items():
                print(f'{i}\t{k}\t{kind}\t{t}')
    else:
        sys.exit(__doc__)
