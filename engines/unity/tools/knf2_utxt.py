"""knf2_utxt.py - Cybird Knf2 / UniScript.Decoder text table (`*_text_*.bytes`, magic UTXT) codec.

Format (recovered from TextTableReader / BinaryDataReader / MultiBytesReader disassembly, Ikemen Sengoku Switch):
  'UTXT' | u32 version | u32 creation time | u32 body_start | vu count | count x vu byte length | 'TEND' | body
  vu  = unsigned big-endian base-128 varint, bit7 = more, at most 4 bytes (28 bits; a 5th byte = reader ErrorValue).
  body_start = offset right after 'TEND' (Ready fails unless the reader is exactly there); the body is copied into its
  own array, so string i (1-based id) = body[start_i : start_i + len_i], start = running sum of the lengths.
  A string is a run of vu values: 0 = '\\n', v > 0 = chartable[v - 1]; chartable = the TextAsset `chartable`
  (UTF-8 m_Script, indexed as a .NET string incl. its CR/LF row breaks). Characters are re-encoded with their first
  index in the table; Korean = characters appended to the chartable (larger indices just take more varint bytes).

  python -I knf2_utxt.py decode   <text.bytes> <CT> <out.tsv>          id<TAB>text (escaped \\n \\r \\t \\\\)
  python -I knf2_utxt.py encode   <text.bytes> <CT> <in.tsv> <out.bytes> <out_chartable.txt>
          in.tsv: id, text[, ko] - a non-empty ko (else text) replaces string id; missing chars are appended to CT
  python -I knf2_utxt.py noop     <text.bytes> <CT>     decode -> encode with the same table == byte-identical
  python -I knf2_utxt.py mutation <text.bytes> <CT>     every string -> Hangul probe (newlines kept), CT extended,
          encode -> decode == probes; with CT in an .assets file the new chartable is also saved into that file in
          memory, reloaded, and every other object compared raw-exact
  python -I knf2_utxt.py setct    <assets> <path_id> <chartable.txt> <out assets>   write a chartable TextAsset
  python -I knf2_utxt.py selftest
  CT = chartable.txt (UTF-8, read without newline translation) or <file.assets>[:<path_id>] (TextAsset `chartable`).
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir

MAGIC, TEND = b'UTXT', b'TEND'


def rvu(b, p):
    v = 0
    for _ in range(4):
        x = b[p]; p += 1
        v = (v << 7) | (x & 0x7F)
        if not x & 0x80:
            return v, p
    raise ValueError(f'varint longer than 4 bytes at {p - 4}')


def wvu(v):
    assert 0 <= v < 1 << 28, v
    out = [v & 0x7F]
    v >>= 7
    while v:
        out.append(0x80 | (v & 0x7F)); v >>= 7
    return bytes(reversed(out))


def parse(data):
    assert data[:4] == MAGIC, 'not a UTXT table'
    ver, ctime, start = struct.unpack_from('<III', data, 4)
    n, p = rvu(data, 16)
    lens = []
    for _ in range(n):
        v, p = rvu(data, p); lens.append(v)
    assert data[p:p + 4] == TEND and p + 4 == start, 'TEND / body_start mismatch'
    body = data[start:]
    assert sum(lens) == len(body), 'length table != body size'
    return dict(version=ver, ctime=ctime, lens=lens, body=body)


def decode(data, ct):
    t = parse(data)
    out, off = [], 0
    for ln in t['lens']:
        q, s = off, []
        while q < off + ln:
            v, q = rvu(t['body'], q)
            s.append('\n' if v == 0 else ct[v - 1])
        assert q == off + ln, 'string overruns its length'
        out.append(''.join(s)); off += ln
    return out


def extend(ct, texts):
    have = set(ct)
    new = sorted({c for s in texts for c in s if c != '\n' and c not in have})
    return ct + ''.join(new), new


def encode(texts, ct, version=1, ctime=0):
    idx = {}
    for i, c in enumerate(ct):
        idx.setdefault(c, i + 1)
    strs = [b''.join(wvu(0) if c == '\n' else wvu(idx[c]) for c in s) for s in texts]
    head = b''.join([wvu(len(strs))] + [wvu(len(s)) for s in strs]) + TEND
    start = 16 + len(head)
    return MAGIC + struct.pack('<III', version, ctime, start) + head + b''.join(strs)


def esc(s):
    return s.replace('\\', '\\\\').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')


def unesc(s):
    import re
    return re.sub(r'\\(.)', lambda m: {'n': '\n', 'r': '\r', 't': '\t', '\\': '\\'}[m.group(1)], s)


def _ct_obj(spec):
    """(env, object, chartable str) for <file.assets>[:path_id]; UnityPy via ucommon."""
    from ucommon import load_env
    f, _, pid = spec.rpartition(':') if spec.rpartition(':')[2].isdigit() else (spec, '', '')
    p = Path(f)
    rom = next((a for a in p.parents if a.name.startswith('romfs')), None)
    env = load_env(p, p.relative_to(rom).as_posix() if rom else '', rom)
    for o in env.objects:
        if o.type.name == 'TextAsset' and (o.path_id == int(pid) if pid else o.peek_name() == 'chartable'):
            t = o.read_typetree()
            return env, o, t['m_Script']
    raise SystemExit(f'chartable not found in {spec}')


def load_ct(spec):
    if spec.endswith('.txt'):
        return Path(spec).read_bytes().decode('utf-8')
    return _ct_obj(spec)[2]


def set_ct(env, o, ct):
    t = o.read_typetree(); t['m_Script'] = ct; o.save_typetree(t)
    return env.file.save(packer='original')


def raw_objs(env):
    return {o.path_id: o.get_raw_data() for o in env.objects}


def probe(s, k):
    """Hangul probe of the same line structure; cycles through many syllables so new indices get long varints."""
    return '\n'.join(''.join(chr(0xAC00 + (k * 7 + j * 13) % 11172) for j in range(max(1, len(ln)))) if ln else ''
                     for ln in s.split('\n'))


def noop(data, ct):
    t = parse(data)
    out = encode(decode(data, ct), ct, t['version'], t['ctime'])
    return out == data


def mutation(data, ct, ct_spec=None):
    t = parse(data)
    texts = decode(data, ct)
    probes = [probe(s, k) for k, s in enumerate(texts)]
    ct2, new = extend(ct, probes)
    out = encode(probes, ct2, t['version'], t['ctime'])
    assert decode(out, ct2) == probes, 'probe decode mismatch'
    assert decode(out, ct2 + 'X') == probes  # appended entries never shift old indices
    res = dict(strings=len(texts), new_chars=len(new), bytes_in=len(data), bytes_out=len(out),
               max_index=len(ct2))
    if ct_spec and not ct_spec.endswith('.txt'):
        import UnityPy
        env, o, _ = _ct_obj(ct_spec)
        before = raw_objs(env)
        saved = set_ct(env, o, ct2)
        env2 = UnityPy.load(saved)
        o2 = next(x for x in env2.objects if x.path_id == o.path_id)
        ct_back = o2.read_typetree()['m_Script']
        assert ct_back == ct2, 'chartable read-back mismatch'
        assert decode(out, ct_back) == probes
        after = raw_objs(env2)
        diff = [k for k in before if k != o.path_id and before[k] != after.get(k)]
        assert not diff and set(before) == set(after), f'other objects changed: {diff[:5]}'
        res.update(assets_bytes=len(saved), other_objects_exact=len(before) - 1)
    return res


def read_tsv(path):
    lines = Path(path).read_bytes().decode('utf-8-sig').split('\n')
    hdr = lines[0].rstrip('\r').split('\t')
    return [dict(zip(hdr, ln.rstrip('\r').split('\t'))) for ln in lines[1:] if ln.strip()]


def selftest():
    for v in (0, 1, 127, 128, 16383, 16384, (1 << 28) - 1):
        assert rvu(wvu(v), 0) == (v, len(wvu(v)))
    assert wvu(128) == b'\x81\x00' and wvu(4328) == b'\xa1\x68'
    ct = 'ab\r\nc\u3042'
    texts = ['ab', 'c\n\u3042a', '', 'b']
    d = encode(texts, ct, 1, 2161328)
    assert decode(d, ct) == texts and noop(d, ct)
    assert esc('a\\n\n\t') == 'a\\\\n\\n\\t' and unesc(esc('a\\n\n\t\r')) == 'a\\n\n\t\r'
    big = ct + ''.join(chr(0x4E00 + i) for i in range(200))
    d2 = encode(['\u4e00' + chr(0x4E00 + 199)], big)
    assert decode(d2, big) == ['\u4e00' + chr(0x4E00 + 199)]
    r = mutation(d, ct)
    assert r['strings'] == 4 and r['new_chars'] > 0
    print('knf2_utxt selftest OK')


def main(a):
    cmd = a[0] if a else ''
    if cmd == 'selftest':
        return selftest()
    if cmd == 'decode':
        data, ct = Path(a[1]).read_bytes(), load_ct(a[2])
        rows = decode(data, ct)
        Path(a[3]).write_text('id\ttext\n' + ''.join(f'{i}\t{esc(s)}\n' for i, s in enumerate(rows, 1)),
                              encoding='utf-8', newline='\n')
        print(f'decoded {len(rows)} strings -> {a[3]}')
    elif cmd == 'encode':
        data, ct = Path(a[1]).read_bytes(), load_ct(a[2])
        t = parse(data)
        texts = decode(data, ct)
        for r in read_tsv(a[3]):
            i = int(r['id']) - 1
            assert 0 <= i < len(texts), r['id']
            texts[i] = unesc(r.get('ko') or r['text'])
        ct2, new = extend(ct, texts)
        out = encode(texts, ct2, t['version'], t['ctime'])
        assert decode(out, ct2) == texts
        Path(a[4]).write_bytes(out)
        Path(a[5]).write_bytes(ct2.encode('utf-8'))
        print(f'encoded {len(texts)} strings, +{len(new)} chars -> {a[4]} ({len(out)} B), {a[5]}')
    elif cmd == 'noop':
        ok = noop(Path(a[1]).read_bytes(), load_ct(a[2]))
        print('noop', 'PASS byte-identical' if ok else 'FAIL'); return 0 if ok else 1
    elif cmd == 'mutation':
        print('mutation PASS', mutation(Path(a[1]).read_bytes(), load_ct(a[2]), a[2]))
    elif cmd == 'setct':
        env, o, _ = _ct_obj(f'{a[1]}:{a[2]}')
        Path(a[4]).write_bytes(set_ct(env, o, Path(a[3]).read_bytes().decode('utf-8')))
        print(f'chartable -> {a[4]}')
    else:
        print(__doc__); return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]) or 0)
