"""msgpack_dict_adapter.py - bulk_tool adapter for per-language text files that each hold one MessagePack string
dictionary {key: text}, plain or MessagePack-CSharp Lz4BlockArray-compressed (ext type 98), laid out as
`<dir>/<lang>/<name>` (e.g. Spike Chunsoft Unity titles: `Data/StreamingAssets/Text/{ja,en,zh_CN,zh_TW}/A1_010_...`).
Root = romfs (SRC_REL).

  python -I scripts/bulk/bulk_tool.py extract|check|merge|inject|verify|roundtrip -p <_work/TID> --adapter <this file> ...
  python -I msgpack_dict_adapter.py noop -p <_work/TID>     decode + re-encode every file of every language: byte-exact
  python -I msgpack_dict_adapter.py mutation -p <_work/TID> --out <new dir>   Hangul probe on every row, all slots
  python -I msgpack_dict_adapter.py selftest

Config: <_work/TID>/30_translation/text/msgpack_dict.json
  {"dir": "Data/StreamingAssets/Text", "source": "ja", "ref": "en", "slots": ["en", "ja"],
   "token": "<[^<>]*>|\\{\\d+\\}|\\[[A-Za-z]+\\]"}
  source: language read into the manifest `ja` column; ref: language copied into `en` (reference only);
  slots: languages written by inject (the same Korean text goes to every slot; read() checks the first slot).
  token: optional runtime-markup regex for bulk_tool (TOKEN_DEFAULT otherwise).
  ref_only: optional true -> extract also yields keys only the ref file has (e.g. lines cut from the ja script but
  still in en) as source_file `<dir>/<ref>/<name>`, ja = en = ref text, notes `ref_only`; meant for supp-extract
  `--files <dir>/<ref>/<name>,...` after the canonical manifest is frozen. inject adds such a key to every msgpack
  slot (source included); a ZeroFormatter slot without the key is skipped as usual.
Rows: source_file = `<dir>/<source>/<name>`, source_key = `<name>|<key>`; empty values are skipped. Values with real
LF/CR/TAB are stored as 2-char escapes with notes `esc`. Every slot file must hold the same key set as the source file.
Encoding contract (asserted by noop): inner dict = msgpack (minimal headers, insertion order), outer Lz4BlockArray =
fixarray [ext8(98, packed uncompressed block lengths), bin32 block...]. An untouched file keeps its original bytes; a
written file is re-chunked at the original largest block size and LZ4 block-compressed.
"""
import json
import re
import struct
import sys
from pathlib import Path

import lz4.block
import msgpack

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from ucommon import esc, has_esc, overlay_root, unesc, w_atomic  # noqa: E402

SRC_REL = '10_extract/romfs_original'
TOKEN_DEFAULT = r'<[^<>]*>|\{\d+\}'
CFG_REL = Path('30_translation') / 'text' / 'msgpack_dict.json'
LZ4_EXT = 98


def _argv_project(argv):
    for i, a in enumerate(argv[:-1]):
        if a in ('-p', '--project'):
            return Path(argv[i + 1])
    return None


def _token():
    p = _argv_project(sys.argv)
    try:
        t = json.loads((p / CFG_REL).read_text(encoding='utf-8')).get('token') if p else None
    except FileNotFoundError:
        t = None
    return re.compile(t or TOKEN_DEFAULT)


TOKEN = _token()


def cfg_of(src_root):
    c = json.loads((Path(src_root).resolve().parent.parent / CFG_REL).read_text(encoding='utf-8'))
    c.setdefault('ref', '')
    c.setdefault('slots', [c['source']])
    return c


# ---------------- codec ----------------
def _zf_str(b, p):
    n = struct.unpack_from('<i', b, p)[0]
    if n < 0:
        return None, p + 4
    return b[p + 4:p + 4 + n].decode('utf-8'), p + 4 + n


def _zf_bstr(s):
    if s is None:
        return struct.pack('<i', -1)
    e = s.encode('utf-8')
    return struct.pack('<i', len(e)) + e


def zf_decode(b):
    """ZeroFormatter Dictionary<string,string>: int byteSize, int count, int[] buckets (len-prefixed), entries list
    (int byteSize, int n, int offset[n] from list start, entry = int hash, int next, string key, string value;
    string = int32 UTF-8 length + bytes, -1 = null). -> {'zf': (count, buckets, entries)} with entries [h, next, k, v]."""
    total, count, nb = struct.unpack_from('<Iii', b, 0)
    assert total == len(b) and nb >= 0, 'not a ZeroFormatter dictionary'
    buckets = list(struct.unpack_from(f'<{nb}i', b, 12))
    pos = 12 + 4 * nb
    ebytes, ne = struct.unpack_from('<Ii', b, pos)
    assert pos + ebytes == len(b), 'zf entries size'
    offs = struct.unpack_from(f'<{ne}I', b, pos + 8)
    entries, p = [], pos + 8 + 4 * ne
    for off in offs:
        assert pos + off == p, 'zf entries not contiguous'
        h, nxt = struct.unpack_from('<ii', b, p)
        k, p = _zf_str(b, p + 8)
        v, p = _zf_str(b, p)
        entries.append([h, nxt, k, v])
    assert p == len(b), 'zf trailing bytes'
    return {'zf': (count, buckets, entries)}, {e[2]: e[3] for e in entries if e[2] is not None}


def zf_encode(meta, d):
    count, buckets, entries = meta['zf']
    body = [struct.pack('<ii', h, nxt) + _zf_bstr(k) + _zf_bstr(d.get(k, v) if k is not None else v)
            for h, nxt, k, v in entries]
    offs, o = [], 8 + 4 * len(body)
    for x in body:
        offs.append(o)
        o += len(x)
    elist = struct.pack(f'<Ii{len(offs)}I', o, len(body), *offs) + b''.join(body)
    head = struct.pack(f'<i{len(buckets)}i', len(buckets), *buckets)
    return struct.pack('<Ii', 8 + len(head) + len(elist), count) + head + elist


def decode(b):
    """bytes -> (meta, dict). meta = None (plain msgpack), the list of block sizes (uncompressed) of an Lz4BlockArray,
    or {'zf': ...} for a ZeroFormatter dictionary (first int32 = file size). Values are str or None (null)."""
    if len(b) >= 8 and struct.unpack_from('<I', b, 0)[0] == len(b):
        meta, d = zf_decode(b)
        assert all(isinstance(v, (str, type(None))) for v in d.values()), 'not a string dictionary'
        return meta, d
    o = msgpack.unpackb(b, raw=False, strict_map_key=False, ext_hook=msgpack.ExtType)
    meta = None
    if isinstance(o, list) and o and isinstance(o[0], msgpack.ExtType) and o[0].code == LZ4_EXT:
        u = msgpack.Unpacker()
        u.feed(o[0].data)
        meta = list(u)
        assert len(meta) == len(o) - 1, 'block count'
        raw = b''.join(lz4.block.decompress(blk, uncompressed_size=n) for blk, n in zip(o[1:], meta))
        o = msgpack.unpackb(raw, raw=False, strict_map_key=False)
    assert isinstance(o, dict) and all(isinstance(v, (str, type(None))) for v in o.values()), 'not a string dictionary'
    return meta, o


def _outer(lens, blocks):
    head = b''.join(msgpack.packb(n) for n in lens)
    assert len(head) < 256 and len(lens) < 15
    out = bytes([0x90 | (len(blocks) + 1)]) + msgpack.packb(msgpack.ExtType(LZ4_EXT, head))  # fixext1/2/4/8/16 or ext8
    return out + b''.join(b'\xc6' + struct.pack('>I', len(x)) + x for x in blocks)


def encode(meta, d):
    if isinstance(meta, dict):
        return zf_encode(meta, d)
    raw = msgpack.packb(d, use_bin_type=True)
    if meta is None:
        return raw
    size = max(meta)
    chunks = [raw[i:i + size] for i in range(0, len(raw), size)] or [b'']
    return _outer([len(x) for x in chunks], [lz4.block.compress(x, store_size=False) for x in chunks])


def noop_file(b):
    """byte-exact proof of the codec on one file (outer writer with the original blocks + inner re-pack)."""
    meta, d = decode(b)
    if isinstance(meta, dict):
        return zf_encode(meta, d) == b
    o = msgpack.unpackb(b, raw=False, strict_map_key=False, ext_hook=msgpack.ExtType)
    if meta is None:
        return msgpack.packb(d, use_bin_type=True) == b
    raw = b''.join(lz4.block.decompress(blk, uncompressed_size=n) for blk, n in zip(o[1:], meta))
    re_enc = decode(encode(meta, d))[1] == d
    return _outer(meta, o[1:]) == b and msgpack.packb(d, use_bin_type=True) == raw and re_enc


def cell(v):
    return (esc(v), True) if re.search(r'[\n\r\t]', v) else (v, False)


def _files(src_root, c, lang):
    base = Path(src_root) / c['dir'] / lang
    return sorted(p.relative_to(base).as_posix() for p in base.rglob('*') if p.is_file())


def _load(root, c, lang, name):
    return decode((Path(root) / c['dir'] / lang / name).read_bytes())


# ---------------- adapter API ----------------
def extract(src_root):
    c = cfg_of(src_root)
    for name in _files(src_root, c, c['source']):
        _, d = _load(src_root, c, c['source'], name)
        refp = Path(src_root) / c['dir'] / c['ref'] / name
        ref = _load(src_root, c, c['ref'], name)[1] if c['ref'] and refp.exists() else {}
        for k, v in d.items():
            if not isinstance(v, str) or not v.strip():
                continue
            text, e = cell(v)
            yield {'source_file': f"{c['dir']}/{c['source']}/{name}", 'source_key': f'{name}|{k}', 'ja': text,
                   'en': cell(ref.get(k) or '')[0], 'notes': 'msgpack_dict;file=' + name + (';esc' if e else '')}
        if c.get('ref_only'):
            for k, v in ref.items():
                if k not in d and isinstance(v, str) and v.strip():
                    text, e = cell(v)
                    yield {'source_file': f"{c['dir']}/{c['ref']}/{name}", 'source_key': f'{name}|{k}', 'ja': text,
                           'en': text, 'notes': 'msgpack_dict;file=' + name + ';ref_only' + (';esc' if e else '')}


SKIPPED = []  # (slot rel, key) the last inject could not write: slot file absent, or key absent from a ZF slot


def inject(rows, src_root, out_root):
    """Source slot: every key exists. Other slots: a missing file is skipped (the game has no such file in that
    language); a key missing from a msgpack slot is added (dict), from a ZeroFormatter slot skipped (hash table).
    Skips are listed in SKIPPED and printed as a count."""
    c = cfg_of(src_root)
    by, ref_only = {}, set()
    for r in rows:
        name, k = r['source_key'].split('|', 1)
        if 'ref_only' in r.get('notes', '').split(';'):
            ref_only.add((name, k))
        v = unesc(r['value']) if has_esc(r) else r['value']
        if re.search(r'[\t\r\n]', v) and not has_esc(r):
            raise SystemExit(f"refuse {r['id']}: raw control char in value {v[:40]!r}")
        by.setdefault(name, {})[k] = v
    written = []
    SKIPPED.clear()
    for name in sorted(by):
        for lang in c['slots']:
            rel = f"{c['dir']}/{lang}/{name}"
            if not (Path(src_root) / rel).exists():
                assert lang != c['source'], rel
                SKIPPED.extend((rel, k) for k in by[name])
                continue
            meta, d = _load(src_root, c, lang, name)
            changed = False
            for k, v in by[name].items():
                if k not in d and (lang == c['source'] and (name, k) not in ref_only or isinstance(meta, dict)):
                    assert lang != c['source'] or (name, k) in ref_only, (rel, k)
                    SKIPPED.append((rel, k))
                    continue
                changed |= d.get(k) != v
                d[k] = v
            if changed:
                w_atomic(overlay_root(out_root) / rel, encode(meta, d))
                written.append(rel)
    if SKIPPED:
        print(f'inject skipped={len(SKIPPED)} (slot file or ZF key absent), e.g. {SKIPPED[:3]}')
    return written


def read(roots, rows):
    """Read back from the source slot when it is written, else the first slot."""
    if not rows:
        return []
    c = cfg_of(roots[-1])
    lang = c['source'] if c['source'] in c['slots'] else c['slots'][0]
    cache, out = {}, []
    for r in rows:
        name, k = r['source_key'].split('|', 1)
        if name not in cache:
            p = next(Path(x) for x in roots if (Path(x) / c['dir'] / lang / name).exists())
            cache[name] = _load(p, c, lang, name)[1]
        v = cache[name].get(k)
        out.append(None if v is None else cell(v)[0])
    return out


# ---------------- CLI ----------------
def noop(prj):
    rom = Path(prj) / SRC_REL
    c = cfg_of(rom)
    base = rom / c['dir']
    langs = sorted(p.name for p in base.iterdir() if p.is_dir())
    n = bad = keys = 0
    for lang in langs:
        for name in _files(rom, c, lang):
            b = (base / lang / name).read_bytes()
            ok = noop_file(b)
            n += 1
            bad += not ok
            keys += len(decode(b)[1])
            if not ok:
                print('NOOP-FAIL', lang, name)
    print(f'noop dir={c["dir"]} langs={",".join(langs)} files={n} keys={keys} fail={bad}')
    return 1 if bad else 0


def mutation(prj, out):
    """Hangul probe on every manifest row: value = '한글검증 ' + source (longer, multi-byte, tokens kept) -> inject
    into <out> (must not exist) -> read every row back from every slot + decode every written file."""
    from ucommon import read_manifest
    rom, out = Path(prj) / SRC_REL, Path(out)
    assert not out.exists(), f'{out} exists'
    rows = read_manifest(Path(prj) / '30_translation' / 'text' / 'translation_manifest.tsv')
    for r in rows:
        r['value'] = '한글검증 ' + r['ja']
    files = inject(rows, rom, out)
    skip = set(SKIPPED)
    c, bad, n = cfg_of(rom), 0, 0
    for lang in c['slots']:
        cache = {}
        for r in rows:
            name, k = r['source_key'].split('|', 1)
            rel = f"{c['dir']}/{lang}/{name}"
            if (rel, k) in skip:
                continue
            if name not in cache:
                cache[name] = decode((overlay_root(out) / rel).read_bytes())[1]
            n += 1
            bad += cell(cache[name].get(k) or '')[0] != r['value']
    print(f'mutation rows={len(rows)} slots={",".join(c["slots"])} files={len(files)} checked={n} '
          f'skipped={len(skip)} mismatch={bad}')
    return 1 if bad else 0


def selftest():
    d = {'001_011': '*huff*', 'dialog_001': 'あ\nい<color=red>OFF</color>', 'x': ''}
    assert decode(msgpack.packb(d)) == (None, d) and noop_file(msgpack.packb(d))
    raw = msgpack.packb(d)
    big = _outer([len(raw)], [lz4.block.compress(raw, store_size=False)])
    assert decode(big) == ([len(raw)], d) and noop_file(big)
    d2 = {f'k{i}': 'テキスト' * (i % 7) for i in range(300)}
    e2 = encode([2048], d2)
    meta, back = decode(e2)
    assert back == d2 and len(meta) > 1 and max(meta) <= 2048 and noop_file(e2)
    zf = zf_encode({'zf': (2, [1, -1, 0], [[7, -1, 'map_001', '警察'], [8, -1, 'map_002', None], [0, 0, None, None]])},
                   {})
    meta, dz = decode(zf)
    assert dz == {'map_001': '警察', 'map_002': None} and noop_file(zf)
    assert decode(encode(meta, dict(dz, map_001='경찰청 본부')))[1]['map_001'] == '경찰청 본부'
    assert cell('a\nb') == ('a\\nb', True) and unesc(cell('a\nb')[0]) == 'a\nb'
    for bad in (msgpack.packb([1]), msgpack.packb({'a': 1})):
        try:
            decode(bad)
            raise SystemExit('selftest: accepted non-string dictionary')
        except AssertionError:
            pass
    import tempfile  # ref_only: en-only key -> extracted from the ref file, injected into both msgpack slots
    with tempfile.TemporaryDirectory() as t:
        rom = Path(t) / 'w' / 'x' / 'romfs'
        (Path(t) / 'w' / CFG_REL).parent.mkdir(parents=True)
        (Path(t) / 'w' / CFG_REL).write_text(json.dumps({'dir': 'T', 'source': 'ja', 'ref': 'en', 'slots': ['en', 'ja'],
                                                          'ref_only': True}), encoding='utf-8')
        for lang, dd in (('ja', {'a': 'あ'}), ('en', {'a': 'A', 'b': 'Bee'})):
            (rom / 'T' / lang).mkdir(parents=True)
            (rom / 'T' / lang / 'f').write_bytes(msgpack.packb(dd))
        rows = list(extract(rom))
        assert [(r['source_file'], r['ja']) for r in rows] == [('T/ja/f', 'あ'), ('T/en/f', 'Bee')], rows
        for r in rows:
            r['value'] = '가' + r['ja']
        inject(rows, rom, Path(t) / 'o')
        for lang in ('ja', 'en'):
            assert decode((Path(t) / 'o' / 'romfs' / 'T' / lang / 'f').read_bytes())[1]['b'] == '가Bee'
    print('msgpack_dict_adapter selftest OK')
    return 0


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['noop', 'mutation', 'selftest'])
    ap.add_argument('-p')
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    if a.cmd == 'mutation':
        return mutation(a.p, a.out)
    return selftest() if a.cmd == 'selftest' else noop(a.p)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
