"""av_script_adapter.py - bulk_tool adapter for the AirVelocity console-port VN engine `script/script.arc`
(HOOKSOFT ports, e.g. Happy Weekend 01007A3028968000). Root = romfs (SRC_REL).

  python -I scripts/bulk/bulk_tool.py extract|inject|verify|roundtrip -p <_work/TID> --adapter <this file> ...
  python -I av_script_adapter.py noop -p <_work/TID>              parse + rebuild archive: byte-identical
  python -I av_script_adapter.py mutation -p <_work/TID> --out D  every row -> Hangul probe through a temporary
                                                                  SJIS slot map, inject, read back: mismatch 0
  python -I av_script_adapter.py selftest

Archive: u32 data_start (= 8 + 72*count), u32 count, count x {name[64] NUL + 0xFE fill, u32 size, u32 offset};
data in table order, each entry followed by a NUL + zero fill to 8 (aligned end -> 8 bytes), none after the last.
Entries `*.txt` = cp932, CRLF, one command per line `<tag arg>`. `00_info.bin` (binary) is copied unchanged.
Rows (source_key `<entry>|L<line 0-based>|<field>`):
  text  `<text ARG>`                    notes `text` (speaker = last `<name X>` since the previous `<keywait>`)
  name  `<name ARG>`                    notes `speaker`
  opt<k> `<select a,b,k:OPT,...,outline:>` option texts (value must not contain `,` or `:`)
  f1/f2 `<setdefaultname 0,姓,名>` / `<setsubstitutionname 0,label,label>` (notes `name_input`)
  arg   `<setmainnameofline X>`         notes `check_usage` (may be a lookup value)
In-text tokens: `#n` line break, `$4..$4` emphasis, `/ruby:base&reading/`, `/color:0x..../`, `#Add[0]`.
Encoding: cp932. Hangul needs a slot map (`engines/compileheart/tools/sjis_remap.py` map TSV, config
`30_translation/text/av_script.json` {"remap": "<map.tsv>"}) - which also needs the matching font cmap remap.

Message tables `script/*.mul` (UTF-8, no NUL): u8 nlang (4: ja, en, zh-Hans, zh-Hant), u8 nsec, u16 0, u32 total,
u32 sec_count[10] (sum * nlang = total), total x {u32 offset, u32 size} (offsets relative to the data start, packed in
order), then the strings. Rows (source_file = the .mul, source_key `M<message>`, notes `mul`): the Japanese column of
each message. A translated message is written to EVERY language column (the game may pick a column by system
language) as UTF-8 of the slot-mapped text, so it renders through the same font cmap remap whichever path (UTF-8 or
cp932) the engine takes; it must be cp932-storable after the slot map. Untranslated messages stay byte-identical.
"""
import json
import re
import struct
import sys
from pathlib import Path

SRC_REL = '10_extract/romfs_original'
ARC = 'script/script.arc'
MUL = ('script/system_mes.mul', 'script/sysgra_mes.mul')
TOKEN = re.compile(r'#n|\$\d|/ruby:|/color:[^/]*/|#Add\[\d+\]|&|/')
BREAK = re.compile(r'#n')
LINE = re.compile(r'<(\w+)(?: (.*))?>$')
JP = re.compile(r'[぀-ヿ一-鿿]')


# ---------------- archive codec ----------------
def parse_arc(d):
    start, n = struct.unpack_from('<II', d, 0)
    assert start == 8 + 72 * n, 'arc header'
    ents = []
    for i in range(n):
        o = 8 + 72 * i
        raw = d[o:o + 64]
        name = raw.split(b'\0')[0].decode('ascii')
        assert raw == name.encode() + b'\0' + b'\xfe' * (63 - len(name)), f'name field {name}'
        size, off = struct.unpack_from('<II', d, o + 64)
        ents.append([name, d[off:off + size]])
    assert build_arc(ents) == d, 'arc rebuild differs'
    return ents


def build_arc(ents):
    n = len(ents)
    hdr, data, pos = bytearray(struct.pack('<II', 8 + 72 * n, n)), bytearray(), 8 + 72 * n
    for i, (name, body) in enumerate(ents):
        hdr += name.encode() + b'\0' + b'\xfe' * (63 - len(name)) + struct.pack('<II', len(body), pos + len(data))
        data += body
        if i < n - 1:  # NUL terminator, then zero fill to 8 (an already aligned end gets 8 bytes)
            data += b'\0' + b'\0' * (-(pos + len(data) + 1) % 8)
    return bytes(hdr + data)


def parse_mul(d):
    """(header[0x30], [string bytes], nlang); asserts the rebuild is byte-identical."""
    nl, tot = d[0], struct.unpack_from('<I', d, 4)[0]
    assert nl and tot % nl == 0 and sum(struct.unpack_from('<10I', d, 8)) * nl == tot, 'mul header'
    base = 0x30 + 8 * tot
    strs = [d[base + o:base + o + s] for o, s in (struct.unpack_from('<II', d, 0x30 + 8 * i) for i in range(tot))]
    assert build_mul(d[:0x30], strs) == d, 'mul rebuild differs'
    return d[:0x30], strs, nl


def build_mul(hdr, strs):
    tab, data = bytearray(), bytearray()
    for s in strs:
        tab += struct.pack('<II', len(data), len(s))
        data += s
    return bytes(hdr) + bytes(tab) + bytes(data)


# ---------------- codec (cp932 + optional slot map) ----------------
class Codec:
    def __init__(self, fwd=None):
        self.fwd = fwd or {}                       # char -> slot kanji
        self.rev = {v: k for k, v in self.fwd.items()}

    def enc(self, s):
        return ''.join(self.fwd.get(c, c) for c in s).encode('cp932')

    def dec(self, b):
        return ''.join(self.rev.get(c, c) for c in b.decode('cp932'))

    def enc8(self, s):  # .mul: UTF-8 of the slot-mapped text; refuses what cp932 cannot store after the map
        self.enc(s)
        return ''.join(self.fwd.get(c, c) for c in s).encode('utf-8')

    def dec8(self, b):
        return ''.join(self.rev.get(c, c) for c in b.decode('utf-8'))


def codec_of(src_root):
    p = Path(src_root).resolve().parent.parent / '30_translation' / 'text' / 'av_script.json'
    if not p.exists():
        return Codec()
    m = json.loads(p.read_text(encoding='utf-8')).get('remap')
    if not m:
        return Codec()
    fwd = {}
    for ln in Path(m).read_text(encoding='utf-8').splitlines()[1:]:
        ch, _, slot = ln.split('\t')[:3]
        fwd[ch] = slot
    return Codec(fwd)


# ---------------- script rows ----------------
def fields(tag, arg):
    """[(field, value)] translatable parts of one command; rebuild via put()."""
    if tag == 'text':
        return [('text', arg)]
    if tag == 'name' and arg:
        return [('name', arg)]
    if tag == 'select':
        p = arg.split(',')
        return [(f'opt{x.split(":", 1)[0]}', x.split(':', 1)[1]) for x in p[2:]
                if ':' in x and x.split(':', 1)[0].isdigit() and x.split(':', 1)[1]]
    if tag in ('setdefaultname', 'setsubstitutionname'):
        p = arg.split(',')
        return [(f'f{i}', p[i]) for i in (1, 2) if len(p) > i and p[i]]
    if tag == 'setmainnameofline' and arg:
        return [('arg', arg)]
    return []


def put(tag, arg, field, v):
    if field in ('text', 'name', 'arg'):
        return v
    p = arg.split(',')
    if field.startswith('opt'):
        k = field[3:]
        i = next(i for i, x in enumerate(p) if i >= 2 and x.split(':', 1)[0] == k)
        p[i] = f'{k}:{v}'
    else:
        p[int(field[1:])] = v
    return ','.join(p)


def walk(ents, codec):
    """yield (entry index, line index, tag, arg, field, value, speaker) for every translatable field."""
    for ei, (name, body) in enumerate(ents):
        if not name.endswith('.txt'):
            continue
        spk = ''
        for li, ln in enumerate(codec.dec(body).split('\r\n')):
            m = LINE.match(ln)
            if not m:
                continue
            tag, arg = m.group(1), m.group(2) or ''
            if tag == 'keywait':
                spk = ''
            for f, v in fields(tag, arg):
                yield ei, li, tag, arg, f, v, spk
            if tag == 'name':
                spk = arg


def load(root):
    return parse_arc((Path(root) / ARC).read_bytes())


def extract(src_root):
    ents = load(src_root) if (Path(src_root) / ARC).exists() else []
    kinds = {'text': 'text', 'name': 'speaker', 'arg': 'check_usage'}
    for ei, li, tag, arg, f, v, spk in walk(ents, Codec()):
        kind = kinds.get(f, 'choice' if f.startswith('opt') else 'name_input')
        notes = ['av', kind] + ([] if JP.search(v) else ['nojp'])
        r = {'source_file': ARC, 'source_key': f'{ents[ei][0]}|L{li}|{f}', 'ja': v, 'notes': ';'.join(notes)}
        if spk and f == 'text':
            r['speaker'] = spk
        yield r
    for mf in MUL:
        if (Path(src_root) / mf).exists():
            _, strs, nl = parse_mul((Path(src_root) / mf).read_bytes())
            for g in range(len(strs) // nl):
                v = strs[g * nl].decode('utf-8')
                yield {'source_file': mf, 'source_key': f'M{g}', 'ja': v,
                       'notes': ';'.join(['av', 'mul'] + ([] if JP.search(v) else ['nojp']))}


def split_key(sk):
    e, l, f = sk.rsplit('|', 2)
    return e, int(l[1:]), f


def _write(out, data):
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + '.tmp')
    tmp.write_bytes(data)
    tmp.replace(out)


def inject_mul(rows, src_root, out_root, codec):
    done = []
    for mf in MUL:
        mine = [r for r in rows if r['source_file'] == mf]
        if not mine:
            continue
        hdr, strs, nl = parse_mul((Path(src_root) / mf).read_bytes())
        for r in mine:
            g, v = int(r['source_key'][1:]), r['value']
            if re.search(r'[\r\n\0]', v):
                raise SystemExit(f"refuse {r.get('id')}: control char in value {v[:40]!r}")
            if v != strs[g * nl].decode('utf-8'):
                strs[g * nl:(g + 1) * nl] = [codec.enc8(v)] * nl
        data = build_mul(hdr, strs)
        parse_mul(data)
        _write(Path(out_root) / mf, data)
        done.append(mf)
    return done


def inject(rows, src_root, out_root, codec=None):
    codec = codec or codec_of(src_root)
    done = inject_mul(rows, src_root, out_root, codec)
    rows = [r for r in rows if r['source_file'] == ARC]
    if not rows:
        return done
    ents = load(src_root)
    ix = {n: i for i, (n, _) in enumerate(ents)}
    by = {}
    for r in rows:
        e, li, f = split_key(r['source_key'])
        v = r['value']
        if re.search(r'[\r\n<>]', v) or (f.startswith(('opt', 'f')) and re.search(r'[,:]', v)):
            raise SystemExit(f"refuse {r.get('id')}: forbidden char in value {v[:40]!r}")
        by.setdefault(e, []).append((li, f, v))
    for e, edits in by.items():
        lines = codec.dec(ents[ix[e]][1]).split('\r\n')
        for li, f, v in edits:
            m = LINE.match(lines[li])
            tag, arg = m.group(1), m.group(2) or ''
            assert f in dict(fields(tag, arg)), (e, li, f)
            lines[li] = f'<{tag} {put(tag, arg, f, v)}>'
        ents[ix[e]][1] = codec.enc('\r\n'.join(lines))
    data = build_arc(ents)
    parse_arc(data)
    _write(Path(out_root) / ARC, data)
    return done + [ARC]


def read(roots, rows, codec=None):
    if not rows:
        return []
    codec = codec or codec_of(roots[-1])
    p = next((Path(x) for x in roots if (Path(x) / ARC).exists()), None)
    ents = load(p) if p else []
    ix = {n: i for i, (n, _) in enumerate(ents)}
    cache, out, muls = {}, [], {}
    for r in rows:
        if r['source_file'] in MUL:
            mf = r['source_file']
            if mf not in muls:
                _, strs, nl = parse_mul(next((Path(x) / mf).read_bytes() for x in roots if (Path(x) / mf).exists()))
                muls[mf] = strs, nl
            strs, nl = muls[mf]
            g = int(r['source_key'][1:])
            col = {codec.dec8(s) for s in strs[g * nl:(g + 1) * nl]}  # every column must carry the value
            out.append(codec.dec8(strs[g * nl]) if len(col) == 1 or r.get('value') == r['ja'] else None)
            continue
        e, li, f = split_key(r['source_key'])
        if e not in cache:
            cache[e] = codec.dec(ents[ix[e]][1]).split('\r\n')
        m = LINE.match(cache[e][li]) if li < len(cache[e]) else None
        out.append(dict(fields(m.group(1), m.group(2) or '')).get(f) if m else None)
    return out


# ---------------- CLI ----------------
def noop(prj):
    p = Path(prj) / SRC_REL / ARC
    d = p.read_bytes()
    ents = parse_arc(d)
    txt = [e for e in ents if e[0].endswith('.txt')]
    for e in txt:  # text layer identity: decode/encode every script byte-exact
        assert Codec().enc(Codec().dec(e[1])) == e[1], e[0]
    print(f'noop {ARC} entries={len(ents)} txt={len(txt)} bytes={len(d)} identical={build_arc(ents) == d}')
    for mf in MUL:  # parse_mul asserts the byte-identical rebuild
        _, strs, nl = parse_mul((Path(prj) / SRC_REL / mf).read_bytes())
        print(f'noop {mf} strings={len(strs)} languages={nl} messages={len(strs) // nl} identical=True')
    return 0


def slot_codes(used):
    """JIS level-2 kanji codes absent from the corpus, trail byte not ASCII punctuation (sjis_remap rule)."""
    for lead in list(range(0x98, 0xA0)) + list(range(0xE0, 0xEB)):
        for tr in list(range(0x40, 0x7F)) + list(range(0x80, 0xFD)):
            if tr in (0x5B, 0x5C, 0x5D, 0x7B, 0x7C, 0x7D):
                continue
            try:
                c = bytes([lead, tr]).decode('cp932')
            except UnicodeDecodeError:
                continue
            if c not in used and len(c) == 1 and c.encode('cp932') == bytes([lead, tr]):
                yield c


def probe(s):
    out, i, n = [], 0, 0
    for m in re.finditer(TOKEN.pattern + r'|\s+', s):
        seg = s[i:m.start()]
        out.append(''.join(chr(0xAC00 + (n + j) * 28 % 11172) for j in range(len(seg))))
        n += len(seg)
        out += [m.group(0)]
        i = m.end()
    seg = s[i:]
    return ''.join(out) + ''.join(chr(0xAC00 + (n + j) * 28 % 11172) for j in range(len(seg)))


def mutation(prj, out):
    rom = Path(prj) / SRC_REL
    rows = [dict(r, id=str(i), value=probe(r['ja'])) for i, r in enumerate(extract(rom))]
    used = set(''.join(Codec().dec(b) for n, b in load(rom) if n.endswith('.txt')))
    used |= {c for mf in MUL for s in parse_mul((rom / mf).read_bytes())[1] for c in s.decode('utf-8')}
    need = sorted({c for r in rows for c in r['value'] if 0xAC00 <= ord(c) <= 0xD7A3})
    codec = Codec(dict(zip(need, slot_codes(used))))
    assert len(codec.fwd) == len(need), 'not enough slot codes'
    inject(rows, rom, out, codec)
    got = read([out, rom], rows, codec)
    bad = [r['source_key'] for r, g in zip(rows, got) if g != r['value']]
    print(f'mutation rows={len(rows)} hangul={len(need)} mismatch={len(bad)} out={out}')
    for b in bad[:10]:
        print('MISMATCH', b)
    return 0 if not bad else 1


def selftest():
    s1 = '<label :start>\r\n<name 蓮二>\r\n<text 「乾杯！」#n「$4よし$4」>\r\n<keywait 0>\r\n<text 地の文>\r\n' \
         '<select 0,0,0:雪,1:陽向,outline:>\r\n<setdefaultname 0,山吹,湊人>\r\n'
    ents = [['a.txt', s1.encode('cp932')], ['00_info.bin', b'\xf7\x01\x02'], ['b.txt', '<text x>'.encode('cp932')]]
    d = build_arc(ents)
    assert parse_arc(d) == ents and struct.unpack_from('<II', d, 0) == (8 + 72 * 3, 3)
    offs = [struct.unpack_from('<I', d, 8 + 72 * i + 68)[0] for i in range(3)]
    assert all(o % 8 == 0 for o in offs) and len(d) == offs[-1] + 8
    rows = list(walk(ents, Codec()))
    got = [(f, v, spk) for _, _, _, _, f, v, spk in rows]
    assert got == [('name', '蓮二', ''), ('text', '「乾杯！」#n「$4よし$4」', '蓮二'), ('text', '地の文', ''),
                   ('opt0', '雪', ''), ('opt1', '陽向', ''), ('f1', '山吹', ''), ('f2', '湊人', ''), ('text', 'x', '')], got
    assert put('select', '0,0,0:雪,1:陽向,outline:', 'opt1', '히나타') == '0,0,0:雪,1:히나타,outline:'
    assert put('setdefaultname', '0,山吹,湊人', 'f2', '미나토') == '0,山吹,미나토'
    c = Codec({'가': '亞'})
    assert c.dec(c.enc('가あ')) == '가あ'
    assert next(slot_codes(set())) and probe('「$4よし$4」#n') .count('$4') == 2
    # .mul: 2 messages x 4 languages; a translated message fills every column, an untouched one stays byte-identical
    msgs = ['はい', 'Yes', '是', '是', 'データ#n保存', 'Save', '保存', '儲存']
    m = build_mul(bytes([4, 1, 0, 0]) + struct.pack('<I10I', 8, 2, *[0] * 9), [x.encode() for x in msgs])
    assert parse_mul(m)[2] == 4 and parse_mul(m)[1][4] == 'データ#n保存'.encode()
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        src, out = Path(t) / 'src', Path(t) / 'out'
        (src / 'script').mkdir(parents=True)
        (src / MUL[0]).write_bytes(m)
        rows = [r for r in extract(src) if r['source_file'] == MUL[0]]
        assert [(r['source_key'], r['ja']) for r in rows] == [('M0', 'はい'), ('M1', 'データ#n保存')]
        rows[0]['value'], rows[1]['value'] = '예·', rows[1]['ja']
        c = Codec({'예': '亞', '·': '唖'})
        assert inject(rows, src, out, c) == [MUL[0]] and read([out, src], rows, c) == ['예·', 'データ#n保存']
        got = parse_mul((out / MUL[0]).read_bytes())[1]
        assert got[:4] == ['亞唖'.encode()] * 4 and got[4:] == [x.encode() for x in msgs[4:]]
        try:
            inject([dict(rows[0], value='뷁')], src, Path(t) / 'o2', c)
            raise SystemExit('selftest: accepted unmapped Hangul in .mul')
        except UnicodeEncodeError:
            pass
    print('av_script_adapter selftest OK')
    return 0


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['noop', 'mutation', 'selftest'])
    ap.add_argument('-p')
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    if a.cmd == 'selftest':
        return selftest()
    if a.cmd == 'mutation':
        if not a.out or Path(a.out).exists():
            sys.exit('refuse: --out must be a new directory')
        return mutation(a.p, a.out)
    return noop(a.p)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
