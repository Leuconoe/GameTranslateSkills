#!/usr/bin/env python3
"""sjis_remap.py - map Hangul (and any other char cp932 cannot store) onto spare Shift-JIS kanji codes (shared tool).

For engines whose scripts, tables and bitmap fonts are cp932 and whose fonts are indexed by the SJIS code
(compileheart Neptunia FFU: glyph code = SJIS int). TrueType fonts (`--fonts x.ttf[.gz]`, e.g. AirVelocity
font_00.ttf, cp932 decoded to Unicode before the cmap lookup) count the SJIS codes of their cmap chars; their slot
code points are then re-pointed to the Hangul glyphs with `scripts/fonts/ttf_append.py build --remap <map.tsv>`. After translation no Japanese is needed, but untranslated rows
must keep rendering, so a slot is a JIS X 0208 kanji code (lead 0x88-0x9F / 0xE0-0xEA) that
  - exists in every given font (the glyph bitmap is replaced in place: no new code, no range-table change),
  - never occurs in the original corpus (all game text incl. non-dialogue tables, STCM literals and exefs UI),
  - has no ASCII-punctuation trail byte (0x5B [ 0x5C \\ 0x5D ] 0x7B { 0x7C | 0x7D }),
  - round-trips through cp932 (canonical code).
So decoding is unambiguous and the original Japanese glyphs stay intact. Chars cp932 can already store (ASCII,
full-width alnum, kana/punctuation such as ！？…「」・～) are never remapped.

Map TSV (UTF-8, header `char<TAB>sjis<TAB>slot`): char, its 2-byte code (hex), the cp932 kanji that code decodes to.
Assignment is append-only: KS X 1001 Hangul (2,350 syllables + 51 compatibility jamo) first in code order, then
manifest chars that cp932 cannot store, in first-seen order; `extend` never moves an existing char.

Codec: register(name, map_tsv) adds a Python codec `name` (encode: char -> slot kanji, then cp932 strict; decode:
cp932, then slot kanji -> char). It is a drop-in `enc` for gbnl / stcm2 (nep_adapter `Neptunia(remap=...)`).
UTF-8 strings that the engine converts to SJIS at run time (Neptunia exefs: nepCesUtf8StrToMbcsStr) take
to_slots(text) and are written as UTF-8.

  python -I -X utf8 sjis_remap.py init   <map.tsv> --fonts <a.ffu> [...] --corpus <utf-8 text> [...] [--manifest <tsv> [--col target_ko]]
  python -I -X utf8 sjis_remap.py extend <map.tsv> --fonts ... --corpus ... --manifest <tsv> [--col target_ko]
  python -I -X utf8 sjis_remap.py check  <map.tsv> --manifest <tsv> [--col target_ko]   unstorable / slot / JP chars
  python -I -X utf8 sjis_remap.py selftest
"""
import codecs
import csv
import sys
from pathlib import Path

BAD_TRAIL = {0x5B, 0x5C, 0x5D, 0x7B, 0x7C, 0x7D}
HEAD = 'char\tsjis\tslot\n'


def ksx1001_hangul():
    """2,350 KS X 1001 syllables + 51 compatibility jamo (ㄱ..ㅣ), code order."""
    out = [bytes([0xA4, lo]).decode('euc-kr') for lo in range(0xA1, 0xA1 + 51)]
    for hi in range(0xB0, 0xC9):
        for lo in range(0xA1, 0xFF):
            try:
                out.append(bytes([hi, lo]).decode('euc-kr'))
            except UnicodeDecodeError:
                pass
    return out


def storable(ch):
    try:
        ch.encode('cp932')
        return True
    except UnicodeEncodeError:
        return False


def slot_pool(font_codes, corpus_chars):
    """sorted spare kanji codes: in every font, unused by the corpus, safe trail byte, canonical cp932."""
    used = set()
    for ch in corpus_chars:
        try:
            b = ch.encode('cp932')
        except UnicodeEncodeError:
            continue
        if len(b) == 2:
            used.add(int.from_bytes(b, 'big'))
    pool = []
    for c in sorted(set.intersection(*map(set, font_codes))):
        hi, lo = c >> 8, c & 0xFF
        if not (0x889F <= c <= 0x9FFC or 0xE040 <= c <= 0xEAA4) or lo in BAD_TRAIL or c in used:
            continue
        try:
            ch = bytes([hi, lo]).decode('cp932')
        except UnicodeDecodeError:
            continue
        if ch.encode('cp932') == bytes([hi, lo]):
            pool.append(c)
    # rarer JIS level-2 kanji (0x989F+) first: text the corpus could not see (code literals) rarely uses them
    return sorted(pool, key=lambda c: (c < 0x989F, c))


def load(p):
    rows = Path(p).read_text(encoding='utf-8').split('\n')
    assert rows[0] + '\n' == HEAD, f'{p}: bad header'
    m = {}
    for r in rows[1:]:
        if r:
            ch, code, slot = r.split('\t')
            assert bytes.fromhex(code).decode('cp932') == slot and ch not in m
            m[ch] = int(code, 16)
    assert len(set(m.values())) == len(m), 'duplicate slot'
    return m


def save(p, m):
    with open(p, 'w', encoding='utf-8', newline='\n') as f:
        f.write(HEAD)
        for ch, c in m.items():
            f.write(f'{ch}\t{c:04X}\t{c.to_bytes(2, "big").decode("cp932")}\n')


def assign(m, chars, pool):
    """append-only: new chars take the lowest free pool codes; returns the list of added chars."""
    free = iter(c for c in pool if c not in set(m.values()))
    added = []
    for ch in chars:
        if ch in m or storable(ch) or ch in '\n\r\t' or ord(ch) < 0x20:
            continue
        c = next(free, None)
        assert c is not None, f'slot pool exhausted at {ch!r} ({len(m)} assigned)'
        m[ch] = c
        added.append(ch)
    return added


class Remap:
    def __init__(self, m):
        self.m = m
        self.enc_t = {ord(ch): c.to_bytes(2, 'big').decode('cp932') for ch, c in m.items()}
        self.dec_t = {ord(s): chr(o) for o, s in self.enc_t.items()}

    def to_slots(self, s):
        return s.translate(self.enc_t)

    def from_slots(self, s):
        return s.translate(self.dec_t)

    def encode(self, s, errors='strict'):
        return self.to_slots(s).encode('cp932', errors), len(s)

    def decode(self, b, errors='strict'):
        return self.from_slots(bytes(b).decode('cp932', errors)), len(b)


_REG = {}


def register(name, map_tsv_or_dict):
    """register codec `name` (lower-case, no '-') for the map; returns the Remap."""
    m = map_tsv_or_dict if isinstance(map_tsv_or_dict, dict) else load(map_tsv_or_dict)
    r = Remap(m)
    if name not in _REG:
        codecs.register(lambda n, _name=name: _REG[_name][1] if n == _name else None)
    _REG[name] = (r, codecs.CodecInfo(r.encode, r.decode, name=name))
    return r


# ---- inputs ----
def ttf_codes(cmap):
    """SJIS 2-byte codes of the chars a Unicode cmap maps (TrueType fonts looked up by Unicode after cp932 decode)."""
    out = set()
    for cp in cmap:
        try:
            b = chr(cp).encode('cp932')
        except (UnicodeEncodeError, ValueError):
            continue
        if len(b) == 2:
            out.add(int.from_bytes(b, 'big'))
    return out


def font_codes(paths):
    """per font the set of SJIS codes it can draw: .ffu (code-indexed) or .ttf/.otf[.gz] (Unicode cmap)."""
    out = []
    for p in paths:
        if str(p).lower().endswith(('.ttf', '.otf', '.ttf.gz', '.otf.gz')):
            import gzip, io
            sys.path.insert(0, r'E:\NSW\_tools\python')
            from fontTools.ttLib import TTFont
            b = Path(p).read_bytes()
            out.append(ttf_codes(TTFont(io.BytesIO(gzip.decompress(b) if b[:2] == b'\x1f\x8b' else b)).getBestCmap()))
        else:
            sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'otomate' / 'tools'))
            import ffu
            out.append(set(ffu.load(Path(p).read_bytes())['glyphs']))
    return out


def corpus_chars(paths):
    out = set()
    for p in paths:
        out |= set(Path(p).read_text(encoding='utf-8'))
    return out


def manifest_chars(p, col):
    out = {}
    with open(p, encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            for ch in (r.get(col) or '').replace('\\n', '\n'):
                out.setdefault(ch, r.get('id', ''))
    return out


def check(m, chars):
    """[(kind, char, first id)]: unstorable (no cp932, no slot), slot (a slot kanji typed literally), jp (kana/kanji)."""
    slots = {c.to_bytes(2, 'big').decode('cp932') for c in m.values()}
    bad = []
    for ch, rid in chars.items():
        if ch in m:
            continue
        if ch in slots:
            bad.append(('slot', ch, rid))
        elif not storable(ch) and ch not in '\n':
            bad.append(('unstorable', ch, rid))
        elif '぀' <= ch <= 'ヿ' and ch not in '・ー' or '一' <= ch <= '鿿':
            bad.append(('jp', ch, rid))
    return bad


def selftest():
    fonts = [set(range(0x8140, 0x8150)) | set(range(0x889F, 0x9872)) | set(range(0x989F, 0xEAA5))]
    corpus = set('漢字国一口は') | {bytes([0x88, 0xA0]).decode('cp932')}
    pool = slot_pool(fonts, corpus)
    assert 0x889F in pool and 0x88A0 not in pool and all((c & 0xFF) not in BAD_TRAIL for c in pool)
    assert pool[0] == 0x989F and pool.index(0x889F) > pool.index(0xEAA4)  # level-2 first
    assert int.from_bytes('漢'.encode('cp932'), 'big') not in pool
    m = {}
    ks = ksx1001_hangul()
    assert len(ks) == 2401 and ks[0] == 'ㄱ' and ks[51] == '가' and ks[-1] == '힝'
    add = assign(m, ks + list('똠A！…·'), pool)
    assert len(add) == 2403 and 'A' not in m and '！' not in m and '…' not in m and '·' in m
    before = dict(m)
    assign(m, list('햏가'), pool)
    assert all(m[k] == v for k, v in before.items()) and '햏' in m  # append-only
    r = register('sjisremaptest', m)
    s = 'ABC 한글 테스트！「똠·햏」…\n%s #n'
    b = s.encode('sjisremaptest')
    assert b.decode('sjisremaptest') == s and b'ABC ' in b and '！'.encode('cp932') in b
    assert '국어'.encode('sjisremaptest').decode('cp932') == r.to_slots('국어')
    assert all(not (0x3040 <= ord(c) <= 0x30FF) for c in r.to_slots('가나다'))
    tmp = Path(__file__).with_name('_sjis_remap_selftest.tsv')
    try:
        save(tmp, m)
        assert load(tmp) == m
    finally:
        tmp.unlink(missing_ok=True)
    bad = check(m, {'가': 'a', 'あ': 'b', r.to_slots('가'): 'c', '♥': 'd', '漢': 'e'})
    assert sorted(k for k, *_ in bad) == ['jp', 'jp', 'slot', 'unstorable'], bad
    assert ttf_codes({ord('亜'), ord('A'), 0xAC00, ord('·')}) == {0x889F}  # TTF: 2-byte cp932 chars only
    print(f'selftest ok: pool {len(pool)}, assigned {len(m)}, codec round trip, append-only, check')


def _opt(a, k, many=False):
    if k not in a:
        return [] if many else None
    i = a.index(k) + 1
    if not many:
        return a[i]
    out = []
    while i < len(a) and not a[i].startswith('--'):
        out.append(a[i]); i += 1
    return out


def main(a):
    if not a or a[0] == 'selftest':
        return selftest()
    cmd, mp = a[0], a[1]
    col = _opt(a, '--col') or 'target_ko'
    man = manifest_chars(_opt(a, '--manifest'), col) if _opt(a, '--manifest') else {}
    if cmd in ('init', 'extend'):
        pool = slot_pool(font_codes(_opt(a, '--fonts', True)), corpus_chars(_opt(a, '--corpus', True)))
        if cmd == 'init':
            assert not Path(mp).exists(), f'refuse: {mp} exists (use extend)'
            m = {}
            added = assign(m, ksx1001_hangul(), pool) + assign(m, list(man), pool)
        else:
            m = load(mp)
            assert all(c in pool for c in m.values()), 'an assigned slot left the pool (corpus/fonts changed)'
            added = assign(m, list(man), pool)
        save(mp, m)
        print(f'{cmd}: pool {len(pool)} spare codes, map {len(m)} (+{len(added)}: {"".join(added[-40:])}), '
              f'{len(pool) - len(m)} left -> {mp}')
    elif cmd == 'check':
        bad = check(load(mp), man)
        for k, ch, rid in bad:
            print(f'{k}\tU+{ord(ch):04X}\t{ch}\t{rid}')
        print(f'check: {len(bad)} problem chars ({col})')
        return 1 if any(k != 'jp' for k, *_ in bad) else 0
    else:
        print(__doc__)
        return 2


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1:]) or 0)
