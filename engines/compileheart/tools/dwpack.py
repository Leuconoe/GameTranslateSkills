#!/usr/bin/env python3
"""dwpack.py - Compile Heart / Idea Factory 'DW_PACK' (.pac) archives + 'neptunia' Huffman codec (shared tool).

PAC: 'DW_PACK\\0', u32 0, u32 count, u32 0; then count x 0x120 entries:
  u32 0, u32 index, char name[0x104] (cp932, '\\' separators), u32 0, u32 zsize, u32 size, u32 packed, u32 offset
  (offset relative to data start = 0x14 + count*0x120). packed=0: stored.
Packed payload (quickbms 'neptunia'): u32 0x1234, u32 chunks, u32 chunk_size (0x20000), u32 header_size
  (0x10 + 12*chunks), chunks x (u32 size, u32 zsize, u32 offset rel. to header end); without the 0x1234 magic the
  payload is one bare Huffman block ('neptunia0'). Each block = pre-order byte Huffman tree (bit 1 = node: left
  (bit 0) subtree then right (bit 1) subtree; bit 0 = leaf + 8 bit symbol), then the codes; bits MSB first.

  python -I dwpack.py list <pac>
  python -I dwpack.py extract <pac> <out dir> [--only REGEX]      decoded files (name '\\' -> '/')
  python -I dwpack.py repack <pac> <replacement root> <out pac>   files present under the root (same relative
          path) replace their entries: re-encoded and appended after the last payload; every other byte (header
          slots, untouched payloads, entry order) stays identical. No replacement = byte-identical copy.
  python -I dwpack.py verify <pac> <replacement root> [<source pac>]  replaced entries == root files; others
          == source payload bytes (or, without a source, decode with the right size)
  python -I dwpack.py selftest
"""
import heapq
import os
import re
import struct
import sys

MAGIC = b'DW_PACK\0'
ESZ = 0x120


# ---------------- Huffman codec
class _Bits:
    def __init__(self, b):
        self.b, self.p = b, 0

    def bit(self):
        v = (self.b[self.p >> 3] >> (7 - (self.p & 7))) & 1
        self.p += 1
        return v

    def byte(self):
        v = 0
        for _ in range(8):
            v = v << 1 | self.bit()
        return v


def _tree(br):
    """-> (root, left, right): leaves are ints < 256, nodes 256+."""
    left, right = {}, {}
    nxt = [256]

    def rec():
        if br.bit():
            n = nxt[0]
            nxt[0] += 1
            assert n < 2048, 'tree too large'
            left[n] = rec()
            right[n] = rec()
            return n
        return br.byte()
    return rec(), left, right


def huff_decode(b, size):
    br = _Bits(b)
    root, L, R = _tree(br)
    if root < 256:
        return bytes([root]) * size
    codes = {}

    def walk(n, c, ln):
        if n < 256:
            codes[n] = (c, ln)
        else:
            walk(L[n], c << 1, ln + 1)
            walk(R[n], c << 1 | 1, ln + 1)
    walk(root, 0, 0)
    K = max(ln for _, ln in codes.values())
    out = bytearray(size)
    if K <= 20:
        sym = [0] * (1 << K)
        lens = [0] * (1 << K)
        for s, (c, ln) in codes.items():
            base = c << (K - ln)
            for v in range(base, base + (1 << (K - ln))):
                sym[v], lens[v] = s, ln
        s = format(int.from_bytes(b, 'big'), f'0{len(b) * 8}b') + '0' * K  # bit string, zero-padded tail
        p = br.p
        for i in range(size):
            v = int(s[p:p + K], 2)
            out[i] = sym[v]
            p += lens[v]
        return bytes(out)
    for i in range(size):  # rare: very deep tree
        n = root
        while n >= 256:
            n = R[n] if br.bit() else L[n]
        out[i] = n
    return bytes(out)


def huff_encode(data):
    freq = [0] * 256
    for x in data:
        freq[x] += 1
    syms = [s for s in range(256) if freq[s]]
    bits = []
    if len(syms) <= 1:
        s = syms[0] if syms else 0
        bits.append(0)
        bits.extend((s >> (7 - k)) & 1 for k in range(8))
        codes = {s: ''}
    else:
        h = [(freq[s], s, s) for s in syms]  # (weight, tiebreak, tree)
        heapq.heapify(h)
        t = 256
        while len(h) > 1:
            a, b = heapq.heappop(h), heapq.heappop(h)
            heapq.heappush(h, (a[0] + b[0], t, (a[2], b[2])))
            t += 1
        codes = {}

        def ser(n, c):
            if isinstance(n, tuple):
                bits.append(1)
                ser(n[0], c + '0')
                ser(n[1], c + '1')
            else:
                bits.append(0)
                bits.extend((n >> (7 - k)) & 1 for k in range(8))
                codes[n] = c
        ser(h[0][2], '')
    s = ''.join(map(str, bits)) + ''.join(codes[x] for x in data)
    s += '0' * (-len(s) % 8)
    return int(s, 2).to_bytes(len(s) // 8, 'big') if s else b''


def unpack_payload(z, size):
    if len(z) >= 16 and struct.unpack_from('<I', z, 0)[0] == 0x1234:
        n, cs, ho = struct.unpack_from('<3I', z, 4)
        out = bytearray()
        for i in range(n):
            us, zs, off = struct.unpack_from('<3I', z, 16 + 12 * i)
            out += huff_decode(z[ho + off:ho + off + zs], min(us, size - len(out)))
        assert len(out) == size, (len(out), size)
        return bytes(out)
    return huff_decode(z, size)


def pack_payload(data, chunk=0x20000):
    parts = [huff_encode(data[i:i + chunk]) for i in range(0, max(len(data), 1), chunk)]
    ho = 16 + 12 * len(parts)
    hd = struct.pack('<4I', 0x1234, len(parts), chunk, ho)
    off = 0
    for i, p in enumerate(parts):
        hd += struct.pack('<3I', min(chunk, len(data) - i * chunk), len(p), off)
        off += len(p)
    return hd + b''.join(parts)


# ---------------- archive
def parse(path):
    with open(path, 'rb') as f:
        h = f.read(0x14)
        assert h[:8] == MAGIC, h[:8]
        n = struct.unpack_from('<I', h, 0xC)[0]
        E = f.read(n * ESZ)
    ents = []
    for i in range(n):
        e = E[i * ESZ:(i + 1) * ESZ]
        z0, idx = struct.unpack_from('<II', e)
        name = e[8:0x10C].split(b'\0')[0].decode('cp932')
        z1, zs, sz, pk, off = struct.unpack_from('<5I', e, 0x10C)
        ents.append(dict(i=i, idx=idx, name=name, zsize=zs, size=sz, packed=pk, off=off))
    return dict(n=n, data=0x14 + n * ESZ, ents=ents)


def read_entry(path, pac, e, raw=False):
    with open(path, 'rb') as f:
        f.seek(pac['data'] + e['off'])
        z = f.read(e['zsize'])
    if raw or not e['packed']:
        return z
    return unpack_payload(z, e['size'])


def rel(name):
    return name.replace('\\', '/')


def repack(src, root, out):
    pac = parse(src)
    repl = {}
    for e in pac['ents']:
        p = os.path.join(root, rel(e['name']))
        if os.path.isfile(p):
            repl[e['i']] = open(p, 'rb').read()
    end = max((e['off'] + e['zsize'] for e in pac['ents']), default=0)
    with open(src, 'rb') as f:
        blob = bytearray(f.read())
    tail = bytearray()
    for i, data in sorted(repl.items()):
        e = pac['ents'][i]
        z = pack_payload(data) if e['packed'] else data
        assert unpack_payload(z, len(data)) == data if e['packed'] else True
        o = 0x14 + i * ESZ + 0x10C
        struct.pack_into('<5I', blob, o, 0, len(z), len(data), e['packed'], end + len(tail))
        tail += z
    data_end = pac['data'] + end
    blob = blob[:data_end] + tail + blob[data_end:]  # keep any trailing bytes after the last payload
    tmp = out + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(blob)
    os.replace(tmp, out)
    return sorted(pac['ents'][i]['name'] for i in repl)


def verify(path, root, src=None):
    """Replaced entries (file under root) must decode to that file. With src, every other entry's stored payload
    must equal the source pac's (no decode needed); without src every entry is decoded and size-checked."""
    pac = parse(path)
    sp = parse(src) if src else None
    assert not sp or [(e['idx'], e['name']) for e in sp['ents']] == [(e['idx'], e['name']) for e in pac['ents']]
    bad = 0
    for e in pac['ents']:
        p = os.path.join(root, rel(e['name'])) if root else ''
        if p and os.path.isfile(p):
            ok = read_entry(path, pac, e) == open(p, 'rb').read()
        elif sp:
            ok = read_entry(path, pac, e, raw=True) == read_entry(src, sp, sp['ents'][e['i']], raw=True)
        else:
            ok = len(read_entry(path, pac, e)) == e['size']
        if not ok:
            bad += 1
            print('MISMATCH', e['name'])
    return bad


# ---------------- selftest (synthetic, no title data)
def selftest():
    import random
    import tempfile
    rnd = random.Random(7)
    for data in (b'', b'a', b'aaaa', bytes(range(256)) * 3, bytes(rnd.choice(b'abcdeeeeeee\x00\xff') for _ in range(5000)),
                 bytes(rnd.getrandbits(8) for _ in range(0x20000 + 77))):
        z = pack_payload(data)
        assert unpack_payload(z, len(data)) == data
        assert huff_decode(huff_encode(data), len(data)) == data
    # skewed distribution -> deep codes (> 20 bit fallback path)
    fib = [1, 1]
    while len(fib) < 26:
        fib.append(fib[-1] + fib[-2])
    deep =bytes([k for k, f in enumerate(fib) for _ in range(f)][:200000])
    assert huff_decode(huff_encode(deep), len(deep)) == deep
    with tempfile.TemporaryDirectory() as td:
        files = {'a\\x.txt': b'hello' * 100, 'b\\y.bin': bytes(range(200)), 'c\\stored.dat': b'raw!'}
        body, ents = b'', []
        for i, (n, d) in enumerate(files.items()):
            pk = 0 if n.endswith('.dat') else 1
            z = pack_payload(d) if pk else d
            ents.append(struct.pack('<II', 0, i) + n.encode().ljust(0x104, b'\0') + struct.pack('<5I', 0, len(z), len(d), pk, len(body)))
            body += z
        src = os.path.join(td, 'T.pac')
        open(src, 'wb').write(MAGIC + struct.pack('<3I', 0, len(files), 0) + b''.join(ents) + body)
        pac = parse(src)
        assert [read_entry(src, pac, e) for e in pac['ents']] == list(files.values())
        root = os.path.join(td, 'r')
        out = os.path.join(td, 'O.pac')
        assert repack(src, root, out) == [] and open(out, 'rb').read() == open(src, 'rb').read()
        os.makedirs(os.path.join(root, 'a'))
        os.makedirs(os.path.join(root, 'c'))
        open(os.path.join(root, 'a', 'x.txt'), 'wb').write(b'LONGER replacement ' * 50)
        open(os.path.join(root, 'c', 'stored.dat'), 'wb').write(b'')
        assert repack(src, root, out) == ['a\\x.txt', 'c\\stored.dat']
        assert verify(out, root) == 0
        o = open(out, 'rb').read()
        s = open(src, 'rb').read()
        assert o[:len(s)][0x14 + ESZ:0x14 + 2 * ESZ] == s[0x14 + ESZ:0x14 + 2 * ESZ]  # untouched entry slot identical
        assert o.startswith(s[:0x14]) and o[parse(out)['data']:].startswith(body)  # old payloads kept in place
    print('selftest ok')


def main(a):
    if not a or a[0] == 'selftest':
        return selftest()
    cmd = a[0]
    if cmd == 'list':
        pac = parse(a[1])
        for e in pac['ents']:
            print(f"{e['idx']}\t{e['name']}\t{e['size']}\t{e['zsize']}\t{e['packed']}")
    elif cmd == 'extract':
        pac = parse(a[1])
        only = re.compile(a[a.index('--only') + 1]) if '--only' in a else None
        n = 0
        for e in pac['ents']:
            if only and not only.search(e['name']):
                continue
            p = os.path.join(a[2], rel(e['name']))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, 'wb').write(read_entry(a[1], pac, e))
            n += 1
        print('extracted', n)
    elif cmd == 'repack':
        print('replaced', len(repack(a[1], a[2], a[3])))
    elif cmd == 'verify':
        bad = verify(a[1], a[2] if len(a) > 2 else None, a[3] if len(a) > 3 else None)
        print('verify', 'ok' if not bad else f'{bad} mismatches')
        return 1 if bad else 0
    else:
        print(__doc__)
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]) or 0)
