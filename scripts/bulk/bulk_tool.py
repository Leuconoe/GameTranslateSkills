#!/usr/bin/env python3
"""bulk_tool.py - engine-agnostic bulk text harness (GameTranslateSkills shared tool).

  python -I bulk_tool.py <cmd> -p <title _work/TID dir> [options]

  extract   --adapter A [--src DIR] [--prefix ID] [--force]  adapter.extract -> translation_manifest.tsv (refuses overwrite)
  export    [--speaker] [--include-short-sentences]
                                 exports/source/bulk_source.txt: n<TAB>source (n = 1-based manifest row); first row of
                                 each unique (name-row?, source); non-translatable rows (digits/symbols/IDs/Korean) skipped.
                                 The ID rule also skips one-word sentences (`Sun.` `Liar.` `Well...`). NEW projects only:
                                 --include-short-sentences makes those translatable (writes batches/bulk/SHORT_SENTENCES,
                                 which every later command honours); refused once an export or merged row exists
  skipped                        read-only report: skipped / merged-nontrans rows that read as text, kind `sentence` (one
                                 word + sentence punctuation; what the opt-in covers) or `letters` (full-width Latin
                                 labels, Cyrillic...): `n<TAB>id<TAB>status<TAB>kind<TAB>source` + summary.
                                 Export numbering is untouched: answer new rows as part lines n<TAB>ko (omit to keep the
                                 source; <KEEP> on them is refused), merged rows via review-apply
  next                           resume point: first export line whose n is in no out/*.tsv part yet (generated too)
                                 (single worker only; parallel workers use gaps with their own range)
  gaps      [--from L|n:N] [--to L]  untranslated spans `export a-b  n x-y  (k rows)` + total. Units: `export` = line
                                 number of bulk_source.txt, `n` = manifest row. Done = n in any out/*.tsv part or held
  slice     [--from L|n:N] [--count 400] [--todo]  source lines `n<TAB>speaker<TAB>text` from export line L (or the
                                 first export line with n >= N); --todo skips rows already in parts (printed as
                                 `= ko` context, not counted) and held rows. Last line `@next <export line>`.
                                 Replaces per-title todo_slice.py copies
  dupfill   [--tm MANIFEST ...]  out/PZ_dupfill.tsv (same-speaker donor preferred; cross-speaker fills listed in
                                 dupfill_xspk.tsv for review) + out/PZ_tm.tsv (exact source from sibling-title manifests).
                                 Exact-source reuse (export dedup, dupfill, TM) stays inside one row class = notes kind
                                 (speaker/name/chara kinds -> name); a row whose notes carry `xclass` opts in to any class
  check     [--width N] [--ws-strict] [--charset ksx1001]
                                 validate every out/*.tsv row (tokens, line breaks, brackets, JP residue, line width);
                                 ruby markup (<ruby=..>..</ruby> {ruby:base|..} [ruby=..]..[/ruby] @rbase@reading@):
                                 drop reading-gloss ruby; Korean may keep a source ruby only when base and ruby differ
                                 (flags: ruby without source ruby, ruby same as base, kana left in a ruby reading)
                                 --width counts East-Asian wide chars (kana/kanji/Hangul/full-width) as 2 cells, so
                                 "N full-width chars per line" = --width 2N (e.g. 23 -> 46). Per line the limit is
                                 max(N, that source line's own width). ALWAYS pass --adapter for check/merge/
                                 review-apply: the adapter's TOKEN and BREAK (`#n`, `%N`...) decide what is stripped
                                 and where a width line ends; without it tags count as text.
                                 --ws-strict (opt-in): each line's leading/trailing ' ' U+3000 U+2002 must equal the
                                 source line's (Write tools silently strip trailing spaces). Opt-in so already-merged
                                 manifests stay valid for check-all/review-apply.
                                 --charset ksx1001 (or adapter CHARSET = 'ksx1001'): Hangul must be one of the 2,350
                                 KS X 1001 syllables or its 51 modern compatibility jamo (legacy-encoding font remaps)
                                 --ko-punct (opt-in, also check-all/review-apply): no `·` in Korean (`・` `。` are JP
                                 residue already) and paren width follows the source (source （） -> Korean （）)
  suspect   [--mark]             list rows that look like binary bytes decoded as text (`鰊0` `デ[` `點`, C1/PUA);
                                 --mark adds notes `extract_only;suspect` (backup copy + merge_log SUSPECT first).
                                 Heuristic, conservative: review the list before --mark; unflag reverses a row
  seg-export [--long N] [--force] / seg-build   segment TM for long templated rows (glossary-rules rule 10)
  tpl       [--short N]          template TM for short rows differing only in slots (rule 12): out/PT_tpl.tsv fills +
                                 exports/source/tpl_source.txt (one n<TAB>source per untranslated group; answer in a part).
                                 Slots: 「…」『…』【…】 contents with a known Korean (names + translated short rows);
                                 names = glossary.tsv category=character + batches/bulk/names.tsv ja<TAB>ko (longest match);
                                 batches/bulk/slots.tsv class<TAB>ja<TAB>ko; numbers; (曜日). Whole-row template first, then
                                 per-sentence templates. 을/를 이/가 은/는 과/와 으로/로 after a name follow its final consonant.
  merge     [--width N]          ONE atomic manifest write + merge_log (refuses on any error or pending row)
  supp-extract --adapter A --files F1,F2 --prefix ID [--force]  adapter rows of source files the frozen canonical
                                 manifest lacks -> text/supplement/SUPP_MANIFEST.tsv + SUPP_SOURCE.txt (n<TAB>source)
  supp-merge [--tm MANIFEST ...] [--width N]  manifest + text/supplement/SUPP_MANIFEST.tsv -> text/
                                 translation_manifest_merged.tsv (atomic + merge_log). Supplement row n value: part
                                 supplement/out/*.tsv `n<TAB>ko` first, else exact-source TM (--tm, e.g. the canonical
                                 manifest, + the parts). No value / `<KEEP>` / value == source: row untouched. Filled
                                 rows pass check; refuses on any error or id collision. TM never fills a row whose
                                 source is one character or a keyboard/kana-grid row (name-entry keyboards: `あ い う`,
                                 `かきくけこ`, `QWERTY`); give those a part line
  check-all [--width N]          the check rules over the canonical manifest (every translated row with a target_ko)
  review-apply <edits.tsv> [--width N]  review edits `id<TAB>ko<TAB>category` (optional `id` header; ko `<KEEP>` reverts a row to source) -> ONE atomic
                                 manifest write + merge_log `REVIEW ... edits=<hash>`; refuses on unknown/duplicate/
                                 non-translated ids, any check error, check-all errors on the result, or an existing
                                 REVIEW line with the same edits hash (never applied twice). Nothing written on refusal.
                                 Ids of text/supplement/SUPP_MANIFEST.tsv rows edit their supplement/out part line
                                 (no part line yet -> supplement/out/PR_review.tsv); rerun supp-merge afterwards
  unflag <ids.tsv>               `id<TAB>flag<TAB>reason` -> remove that notes flag (e.g. `extract_only` once a usage
                                 review clears the row for injection); ONE atomic write + merge_log UNFLAG; refuses
                                 unknown/duplicate ids, empty reason, or a flag the row lacks
  import-held                    30_translation/text/HELD_FOR_USER.tsv (id, text): text != source -> translation
  held-release                   distribution copies translation_manifest[_merged].release.tsv: every HELD_FOR_USER.tsv
                                 id back to source (status new, notes held_release_source); feed them to verify --rows
  resume-md [--force]            write a <=40-line 30_translation/RESUME.md skeleton
  inject / verify / roundtrip --adapter A --out NEWDIR [--merged]   overlay write; verify/roundtrip read every row
                                 back by key (--merged: use translation_manifest_merged.tsv = canonical + supplement)
  selftest

Parts: out/*.tsv lines `n<TAB>ko` (`<KEEP>` keeps the source). PZ_*/PS_*/PT_* parts are generated by this tool.
Line breaks: each row keeps its own source form (engine escape `\\n` vs escaped `\\\\n`); parts may use either.
Held rows: ids listed in HELD_FOR_USER.tsv (+ legacy HELD_ROWS.tsv `first<TAB>last` n ranges) stay source until import-held.
Adapter (python file): SRC_REL; extract(src_root) -> iter of dict(source_file, source_key, ja, notes[, speaker][, en = reference text]);
  inject(rows, src_root, out_root) -> [rel paths] writing row['value']; read(roots, rows) -> [value at each row key]
  (roots = [overlay, src_root], first existing file wins; never filter by language); optional TOKEN regex;
  optional configure(project_root) called before TOKEN is read (per-title settings, e.g. textasset bracket_tags);
  optional overlay_root(out) -> the dir inject actually writes (Unity: <out>/romfs), used for read-back.
"""
import argparse
import collections
import contextlib
import hashlib
import importlib.util
import io
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path

JP = re.compile(r'[぀-ヿ㐀-鿿ｦ-ﾟ々〆、。・]')
LETTER = re.compile(r'[A-Za-z぀-ヿ㐀-鿿ｦ-ﾟ]')
IDLIKE = re.compile(r'^(?=.*[0-9_./])[A-Za-z0-9_./:#-]+$')
HANGUL = re.compile(r'[가-힣]')
TOKEN = re.compile(r'<[^<>]*>|\{\d+\}|%%C|%C|%[-+ 0-9.]*[sdfx]|\$\{[^}]*\}|\[[^\[\]\u3040-\u9fff\uac00-\ud7a3]*\]')
BR = re.compile(r'\\\\n|\\n')  # escaped form (3 chars) first, then the 2-char engine escape
WBR = BR  # width-check line split; an adapter may widen it with BREAK (e.g. Otomate in-text #n)
PAIRS = ('「」', '『』', '（）', '【】')
GLOSS = re.compile(r'([㐀-鿿々]+[぀-ゟ]*(?:[ 　][㐀-鿿々]+[぀-ゟ]*)*[」』]?)[（(]([぀-ヿ]+(?:[ 　][぀-ヿ]+)*)[）)]')  # inline reading gloss 漢字（かな）: Korean drops it
QUOTES = '「」『』“”‘’"'
APOS = re.compile(r'(?<=[A-Za-z0-9가-힣])’(?=[A-Za-z가-힣])|(?<=[A-Za-z]s)’(?=[\s,.!?;:]|$)')  # N30’s, Euros’  # word-internal apostrophe, not counted as a quote
ESC = re.compile(r'\\\\|\\.')
GEN = ('PZ_dupfill.tsv', 'PZ_tm.tsv')  # dupfill's own outputs (not donors)
RUBY = re.compile(r'<ruby=[^<>]*>|</ruby>|\[ruby=[^\[\]]*\]|\[/ruby\]|\{ruby:([^{}|:]*)(?:[|:][^{}]*)?\}|@r([^@]*)@[^@]*@|#R\([^()]*\)|#Ruby\[([^,\]]*),[^\]]*\]'
                  r"|\[([^\x00-\x7f\[\]'\n]+)'[^\x00-\x7f\[\]'\n]+\]"
                  r'|\[ruby text="[^"\]\n]*"\]|\[ch text="([^"\]\n]*)"\]')  # KAG tags: [ruby text=".."] dropped, [ch text="base"] -> base; rrlib: #R(reading)base; Otomate: #Ruby[base,reading]; KAG-JSON [base'reading] (non-ASCII only)
NAME_KIND = re.compile(r'speaker|name|chara', re.I)
KOPOL = re.compile(r'(요|니다|니까|죠|세요)[!?~.…―\s」』）)]*$')
# 을(를) 이(가) 은(는) 과(와) (으)로 (either order): a josa fallback, not a bracket pair
JOSA_ALT = re.compile(r'(?<=을)\(를\)|(?<=를)\(을\)|(?<=이)\(가\)|(?<=가)\(이\)|(?<=은)\(는\)|(?<=는)\(은\)'
                      r'|(?<=과)\(와\)|(?<=와)\(과\)|\(으\)(?=로)')
VERBATIM = re.compile(r'\{[^{}]*\}|#[^\s\\<>#、。，！？!?,.「」『』（）()]+')  # {名前キー} / #hashtag spans copied from the source
WS = ' 　 '  # edge whitespace kept per line under --ws-strict
WS_STRICT = False
KO_PUNCT = False  # --ko-punct: no `·` in Korean; paren width (（） vs ()) follows the source
CHARSET = None  # 'ksx1001': legacy-encoding font remaps render only KS X 1001 Hangul
JAMO = re.compile('[ᄀ-ᇿ㄰-㆏ꥠ-꥿ힰ-퟿ﾠ-ￜ]')
_KS = None
SENT = re.compile(r"^[A-Za-z]+(?:['’-][A-Za-z]+)*[.!?…。]+$")
SHORT_SENT = False  # natural() rows count as translatable: set by export --include-short-sentences (new projects only)


def ksx1001():
    """the 2,350 KS X 1001 syllables + 51 modern compatibility jamo, decoded code by code. Encoding to euc_kr is NOT a
    membership test: Python encodes any syllable via the 8-byte KS X 1001 annex sequence (쌰 -> A4D4 A4B6 A4C1 A4D4)."""
    global _KS
    if _KS is None:
        _KS = frozenset(bytes((h, lo)).decode('euc_kr') for h in range(0xB0, 0xC9) for lo in range(0xA1, 0xFF)) | \
            frozenset(bytes((0xA4, lo)).decode('euc_kr') for lo in range(0xA1, 0xD4))
    return _KS


def edges(s):
    """(leading, trailing) whitespace of one line; a whitespace-only line is all leading."""
    lead = s[:len(s) - len(s.lstrip(WS))]
    rest = s[len(lead):]
    return lead, rest[len(rest.rstrip(WS)):]


PUNCT = set('!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~')


def suspect(s):
    """binary bytes that a legacy-encoding scan decoded as text (seen in Compile Heart DB/STCM scans). Conservative:
    C1 controls / PUA anywhere; exactly 2 chars = one kana/kanji then one ASCII digit or symbol (`鰊0` `運2` `デ[`);
    exactly 1 char = a JIS X 0208 level-2 kanji or a kanji outside cp932 (`點`; common one-kanji labels are level 1).
    Known false positives: `第2`-style labels - review the list before --mark."""
    if any('\x80' <= c <= '\x9f' or '' <= c <= '' for c in s):
        return True
    if len(s) == 2:
        return bool(JP.match(s[0])) and s[0] not in '、。・' and (s[1] in '0123456789' or s[1] in PUNCT)
    if len(s) == 1 and '㐀' <= s <= '鿿':
        try:
            return s.encode('cp932')[0] >= 0x98  # level-2 kanji start at 0x989F
        except UnicodeEncodeError:
            return True
    return False


# ---------- project paths / manifest ----------
class Prj:
    def __init__(self, root):
        self.root = Path(root)
        t = self.root / '30_translation'
        self.man = t / 'text' / 'translation_manifest.tsv'
        self.src = t / 'exports' / 'source' / 'bulk_source.txt'
        self.segsrc = t / 'exports' / 'source' / 'seg_source.txt'
        self.tplsrc, self.gloss = t / 'exports' / 'source' / 'tpl_source.txt', t / 'text' / 'glossary.tsv'
        self.bulk = t / 'text' / 'batches' / 'bulk'
        self.slots, self.names = self.bulk / 'slots.tsv', self.bulk / 'names.tsv'
        self.out, self.oseg = self.bulk / 'out', self.bulk / 'out_seg'
        self.held_rows, self.hfu = self.bulk / 'HELD_ROWS.tsv', t / 'text' / 'HELD_FOR_USER.tsv'
        self.log, self.resume = t / 'text' / 'batches' / 'merge_log.tsv', t / 'RESUME.md'
        self.supp = t / 'text' / 'supplement'


def w_atomic(path, text, bom=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    with open(tmp, 'w', encoding='utf-8-sig' if bom else 'utf-8', newline='\n') as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def load(p):
    raw = p.man.read_bytes()
    lines = raw.decode('utf-8-sig').split('\n')
    hdr = lines[0].rstrip('\r').split('\t')
    for c in ('id', 'ja', 'target_ko', 'status', 'notes'):
        assert c in hdr, f'manifest header lacks {c}'
    rows = [dict(zip(hdr, l.rstrip('\r').split('\t'))) for l in lines[1:] if l.strip()]
    return hdr, rows, raw.startswith(b'\xef\xbb\xbf')


def save(p, hdr, rows, bom):
    w_atomic(p.man, '\t'.join(hdr) + '\n' + ''.join('\t'.join(r.get(h, '') for h in hdr) + '\n' for r in rows), bom)
    return hashlib.sha256(p.man.read_bytes()).hexdigest()


def log(p, text):
    p.log.parent.mkdir(parents=True, exist_ok=True)
    with open(p.log, 'a', encoding='utf-8', newline='\n') as fh:
        fh.write(text + '\n')


def kind(r):
    return r['notes'].split(';')[0]


def spk(r):
    m = re.search(r'spk=([^;]*)', r['notes'])
    return m.group(1).split('|')[0] if m else ''


def key(r):
    """exact-source reuse bucket: (row class, source). Row class = the notes kind (speaker/name/chara kinds -> 'name');
    rows tagged `xclass` in notes opt in to any-class donors and share the bucket ('*', source)."""
    if 'xclass' in r['notes'].split(';'):
        return ('*', r['ja'])
    return ('name' if NAME_KIND.search(kind(r)) else kind(r), r['ja'])


def translatable(s):
    t = TOKEN.sub('', BR.sub('', s)).strip()
    return (bool(LETTER.search(t)) and not IDLIKE.match(t)) or (SHORT_SENT and natural(s) == 'sentence')


def natural(s):
    """why a row the default rule skips still reads as language, else '': 'sentence' = one word (inner - ' allowed,
    2+ letters, full-width folded) + sentence punctuation (`Sun.` `Liar.` `Well...` `ＨＡＨＡ！`, which IDLIKE takes
    for an id); 'letters' = letters outside LETTER (full-width Latin labels `ＯＮ`, Cyrillic, Greek...).
    Hangul/jamo-only rows are already Korean."""
    t = TOKEN.sub('', BR.sub('', s)).strip()
    if SENT.match(unicodedata.normalize('NFKC', t)) and len(t.rstrip('.!?…。．！？')) > 1:
        return 'sentence'
    if any(c.isalpha() and not LETTER.match(c) and not HANGUL.match(c) and not JAMO.match(c) for c in t):
        return 'letters'
    return ''


def held(p, rows):
    out = set()
    if p.held_rows.exists():
        for l in p.held_rows.read_text(encoding='utf-8-sig').split('\n')[1:]:
            g = l.rstrip('\r').split('\t')
            if len(g) >= 2 and g[0].isdigit() and g[1].isdigit():
                out.update(range(int(g[0]), int(g[1]) + 1))
    if p.hfu.exists():
        ids = {l.split('\t')[0] for l in p.hfu.read_text(encoding='utf-8-sig').split('\n')[1:] if l.strip()}
        out.update(n for n, r in enumerate(rows, 1) if r['id'] in ids)
    return out


def pending(rows, h):
    return [n for n, r in enumerate(rows, 1) if r['status'] == 'new' and n not in h and translatable(r['ja'])]


# ---------- line breaks / checks ----------
def fix_br(ja, ko):
    """rewrite ko breaks into the row's own source form when the source uses exactly one form."""
    forms = set(BR.findall(ja))
    if len(forms) == 1:
        f = forms.pop()
        return BR.sub(lambda m: f, ko)
    return ko


def width(s):
    return sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in s)


def balanced(s, o, c):
    d = 0
    for ch in s:
        d += (ch == o) - (ch == c)
        if d < 0:
            return False
    return d == 0


def unruby(s):
    """drop ruby markup, keep the base text."""
    return RUBY.sub(lambda m: m.group(1) or m.group(2) or m.group(3) or m.group(4) or m.group(5) or '', s)


# Korean keeps a ruby only when base and ruby say different things (e.g. 本気/マジ); reading-gloss ruby is dropped.
RUBY_BR = re.compile(r'\{ruby:([^{}|:]*)[|:]([^{}]*)\}|@r([^@]*)@([^@]*)@|#Ruby\[([^,\]]*),([^\]]*)\]'
                     r"|\[([^\x00-\x7f\[\]'\n]+)'([^\x00-\x7f\[\]'\n]+)\]"
                     r'|<ruby=(?P<r1>[^<>]*)>(?P<b1>[^<>]*)</ruby>|\[ruby=(?P<r2>[^\[\]]*)\](?P<b2>[^\[\]]*)\[/ruby\]')
RUBY_READ = re.compile(r'<ruby=([^<>]*)>|\[ruby=([^\[\]]*)\]|#R\(([^()]*)\)|\[ruby text="([^"\]\n]*)"\]')
RUBY_CLOSE = re.compile(r'</ruby>|\[/ruby\]|\[ch text=')
KANA = re.compile(r'[぀-ヿ]')


def ruby_errs(ja, ko):
    groups = lambda s: sum(1 for m in RUBY.finditer(s) if not RUBY_CLOSE.match(m.group()))
    if not groups(ko):
        return []
    errs = [] if groups(ko) <= groups(ja) else [f'ruby in Korean without source ruby {[m.group() for m in RUBY.finditer(ko)][:2]}']
    reads = []
    for m in RUBY_BR.finditer(ko):
        d = m.groupdict()
        g = [d['b1'], d['r1']] if d['r1'] is not None else [d['b2'], d['r2']] if d['r2'] is not None \
            else [x for x in m.groups() if x is not None]
        if g[0].strip() == g[1].strip():
            errs.append(f'ruby same as base {m.group()!r} (drop reading-gloss ruby)')
        reads.append(g[1])
    reads += [x for m in RUBY_READ.finditer(RUBY_BR.sub('', ko)) for x in m.groups() if x is not None]
    if any(KANA.search(r) for r in reads):
        errs.append('untranslated ruby reading (drop reading-gloss ruby)')
    return errs


def check_row(ja, ko, kd='', maxw=0, tok=None):
    tok = tok or TOKEN
    if not ko.strip():
        return ['empty']
    if re.search(r'[\t\r\n]', ko):
        return ['control char']
    errs = ruby_errs(ja, ko)
    ja0, ko0 = ja, ko
    # Japanese-bearing {key}/#tag spans present verbatim in both sides are runtime keys, not JP residue; tokens stay
    keep = {m.group() for m in VERBATIM.finditer(ja) if JP.search(m.group()) and not tok.fullmatch(m.group())} & \
        {m.group() for m in VERBATIM.finditer(ko)}
    for s in sorted(keep, key=len, reverse=True):
        ja, ko = ja.replace(s, ''), ko.replace(s, '')
    ko = JOSA_ALT.sub('', ko)
    ja = unruby(ja)
    if tok.findall(ja) != tok.findall(unruby(ko)):
        errs.append(f'tokens {tok.findall(ja)} != {tok.findall(ko)}')
    if BR.findall(ja) != BR.findall(ko):
        errs.append(f'line breaks {len(BR.findall(ja))} != {len(BR.findall(ko))} (or form)')
    else:
        for a, b in zip(BR.split(ja)[1:], BR.split(ko)[1:]):
            if a.startswith('　') != b.startswith('　'):
                errs.append('leading 　 after break differs')
                break
    if not set(ESC.findall(BR.sub('', ko))) <= set(ESC.findall(BR.sub('', ja))):
        errs.append('stray backslash escape')
    # Quote substitution is allowed: 「」『』 may become “” ‘’ "" in Korean. Only the total number of quote marks must match.
    # an English word-internal apostrophe (don’t, Let’s, O’Neil) is not a quote mark: a translation drops it
    q = lambda s: sum(s.count(x) for x in QUOTES) - len(APOS.findall(s))  # noqa: E731
    quotes_swapped = any(x in ko for x in '“”‘’"') and q(ja) == q(ko)
    if q(ja) != q(ko):
        errs.append('quote count (「」『』“”‘’")')
    for o, c in PAIRS:
        if quotes_swapped and o in '「『':
            continue
        n = lambda s, x: s.count(x) + (s.count('(' if x == '（' else ')') if x in '（）' else 0)  # noqa: E731
        if o in '「『' and q(ja) != q(ko):
            continue  # already reported as a quote-count error
        if (n(ja, o), n(ja, c)) != (n(ko, o), n(ko, c)):
            jg = GLOSS.sub(r'\1', WBR.sub('', ja)) if o == '（' else ja  # a gloss may span a line break (DB #n)
            if (n(jg, o), n(jg, c)) != (n(ko, o), n(ko, c)):
                errs.append(f'bracket count {o}{c}')
        elif o != '（' and balanced(ja, o, c) and not balanced(ko, o, c):
            errs.append(f'bracket balance {o}{c}')
    if JP.search(tok.sub('', ko)):
        errs.append(f'JP residue {JP.findall(tok.sub("", ko))[:3]}')
    if NAME_KIND.search(kd) and tok.findall(ko) and not tok.findall(ja):  # source-borne tags (player-name param) stay
        errs.append('tag in name row')
    if maxw:
        w = max(width(tok.sub('', x)) for x in WBR.split(ko0))
        lim = max(maxw, max(width(tok.sub('', x)) for x in WBR.split(ja)))  # a source line already over the limit sets its own budget
        if w > lim:
            errs.append(f'line width {w} > {lim}')
    if WS_STRICT:
        # tokens become a placeholder, not '', so a word space after an inline value token (%s 입수) is not an edge
        js, ks = [tok.sub('\0', x) for x in WBR.split(unruby(ja0))], [tok.sub('\0', x) for x in WBR.split(ko0)]
        if len(js) != len(ks):  # break-count error already reported: compare the row's own edges
            js, ks = [''.join(js)], [''.join(ks)]
        for i, (a, b) in enumerate(zip(js, ks), 1):
            if edges(a) != edges(b):
                errs.append(f'edge whitespace line {i} {edges(a)!r} != {edges(b)!r}')
                break
    if CHARSET == 'ksx1001':
        bad = sorted({c for c in ko0 if ('가' <= c <= '힣' or JAMO.match(c)) and c not in ksx1001()})
        if bad:
            errs.append(f'outside KS X 1001 {bad[:5]}')
    if KO_PUNCT:
        kt = tok.sub('', JOSA_ALT.sub('', ko0))
        if '·' in kt:
            errs.append('ko punct · (use a comma, space or period)')
        form = lambda s: {'full' if c in '（）' else 'half' for c in s if c in '()（）'}  # noqa: E731
        extra = form(kt) - form(tok.sub('', unruby(ja0)))
        if extra and form(tok.sub('', unruby(ja0))):
            errs.append(f'paren width {"/".join(sorted(extra))} not in source (keep the source （） or ())')
    return errs


def read_parts(p, generated=True):
    got = []
    for f in sorted(p.out.glob('*.tsv')):
        if f.name in GEN and not generated:
            continue
        for i, l in enumerate(f.read_text(encoding='utf-8-sig').split('\n'), 1):
            if l.strip():
                got.append((f'{f.name}:{i}', l.rstrip('\r').split('\t')))
    return got


def collect(p, rows, maxw=0, tok=None):
    res, errs, h = {}, [], held(p, rows)
    # a hand-written <KEEP> on a non-export n (a duplicate row) is an invented row: it would block that row's dupfill
    exp = {int(l.split('\t', 1)[0]) for l in p.src.read_text(encoding='utf-8-sig').split('\n')
           if l[:1].isdigit()} if p.src.exists() else set()
    for where, g in read_parts(p):
        if exp and len(g) == 2 and g[1] == '<KEEP>' and g[0].isdigit() and int(g[0]) not in exp \
                and where.split(':')[0] not in GEN:
            errs.append(f'{where}: n {g[0]} <KEEP> on a row not in the export (invented n?)')
            continue
        if len(g) != 2 or not g[0].isdigit() or not 1 <= int(g[0]) <= len(rows):
            errs.append(f'{where}: bad line {g[:2]}')
            continue
        n, r = int(g[0]), rows[int(g[0]) - 1]
        if n in res:
            errs.append(f'{where}: n {n} duplicate')
        elif n in h:
            errs.append(f'{where}: n {n} is held')
        elif r['status'] != 'new':
            if ('' if g[1] == '<KEEP>' else fix_br(r['ja'], g[1])) == r['target_ko']:
                continue  # part line already merged with this exact value (e.g. after import-held): no-op
            errs.append(f'{where}: n {n} status {r["status"]}')
        else:
            ko = g[1] if g[1] == '<KEEP>' else fix_br(r['ja'], g[1])
            res[n] = ko
            if ko != '<KEEP>':
                errs += [f'{where}: n {n} {e}' for e in check_row(r['ja'], ko, kind(r), maxw, tok)]
    return res, errs, h


# ---------- commands ----------
def cmd_export(p, rows, a):
    global SHORT_SENT
    mark = p.bulk / 'SHORT_SENTENCES'
    if getattr(a, 'include_short_sentences', False) and not SHORT_SENT:
        if p.src.exists() or any(r['status'] != 'new' for r in rows):
            sys.exit('refuse --include-short-sentences: this project already has an export or merged rows (it would '
                     'renumber export lines); use `skipped` and answer those n in a part / review-apply')
        w_atomic(mark, 'export --include-short-sentences: natural() rows are translatable for every command\n')
        SHORT_SENT = True
    h, seen, lines = held(p, rows), set(), []
    for n, r in enumerate(rows, 1):
        if r['status'] == 'new' and n not in h and translatable(r['ja']) and key(r) not in seen:
            seen.update((key(r), ('*', r['ja'])))  # an `xclass` row may take any exported class as its donor
            lines.append(f"{n}\t{spk(r)}\t{r['ja']}\n" if a.speaker else f"{n}\t{r['ja']}\n")
    w_atomic(p.src, ''.join(lines))
    skipped = sum(r['status'] == 'new' and not translatable(r['ja']) for r in rows)
    print(f'export {len(lines)} unique rows -> {p.src}; non-translatable skipped {skipped}; held {len(h)}')


def cmd_skipped(p, rows, a):
    """read-only: non-translatable rows (status new, or merged `nontrans` with an empty target_ko; held excluded) that
    natural() reads as text -> `n<TAB>id<TAB>status<TAB>kind<TAB>source` lines + a summary. Never writes."""
    h, nt, out = held(p, rows), 0, []
    for n, r in enumerate(rows, 1):
        open_ = r['status'] == 'new' or ('nontrans' in r['notes'].split(';') and not r['target_ko'])
        if n in h or not open_ or translatable(r['ja']):
            continue
        nt += 1
        k = natural(r['ja'])
        if k:
            out.append((n, r['id'], r['status'], k, r['ja']))
    c = collections.Counter(o[3] for o in out)
    new = sum(o[2] == 'new' for o in out)
    print(''.join('\t'.join(map(str, o)) + '\n' for o in out) +
          f'skipped candidates {len(out)} (sentence {c["sentence"]}, letters {c["letters"]}; new {new}, merged '
          f'{len(out) - new}) of {nt} non-translatable rows | new: part lines n<TAB>ko in out/*.tsv (omit to keep '
          f'source); merged: review-apply id<TAB>ko<TAB>cat')


def cmd_next(p, rows, a):
    done = {int(g[0]) for _, g in read_parts(p) if g and g[0].isdigit()} | held(p, rows)
    ns = [int(l.split('\t', 1)[0]) for l in p.src.read_text(encoding='utf-8').split('\n') if l]
    left = [i for i, n in enumerate(ns) if n not in done]
    print(f'next line {left[0] + 1} n {ns[left[0]]}; remaining {len(left)}/{len(ns)}' if left
          else f'all {len(ns)} export rows done -> dupfill, check, merge')


def exported(p):
    """bulk_source.txt -> [(export line, n, fields)]; export line = 1-based line number in the file."""
    return [(i, int(l.split('\t', 1)[0]), l.split('\t'))
            for i, l in enumerate(p.src.read_text(encoding='utf-8-sig').split('\n'), 1) if l[:1].isdigit()]


def start_line(ex, spec):
    """--from: an export line number, or `n:N` = the first export line whose n >= N."""
    if not spec:
        return 1
    if spec.startswith('n:'):
        return next((i for i, n, _ in ex if n >= int(spec[2:])), len(ex) + 1)
    return int(spec)


def cmd_gaps(p, rows, a):
    """untranslated export spans (n in no out/*.tsv part, not held): `export a-b  n x-y  (k rows)` + total."""
    done = {int(g[0]) for _, g in read_parts(p) if g and g[0].isdigit()} | held(p, rows)
    ex, spans = exported(p), []
    lo, hi = start_line(ex, a.frm), a.to or float('inf')
    for i, n, _ in ex:
        if lo <= i <= hi and n not in done:
            if spans and spans[-1][1] == i - 1:
                spans[-1][1], spans[-1][3], spans[-1][4] = i, n, spans[-1][4] + 1
            else:
                spans.append([i, i, n, n, 1])
    for s in spans:
        print(f'export {s[0]}-{s[1]}  n {s[2]}-{s[3]}  ({s[4]} rows)')
    print(f'gaps {len(spans)} spans, {sum(s[4] for s in spans)} rows untranslated / {len(ex)} export lines')


def cmd_slice(p, rows, a):
    """source lines n<TAB>speaker<TAB>text from --from; --todo: rows already in parts print as `= ko` (context, not
    counted), held rows are skipped. Last line `@next <export line>`."""
    ex = exported(p)
    parts = {int(g[0]): (g + [''])[1] for _, g in read_parts(p) if g and g[0].isdigit()} if a.todo else {}
    skip = held(p, rows) if a.todo else set()
    lo, c, nxt = start_line(ex, a.frm), 0, (ex[-1][0] + 1 if ex else 1)
    for i, n, g in ex:
        if i < lo:
            continue
        if c >= a.count:
            nxt = i
            break
        if n in parts or n in skip:
            if n in parts:
                print('=', parts[n][:40])
            continue
        sp, text = (g[1], g[2]) if len(g) >= 3 else (spk(rows[n - 1]) if n <= len(rows) else '', (g + [''])[1])
        print(f'{n}\t{sp}\t{text}')
        c += 1
    print('@next', nxt)


def load_tm(paths, by_class=False):
    """sibling manifests -> {source: ko}; by_class: {key(row): ko} plus ('*', source) for `xclass` recipients."""
    tm = {}
    for f in paths or ():
        lines = Path(f).read_text(encoding='utf-8-sig').split('\n')
        hdr = lines[0].rstrip('\r').split('\t')
        for l in lines[1:]:
            r = dict(zip(hdr, l.rstrip('\r').split('\t')))
            if r.get('target_ko') and r.get('status', '').startswith('translated'):
                for k in ((key(dict(r, notes=r.get('notes', ''))), ('*', r['ja'])) if by_class else (r['ja'],)):
                    tm.setdefault(k, r['target_ko'])
    return tm


def cmd_dupfill(p, rows, a):
    """exact-source fills only within one row class (key()): a UI はーい never takes a dialogue translation."""
    h, donors = held(p, rows), collections.defaultdict(list)
    have = {}
    for _, g in read_parts(p, generated=False):
        if len(g) == 2 and g[0].isdigit() and 1 <= int(g[0]) <= len(rows):
            have.setdefault(int(g[0]), g[1])
    for n in sorted(have):
        donors[key(rows[n - 1])].append(n)
        if key(rows[n - 1])[0] != '*':
            donors[('*', rows[n - 1]['ja'])].append(n)
    tm, dup, tml, xs = load_tm(a.tm, True), [], [], ['id\tspeaker\tdonor_id\tdonor_speaker\tregister\tja\tko']
    for n, r in enumerate(rows, 1):
        if r['status'] != 'new' or n in have or n in h or not translatable(r['ja']):
            continue
        d = donors.get(key(r))
        if d:
            m = next((x for x in d if spk(rows[x - 1]) == spk(r)), d[0])
            ko = have[m] if have[m] == '<KEEP>' else fix_br(r['ja'], have[m])
            dup.append(f'{n}\t{ko}\n')
            if spk(rows[m - 1]) != spk(r) and HANGUL.search(ko):
                reg = 'polite' if any(KOPOL.search(x.strip()) for x in BR.split(ko)) else 'casual'
                xs.append(f"{r['id']}\t{spk(r)}\t{rows[m - 1]['id']}\t{spk(rows[m - 1])}\t{reg}\t{r['ja']}\t{ko}")
        elif key(r) in tm and not check_row(r['ja'], fix_br(r['ja'], tm[key(r)]), kind(r)):
            tml.append(f"{n}\t{fix_br(r['ja'], tm[key(r)])}\n")
    w_atomic(p.out / 'PZ_dupfill.tsv', ''.join(dup))
    w_atomic(p.out / 'PZ_tm.tsv', ''.join(tml))
    w_atomic(p.bulk / 'dupfill_xspk.tsv', '\n'.join(xs) + '\n')
    print(f'dupfill {len(dup)} rows (cross-speaker {len(xs) - 1} -> dupfill_xspk.tsv); tm {len(tml)} rows '
          f'from {len(tm)} sibling entries')


def cmd_check(p, rows, a, quiet=False):
    res, errs, h = collect(p, rows, a.width)
    pend = [n for n in pending(rows, h) if n not in res]
    if errs:
        print('\n'.join(errs if getattr(a, 'all', False) else errs[:80]))
    if not quiet:
        print(f'check rows={len(res)} errors={len(errs)} pending={len(pend)} {pend[:10]} held={len(h)}')
    return res, errs, pend, h


def check_all(rows, maxw=0):
    """check_row over the canonical manifest: every translated row with a target_ko (keep_source rows are empty)."""
    return [f'{n} {r["id"]}: {e}' for n, r in enumerate(rows, 1) if r['status'] == 'translated' and r['target_ko']
            for e in check_row(r['ja'], r['target_ko'], kind(r), maxw)]


def cmd_check_all(p, rows, a):
    errs = check_all(rows, a.width)
    print('\n'.join(errs[:80]) or f'check-all OK {sum(r["status"] == "translated" for r in rows)}/{len(rows)} '
          f'translated rows')
    return 1 if errs else 0


def cmd_review_apply(p, rows, a):
    """edits TSV (optional `id` header): id<TAB>ko<TAB>category -> ONE atomic manifest write + merge_log REVIEW."""
    if not a.edits:
        sys.exit('review-apply needs <edits.tsv> (id<TAB>ko<TAB>category)')
    hdr, rows, bom = load(p)
    lines = [l.rstrip('\r').split('\t') for l in Path(a.edits).read_text(encoding='utf-8-sig').split('\n') if l.strip()]
    if lines and lines[0][0] == 'id':
        lines = lines[1:]
    edits = [(g + [''] * 3)[:3] for g in lines]
    h = hashlib.sha256(''.join(f'{i}\t{ko}\t{c}\n' for i, ko, c in edits).encode('utf-8')).hexdigest()[:16]
    if p.log.exists() and any(l.startswith('REVIEW\t') and f'edits={h}' in l
                              for l in p.log.read_text(encoding='utf-8').split('\n')):
        sys.exit(f'refuse: merge_log already has REVIEW edits={h} (these edits were applied)')
    supp, sparts = [], {}  # supplement rows (ids not in the manifest) are edited in their supplement/out parts
    if (p.supp / 'SUPP_MANIFEST.tsv').exists():
        sp = Prj(p.root)
        sp.man = p.supp / 'SUPP_MANIFEST.tsv'
        supp = load(sp)[1]
        for f in sorted((p.supp / 'out').glob('*.tsv')):
            for j, l in enumerate(f.read_text(encoding='utf-8-sig').split('\n')):
                if l.split('\t')[0].isdigit():
                    sparts.setdefault(int(l.split('\t')[0]), (f, j))
    sby = {r['id']: n for n, r in enumerate(supp, 1)}
    by, seen, cats, errs, new = {r['id']: n for n, r in enumerate(rows, 1)}, set(), collections.Counter(), [], {}
    snew = {}
    for k, (i, ko, cat) in enumerate(edits, 1):
        n = by.get(i)
        if (n is None and i not in sby) or i in seen:
            errs.append(f'line {k}: id {i} {"duplicate" if i in seen else "unknown"}')
            continue
        seen.add(i)
        r = rows[n - 1] if n else supp[sby[i] - 1]
        if len(lines[k - 1]) != 3 or not cat:
            errs.append(f'line {k}: {i} needs id<TAB>ko<TAB>category')
        elif n and r['status'] != 'translated':
            errs.append(f'line {k}: {i} status {r["status"]}')
        elif ko == '<KEEP>' and n:  # revert to source (e.g. a runtime key found in QA): target_ko '' + keep_source
            cats[cat] += 1
            if r['target_ko'] or 'keep_source' not in r['notes'].split(';'):
                new[n] = ko
        else:
            ko = fix_br(r['ja'], ko)
            errs += [f'line {k}: {i} {e}' for e in check_row(r['ja'], ko, kind(r), a.width)]
            cats[cat] += 1
            if n and ko != r['target_ko']:
                new[n] = ko
            elif not n:
                snew[sby[i]] = ko
    if errs:
        print('\n'.join(errs[:80]))
        sys.exit(f'refuse review-apply: {len(errs)} errors - manifest untouched')
    for n, ko in new.items():
        if ko == '<KEEP>':
            rows[n - 1]['target_ko'] = ''
            if 'keep_source' not in rows[n - 1]['notes'].split(';'):
                rows[n - 1]['notes'] += ';keep_source'
        else:
            rows[n - 1]['target_ko'] = ko
    bad = check_all(rows, a.width)
    if bad:
        print('\n'.join(bad[:80]))
        sys.exit(f'refuse review-apply: check-all {len(bad)} errors on the result - manifest untouched')
    files = collections.defaultdict(dict)  # part file -> {line index: new line}; rows without a part -> PR_review.tsv
    for n, ko in snew.items():
        f, j = sparts.get(n, (p.supp / 'out' / 'PR_review.tsv', None))
        files[f][j if j is not None else ('+', n)] = f'{n}\t{ko}'
    for f, ch in files.items():
        ls = f.read_text(encoding='utf-8-sig').split('\n') if f.exists() else []
        if ls and ls[-1] == '':
            ls.pop()
        ls = [ch.get(j, l) for j, l in enumerate(ls)] + [v for j, v in ch.items() if isinstance(j, tuple)]
        w_atomic(f, '\n'.join(ls) + '\n')
    sha = save(p, hdr, rows, bom)
    log(p, f'REVIEW\t{len(new)} rows\tsupp={len(snew)}\tQA_OK\tedits={h}\t{dict(cats)} '
           f'unchanged={len(edits) - len(new) - len(snew)} src={Path(a.edits).name}\t{sha}')
    print(f'REVIEW applied {len(new)} rows (unchanged {len(edits) - len(new) - len(snew)}) supp parts {len(snew)} '
          f'{dict(cats)} edits={h} | check-all OK | sha256 {sha}' + (' | rerun supp-merge' if snew else ''))


def cmd_unflag(p, rows, a):
    """id<TAB>flag<TAB>reason (optional `id` header) -> drop that notes flag (e.g. extract_only after a per-title usage
    review) in ONE atomic manifest write + merge_log UNFLAG; refuses unknown/duplicate ids, a missing reason or a flag
    the row does not carry (so a set is never applied twice). target_ko/status are untouched."""
    if not a.edits:
        sys.exit('unflag needs <ids.tsv> (id<TAB>flag<TAB>reason)')
    hdr, rows, bom = load(p)
    sp = Prj(p.root)  # supplement ids (text/supplement/SUPP_MANIFEST.tsv) are unflagged in that manifest
    sp.man = p.supp / 'SUPP_MANIFEST.tsv'
    shdr, srows, sbom = load(sp) if sp.man.exists() else (None, [], False)
    lines = [l.rstrip('\r').split('\t') for l in Path(a.edits).read_text(encoding='utf-8-sig').split('\n') if l.strip()]
    if lines and lines[0][0] == 'id':
        lines = lines[1:]
    by, seen, errs, flags = {r['id']: r for r in srows + rows}, set(), [], collections.Counter()
    for k, g in enumerate(lines, 1):
        i, fl, why = (g + [''] * 3)[:3]
        r = by.get(i)
        if r is None or i in seen or len(g) != 3 or not why or fl not in r['notes'].split(';')[1:]:
            errs.append(f'line {k}: {i} unknown/duplicate/no reason/flag {fl!r} not in notes')
        seen.add(i)
        flags[fl] += 1
    if errs or not lines:
        print('\n'.join(errs[:80]))
        sys.exit(f'refuse unflag: {len(errs)} errors - manifest untouched')
    for i, fl, _ in (g[:3] for g in lines):
        by[i]['notes'] = ';'.join(x for x in by[i]['notes'].split(';') if x != fl)
    sids = {r['id'] for r in srows}
    if any(g[0] in sids for g in lines):
        print(f'supplement {sp.man.name} sha256 {save(sp, shdr, srows, sbom)}')
    sha = save(p, hdr, rows, bom)
    log(p, f'UNFLAG\t{len(lines)} rows\t{dict(flags)}\tsrc={Path(a.edits).name}\t{sha}')
    print(f'UNFLAG {len(lines)} rows {dict(flags)} | sha256 {sha}')


def cmd_suspect(p, rows, a):
    """list rows whose source looks like binary bytes decoded as text (suspect()); --mark adds notes
    `extract_only;suspect` (inject keeps the source bytes) after a backup copy of the manifest. Notes only."""
    hdr, rows, bom = load(p)
    hits = [(n, r) for n, r in enumerate(rows, 1) if suspect(r['ja']) and 'suspect' not in r['notes'].split(';')]
    for n, r in hits[:200]:
        print(f'{n}\t{r["id"]}\t{r["status"]}\t{r["ja"]!r}\t{r["notes"]}')
    if not a.mark or not hits:
        return print(f'suspect {len(hits)} rows' + (' (--mark to flag them)' if hits else ''))
    raw = p.man.read_bytes()
    bak = p.man.with_name(f'{p.man.stem}.pre-suspect-{hashlib.sha256(raw).hexdigest()[:12]}.tsv')
    if not bak.exists():
        bak.write_bytes(raw)
    for _, r in hits:
        r['notes'] += ''.join(f';{f}' for f in ('extract_only', 'suspect') if f not in r['notes'].split(';'))
    sha = save(p, hdr, rows, bom)
    log(p, f'SUSPECT\t{len(hits)} rows\tbackup={bak.name}\t{sha}')
    print(f'SUSPECT marked {len(hits)} rows (backup {bak.name}) | sha256 {sha}')


def cmd_merge(p, rows, a):
    hdr, rows, bom = load(p)
    res, errs, pend, h = cmd_check(p, rows, a, quiet=True)
    if errs or pend:
        sys.exit(f'refuse merge: errors {len(errs)}, pending {len(pend)} {pend[:10]} (run dupfill / fix parts)')
    nt = 0
    for n, ko in res.items():
        r = rows[n - 1]
        r['target_ko'], r['status'] = ('' if ko == '<KEEP>' else ko), 'translated'
        if ko == '<KEEP>':
            r['notes'] += ';keep_source'
    for n, r in enumerate(rows, 1):
        if r['status'] == 'new' and not translatable(r['ja']):
            r['status'], r['notes'], nt = 'translated', r['notes'] + ';keep_source;nontrans', nt + 1
    sha = save(p, hdr, rows, bom)
    log(p, f'BULK\t{len(res)} rows\tnontrans={nt}\tQA_OK\theld={len(h)}\t{sha}')
    print(f'merged {len(res)} + nontrans {nt} | translated {sum(r["status"] == "translated" for r in rows)}/'
          f'{len(rows)} | held {len(h)} | sha256 {sha}')


def cmd_preview(p, rows, a):
    """dry-build rows while translation is still running: manifest + every check-clean part row + in-memory exact
    duplicate fills (same key()) -> --out TSV. Never writes the canonical manifest, merge_log or parts; feed the
    file to inject/verify --rows and to the engine build's --manifest."""
    hdr, rows, _ = load(p)
    out = Path(a.out).resolve()
    if out.exists() or out.parent == p.man.parent.resolve():
        sys.exit(f'refuse: {out} exists or sits beside the canonical manifest')
    res, errs, h = collect(p, rows, a.width)
    bad = {int(m.group(1)) for e in errs for m in [re.search(r': n (\d+) ', e)] if m}
    res = {n: ko for n, ko in res.items() if n not in bad}
    don = {}
    for n, ko in res.items():
        don.setdefault(key(rows[n - 1]), ko)
    dup = 0
    for n, r in enumerate(rows, 1):
        ko = res.get(n)
        if ko is None and r['status'] == 'new' and n not in h and key(r) in don:
            ko, dup = don[key(r)], dup + 1
            ko = ko if ko == '<KEEP>' else fix_br(r['ja'], ko)
        if ko is not None:
            r['target_ko'], r['status'] = ('' if ko == '<KEEP>' else ko), 'translated'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('\t'.join(hdr) + '\n' + ''.join('\t'.join(r.get(x, '') for x in hdr) + '\n' for r in rows),
                   encoding='utf-8', newline='\n')
    print(f'preview {out}: parts {len(res)} (skipped {len(bad)} rows with check errors) + dup {dup} | '
          f'translated {sum(r["status"] == "translated" for r in rows)}/{len(rows)} | held {len(h)}')


def lead(ja, ko):
    """leading full-width spaces after each break follow the source (TM values may carry half-width ones)."""
    js, ks, seps = BR.split(ja), BR.split(ko), BR.findall(ko)
    if len(js) != len(ks):
        return ko
    out = [ks[0]] + [re.match('　*', a).group() + c.lstrip(' 　') if a[:1] == '　' or c[:1] in ' 　' and c else c
                     for a, c in zip(js[1:], ks[1:])]
    return out[0] + ''.join(s + t for s, t in zip(seps, out[1:]))


_KANA = 'あいうえお かきくけこ さしすせそ たちつてと なにぬねの はひふへほ まみむめも やゆよ らりるれろ わをん ' \
        'がぎぐげご ざじずぜぞ だぢづでど ばびぶべぼ ぱぴぷぺぽ ぁぃぅぇぉ っゃゅょゎ'
GRID_ROWS = _KANA.split() + ''.join(chr(ord(c) + 0x60) if c != ' ' else c for c in _KANA).split() + \
    [s for x in ('ABCDEFGHIJKLMNOPQRSTUVWXYZ', '0123456789', 'QWERTYUIOP', 'ASDFGHJKL', 'ZXCVBNM') for s in (x, x.lower())]


def tm_unsafe(s):
    """exact-source TM must not fill: a single character, or a keyboard/kana-grid row (name-entry keyboards):
    >= 3 one-character cells split by spaces/breaks, or >= 3 consecutive characters of one kana/alphabet/keyboard row."""
    cells = unicodedata.normalize('NFKC', TOKEN.sub(' ', BR.sub(' ', s))).split()
    t = ''.join(cells)
    return len(t) <= 1 or (len(cells) >= 3 and all(len(c) == 1 for c in cells)) or \
        (len(t) >= 3 and any(t in r for r in GRID_ROWS))


def cmd_supp_merge(p, rows, a):
    """canonical manifest + supplement/SUPP_MANIFEST.tsv (parts supplement/out/*.tsv, exact-source TM from --tm and the
    parts) -> translation_manifest_merged.tsv. Rows with no value, `<KEEP>` or value == source stay untouched."""
    hdr, rows, bom = load(p)
    sp = Prj(p.root)
    sp.man = p.supp / 'SUPP_MANIFEST.tsv'
    _, supp, _ = load(sp)
    part, errs = {}, []
    for f in sorted((p.supp / 'out').glob('*.tsv')):
        for i, l in enumerate(f.read_text(encoding='utf-8-sig').split('\n'), 1):
            g = l.rstrip('\r').split('\t')
            if len(g) >= 2 and g[0].isdigit():
                n = int(g[0])
                if not 1 <= n <= len(supp) or n in part:
                    errs.append(f'{f.name}:{i}: n {n} out of range or duplicate')
                part.setdefault(n, g[1])
    tm = load_tm(a.tm)
    for n, ko in part.items():
        if 1 <= n <= len(supp) and ko != '<KEEP>':
            tm.setdefault(supp[n - 1]['ja'], ko)
    src = collections.Counter()
    for n, r in enumerate(supp, 1):
        ko = part.get(n) or (None if tm_unsafe(r['ja']) else tm.get(r['ja']))
        if r['status'] != 'new' or not ko or ko in ('<KEEP>', r['ja']):
            src['untouched'] += 1
            continue
        src['part' if n in part else 'tm'] += 1
        ko = lead(r['ja'], fix_br(r['ja'], ko))
        errs += [f'SUPP {n} {r["id"]}: {e}' for e in check_row(r['ja'], ko, kind(r), a.width)]
        r['target_ko'], r['status'] = ko, 'translated'
    ids = {r['id'] for r in rows}
    errs += [f'id collision {r["id"]}' for r in supp if r['id'] in ids]
    if errs:
        sys.exit('\n'.join(errs[:80]) + f'\nrefuse supp-merge: errors {len(errs)}')
    out = p.man.with_name('translation_manifest_merged.tsv')
    w_atomic(out, '\t'.join(hdr) + '\n' + ''.join('\t'.join(r.get(h, '') for h in hdr) + '\n'
                                                  for r in rows + supp), bom)
    sha = hashlib.sha256(out.read_bytes()).hexdigest()
    log(p, f'SUPP\t{len(supp)} rows\tpart={src["part"]}\ttm={src["tm"]}\tuntouched={src["untouched"]}\tQA_OK\t{sha}')
    print(f'supp-merge main {len(rows)} + supp {len(supp)} {dict(src)} -> {out} | sha256 {sha}')


def cmd_held_release(p, rows, a):
    """distribution copies with every HELD_FOR_USER.tsv id reverted to source: translation_manifest.release.tsv and
    (when present) translation_manifest_merged.release.tsv. The canonical/merged manifests stay the user's full set."""
    ids = {l.split('\t')[0] for l in p.hfu.read_text(encoding='utf-8-sig').split('\n')[1:] if l.strip()} \
        if p.hfu.exists() else set()
    for src in (p.man, p.man.with_name('translation_manifest_merged.tsv')):
        if not src.exists():
            continue
        sp = Prj(p.root)
        sp.man = src
        hdr, rs, bom = load(sp)
        hit = [r for r in rs if r['id'] in ids]
        if len(hit) != len(ids):
            sys.exit(f'refuse held-release: {src.name} has {len(hit)}/{len(ids)} held ids')
        for r in hit:
            notes = [x for x in r['notes'].split(';') if x != 'held_user']
            r['target_ko'], r['status'], r['notes'] = '', 'new', ';'.join(notes + ['held_release_source'])
        out = src.with_name(src.stem + '.release.tsv')
        w_atomic(out, '\t'.join(hdr) + '\n' + ''.join('\t'.join(r.get(h, '') for h in hdr) + '\n' for r in rs), bom)
        sha = hashlib.sha256(out.read_bytes()).hexdigest()
        log(p, f'HELD-RELEASE\t{len(hit)} rows reverted\t{out.name}\t{sha}')
        print(f'held-release {out.name}: {len(hit)} held rows -> source | rows {len(rs)} | sha256 {sha}')


def cmd_import_held(p, rows, a):
    hdr, rows, bom = load(p)
    if not p.hfu.exists():
        return print('no HELD_FOR_USER.tsv (0 held)')
    by = {r['id']: r for r in rows}
    edits, errs = [], []
    for i, l in enumerate(p.hfu.read_text(encoding='utf-8-sig').split('\n')[1:], 2):
        g = l.rstrip('\r').split('\t')
        if not l.strip():
            continue
        r = by.get(g[0])
        if r is None and g[0].isdigit() and 0 < int(g[0]) <= len(rows):
            r = rows[int(g[0]) - 1]  # export n (1-based manifest row), as written by the held-row export
        if r is None or len(g) != 2:
            errs.append(f'line {i}: unknown id / not 2 columns')
            continue
        if not g[1].strip() or g[1] == r['ja']:
            continue
        ko = fix_br(r['ja'], g[1])
        e = check_row(r['ja'], ko, kind(r), a.width)
        errs += [f'line {i} {g[0]}: {x}' for x in e]
        edits.append((r, ko))
    if errs:
        print('\n'.join(errs[:80]))
        sys.exit(f'refuse import-held: {len(errs)} errors; nothing written')
    for r, ko in edits:
        r['target_ko'], r['status'], r['notes'] = ko, 'translated', r['notes'] + ';held_user'
    sha = save(p, hdr, rows, bom)
    log(p, f'HELD\t{len(edits)} rows (HELD_FOR_USER.tsv)\tQA_OK\t\t{sha}')
    print(f'import-held {len(edits)} rows | sha256 {sha}')


def cmd_resume_md(p, rows, a):
    if p.resume.exists() and not a.force:
        sys.exit(f'refuse: {p.resume} exists (use --force)')
    c = collections.Counter(spk(r) for r in rows if spk(r))
    me = f'python -I "{Path(__file__).resolve()}" {{}} -p "{p.root}"'
    lines = [f'# RESUME - {p.root.name}', '',
             '## 화자 말투 (상위 화자; 채울 것)', *[f'- {s} ({n}행): ' for s, n in c.most_common(8)], '',
             '## 반드시 지킬 용어 (최대 30개; 채울 것)', '- 원문 → 번역', '',
             '## 원문·파트', f'- 원문: `{p.src}` (n<TAB>원문)', f'- 파트: `{p.out}\\P<첫n>.tsv` (n<TAB>번역, `<KEEP>` = 원문 유지)',
             f'- 재개 지점: `{me.format("next")}` (작업자 1명일 때만; 병렬이면 `gaps --from <a> --to <b>`)',
             '- 구간 단위: 숫자 구간은 항상 `export 줄 a-b`(bulk_source.txt 줄 번호) 또는 `n a-b`(manifest 행)로 쓴다. '
             '모르면 `gaps`로 확인',
             f'- 원문 읽기: `{me.format("slice")} --from <export 줄|n:N> --count 400 --todo` / 미번역 구간: '
             f'`{me.format("gaps")}`',
             '- 보류: `30_translation/text/HELD_FOR_USER.tsv` (id<TAB>text) 끝에 덧붙임. 0행이면 만들지 않음.', '',
             '## 마지막 1회', f'1. `{me.format("dupfill")}`  (자매 타이틀 TM: `--tm <manifest>`)',
             f'2. `{me.format("check")} --adapter <A> --width <전각 N자=2N> [--ws-strict]` → 실패 행만 수정',
             f'3. `{me.format("merge")}`', f'4. `{me.format("verify")} --adapter <A> --out <새 폴더>`', '',
             '## State', '- 실행 | 행 수 / 토큰 | 다음 지점 (export 줄 N)']
    assert len(lines) <= 40
    w_atomic(p.resume, '\n'.join(lines) + '\n')
    print(f'resume-md {len(lines)} lines -> {p.resume}')


# ---------- segment TM (glossary-rules rule 10) ----------
SEP = re.compile(r'(\\\\n|\\n|<[^<>]*>)')
NUM = re.compile(r'[0-9０-９]+')
FW = str.maketrans('０１２３４５６７８９！？～〜・', '0123456789!?~~·')
OPEN, CLOSE, END = '「『（(【', '」』）)】', '。！？!?'


def split_sent(s):
    d = u = 0  # unmatched closers: the piece starts inside a bracket opened before a break/tag
    for c in s:
        if c in OPEN or (c in CLOSE and d):
            d += 1 if c in OPEN else -1
        elif c in CLOSE:
            u += 1
    out, cur, d = [], '', u
    for i, c in enumerate(s):
        cur += c
        d = max(0, d + (c in OPEN) - (c in CLOSE))
        if d <= 0 and (c in END or (c == '.' and (i + 1 == len(s) or s[i + 1] == ' '))):
            out.append(cur)
            cur = ''
    out.append(cur)
    out = [x.strip(' 　') if i else x.rstrip(' 　') for i, x in enumerate(out)]
    return [x for x in out if x] or ['']


def nums(s):
    return [x.translate(FW) for x in NUM.findall(s)]


def subst(rep, ko, seg):
    if rep == seg:
        return ko
    a, b, k = nums(rep), nums(seg), re.findall(r'[0-9]+', ko)
    if k == a:
        it = iter(b)
        return re.sub(r'[0-9]+', lambda m: next(it), ko)
    if sorted(k) == sorted(a) and len(set(a)) == len(a):
        mp = dict(zip(a, b))
        return re.sub(r'[0-9]+', lambda m: mp[m.group()], ko)
    return None


class TM:
    def __init__(self):
        self.exact, self.norm = {}, {}

    def add(self, ja, ko, exact_only=False):
        self.exact[ja] = ko
        if not exact_only:
            self.norm.setdefault(NUM.sub('#', ja), (ja, ko))

    def get(self, seg):
        if not JP.search(seg):
            return seg.translate(FW)
        if seg in self.exact:
            return self.exact[seg]
        r = self.norm.get(NUM.sub('#', seg))
        return subst(*r, seg) if r else None


def assemble(ja, tm, miss):
    p = SEP.split(ja)
    out = []
    for t in p[0::2]:
        if not t.strip(' 　'):  # whitespace-only line (e.g. a lone 　) stays exactly as is
            out.append(t)
            continue
        ko = []
        for s in split_sent(t):
            k = tm.get(s)
            if k is None:
                miss.append(s)
            ko.append(k or '')
        out.append(' '.join(ko))
    return ''.join(x for pair in zip(out, p[1::2] + ['']) for x in pair)


def sent_pairs(ja, ko):
    """aligned (ja sentence, ko sentence) pairs of a translated row (breaks/tags and sentence counts must agree)."""
    jp, kp = SEP.split(ja), SEP.split(fix_br(ja, ko))
    if jp[1::2] != kp[1::2]:
        return
    for x, y in zip(jp[0::2], kp[0::2]):
        sa = split_sent(x)
        sb = [y.strip(' ')] if len(sa) == 1 else [z for z in re.split(r'(?<=[.!?]) +', y) if z]
        if len(sa) == len(sb):
            yield from ((s, k) for s, k in zip(sa, sb) if JP.search(s) and not JP.search(k))


def seg_errs(ja, ko):
    e = [] if SEP.findall(ja) == SEP.findall(ko) else ['breaks/tags']
    if TOKEN.findall(ja) != TOKEN.findall(ko):
        e.append('tokens')
    kd = collections.Counter(re.findall(r'[0-9]+', ko))
    if collections.Counter(nums(ja)) - kd:
        e.append('numbers')
    return e + [x for x in check_row(ja, ko) if x.startswith(('bracket', 'JP'))]


def seg_targets(p, rows, a):
    src = {int(l.split('\t', 1)[0]): unruby(rows[int(l.split('\t', 1)[0]) - 1]['ja'])
           for l in p.src.read_text(encoding='utf-8').split('\n') if l}
    done = {int(g[0]): g[1] for _, g in read_parts(p) if len(g) == 2 and g[0].isdigit()
            and not _.startswith('PS_seg.tsv:')}
    h = held(p, rows)
    return src, done, [(n, ja) for n, ja in src.items() if n not in done and n not in h and len(ja) > a.long]


def cmd_seg_export(p, rows, a):
    if p.segsrc.exists() and not a.force:
        sys.exit(f'refuse: {p.segsrc} exists (segment ids must stay stable; --force)')
    src, done, target = seg_targets(p, rows, a)
    tm, seeded = TM(), 0
    for n, ko in done.items():
        ja = src.get(n)
        if not ja or ko == '<KEEP>':
            continue
        for s, k in sent_pairs(ja, ko):
            if s not in tm.exact:
                tm.add(s, k)
                seeded += 1
    seen, todo, tot = set(), [], collections.Counter()
    for n, ja in target:
        for t in SEP.split(ja)[0::2]:
            for s in split_sent(t):
                if JP.search(s):
                    tot[s] += 1
                    if tm.get(s) is None and NUM.sub('#', s) not in seen:
                        seen.add(NUM.sub('#', s))
                        todo.append(s)
    used = {s: tm.exact[s] for s in tot if s in tm.exact}
    w_atomic(p.oseg / 'S_seed.tsv', ''.join(f'=\t{x}\t{y}\n' for x, y in used.items()))
    w_atomic(p.segsrc, ''.join(f'{k}\t{s}\n' for k, s in enumerate(todo, 1)))
    print(f'seg-export rows {len(target)}; unique segs {len(tot)}; seeded {seeded} (used {len(used)}); '
          f'to translate {len(todo)} -> {p.segsrc} (answers: out_seg/*.tsv k<TAB>ko or =<TAB>ja<TAB>ko)')


def cmd_seg_build(p, rows, a):
    src, done, target = seg_targets(p, rows, a)
    segsrc = dict(l.split('\t', 1) for l in p.segsrc.read_text(encoding='utf-8').split('\n') if l)
    tm = TM()
    for f in sorted(p.oseg.glob('*.tsv')):
        for l in f.read_text(encoding='utf-8-sig').split('\n'):
            g = l.rstrip('\r').split('\t')
            if len(g) == 3 and g[0] == '=':
                tm.add(g[1], g[2], exact_only=f.name != 'S_seed.tsv')
            elif len(g) == 2 and g[0] in segsrc:
                tm.add(segsrc[g[0]], g[1])
    ok, bad, partial = [], [], 0
    for n, ja in target:
        miss = []
        ko = assemble(ja, tm, miss)
        if miss:
            partial += 1
            continue
        e = seg_errs(ja, ko)
        (bad if e else ok).append((n, ko, e))
    w_atomic(p.out / 'PS_seg.tsv', ''.join(f'{n}\t{ko}\n' for n, ko, _ in ok))
    w_atomic(p.bulk / 'seg_fail.txt', ''.join(f'#{n}\t{",".join(e)}\t{ko}\n' for n, ko, e in bad))
    print(f'seg-build target {len(target)}: built {len(ok)} -> PS_seg.tsv; check-fail {len(bad)} -> seg_fail.txt; '
          f'incomplete {partial}')


# ---------- template TM (glossary-rules rule 12) ----------
# slot class = (ja regex, ko regex, ja->ko map or None = digits kept (full-width -> ASCII), ko values or None = any).
# A regex with groups marks its matched group as the slot (quote contents). Classes apply in order, each on the text
# the earlier ones left (placeholders are private-use chars, never digits).
SLOT_NUM = (re.compile(r'(?<![#0-9A-Za-z{])[0-9０-９]+(?![0-9a-fA-F]*[>}])'),
            re.compile(r'(?<![#0-9A-Za-z{])[0-9]+(?![0-9a-fA-F]*[>}])'), None, None)
SLOT_WDAY = (re.compile(r'(?<=[(（])[月火水木金土日](?=[)）])'), re.compile(r'(?<=[(（])[월화수목금토일](?=[)）])'),
             dict(zip('月火水木金土日', '월화수목금토일')), None)
QJA = re.compile(r'「([^「」]+)」|『([^『』]+)』|【([^【】]+)】')
QKO = re.compile(r'「([^「」]+)」|『([^『』]+)』|【([^【】]+)】|“([^“”]+)”|‘([^‘’]+)’|"([^"]+)"')
JOSA = re.compile(r'([-])(?:(으로|을|를|이|가|은|는|과|와|로)(?![가-힣]))?')
JOSA_PAIR = {j: p for p in ('을를', '이가', '은는', '과와') for j in p} | {'으로': '으로', '로': '으로'}


def alt(xs):
    return re.compile('|'.join(map(re.escape, sorted(xs, key=len, reverse=True))))


def read_tsv2(path, n):
    if not path.exists():
        return []
    g = (l.rstrip('\r').split('\t') for l in path.read_text(encoding='utf-8-sig').split('\n'))
    return [x for x in g if len(x) == n and all(x)]


def slot_classes(p, learned=()):
    """quoted names, names (glossary characters + names.tsv, longest match), slots.tsv classes, numbers, weekdays.
    A 「…」 slot needs its whole content in names or `learned` (translated short rows); otherwise it stays literal."""
    cls = collections.defaultdict(dict)
    if p.gloss.exists():
        lines = p.gloss.read_text(encoding='utf-8-sig').split('\n')
        hdr = lines[0].rstrip('\r').split('\t')
        for l in lines[1:]:
            r = dict(zip(hdr, l.rstrip('\r').split('\t')))
            if r.get('category') == 'character' and r.get('source') and r.get('ko'):
                cls['name'][r['source']] = r['ko']
    cls['name'].update(read_tsv2(p.names, 2))
    for c, ja, ko in read_tsv2(p.slots, 3):
        if c != 'class':
            cls[c][ja] = ko
    q = dict(learned) | cls['name']
    return ([(QJA, QKO, q, set(q.values()))] + [(alt(m), alt(set(m.values())), m, None) for m in cls.values() if m]
            + [SLOT_NUM, SLOT_WDAY])


def tpl_key(s, slots):
    vals = []
    for i, (jr, _, mp, _) in enumerate(slots):
        v, out, last = [], [], 0
        for m in jr.finditer(s):
            a, b = m.span(m.lastindex or 0)
            if mp is None or s[a:b] in mp:
                v.append(s[a:b].translate(FW) if mp is None else mp[s[a:b]])
                out += [s[last:a], '\x00' + chr(0xE000 + i)]
                last = b
        s = ''.join(out) + s[last:]
        vals.append(v)
    return s, vals


def josa(v, j):
    c = v.rstrip(')）」』”’" ')[-1:]
    if '가' <= c <= '힣':
        f = (ord(c) - 0xAC00) % 28
        bat, rieul = f != 0, f == 8
    elif c.isdigit():
        bat, rieul = c in '013678', c in '178'
    else:
        return j
    p = JOSA_PAIR[j]
    return ('로' if not bat or rieul else '으로') if p == '으로' else p[0 if bat else 1]


def tpl_fill(ko, va, vb, slots):
    """donor ko must show the donor's slot values per class in source order; swap in the target's."""
    put = []
    for (_, kr, mp, kv), a, b in zip(slots, va, vb):
        hits = [m.span(m.lastindex or 0) for m in kr.finditer(ko)]
        hits = [(x, y) for x, y in hits if kv is None or ko[x:y] in kv]
        if [ko[x:y] for x, y in hits] != a:
            return None
        for (x, y), v in zip(reversed(hits), reversed(b)):
            ko = ko[:x] + chr(0xE000 + len(put)) + ko[y:]
            put.append((v, mp is not None))

    def back(m):
        i = ord(m[1]) - 0xE000
        if i >= len(put):
            return m[0]
        v, name = put[i]
        return v + (josa(v, m[2]) if name and m[2] else m[2] or '')
    return JOSA.sub(back, ko)


def cmd_tpl(p, rows, a):
    h = held(p, rows)
    done = {int(g[0]): g[1] for w, g in read_parts(p) if len(g) == 2 and g[0].isdigit() and g[1] != '<KEEP>'
            and 1 <= int(g[0]) <= len(rows) and not w.startswith('PT_tpl.tsv:')}
    learned = {}  # translated short one-line rows (and whole-row 「name」) give Korean for quoted names
    for n, ko in done.items():
        ja = rows[n - 1]['ja']
        if len(ja) <= a.short and JP.search(ja) and not SEP.search(ja) and not JP.search(ko):
            learned.setdefault(ja, ko)
            mj, mk = QJA.fullmatch(ja), QKO.fullmatch(ko)
            if mj and mk:
                learned.setdefault(mj[mj.lastindex], mk[mk.lastindex])
    slots = slot_classes(p, learned)
    reps, sreps = collections.defaultdict(list), collections.defaultdict(list)
    for n, ko in done.items():
        k, v = tpl_key(rows[n - 1]['ja'], slots)
        if '\x00' in k:
            reps[k].append((v, ko))
        for s, ks in sent_pairs(rows[n - 1]['ja'], ko):
            k, v = tpl_key(s, slots)
            sreps[k].append((v, ks))

    def sent_get(s, unc):  # per-sentence template (slotless sentences match exactly)
        if not JP.search(s):
            return s.translate(FW)
        k, v = tpl_key(s, slots)
        if k not in sreps:
            unc.append(s)
        return next((x for va, ko in sreps.get(k, ()) for x in [tpl_fill(ko, va, v, slots)] if x), None)

    ns = [int(l.split('\t', 1)[0]) for l in p.src.read_text(encoding='utf-8').split('\n') if l]
    keyed = [(n, *tpl_key(rows[n - 1]['ja'], slots)) for n in ns
             if n not in done and n not in h and len(rows[n - 1]['ja']) <= a.short]
    keyed = [x for x in keyed if '\x00' in x[1]]
    size = collections.Counter(k for _, k, _ in keyed)
    out, todo, failed, by_sent = [], {}, 0, 0
    for n, k, v in keyed:
        ja, kd = rows[n - 1]['ja'], kind(rows[n - 1])
        ko2 = next((x for va, ko in reps.get(k, ()) for x in [tpl_fill(fix_br(ja, ko), va, v, slots)]
                    if x and not check_row(ja, x, kd)), None)
        miss, unc = [], []
        if ko2 is None:
            x = assemble(ja, argparse.Namespace(get=lambda s: sent_get(s, unc)), miss)
            if not miss and not check_row(ja, x, kd):
                ko2, by_sent = x, by_sent + 1
        if ko2:
            out.append(f'{n}\t{ko2}\n')
        elif k in reps or not unc:  # a representative existed but some slot did not map/show -> failure
            failed += 1
        elif size[k] >= 2:
            todo.setdefault(k, f'{n}\t{ja}\n')
    w_atomic(p.out / 'PT_tpl.tsv', ''.join(out))
    w_atomic(p.tplsrc, ''.join(todo.values()))
    print(f'tpl short rows with slots {len(keyed)}: filled {len(out)} (by sentence {by_sent}) -> PT_tpl.tsv; '
          f'fill failed {failed}; templates to translate {len(todo)} (cover {sum(size[k] for k in todo)} rows) '
          f'-> {p.tplsrc}')


# ---------- adapter: extract / inject / verify / roundtrip ----------
def adapter(path):
    spec = importlib.util.spec_from_file_location(Path(path).stem, path)
    m = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(Path(path).resolve().parent))
    spec.loader.exec_module(m)
    return m


def src_root(p, a, ad):
    return Path(a.src) if a.src else p.root / ad.SRC_REL


def cmd_extract(p, a):
    ad = adapter(a.adapter)
    if p.man.exists() and p.man.stat().st_size > 200 and not a.force:
        sys.exit(f'refuse: {p.man} exists (frozen source; --force only for a deliberate re-baseline)')
    rows = []
    for n, r in enumerate(ad.extract(src_root(p, a, ad)), 1):
        assert not re.search(r'[\t\r\n]', r['ja']), (r['source_file'], r['source_key'])
        notes = r.get('notes', '') + (f";spk={r['speaker']}" if r.get('speaker') else '')
        rows.append({'id': f'{a.prefix}{n:06d}', 'source_file': r['source_file'], 'source_key': r['source_key'],
                     'ja': r['ja'], 'en': r.get('en', ''), 'target_ko': '', 'status': 'new', 'notes': notes})
        assert not re.search(r'[\t\r\n]', rows[-1]['en']), (r['source_file'], r['source_key'])
    sha = save(p, ['id', 'source_file', 'source_key', 'ja', 'en', 'target_ko', 'status', 'notes'], rows, False)
    print(f'extract rows={len(rows)} unique={len({r["ja"] for r in rows})} sha256={sha}')


def cmd_supp_extract(p, a):
    """adapter rows of the --files source files -> text/supplement/SUPP_MANIFEST.tsv (canonical header, status new) +
    text/supplement/SUPP_SOURCE.txt (`n<TAB>source`, first row of each unique (class, source), translatable only;
    answer in supplement/out/*.tsv, then supp-merge). For sources found after the canonical manifest was frozen: the
    canonical manifest is never touched; refuses an existing SUPP_MANIFEST (--force), a source file already in the
    canonical manifest, or an id colliding with a canonical id."""
    ad, files = adapter(a.adapter), set((a.files or '').split(',')) - {''}
    sp = Prj(p.root)
    sp.man, srcf = p.supp / 'SUPP_MANIFEST.tsv', p.supp / 'SUPP_SOURCE.txt'
    if sp.man.exists() and not a.force:
        sys.exit(f'refuse: {sp.man} exists')
    hdr, rows0, _ = load(p)
    have, ids = {r['source_file'] for r in rows0}, {r['id'] for r in rows0}
    if not files or files & have:
        sys.exit(f'refuse: --files empty or already in the canonical manifest: {sorted(files & have)}')
    rows = []
    for r in ad.extract(src_root(p, a, ad)):
        if r['source_file'] in files:
            assert not re.search(r'[\t\r\n]', r['ja']), (r['source_file'], r['source_key'])
            notes = r.get('notes', '') + (f";spk={r['speaker']}" if r.get('speaker') else '')
            rows.append({'id': f'{a.prefix}{len(rows) + 1:06d}', 'source_file': r['source_file'],
                         'source_key': r['source_key'], 'ja': r['ja'], 'en': '', 'target_ko': '', 'status': 'new',
                         'notes': notes})
    bad = sorted({r['id'] for r in rows} & ids) + sorted(files - {r['source_file'] for r in rows})
    if not rows or bad:
        sys.exit(f'refuse: no rows or id collision / file without rows: {bad[:5]}')
    sha = save(sp, hdr, rows, False)
    seen, lines = set(), []
    for n, r in enumerate(rows, 1):
        if translatable(r['ja']) and key(r) not in seen:
            seen.add(key(r))
            lines.append(f"{n}\t{r['ja']}\n")
    w_atomic(srcf, ''.join(lines))
    log(p, f'SUPP-EXTRACT\t{len(rows)} rows\tunique={len(lines)}\tfiles={",".join(sorted(files))}\t{sha}')
    print(f'supp-extract rows={len(rows)} unique={len(lines)} -> {sp.man} sha256={sha}; source -> {srcf}')


def cmd_overlay(p, rows, a, mode):
    ad = adapter(a.adapter)
    sr, out = src_root(p, a, ad), Path(a.out)
    if out.exists():
        sys.exit(f'refuse: {out} exists (each build gets a new dir)')
    xo = 0  # notes `extract_only`: the adapter never injects the row, so it must read back as source
    for r in rows:
        keep = mode == 'roundtrip' or 'extract_only' in r.get('notes', '').split(';')
        xo += keep and mode != 'roundtrip'
        r['value'] = r['ja'] if keep else (r['target_ko'] or r['ja'])
    files = ad.inject(rows, sr, out)
    ov = Path(ad.overlay_root(out)) if hasattr(ad, 'overlay_root') else out  # e.g. <out>/romfs
    if mode == 'inject':
        return print(f'inject files={len(files)} -> {ov}')
    got = ad.read([ov, sr], rows)
    bad = [(r['id'], r['value'], v) for r, v in zip(rows, got) if v != r['value']]
    same = sum((ov / f).read_bytes() == (sr / f).read_bytes() for f in files)
    for b in bad[:20]:
        print('MISMATCH', *b, sep='\t')
    print(f'{mode} rows={len(rows)} mismatch={len(bad)} files={len(files)} byte_identical={same} extract_only={xo}')
    return 1 if bad else 0


# ---------- selftest ----------
def selftest():
    assert fix_br('a\\nb', 'x\\\\ny') == 'x\\ny' and fix_br('a\\\\nb', 'x\\ny') == 'x\\\\ny'
    assert fix_br('a\\nb\\\\nc', 'x\\\\ny') == 'x\\\\ny'  # mixed source forms: untouched
    assert check_row('「あ」\\n　い%s', '「가」\\n　나%s') == []
    assert check_row('「あ」と『い』', '"가"와 \'나\'') != []          # apostrophes are not quote substitutes
    assert check_row('「あ」と『い』', '"가"와 "나"') == []             # quote substitution allowed
    assert check_row('Let’s go, “Kahp’tl’sm”', '가자, “카프’틀’슴”') == []  # word-internal apostrophes dropped/kept freely
    assert check_row('“a”', '가') != [] and check_row('N30’s and Euros’ box', 'N30과 에우로스의 상자') == []
    assert check_row('初心（うぶ）なところ', '순진한 구석') == []        # reading gloss dropped
    assert check_row('初心（うぶ）なところ', '순진한（우부） 구석') == []
    assert check_row('あ（い）', '아') != []                           # non-gloss parens still counted
    assert check_row('五十鈴 六郎（いすず りくろう）氏', '이스즈 리쿠로 씨') == []  # spaced full-name gloss
    assert check_row('「慎之介」（しんのすけ）', '「신노스케」') == []          # gloss after a quoted name
    assert check_row('#R(れん,びん)憐憫か（笑）', '연민인가（웃음）') == []      # rrlib ruby dropped in Korean
    assert check_row('#R(はら)孕んで', '#R(はら)임신해서') != []            # untranslated reading-gloss ruby left
    assert check_row('孕んで', '#R(배)임신해서') != []                     # Korean ruby without source ruby
    assert check_row('（#Ruby[橙華,とうか]の会）', '（등화회）') == []        # Otomate ruby dropped in Korean
    assert check_row('#Ruby[橙華,とうか]', '#Ruby[등화,등화]') != []        # Otomate ruby left in Korean
    assert check_row("[本気'マジ]だ", '진심이다') == [] and check_row("[本気'マジ]", "[진심'진짜]") == []  # different-content ruby may stay
    assert check_row("[本気'マジ]", "[진심'진심]") != [] and check_row("[本気'マジ]", "[진심'マジ]") != []  # same / untranslated
    assert check_row('ＹＯ[ruby text="Ｉ　ＬＩＫＥ"][ch text="Ｕが好き"]だ', 'ＹＯＵ가 좋아') == []  # KAG ruby/ch tags
    assert unruby("[eval exp='f.a']") == "[eval exp='f.a']"               # ASCII command with a quote is not ruby
    assert check_row('「あ」と『い』', '“가”와 ‘나’') == []
    assert check_row('「あ」', '"가') != []                             # a quote mark lost
    assert check_row('あ\\nい', '가 나') and check_row('あ<b>', '가') and check_row('あ', '가あ')
    assert check_row('あ', '가가가가', maxw=6) and not translatable('123') and not translatable('ui_01')
    assert not translatable('한국어') and translatable('OK') and translatable('あ')
    # ruby: Korean drops every ruby form; other tokens keep count and order; ruby kept in Korean is an error
    for ja in ('<ruby=かんじ>漢字</ruby>を<b>読む</b>', '{ruby:漢字|かんじ}を<b>読む</b>',
               '[ruby=かんじ]漢字[/ruby]を<b>読む</b>', '@r漢字@かんじ@を<b>読む</b>'):
        assert check_row(ja, '한자를 <b>읽는다</b>') == [], ja
        assert check_row(ja, '한자를 읽는다') != [] and check_row(ja, '<b>한자를</b> 읽는다<b>') != []
    assert any('ruby same as base' in e for e in check_row('<ruby=かん>漢</ruby>', '<ruby=한>한</ruby>'))
    assert check_row('<ruby=そら>宇宙</ruby>', '<ruby=하늘>우주</ruby>') == []          # different-content ruby kept
    assert any('without source ruby' in e for e in check_row('漢', '<ruby=한>한자</ruby>'))
    assert check_row('<ruby=a>b</ruby><b>x</b><i>y</i>', '<i>y</i><b>x</b>') != []
    # splitter: no split on ！？。 inside brackets, also when the bracket opened before a break/tag
    assert split_sent('→」「はいチーズ！スタンプ」を。次') == ['→」「はいチーズ！スタンプ」を。', '次']
    assert split_sent('B！C」D。') == ['B！C」D。'] and split_sent('（はい！）と。『え？』') == ['（はい！）と。', '『え？』']
    tm = TM()
    tm.add('※5月1日まで。', '※5월 1일까지.')
    assert tm.get('※12月31日まで。') == '※12월 31일까지.' and tm.get('★５') == '★5'
    assert split_sent('A。「B。C」D。E') == ['A。', '「B。C」D。', 'E']
    tm.add('あ。', 'a.')
    tm.add('い', 'b')
    miss = []
    assert assemble('あ。い\\n<x>あ。', tm, miss) == 'a. b\\n<x>a.' and not miss
    assert assemble('あ。\\n　\\nい', tm, miss) == 'a.\\n　\\nb' and not miss  # whitespace-only lines kept
    with tempfile.TemporaryDirectory() as d:
        p = Prj(d)
        hdr = ['id', 'source_file', 'source_key', 'ja', 'en', 'target_ko', 'status', 'notes']
        src = [('こんにちは\\n元気？', 'dlg;spk=A'), ('こんにちは\\n元気？', 'dlg;spk=B'), ('123', 'ui'),
               ('秘密', 'dlg;spk=A'), ('長い文。' * 30 + '\\n　\\n' + '第3回。' * 5, 'tsv'), ('風太郎', 'speaker'),
               ('風太郎', 'dlg;spk=A')]
        rows = [dict(zip(hdr, (f'T{i}', 'f', str(i), ja, '', '', 'new', nt))) for i, (ja, nt) in enumerate(src, 1)]
        save(p, hdr, rows, True)
        w_atomic(p.hfu, 'id\ttext\nT4\t秘密\n', bom=True)
        ns = argparse.Namespace(speaker=False, tm=None, width=0, long=100, short=60, force=False)
        cmd_export(p, rows, ns)
        assert [l.split('\t')[0] for l in p.src.read_text(encoding='utf-8').split('\n') if l] == ['1', '5', '6', '7']
        w_atomic(p.out / 'P000001.tsv', '1\t안녕\\\\n잘 지내?\n6\t후타로\n7\t후타로\n')
        cmd_seg_export(p, rows, ns)
        segs = dict(l.split('\t') for l in p.segsrc.read_text(encoding='utf-8').split('\n') if l)
        assert set(segs.values()) == {'長い文。', '第3回。'}, segs
        k = {v: k for k, v in segs.items()}
        w_atomic(p.oseg / 'S1.tsv', f"{k['長い文。']}\t긴 문장.\n{k['第3回。']}\t제3회.\n")
        cmd_seg_build(p, rows, ns)
        cmd_dupfill(p, rows, ns)
        assert p.out.joinpath('PZ_dupfill.tsv').read_text(encoding='utf-8') == '2\t안녕\\n잘 지내?\n'
        assert p.bulk.joinpath('dupfill_xspk.tsv').read_text(encoding='utf-8').count('\n') == 2
        assert 'all 4 export rows done' in said(cmd_next, p, rows, ns)  # PS_seg/PZ_* rows count as done
        _, rows, _ = load(p)
        cmd_merge(p, rows, ns)
        _, rows, bom = load(p)
        assert bom and [r['status'] for r in rows] == ['translated'] * 3 + ['new'] + ['translated'] * 3
        assert rows[0]['target_ko'] == '안녕\\n잘 지내?' and rows[2]['notes'].endswith('nontrans')
        assert rows[4]['target_ko'].startswith('긴 문장. 긴 문장.') and '\\n　\\n제3회.' in rows[4]['target_ko']
        w_atomic(p.hfu, 'id\ttext\nT4\t비밀\n', bom=True)
        cmd_import_held(p, rows, ns)
        _, rows, _ = load(p)
        assert rows[3]['target_ko'] == '비밀' and rows[3]['status'] == 'translated'
        assert p.log.read_text(encoding='utf-8').count('\n') == 2
        cmd_resume_md(p, rows, ns)
        assert p.resume.read_text(encoding='utf-8').count('\n') <= 40
    with tempfile.TemporaryDirectory() as d:  # dupfill / TM stay inside one row class unless the row is `xclass`
        p = Prj(d)
        src = [('はーい', 'dlg;spk=A'), ('はーい', 'ui'), ('はーい', 'ui2;xclass'), ('はーい', 'ui3')]
        rows = [dict(zip(hdr, (f'T{i}', 'f', str(i), ja, '', '', 'new', nt))) for i, (ja, nt) in enumerate(src, 1)]
        save(p, hdr, rows, False)
        tmf = Path(d, 'sib.tsv')
        w_atomic(tmf, '\t'.join(hdr) + '\nX1\tf\t1\tはーい\t\t다 됐다\ttranslated\tui\n')
        xn = argparse.Namespace(speaker=False, tm=[str(tmf)], width=0)
        cmd_export(p, rows, xn)
        assert [l.split('\t')[0] for l in p.src.read_text(encoding='utf-8').split('\n') if l] == ['1', '2', '4']
        w_atomic(p.out / 'P1.tsv', '1\t네~\n')
        cmd_dupfill(p, rows, xn)
        assert p.out.joinpath('PZ_dupfill.tsv').read_text(encoding='utf-8') == '3\t네~\n'  # opted-in row only
        assert p.out.joinpath('PZ_tm.tsv').read_text(encoding='utf-8') == '2\t다 됐다\n'   # same class (ui) only
    with tempfile.TemporaryDirectory() as d:  # template TM
        p = Prj(d)
        src = ['一花のリボン×3', '二乃のピアス×5', '三玖のリボン×１２', '10月5日(月)まで', '11月2日(火)まで', 'ただの文']
        rows = [dict(zip(hdr, (f'T{i}', 'f', str(i), ja, '', '', 'new', 'ui'))) for i, ja in enumerate(src, 1)]
        save(p, hdr, rows, False)
        w_atomic(p.gloss, 'source\treading\tko\tcategory\n一花\t\t이치카\tcharacter\n二乃\t\t니노\tcharacter\n'
                          '三玖\t\t미쿠\tcharacter\n')
        w_atomic(p.slots, 'class\tja\tko\nitem\tリボン\t리본\nitem\tピアス\t피어스\n')
        cmd_export(p, rows, ns)
        cmd_tpl(p, rows, ns)
        assert p.tplsrc.read_text(encoding='utf-8') == '1\t一花のリボン×3\n4\t10月5日(月)まで\n'
        w_atomic(p.out / 'P1.tsv', '1\t이치카의 리본×3\n4\t10월 5일(월)까지\n6\t그냥 문장\n')
        cmd_tpl(p, rows, ns)
        assert p.out.joinpath('PT_tpl.tsv').read_text(encoding='utf-8') == \
            '2\t니노의 피어스×5\n3\t미쿠의 리본×12\n5\t11월 2일(화)까지\n'
        assert p.tplsrc.read_text(encoding='utf-8') == ''
        _, errs, pend, _ = cmd_check(p, rows, ns)
        assert not errs and not pend and 'all 6 export rows done' in said(cmd_next, p, rows, ns)
        w_atomic(p.out / 'P1.tsv', '1\t그녀의 리본×3\n')  # donor ko lacks a slot value (name) -> no fill
        assert 'fill failed 2' in said(cmd_tpl, p, rows, ns)
        assert p.out.joinpath('PT_tpl.tsv').read_text(encoding='utf-8') == ''
    assert josa('달의 돌', '를') == '을' and josa('니노', '은') == '는' and josa('2', '으로') == '로'
    with tempfile.TemporaryDirectory() as d:  # quoted names, names.tsv longest match, per-sentence templates
        p = Prj(d)
        src = ['「春のリボン」を獲得！', '「夏の帽子」を獲得！', '明日も来てね。', '明日も来てね。「夏の帽子」を獲得！',
               '星の砂を3個入手', '月の石を5個入手', '「謎」を獲得！', '星を2個入手', '春のリボン']
        rows = [dict(zip(hdr, (f'T{i}', 'f', str(i), ja, '', '', 'new', 'ui'))) for i, ja in enumerate(src, 1)]
        save(p, hdr, rows, False)
        w_atomic(p.names, '星\t별\n星の砂\t별의 모래\n月の石\t달의 돌\n夏の帽子\t여름 모자\n')
        cmd_export(p, rows, ns)
        w_atomic(p.out / 'P1.tsv', '1\t「봄의 리본」 획득!\n3\t내일도 와.\n5\t별의 모래를 3개 입수\n9\t봄의 리본\n')
        assert 'by sentence 1' in said(cmd_tpl, p, rows, ns)
        # 2: quoted name from names.tsv (donor's 春のリボン learned from row 9); 4: two sentence templates;
        # 6/8: longest-match names + josa 를->을; 7: 謎 has no Korean -> literal, not filled
        assert p.out.joinpath('PT_tpl.tsv').read_text(encoding='utf-8') == \
            '2\t「여름 모자」 획득!\n4\t내일도 와. 「여름 모자」 획득!\n6\t달의 돌을 5개 입수\n8\t별을 2개 입수\n'
        w_atomic(p.out / 'P1.tsv', '1\t「리본」 획득!\n3\t내일도 와.\n5\t별의 모래를 3개 입수\n9\t봄의 리본\n')
        assert 'fill failed 2' in said(cmd_tpl, p, rows, ns)  # quoted value missing in donor: rows 2 and 4 fail
        assert p.out.joinpath('PT_tpl.tsv').read_text(encoding='utf-8') == '6\t달의 돌을 5개 입수\n8\t별을 2개 입수\n'
    # name rows: a source-borne tag (player-name param) stays; a tag added in Korean is still an error
    assert check_row('<pname>', '<pname>', 'speaker') == [] and check_row('風太郎', '<b>후타로</b>', 'speaker') != []
    # josa alternations are not brackets; a real stray bracket still is
    assert check_row('リボンを入手', '리본을(를) 입수') == [] and check_row('彼が来た', '그 사람이(가) 왔다') == []
    assert check_row('花は', '꽃은(는)') == [] and check_row('花と', '꽃과(와)') == [] and check_row('家へ', '집(으)로') == []
    assert check_row('リボンを入手', '리본을(가) 입수') != [] and check_row('リボン', '리본(') != []
    # {key}/#tag copied verbatim from the source pass; altered, invented or token-shaped ones do not
    assert check_row('{チケット名称}を使う #ごとぱず！', '{チケット名称}을(를) 사용 #ごとぱず!') == []
    assert check_row('{チケット名称}を使う', '{チケット名}을 사용') != [] and check_row('使う', '{チケット}을 사용') != []
    assert check_row('{0}と{1}', '{1}와 {0}') != [] and check_row('#ごとぱず', '#ごとぱ') != []
    assert check_row('あい', '가나다라(를)', maxw=8) != []  # width counts the original Korean
    global WBR
    _w, WBR = WBR, re.compile(r'\\\\n|\\n|#n')  # adapter BREAK: in-text #n splits width lines
    assert check_row('あ#nい', '가나다#n라마바', maxw=6) == [] and check_row('あい', '가나다라마바', maxw=6) != []
    assert check_row('あいうえ', '가나다라', maxw=6) == [] and check_row('あいうえ', '가나다라마', maxw=6) != []  # source over limit = own budget
    assert check_row('蜂須賀兼#n（はちすか　けん）が', '하치스카 켄#n이') == []  # reading gloss across a break
    assert check_row('等々力（とどろき　#nまさよし）は', '토도로키#n마사요시는') == []
    assert check_row('御國れい（みくに　れい）。', '미쿠니 레이.') == []  # kanji+kana given name
    assert check_row('一色#n康弘（いっしき）と（笑）', '잇시키#n야스히로와') != []  # a real paren pair still counts
    WBR = _w
    with tempfile.TemporaryDirectory() as d:  # supp-merge
        p = Prj(d)
        save(p, hdr, [dict(zip(hdr, ('T1', 'f', '1', '元気？', '', '잘 지내?', 'translated', 'dlg')))], True)
        sp = Prj(d)
        sp.man = p.supp / 'SUPP_MANIFEST.tsv'
        src = [('元気？', 'tsv'), ('あ\\n　い', 'tsv'), ('リテラル', 'lit'), ('{名}を使う', 'tsv'), ('LIT2', 'lit'),
               ('あ\\n　い', 'tsv')]
        save(sp, hdr + ['class'], [dict(zip(hdr, (f'S{i}', 'f', str(i), ja, '', '', 'new', nt)))
                                   for i, (ja, nt) in enumerate(src, 1)], False)
        w_atomic(p.supp / 'out' / 'S1.tsv', '2\t가\\\\n 나\n3\t<KEEP>\n4\t{名}을(를) 사용\n5\tLIT2\n')
        ns = argparse.Namespace(tm=[str(p.man)], width=0)
        cmd_supp_merge(p, None, ns)
        m = p.man.with_name('translation_manifest_merged.tsv')
        got = [l.split('\t') for l in m.read_text(encoding='utf-8-sig').split('\n')[1:] if l]
        assert m.read_bytes().startswith(b'\xef\xbb\xbf') and len(got) == 7 and len(got[0]) == len(hdr)
        assert [(g[5], g[6]) for g in got[1:]] == [('잘 지내?', 'translated'), ('가\\n　나', 'translated'),
                                                    ('', 'new'), ('{名}을(를) 사용', 'translated'), ('', 'new'),
                                                    ('가\\n　나', 'translated')]
        assert 'part=2\ttm=2\tuntouched=2' in p.log.read_text(encoding='utf-8')
        w_atomic(p.supp / 'out' / 'S2.tsv', '1\t元気\n')  # JP residue -> refuse, merged file unchanged
        before = m.read_bytes()
        with contextlib.suppress(SystemExit):
            cmd_supp_merge(p, None, ns)
            raise AssertionError('supp-merge accepted JP residue')
        assert m.read_bytes() == before
        ad = Path(d) / 'ad_supp.py'  # supp-extract: rows of --files only, canonical untouched, refuses a rerun
        ad.write_text("SRC_REL = '.'\ndef extract(src):\n    yield dict(source_file='f', source_key='1', ja='元気？')\n"
                      "    for i, ja in enumerate(('もう一回', '%Nはい', 'もう一回')):\n"
                      "        yield dict(source_file='g', source_key=str(i), ja=ja, notes='nqmsg')\n",
                      encoding='utf-8')
        canon = p.man.read_bytes()
        ns = argparse.Namespace(adapter=str(ad), files='g', prefix='NQ', src=None, force=True)  # replaces the above
        with contextlib.redirect_stdout(io.StringIO()):
            cmd_supp_extract(p, ns)
        ns.force = False
        sm = (p.supp / 'SUPP_MANIFEST.tsv').read_text(encoding='utf-8').split('\n')
        assert p.man.read_bytes() == canon and sm[0].split('\t') == hdr and sm[1].startswith('NQ000001\tg\t0\tもう一回')
        assert len([l for l in sm[1:] if l]) == 3
        assert (p.supp / 'SUPP_SOURCE.txt').read_text(encoding='utf-8') == '1\tもう一回\n2\t%Nはい\n'
        for bad_ns in (ns, argparse.Namespace(adapter=str(ad), files='f', prefix='X', src=None, force=True)):
            with contextlib.suppress(SystemExit):
                cmd_supp_extract(p, bad_ns)
                raise AssertionError('supp-extract accepted a rerun / a canonical source file')
    with tempfile.TemporaryDirectory() as d:  # check-all / review-apply
        p = Prj(d)
        src = [('こんにちは', '안녕', 'translated'), ('元気？\\nうん', '잘 지내?\\n응', 'translated'), ('あ', '', 'new')]
        save(p, hdr, [dict(zip(hdr, (f'T{i}', 'f', str(i), ja, '', ko, st, 'dlg')))
                      for i, (ja, ko, st) in enumerate(src, 1)], True)
        _, rows, _ = load(p)
        ns = argparse.Namespace(width=0, edits=str(Path(d, 'edits.tsv')))
        assert cmd_check_all(p, rows, ns) == 0 and not check_all(rows)
        assert check_all([dict(rows[0], target_ko='안녕あ')]) and check_all([dict(rows[0], target_ko='')]) == []

        def refused(text):
            w_atomic(Path(ns.edits), text)
            before = p.man.read_bytes()
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    cmd_review_apply(p, None, ns)
            except SystemExit as e:
                assert p.man.read_bytes() == before
                return str(e)
            raise AssertionError(f'review-apply accepted {text!r}')
        assert 'manifest untouched' in refused('T3\t아\t윤문\n')                      # status new
        assert 'manifest untouched' in refused('T1\t안녕あ\t윤문\n')                   # JP residue
        assert 'manifest untouched' in refused('T9\t아\t윤문\n')                       # unknown id
        assert 'manifest untouched' in refused('T1\t아\t윤문\nT1\t어\t말투\n')          # duplicate id
        assert 'manifest untouched' in refused('T1\t안녕하세요\n')                      # no category
        edits = 'id\tko\tcategory\nT1\t안녕하세요\t말투\nT2\t잘 지내?\\\\n응\t윤문\n'      # break form follows the row
        w_atomic(Path(ns.edits), edits)
        assert 'REVIEW applied 1 rows (unchanged 1)' in said(cmd_review_apply, p, None, ns)
        _, rows, bom = load(p)
        assert bom and [r['target_ko'] for r in rows] == ['안녕하세요', '잘 지내?\\n응', '']
        lg = [l for l in p.log.read_text(encoding='utf-8').split('\n') if l.startswith('REVIEW\t')]
        assert len(lg) == 1 and 'edits=' in lg[0] and lg[0].endswith(hashlib.sha256(p.man.read_bytes()).hexdigest())
        assert 'already has REVIEW' in refused(edits)                                # same edits never twice
        w_atomic(Path(ns.edits), 'T1\t안녕\t말투\n')                                   # a new edit set still applies
        assert 'REVIEW applied 1 rows' in said(cmd_review_apply, p, None, ns)
        w_atomic(Path(ns.edits), 'T1\t<KEEP>\truntime_key\n')                        # <KEEP> reverts to source
        assert 'REVIEW applied 1 rows' in said(cmd_review_apply, p, None, ns)
        _, rows, _ = load(p)
        assert rows[0]['target_ko'] == '' and 'keep_source' in rows[0]['notes'].split(';')
        w_atomic(Path(ns.edits), 'T1\t안녕\t말투\nT2\t<KEEP>\tx\n')                   # restore for the checks below
        said(cmd_review_apply, p, None, ns)
        # supplement ids: the edit rewrites that row's line in supplement/out, or appends to PR_review.tsv
        sp = Prj(d)
        sp.man = p.supp / 'SUPP_MANIFEST.tsv'
        save(sp, hdr, [dict(zip(hdr, (f'S{i}', 'f', str(i), ja, '', '', 'new', 'u3d_i2'))) for i, ja in
                       enumerate(('閉じる', '戻る'), 1)], False)
        w_atomic(p.supp / 'out' / 'S1.tsv', '1\t닫다\n')
        assert 'manifest untouched' in refused('S1\t닫기あ\t용어\n')
        before = p.man.read_bytes()
        w_atomic(Path(ns.edits), 'S1\t닫기\t용어\nS2\t돌아가기\t용어\n')
        assert 'supp parts 2' in said(cmd_review_apply, p, None, ns) and p.man.read_bytes() == before
        assert p.supp.joinpath('out', 'S1.tsv').read_text(encoding='utf-8') == '1\t닫기\n'
        assert p.supp.joinpath('out', 'PR_review.tsv').read_text(encoding='utf-8') == '2\t돌아가기\n'
        said(cmd_supp_merge, p, None, argparse.Namespace(tm=None, width=0))
        got = p.man.with_name('translation_manifest_merged.tsv').read_text(encoding='utf-8-sig')
        assert '\t닫기\ttranslated' in got and '\t돌아가기\ttranslated' in got
        # unflag: drop a reviewed notes flag (never the kind), atomic, refuses a second application
        _, rows, _ = load(p)
        rows[0]['notes'] = 'lit;extract_only;esc'
        save(p, hdr, rows, True)
        ns.edits = str(Path(d, 'unflag.tsv'))
        for bad in ('T1\textract_only\n', 'T9\textract_only\tok\n', 'T2\textract_only\tok\n', 'T1\tlit\tok\n'):
            w_atomic(Path(ns.edits), bad)
            before = p.man.read_bytes()
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    cmd_unflag(p, None, ns)
                raise AssertionError(f'unflag accepted {bad!r}')
            except SystemExit as e:
                assert 'manifest untouched' in str(e) and p.man.read_bytes() == before
        w_atomic(Path(ns.edits), 'id\tflag\treason\nT1\textract_only\tdisplay text\n')
        assert 'UNFLAG 1 rows' in said(cmd_unflag, p, None, ns)
        _, rows, _ = load(p)
        assert rows[0]['notes'] == 'lit;esc' and rows[0]['target_ko'] == '안녕' and rows[0]['status'] == 'translated'
        assert 'UNFLAG\t1 rows' in p.log.read_text(encoding='utf-8')
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                cmd_unflag(p, None, ns)
            raise AssertionError('unflag applied twice')
        except SystemExit:
            pass
    # --ws-strict: per-line edge whitespace follows the source (off by default)
    global WS_STRICT, CHARSET
    assert check_row('あ　', '아') == []                                  # default: not checked
    WS_STRICT = True
    assert check_row('あ　', '아') != [] and check_row('あ　', '아　') == [] and check_row('あ　', '아 ') != []
    assert check_row('あ\\n　い ', '아\\n　이 ') == [] and check_row('あ\\nい ', '아\\n이') != []
    assert check_row('<b>あ', '<b> 아') == [] and check_row('　\\nあ', '　\\n아') == []  # space after a token is inner; blank line
    assert check_row('<b>あ ', '<b> 아') != []
    assert check_row('名 前', '이 름') == [] and check_row(' あ', ' 아') != []
    WS_STRICT = False
    # --charset ksx1001: the 2,350 syllables + 51 jamo; euc_kr encodability is not membership (쌰 has an 8-byte form)
    assert len(ksx1001()) == 2401 and '쌰'.encode('euc_kr') and '쌰' not in ksx1001() and '힝' in ksx1001()
    assert check_row('よいしょ', '쌰') == []
    CHARSET = 'ksx1001'
    assert check_row('よいしょ', '끙차') == [] and check_row('笑', 'ㅋㅋ') == []
    assert any('KS X 1001' in e for e in check_row('よいしょ', '쌰')) and check_row('あ', '가') != []
    CHARSET = None
    # suspect rows: binary bytes decoded as text
    assert all(suspect(s) for s in ('鰊0', '運2', 'デ[', '點', 'あ', 'あ\x85'))
    assert not any(suspect(s) for s in ('点', '火', 'はい', 'OK', 'A級', '2人', 'あ。', '、0', '鰊の塩焼き'))
    with tempfile.TemporaryDirectory() as d:
        p = Prj(d)
        src = [('鰊0', 'db'), ('はい', 'db'), ('點', 'stcm;extract_only;suspect'), ('デ[', 'stcm')]
        save(p, hdr, [dict(zip(hdr, (f'T{i}', 'f', str(i), ja, '', '', 'new', nt)))
                      for i, (ja, nt) in enumerate(src, 1)], True)
        before = p.man.read_bytes()
        assert said(cmd_suspect, p, None, argparse.Namespace(mark=False)).endswith('suspect 2 rows (--mark to flag them)\n')
        assert p.man.read_bytes() == before
        assert 'SUSPECT marked 2 rows' in said(cmd_suspect, p, None, argparse.Namespace(mark=True))
        _, rows, bom = load(p)
        assert bom and [r['notes'] for r in rows] == ['db;extract_only;suspect', 'db', 'stcm;extract_only;suspect',
                                                      'stcm;extract_only;suspect']
        assert [f.read_bytes() for f in p.man.parent.glob('*.pre-suspect-*.tsv')] == [before]
        assert 'SUSPECT\t2 rows' in p.log.read_text(encoding='utf-8')
        assert said(cmd_suspect, p, None, argparse.Namespace(mark=True)).strip() == 'suspect 0 rows'
    # gaps / slice: export-line and n units, held rows count as done, bracketed project path
    with tempfile.TemporaryDirectory(suffix=' [0100X][JP]') as d:
        p = Prj(d)
        src = ['あ', 'い', 'う', 'え', 'お', 'か', 'き']
        rows = [dict(zip(hdr, (f'T{i}', 'f', str(i), ja, '', '', 'new', 'dlg;spk=A'))) for i, ja in enumerate(src, 1)]
        rows.insert(1, dict(rows[0], id='T0'))  # duplicate source: not exported, so export line != n from here on
        save(p, hdr, rows, False)
        w_atomic(p.hfu, 'id\ttext\nT7\tき\n')
        cmd_export(p, rows, argparse.Namespace(speaker=False))
        w_atomic(p.out / 'P1.tsv', '1\t아\n5\t에\n')
        g = argparse.Namespace(frm=None, to=None)
        assert said(cmd_gaps, p, rows, g).split('\n') == [
            'export 2-3  n 3-4  (2 rows)', 'export 5-6  n 6-7  (2 rows)', 'gaps 2 spans, 4 rows untranslated / 6 export lines', '']
        g.frm, g.to = '3', 5
        assert said(cmd_gaps, p, rows, g).split('\n')[:2] == ['export 3-3  n 4-4  (1 rows)', 'export 5-5  n 6-6  (1 rows)']
        s = argparse.Namespace(frm='n:3', count=2, todo=True)
        assert said(cmd_slice, p, rows, s) == '3\tA\tい\n4\tA\tう\n@next 4\n'
        s.frm = '1'
        assert said(cmd_slice, p, rows, s) == '= 아\n3\tA\tい\n4\tA\tう\n@next 4\n'
        s.frm, s.count = '4', 5
        w_atomic(p.hfu, 'id\ttext\nT7\tき\nT6\tか\n')  # held after export: skipped by slice --todo and gaps
        assert said(cmd_slice, p, rows, s) == '= 에\n6\tA\tお\n@next 7\n'
        assert said(cmd_gaps, p, rows, argparse.Namespace(frm=None, to=None)).startswith(
            'export 2-3  n 3-4  (2 rows)\nexport 5-5  n 6-6  (1 rows)\ngaps 2 spans, 3 rows')
        s.todo, s.frm, s.count = False, '1', 2
        assert said(cmd_slice, p, rows, s) == '1\tA\tあ\n3\tA\tい\n@next 3\n'
    # --ko-punct: no · in Korean; paren width follows the source (josa alternation parens are not parens)
    global KO_PUNCT
    assert check_row('（そうか）', '(그렇구나)') == [] and check_row('A・B', 'A·B') == []  # default: off
    KO_PUNCT = True
    assert check_row('（そうか）', '（그렇구나）') == [] and check_row('(そうか)', '(그렇구나)') == []
    assert any('paren width' in e for e in check_row('（そうか）', '(그렇구나)'))
    assert any('ko punct' in e for e in check_row('A・B', 'A·B')) and check_row('A・B', 'A, B') == []
    assert check_row('リボンを入手', '리본을(를) 입수') == [] and check_row('初心（うぶ）なところ', '순진한 구석') == []
    KO_PUNCT = False
    # supp-merge: exact-source TM skips single characters and keyboard/kana-grid rows
    assert all(tm_unsafe(s) for s in ('あ', 'ア', 'あ い う え お', 'か\\nき\\nく', 'かきくけこ', 'ＱＷＥＲＴＹ', 'abc'))
    assert not any(tm_unsafe(s) for s in ('おかき', 'はい', 'あい', '元気？', 'OK', 'ABC順'))
    with tempfile.TemporaryDirectory() as d:
        p = Prj(d)
        main = [('あ', '아'), ('かきくけこ', '카키쿠케코'), ('おかき', '오카키')]
        save(p, hdr, [dict(zip(hdr, (f'T{i}', 'f', str(i), ja, '', ko, 'translated', 'ui')))
                      for i, (ja, ko) in enumerate(main, 1)], False)
        sp = Prj(d)
        sp.man = p.supp / 'SUPP_MANIFEST.tsv'
        save(sp, hdr, [dict(zip(hdr, (f'S{i}', 'f', str(i), ja, '', '', 'new', 'kbd'))) for i, (ja, _) in
                       enumerate(main, 1)], False)
        (p.supp / 'out').mkdir()
        said(cmd_supp_merge, p, None, argparse.Namespace(tm=[str(p.man)], width=0))
        got = p.man.with_name('translation_manifest_merged.tsv').read_text(encoding='utf-8').split('\n')[4:7]
        assert [g.split('\t')[5] for g in got] == ['', '', '오카키'], got
    # skipped: one-word sentences the ID rule skips; export numbering unchanged unless a NEW project opts in
    global SHORT_SENT
    assert {natural(s) for s in ('Sun.', 'Liar.', 'Uh-huh.', 'Well...', 'Don’t!', '<b>Prev.</b>', 'ＨＡＨＡ！',
                                 'Ｚｚｚ。。。')} == {'sentence'}
    assert {natural(s) for s in ('ＯＫ', 'Привет', '「ＳＴＯＰ」')} == {'letters'}
    assert not any(natural(s) for s in ('ui_01', 'img/a.png', '38.', '...', '<3', 'A.', '한국어.', 'ㅋㅋ', 'v1.2.'))
    assert not translatable('Sun.') and translatable('Sun')
    with tempfile.TemporaryDirectory() as d:
        p = Prj(d)
        src = [('あ', '', 'new', 'dlg'), ('Sun.', '', 'new', 'ui'), ('ui_01', '', 'new', 'ui'), ('Mon.', '', 'new', 'ui'),
               ('Liar.', '', 'translated', 'dlg;keep_source;nontrans'), ('Nothing.', '아무것도.', 'translated', 'dlg;nontrans')]
        rows = [dict(zip(hdr, (f'T{i}', 'f', str(i), ja, '', ko, st, nt))) for i, (ja, ko, st, nt) in enumerate(src, 1)]
        save(p, hdr, rows, False)
        w_atomic(p.hfu, 'id\ttext\nT4\tMon.\n')
        cmd_export(p, rows, argparse.Namespace(speaker=False))
        assert p.src.read_text(encoding='utf-8') == '1\tあ\n'
        assert said(cmd_skipped, p, rows, None).split('\n')[:3] == [
            '2\tT2\tnew\tsentence\tSun.', '5\tT5\ttranslated\tsentence\tLiar.', 'skipped candidates 2 (sentence 2, '
            'letters 0; new 1, merged 1) of 3 non-translatable rows | new: part lines n<TAB>ko in out/*.tsv (omit to '
            'keep source); merged: review-apply id<TAB>ko<TAB>cat']
        w_atomic(p.out / 'P1.tsv', '1\t아\n2\t일.\n')  # a skipped row answered by n: merges without renumbering
        assert collect(p, rows)[:2] == ({1: '아', 2: '일.'}, [])
        opt = argparse.Namespace(speaker=False, include_short_sentences=True)
        try:
            cmd_export(p, rows, opt)
            raise AssertionError('opt-in export on a started project must refuse')
        except SystemExit:
            pass
        assert not SHORT_SENT and not (p.bulk / 'SHORT_SENTENCES').exists()
        for r in rows:
            r['status'] = 'new'
        p.src.unlink()
        said(cmd_export, p, rows, opt)
        assert SHORT_SENT and (p.bulk / 'SHORT_SENTENCES').exists()
        assert translatable('Sun.') and not translatable('ＯＮ')  # the opt-in covers 'sentence' only, not 'letters'
        assert p.src.read_text(encoding='utf-8') == '1\tあ\n2\tSun.\n5\tLiar.\n6\tNothing.\n'
        SHORT_SENT = False
    print('selftest ok')


def said(fn, *args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*args)
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd')
    ap.add_argument('edits', nargs='?', help='review-apply: edits TSV')
    ap.add_argument('-p', '--project')
    ap.add_argument('--adapter')
    ap.add_argument('--src')
    ap.add_argument('--out')
    ap.add_argument('--prefix', default='T')
    ap.add_argument('--files', help='supp-extract: comma-separated source_file values')
    ap.add_argument('--tm', action='append')
    ap.add_argument('--width', type=int, default=0,
                    help='max line width in cells; wide/full-width/Hangul = 2, so N full-width chars = 2N')
    ap.add_argument('--ws-strict', action='store_true', help='check: per-line leading/trailing whitespace = source')
    ap.add_argument('--charset', choices=['ksx1001'], help='check: Hangul limited to KS X 1001 (font remap engines)')
    ap.add_argument('--mark', action='store_true', help='suspect: add notes extract_only;suspect')
    ap.add_argument('--ko-punct', action='store_true', help='check: no · in Korean; paren width follows the source')
    ap.add_argument('--from', dest='frm', help='gaps/slice: start export line, or n:N (first export line with n >= N)')
    ap.add_argument('--to', type=int, help='gaps: last export line')
    ap.add_argument('--count', type=int, default=400, help='slice: rows to print (--todo: untranslated rows)')
    ap.add_argument('--todo', action='store_true', help='slice: skip rows already in parts / held')
    ap.add_argument('--long', type=int, default=100)
    ap.add_argument('--short', type=int, default=60)
    ap.add_argument('--speaker', action='store_true')
    ap.add_argument('--include-short-sentences', action='store_true',
                    help='export (new projects only): natural() rows like `Sun.` are translatable; sticky marker file')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--all', action='store_true', help='check: print every error (default first 80)')
    ap.add_argument('--merged', action='store_true', help='inject/verify/roundtrip: read translation_manifest_merged.tsv')
    ap.add_argument('--rows', help='inject/verify/roundtrip: read this manifest-format TSV (e.g. a preview file)')
    sys.stdout.reconfigure(encoding='utf-8')  # before parse_args: --help prints non-cp949 examples
    a = ap.parse_args()
    if a.cmd == 'selftest':
        return selftest()
    p = Prj(a.project)
    global SHORT_SENT
    SHORT_SENT = (p.bulk / 'SHORT_SENTENCES').exists()  # sticky once export --include-short-sentences made it
    if a.cmd == 'extract':
        return cmd_extract(p, a)
    if a.cmd == 'supp-extract':
        return cmd_supp_extract(p, a)
    global TOKEN, WBR, WS_STRICT, CHARSET, KO_PUNCT
    WS_STRICT, CHARSET, KO_PUNCT = a.ws_strict, a.charset, a.ko_punct
    if a.adapter:
        ad = adapter(a.adapter)
        if hasattr(ad, 'configure'):  # optional: the adapter reads per-title settings (e.g. its TOKEN) first
            ad.configure(p.root)
        TOKEN = getattr(ad, 'TOKEN', TOKEN)
        WBR = getattr(ad, 'BREAK', WBR)
        CHARSET = CHARSET or getattr(ad, 'CHARSET', None)
    if a.cmd in ('inject', 'verify', 'roundtrip'):
        if a.merged:  # canonical + supplement rows (supp-merge output); never written by these commands
            p.man = p.man.with_name('translation_manifest_merged.tsv')
        if a.rows:  # e.g. a `preview` file for a dry build
            p.man = Path(a.rows)
        return cmd_overlay(p, load(p)[1], a, a.cmd)
    _, rows, _ = load(p)
    if a.cmd == 'check':
        res, errs, pend, h = cmd_check(p, rows, a)
        return 1 if errs else 0
    fn = {'export': cmd_export, 'next': cmd_next, 'gaps': cmd_gaps, 'slice': cmd_slice, 'dupfill': cmd_dupfill,
          'merge': cmd_merge,
          'import-held': cmd_import_held, 'held-release': cmd_held_release, 'resume-md': cmd_resume_md, 'seg-export': cmd_seg_export,
          'seg-build': cmd_seg_build, 'tpl': cmd_tpl, 'supp-merge': cmd_supp_merge, 'check-all': cmd_check_all,
          'review-apply': cmd_review_apply, 'unflag': cmd_unflag, 'suspect': cmd_suspect, 'skipped': cmd_skipped,
          'preview': cmd_preview}.get(a.cmd)
    if not fn:
        sys.exit(f'unknown command {a.cmd}')
    return fn(p, rows, a)


if __name__ == '__main__':
    sys.exit(main())
