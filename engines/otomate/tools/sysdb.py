"""GBIN (GBNL footer) and GSTR (GSTL header) UTF-8 table codec with exact string-pool rebuild.

GBNL footer (64 B, last): u32@+0x18 rows, +0x1C row_size, +0x20 nfields, +0x24 field_desc_off,
  +0x2C data_off; field desc = u16 type, u16 offset; type 5 = string (u64 offset into pool at data_off).
GSTL header: u32@0x14 entry_off, @0x18 count, @0x1C entry_size(0x18), @0x2C data_off;
  entry = u64 key_off, u64 id, u64 text_off (pool-relative).
Keys: gbin 'r<row>:<field offset>', gstr 'id<id>'.
usage: python -I sysdb.py roundtrip <DATABASE dir>
"""
import os, struct, sys

ENC = 'utf-8'  # pool encoding; Compile Heart Neptunia DBs are cp932 (set sysdb.ENC = 'cp932')


def _cstr(b, o):
    return b[o:b.index(b'\0', o)].decode(ENC)


def gbin_parse(b):
    fo = b.rfind(b'GBNL')
    assert fo > 0 and len(b) - fo == 64
    h = struct.unpack_from('<12I', b, fo + 4)
    nrow, rs, nf, fd, do = h[5], h[6], h[7], h[8], h[10]
    fields = [struct.unpack_from('<HH', b, fd + 4 * i) for i in range(nf)]
    ptrs = {}  # (row, foff) -> pool offset
    for r in range(nrow):
        for t, o in fields:
            if t == 5:
                ptrs[(r, o)] = struct.unpack_from('<Q', b, r * rs + o)[0]
    return dict(b=b, fo=fo, rs=rs, do=do, ptrs=ptrs)


def gbin_strings(g):
    return {f'r{r}:{o}': _cstr(g['b'], g['do'] + p) for (r, o), p in g['ptrs'].items()}


def _pool(b, do, end, refs, repl):
    """Rebuild pool [do:end). refs: key -> old offset; repl: key -> new text. Unreferenced bytes kept in place order."""
    old = b[do:end]
    # split pool into NUL-terminated segments at original positions
    segs, c = [], 0
    while c < len(old):
        n = old.find(b'\0', c)
        n = len(old) if n < 0 else n + 1
        segs.append((c, old[c:n])); c = n
    by_old = {}
    for k, p in refs.items():
        by_old.setdefault(p, []).append(k)
    out, newoff, keymap = bytearray(), {}, {}
    for so, raw in segs:
        newoff[so] = len(out)
        ks = by_old.get(so, [])
        tx = {repl[k] for k in ks if k in repl}
        if tx:
            # first key keeps the shared slot; differing translations of a shared slot get their own copies
            first = repl.get(ks[0], raw[:-1].decode(ENC)) if ks else None
            out += first.encode(ENC) + b'\0'
            for k in ks:
                t = repl.get(k)
                if t is not None and t != first:
                    keymap[k] = None  # appended later
        else:
            out += raw
    for k in [k for k, v in keymap.items() if v is None]:
        keymap[k] = len(out); out += repl[k].encode(ENC) + b'\0'
    res = {k: keymap.get(k, newoff[p]) for k, p in refs.items()}
    return bytes(out), res


def gbin_build(g, repl=None):
    repl = repl or {}
    b = g['b']
    refs = {f'r{r}:{o}': p for (r, o), p in g['ptrs'].items()}
    pool, newp = _pool(b, g['do'], g['fo'], refs, repl)
    head = bytearray(b[:g['do']])
    for (r, o) in g['ptrs']:
        struct.pack_into('<Q', head, r * g['rs'] + o, newp[f'r{r}:{o}'])
    return bytes(head) + pool + b[g['fo']:]


def gstr_parse(b):
    assert b[:4] == b'GSTL'
    eo, n, es, do = (struct.unpack_from('<I', b, x)[0] for x in (0x14, 0x18, 0x1C, 0x2C))
    assert es == 0x18
    ents = [struct.unpack_from('<QQQ', b, eo + i * es) for i in range(n)]
    return dict(b=b, eo=eo, do=do, ents=ents)


def gstr_strings(g):
    b, do = g['b'], g['do']
    return {f'id{i}': _cstr(b, do + t) for k, i, t in g['ents']}


def gstr_build(g, repl=None):
    repl = repl or {}
    b, do = g['b'], g['do']
    refs = {}
    for k, i, t in g['ents']:
        refs[f'k{i}'] = k; refs[f'id{i}'] = t
    pool, newp = _pool(b, do, len(b), refs, repl)
    head = bytearray(b[:do])
    for n, (k, i, t) in enumerate(g['ents']):
        struct.pack_into('<QQQ', head, g["eo"] + n * 0x18, newp[f"k{i}"], i, newp[f'id{i}'])
    return bytes(head) + pool


def _rt(path):
    b = open(path, 'rb').read()
    P, S, B = (gbin_parse, gbin_strings, gbin_build) if path.endswith('.gbin') else (gstr_parse, gstr_strings, gstr_build)
    g = P(b)
    assert B(g) == b, f'no-op differs {path}'
    ss = S(g)
    repl = {k: v + 'あい'[:len(k) % 2 + 1] for k, v in ss.items()}
    g2 = P(B(g, repl))
    assert S(g2) == repl, f'edit read-back differs {path}'
    return len(ss)


if __name__ == '__main__':
    n = f = 0
    for fn in sorted(os.listdir(sys.argv[2])):
        if fn.endswith(('.gbin', '.gstr')):
            n += _rt(os.path.join(sys.argv[2], fn)); f += 1
    print(f'roundtrip OK files={f} strings={n}')
