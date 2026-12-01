# rrlib (RSON / memfs / tatc) — Idea Factory NSW ADV runtime

First seen: マツリカの炯 -kEi- 天命胤異伝 (0100EA001A626000) and 天命華燭伝 (0100DAA021616000), 2026-11-26.

## Identification (signatures, not titles)

- RomFS `common/script.memfs` + `common/script.membody`, `common/app_info.rson`, `spec_win/font/*.font.memfs`,
  `spec_win/ssdata/*.memfs` (SpriteStudio `SSAD`), `spec_switch/sound/*.memfs` (adpcm/RSND).
- RSON magic `RSON`; strings `rrlib/memfs`, `rrlib/rfnt2`, `version_rrlib`.
- Scripts: `.tatc` entries in `script.memfs`, magic `C1 AB DE C0 'KUV '`.

## Containers

| Format | Layout |
|---|---|
| RZ blob | `RZ` + u32 BE raw size + zlib stream (originals: non-Python zlib, so recompressed bytes differ; raw is identical) |
| RSON | `RSON`, u32 total, u32 root offset, u32 1; nodes from 0x10, written post-order. Tag = type(bits 7-5) | size code(4-3: 0/1/2/4 BE bytes) | 3 high value bits. Types: 1 bool (`0x20`/`0x21`), 2 int (signed 3+8n bits; code 0 special: 0→`40`, +p→`40|2p-1`, −p→`40|2p`), 4 UTF-16LE string + NUL16 (tag at even offset), 5 blob (data 4-aligned), 6 array (count, et: 1 = refs u16 LE back-dist, 2 = refs u24 BE, both payload 4-aligned; typed 0x10 i8 / 0x40 u8 / 0x30 u16 / 0x20 u32(i32), aligned to elem size), 7 map (count, w: bit0 value dists u32 else u16; key dists ALWAYS u16; n u16 hashes = CRC-16/CCITT-FALSE of the UTF-16LE key; entries sorted by hash; payload 4-aligned; values, then keys, then the map). Zero pad goes before a tag. `rrlib_font.py` re-encodes every font memfs, nested fontdata.rson and script.memfs byte-identically |
| memfs index | root map {alignBytes, hasSeparateBody, path: map{path → [offset,size]}, @fileType, @version}. `hasSeparateBody=false` files (fonts, effect.memfs) carry the payload inline. Small ssdata memfs may use 1-byte entry elements and then zero-pad before the path strings (e.g. `mtfd_cho.memfs`; `MemfsIndex` skips the pad, read-only) |
| tatc | u32 header: [4] string count, [10..19] = table, tableEnd, s1, s1End, s2, s2End, pool, poolEnd, code, codeLen. String table (offset, bytelen) → UTF-16LE NUL-terminated pool; padding after pool and before code is kept. Code: `0x0E` + u32 BE string index = push, `0x2B 0x2C` + u16 LE argc = call (command name = last pushed string) |
| rfnt2 font | memfs root {alignBytes, bin[blobs], hasSeparateBody=false, path{'/fontdata.NN.rtex'/'/fontdata.rson' → bin index}}; fontdata.rson {baseInfo{charWidth, charHeight, charaCount, textureCount, textureWidth/Height, paddingBottom/Right, packMarginX/Y, renderMarginX/Y, offsetX/Y, rgb, bTrimGryph}, gryphInfo[[page, x, y, cellW, cellH, advance, xAdjust(i32), v7]], charToIndex{char → index}}. cellW = charWidth+renderMarginX, cellH = charHeight+renderMarginY, packed column-major with step cell+2·packMargin, from (0,0). Full-width glyph = [.., charWidth, 0, 7 (40 px) / 8 (50 px)]. `*_outline` fonts share the base layout; alpha = soft dilation (≈255 to 4.5 px, 0 by 6–7 px) |
| RTEX | `RTEX`, u32 0, u16 w, h, w2, h2 (stored rows), u32 0x20, u32 zsize, u32 flags, u32 row pitch, then RZ. flags low byte = layout `0x02` RGBA8 / `0x14` RGB8 / `0x28` L8 / `0x33` LA8; `0x80000` = block compressed (`0x4000` BC3, `0x1000` BC1) in LINEAR block order (no Tegra swizzle); `0x400000` = Morton/twiddled pixels (bit 2k = y, 2k+1 = x). Fonts = `0x84002` BC3: alpha = glyph, RGB = binary white mask (alpha>0 dilated ≈2 px). One level, no mips. Inline `effect.memfs` RTEX carry an uncompressed payload (zsize = raw size, no `RZ`); the codec decodes it and keeps it uncompressed on rebuild. Some ssdata `.rtex` entries are really WebP (RIFF; lossy VP8 or VP8X+ALPH+VP8): `webp_decode` / `webp_encode` (lossless VP8L, pixel-exact round trip; VP8L acceptance by the loader is a runtime check). Layout `0x3c` (1 B/px) seen only in all-zero placeholder textures; not decoded |

## Text

Text call sites (all Japanese pool strings are covered by these; orphan check = 0 in both titles):
`NameMess(name, msg)`, `GuideMess(text)` (narration), `SltAdd(a, b, choice)`.
`Mov(GAMESTR_DictWords, key)` = dictionary unlock key → manifest row `dictword;extract_only` (never injected;
the key is compared at runtime). A string index that also has a non-text use (e.g. a key) is cloned on inject
and only its text pushes are repointed.

Tags (bulk TOKEN): `#P(x,y)` `#PY(y)` `#LC` `#C(TR,0x..)`…`#C(TR,prev)` `#T1`/`#T2`/`#T0` (default-name /
custom-name variants in one string) `#KW` `${FirstName}` etc., choice/name codes `【N3】` `【X1】` `【CH06】`.
Ruby `#R(reading,…)base` is not a token: Korean drops the markup and keeps the base. Line breaks LF or CRLF per
string (notes `crlf`); one Iniden string carries a stray TAB (`\t` escape).

## Tools

| File | Purpose |
|---|---|
| `tools/rrlib_adapter.py` | bulk_tool adapter (SRC_REL `10_extract/romfs_original`). Inject rebuilds changed tatc, appends their RZ blobs to `script.membody`, rewrites `script.memfs` entries (u16 entries widen to u32; path map + root map distances and header total/tail are fixed up) |
| `tools/rrlib_font.py` | generic RSON codec, RTEX codec (all layouts; BC3 encode, BC1 decode-only), rfnt2 font Hangul append (`charset`, `build` from a per-title `font_plan.tsv`: font, face, wght, shear, ratio, fallback; one common scale fitted to the median ideograph ink box; outline fonts derived per cell from the base with the measured profile), `render` proof through atlas+metrics, `png`, `selftest` |
| `tools/rrlib_inventory.py` | image inventory TSV (every RTEX in memfs + loose rtex/webp/png, filename-level candidate hint) |

```
python -I tools/rrlib_adapter.py selftest <romfs>                 # memfs + every tatc identity rebuild byte-identical
python -I tools/rrlib_font.py selftest <romfs>/spec_win/font <romfs>/spec_switch/platform   # RSON/RTEX identity
python -I tools/rrlib_font.py charset <P>/40_build/font_r1/charset_ko.txt <out tsv dir> <glossary.tsv>...
python -I tools/rrlib_font.py build <P>/40_build/font_r1/font_plan.tsv <romfs>/spec_win/font <P>/40_build/font_r1/romfs/spec_win/font --chars <charset>
python -I tools/rrlib_font.py render <font.memfs> <out.png> --text <lines.txt> [--outline <x_outline.font.memfs>]
python -I tools/rrlib_adapter.py mutation <romfs> <new out dir>   # Korean into every row → read back exact
python -I scripts/bulk/bulk_tool.py roundtrip -p <_work/TID> --adapter engines/rrlib/tools/rrlib_adapter.py --out <new dir>
python -I tools/rrlib_font.py repack-tsv <src romfs> <out romfs> <map.tsv>   # image/texture replacement (any size)
```

Texture replacement (images): `rrlib_font.repack_many(src_root, out_root, {container: {entry: bytes}}, compact=True)`
(CLI `repack-tsv`, TSV columns `container, entry, file`). Every listed memfs (+ `.membody`) is rebuilt and fail-closed
re-extracted (replaced = new bytes, all others = source bytes). `compact=True` rewrites the body with live entries only
(no stale copies; all offsets re-encoded, typed entry arrays widened only when needed) — Eden-verified on Iniden v0.0.2
(35 ssdata/image containers). Without `compact` the source body stays a byte prefix and changed entries are appended.

## Open items (runtime / QA)

- Runtime-verified (Eden, Iniden 2026-11-26): widened memfs entries, appended membody blobs, Python-zlib RZ, and
  font memfs grown 8→11 pages (ui 2→5) all load; Hangul renders in dialogue, narration, `#P` positioned text,
  `#KW`/`#C` highlights and choices. Face choices per font stay judgement calls in each `font_plan.tsv`.
- `#P(x,1200)` captions (voiced poem lines) sit below the 1080-px screen in the original too: invisible by design.
- Menus, settings, save/load, confirm dialogs, term-explanation prompt and title are images (typeset branch). Save-slot
  route/chapter labels and the `${FirstName}` speaker tag (name-entry value) are outside the tatc text.
- Eden control has no analog stick: the backlog was not reached via MCP input.
- `rrlib_adapter.py` MemfsIndex reads w=1 map key dists as u32; keys are always u16 (script.memfs maps are w=0, so current injects are unaffected).
- Name entry (`nameentry*.font.memfs`, `nameentry_ignore_ch.rson`, exefs kana tables) stays Japanese-input unless
  separately patched; default heroine name comes from `#T1` text variants.
- exefs `main` .rodata holds the system strings as NUL-terminated UTF-32LE (Iniden: 784 code/pointer-referenced CJK
  literals): button guides (`{A}{B}{L}{R}…` tokens kept), confirm/notice dialogs (some are concatenated at runtime,
  e.g. `…しますか？` + `\n保存していないデータは破棄されます｡`), save-slot labels (stored INTO the save at save time,
  so old saves keep their language), chapter/route names, BGM and movie-gallery names, character speaker-alias table,
  default name (`ナーヤ`), the dictionary table {headword `#R(ruby)base`, body, 0, kana-index int} and ~170 script
  compiler / LWO loader developer messages. Patch with the shared `platforms/nsw/tools/nso_strings.py` (in place +
  pointer relocation into donor/slack space; developer messages are the donors). Eden-verified on Iniden v0.0.3.
  Kashokuden (update v1.0.1 main): 1,701 rows incl. ~200 story synopses + ~70 character diaries, pointer tables in
  DT_RELR (MOD0 sits in .rodata; nso_strings reads both), dictionary records {headword, body, reading kana, kana-group
  int} (153, 0x20 stride; readings are sort keys, kept). Korean UTF-32 outgrows the slots: total growth must stay under
  the donor pool (~23 KB there), so long rows are condensed toward the Japanese length before patching.
- Dictionary keys: `Mov(GAMESTR_DictWords, key)` is compared with the ruby-stripped exefs headword. To translate the
  dictionary, give each headword the same Korean as its key row, `bulk_tool unflag` the `dictword` rows
  (`extract_only`), and keep the Korean keys unique (九卦/玖卦 both read 구괘). When any dictword row is injectable the
  adapter also moves the key pushes of a cloned shared string with its text.
- Typesetting: white text drawn on a semi-opaque brush stroke must be inpainted, not alpha-erased (alpha erase leaves
  glyph-shaped holes that show the scene behind); check the ring alpha around the source glyphs first.
