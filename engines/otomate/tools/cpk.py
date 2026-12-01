"""Minimal CRI CPK reader (TOC/ITOC, @UTF tables, CRILAYLA).
usage: python -I cpk.py list <file.cpk>
       python -I cpk.py extract <file.cpk> <outdir> [name-filter-substring]
       python -I cpk.py repack <src.cpk> <out.cpk> <replace_dir>   (writer: changed files stored uncompressed;
                                                                    ITOC/ID-only CPK: same-size in-place only)
       python -I cpk.py verify <file.cpk> <root> [<root> ...]
       python -I cpk.py selftest
Masked (encrypted) @UTF header/TOC/ITOC tables are read and also written: repack unmasks, patches, re-masks.
"""
import os, struct, sys

TYPES = {0: '>B', 1: '>b', 2: '>H', 3: '>h', 4: '>I', 5: '>i', 6: '>Q', 7: '>q', 8: '>f'}


def _decrypt(b):
    out, m = bytearray(b), 0x655F
    for i in range(len(out)):
        out[i] ^= m & 0xFF
        m = (m * 0x4115) & 0xFFFFFFFF
    return bytes(out)


def utf_table(buf):
    """Parse one @UTF table -> list of row dicts."""
    if buf[:4] != b'@UTF':
        buf = _decrypt(buf)
    assert buf[:4] == b'@UTF', 'not @UTF'
    b = buf[8:]
    _, rows_off, str_off, data_off, _name, ncol, rowlen, nrow = struct.unpack_from('>HHIIIHHI', b, 0)

    def cstr(o):
        o += str_off
        return b[o:b.index(b'\0', o)].decode('utf-8', 'replace')

    def val(t, o):
        if t == 0xA:
            return cstr(struct.unpack_from('>I', b, o)[0]), 4
        if t == 0xB:
            do, ds = struct.unpack_from('>II', b, o)
            return b[data_off + do:data_off + do + ds], 8
        f = TYPES[t]
        return struct.unpack_from(f, b, o)[0], struct.calcsize(f)

    cols, p = [], 24
    for _ in range(ncol):
        flags = b[p]; name = cstr(struct.unpack_from('>I', b, p + 1)[0]); p += 5
        st, t, const = flags & 0xF0, flags & 0x0F, None
        if st in (0x30, 0x70):
            const, n = val(t, p); p += n
        cols.append((name, st, t, const))
    out = []
    for r in range(nrow):
        p, row = rows_off + r * rowlen, {}
        for name, st, t, const in cols:
            if st == 0x50:
                row[name], n = val(t, p); p += n
            elif st in (0x30, 0x70):
                row[name] = const
            else:
                row[name] = None
        out.append(row)
    return out


def _chunk(f, off):
    f.seek(off + 8); size = struct.unpack('<Q', f.read(8))[0]
    return f.read(size)


def entries(path):
    with open(path, 'rb') as f:
        head = utf_table(_chunk(f, 0))[0]
        toc, content = head.get('TocOffset') or 0, head.get('ContentOffset') or 0
        res = []
        if toc:
            add = min(toc, content) if content else toc
            for r in utf_table(_chunk(f, toc)):
                d = r.get('DirName') or ''
                name = f"{d}/{r['FileName']}" if d else r['FileName']
                res.append(dict(name=name, offset=r['FileOffset'] + add, size=r['FileSize'],
                                extract=r.get('ExtractSize') or r['FileSize'], id=r.get('ID')))
        elif head.get('ItocOffset'):
            align = head.get('Align') or 1
            it = utf_table(_chunk(f, head['ItocOffset']))[0]
            items = []
            for key in ('DataL', 'DataH'):
                if it.get(key):
                    items += utf_table(it[key])
            items.sort(key=lambda r: r['ID'])
            off = content
            for r in items:
                size = r['FileSize']; ext = r.get('ExtractSize') or size
                res.append(dict(name=f"{r['ID']:05d}.bin", offset=off, size=size, extract=ext, id=r['ID']))
                off += size
                if off % align: off += align - off % align
        return head, res


def crilayla(src):
    usize, hoff = struct.unpack_from('<II', src, 8)
    res = bytearray(usize + 0x100)
    res[:0x100] = src[hoff + 0x10:hoff + 0x110]
    st = {'i': len(src) - 0x100 - 1, 'pool': 0, 'left': 0}

    def bits(n):
        v = 0
        while n:
            if not st['left']:
                st['pool'] = src[st['i']]; st['left'] = 8; st['i'] -= 1
            k = min(st['left'], n)
            v = (v << k) | ((st['pool'] >> (st['left'] - k)) & ((1 << k) - 1))
            st['left'] -= k; n -= k
        return v

    out_end, done = 0x100 + usize - 1, 0
    while done < usize:
        if bits(1):
            ref = out_end - done + bits(13) + 3
            ln = 3
            for w in (2, 3, 5, 8):
                x = bits(w); ln += x
                if x != (1 << w) - 1:
                    break
            else:
                while True:
                    x = bits(8); ln += x
                    if x != 255:
                        break
            for _ in range(ln):
                res[out_end - done] = res[ref]; ref -= 1; done += 1
        else:
            res[out_end - done] = bits(8); done += 1
    return bytes(res)


def read(path, e):
    with open(path, 'rb') as f:
        f.seek(e['offset']); d = f.read(e['size'])
    return crilayla(d) if d[:8] == b'CRILAYLA' else d


def _cells(b, chunk_off):
    """byte offset + struct format of every per-row cell of the (unencrypted) @UTF table at chunk_off."""
    base = chunk_off + 16
    assert b[base:base + 4] == b'@UTF', 'encrypted/absent @UTF table: writer refuses'
    t = base + 8
    _, rows_off, str_off, _, _, ncol, rowlen, nrow = struct.unpack_from('>HHIIIHHI', b, t)
    cols, p = [], t + 24
    for _ in range(ncol):
        fl = b[p]; no = struct.unpack_from('>I', b, p + 1)[0] + t + str_off; p += 5
        name, ty = bytes(b[no:b.index(b'\0', no)]).decode(), fl & 0xF
        fmt = '>I' if ty == 0xA else '>Q' if ty == 0xB else TYPES[ty]
        if fl & 0xF0 in (0x30, 0x70):
            p += struct.calcsize(fmt)
        cols.append((name, fl & 0xF0, fmt))
    rows = []
    for r in range(nrow):
        q, row = t + rows_off + r * rowlen, {}
        for name, st, fmt in cols:
            if st == 0x50:
                row[name] = (q, fmt); q += struct.calcsize(fmt)
        rows.append(row)
    return rows


def _mask(b, off):
    """XOR-mask (= unmask: the stream is an involution) the @UTF table of the chunk at off, in place."""
    size = struct.unpack_from('<Q', b, off + 8)[0]
    b[off + 16:off + 16 + size] = _decrypt(bytes(b[off + 16:off + 16 + size]))


def _unmask(b, offs):
    """Unmask the masked @UTF tables of the chunks at offs (in place); returns the offsets that were masked."""
    done = []
    for off in offs:
        if b[off + 16:off + 20] != b'@UTF':
            _mask(b, off)
            assert b[off + 16:off + 20] == b'@UTF', f'chunk at {off}: not an @UTF table'
            done.append(off)
    return done


def repack(src, repl):
    """Rebuild src CPK with {name: bytes} replaced. Header/TOC/GTOC and every untouched file stay in place;
    replacements are appended uncompressed (aligned) after the content, ETOC moves to the end.
    Masked (encrypted) header/TOC/ITOC tables are unmasked for patching and masked again in the output.
    No replacements -> byte-identical output."""
    b = bytearray(open(src, 'rb').read())
    head, es = entries(src)
    names = {e['name']: i for i, e in enumerate(es)}
    unknown = sorted(set(repl) - set(names))
    assert not unknown, f'not in CPK: {unknown[:5]}'
    if not repl:
        return bytes(b)
    masked = _unmask(b, [0] + [o for o in (head.get('TocOffset'), head.get('ItocOffset')) if o])
    out = bytearray(repack_plain(b, head, es, names, repl))
    for off in masked:  # header/TOC/ITOC chunks keep their offsets: re-apply the mask
        _mask(out, off)
    return bytes(out)


def repack_plain(b, head, es, names, repl):
    if not head.get('TocOffset'):
        return _repack_itoc(b, head, es, names, repl)
    h = _cells(b, 0)[0]
    toc = _cells(b, head['TocOffset'])
    get = lambda c: struct.unpack_from(c[1], b, c[0])[0]
    put = lambda c, v: struct.pack_into(c[1], b, c[0], v)
    etoc, align = get(h['EtocOffset']), head.get('Align') or 1
    assert etoc + get(h['EtocSize']) == len(b), 'ETOC must end the file'
    add = min(head['TocOffset'], head['ContentOffset'])
    parts, pos, dp, dd = [bytes(b[etoc:])], etoc, 0, 0  # parts[0] = ETOC chunk (moved last)
    for name in sorted(repl, key=names.get):
        r, d = toc[names[name]], repl[name]
        pad = -pos % align
        dp += len(d) - get(r['FileSize']); dd += len(d) - get(r['ExtractSize'])
        put(r['FileSize'], len(d)); put(r['ExtractSize'], len(d)); put(r['FileOffset'], pos + pad - add)
        parts.append(b'\0' * pad + d); pos += pad + len(d)
    if repl:
        parts.append(b'\0' * (-pos % align)); pos += -pos % align
        put(h['EtocOffset'], pos); put(h['ContentSize'], pos - head['ContentOffset'])
        put(h['EnabledPackedSize'], get(h['EnabledPackedSize']) + dp)
        put(h['EnabledDataSize'], get(h['EnabledDataSize']) + dd)
    return bytes(b[:etoc]) + b''.join(parts[1:]) + parts[0]


def _repack_itoc(b, head, es, names, repl):
    """ID-only (ITOC) CPK (NORN9 LOFN): offsets are implicit (content in ID order, Align-padded), so the content is
    rewritten in order with replacements stored uncompressed; FileSize/ExtractSize are patched in the nested
    DataL (u16 sizes) / DataH (u32) tables, ContentSize / Enabled*Size in the header. A replacement that would have
    to move from DataL to DataH (> 0xFFFF bytes) is refused. No replacements -> byte-identical output."""
    assert head.get('ItocOffset') and head.get('ContentOffset'), 'no TOC/ITOC'
    align, c0 = head.get('Align') or 1, head['ContentOffset']
    assert head['ItocOffset'] < c0, 'ITOC must precede the content'
    h = _cells(b, 0)[0]
    get = lambda c: struct.unpack_from(c[1], b, c[0])[0]
    put = lambda c, v: struct.pack_into(c[1], b, c[0], v)
    it = _cells(b, head['ItocOffset'])[0]
    t = head['ItocOffset'] + 16 + 8
    data_off = struct.unpack_from('>I', b, t + 8)[0]
    size_cells = {}
    for key in ('DataL', 'DataH'):
        if key not in it:
            continue
        v = get(it[key])  # data cell: u32 offset, u32 size (read as one >Q)
        do, ds = v >> 32, v & 0xFFFFFFFF
        if not ds:
            continue
        for r in _cells(b, t + data_off + do - 16):
            size_cells[get(r['ID'])] = r
    body, dp, dd = bytearray(), 0, 0
    for k, e in enumerate(es):
        d = repl.get(e['name'])
        if d is None:
            d = bytes(b[e['offset']:e['offset'] + e['size']])
        else:
            r = size_cells[e['id']]
            fmt = r['FileSize'][1]
            assert len(d) < (1 << 8 * struct.calcsize(fmt)), f'{e["name"]}: {len(d)} B does not fit {fmt}'
            dp += len(d) - e['size']
            dd += len(d) - e['extract']
            put(r['FileSize'], len(d))
            put(r['ExtractSize'], len(d))
        body += d
        if k < len(es) - 1:
            body += b'\0' * (-len(body) % align)
    if repl:
        put(h['ContentSize'], len(body) + (-len(body) % align))
        put(h['EnabledPackedSize'], get(h['EnabledPackedSize']) + dp)
        put(h['EnabledDataSize'], get(h['EnabledDataSize']) + dd)
    return bytes(b[:c0]) + bytes(body)


def verify(path, roots, only=None):
    """every entry of path (TOC re-parsed) == the same-named file in the first root that has it.
    only: names to decompress and compare (callers that prove the other entries raw-identical to the source CPK,
    e.g. a 7,000-entry CRILAYLA GAME.cpk with a few replaced textures)."""
    _, es = entries(path)
    bad = []
    for e in es:
        if only is not None and e['name'] not in only:
            continue
        d = read(path, e)
        ref = next(os.path.join(r, *e['name'].split('/')) for r in roots
                   if os.path.exists(os.path.join(r, *e['name'].split('/'))))
        if len(d) != e['extract'] or d != open(ref, 'rb').read():
            bad.append(e['name'])
    return len(es), bad


def selftest():
    tab = b'@UTF' + b'\0' * 28
    chunk = bytearray(b'CPK \xff\0\0\0' + struct.pack('<Q', len(tab)) + _decrypt(tab))  # a masked table
    orig = bytes(chunk)
    assert _unmask(chunk, [0]) == [0] and chunk[16:20] == b'@UTF' and _unmask(chunk, [0]) == []
    _mask(chunk, 0)
    assert bytes(chunk) == orig
    print('cpk selftest OK')


def main(a):
    if a[0] == 'selftest':
        return selftest()
    if a[0] == 'repack':  # repack <src.cpk> <out.cpk> <replace_dir> (files mirror CPK names)
        repl = {}
        for dp_, _, fs in os.walk(a[3]):
            for fn in fs:
                p = os.path.join(dp_, fn)
                repl[os.path.relpath(p, a[3]).replace(os.sep, '/')] = open(p, 'rb').read()
        out = repack(a[1], repl)
        with open(a[2], 'wb') as f:
            f.write(out)
        print(f'repacked {a[2]}: replaced {len(repl)}, size {len(out)}')
        return
    if a[0] == 'verify':  # verify <cpk> <root> [<root> ...]  (earlier roots win)
        n, bad = verify(a[1], a[2:])
        print(f'verify {n} entries, mismatch {len(bad)} {bad[:5]}')
        sys.exit(1 if bad else 0)
    head, es = entries(a[1])
    if a[0] == 'list':
        for e in es:
            print(f"{e['name']}\t{e['size']}\t{e['extract']}\t{e['offset']}")
        print(f'# files={len(es)}', file=sys.stderr)
    elif a[0] == 'extract':
        flt = a[3] if len(a) > 3 else ''
        n = 0
        for e in es:
            if flt and flt not in e['name']:
                continue
            d = read(a[1], e)
            assert len(d) == e['extract'], (e['name'], len(d), e['extract'])
            p = os.path.join(a[2], *e['name'].split('/'))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'wb') as f:
                f.write(d)
            n += 1
        print(f'extracted {n}')


if __name__ == '__main__':
    main(sys.argv[1:])
