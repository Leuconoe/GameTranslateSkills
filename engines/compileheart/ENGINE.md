# compileheart (DW_PACK + CL3L + STCM2L/GBNL + FFU) — Compile Heart / Idea Factory Neptunia NSW

First seen: 超次次元ゲイム ネプテューヌRe;Birth1 (01007CB01C4B6000), Re;Birth2 (01005C301C4BA000),
Re;Birth3 (0100FE301C4BC000) Switch ports, 2026-11-27. Related formats live in `engines/otomate` (STCM2L, GBIN)
and `engines/vn-common/tools/tid_image.py` (.tid textures).

## Identification (signatures, not titles)

- RomFS `data/<GROUP>NNNNN.pac` with magic `DW_PACK\0` + same-name `<GROUP>.cpk` (Huffman-packed name index,
  not CRI CPK), `data/SOUND/*.hca`, `data/movie/*.usm`; per-DLC `DLC/<id>/<id>00000.pac` inside the base RomFS.
- Inside the pacs: `event/script/<id>/main.cl3` (`CL3L`) holding `main.DAT` (`STCM2L <build date>`),
  `database/*.gbin` (GBNL footer) / `*.gstr` (`GSTL` header), `window/font/{adv,msg,sys}font.ffu` (`UF_\0`), `*.tid`.
- Text is **cp932** (Shift-JIS) everywhere (scripts, tables, font codes). exefs `main` carries a few hundred
  UTF-8 UI strings added by the Switch port.

## Formats

| Tool | Format notes |
|---|---|
| `tools/dwpack.py` | PAC header 0x14 + 0x120-byte entries (name[0x104] cp932, zsize, size, packed, offset rel. to data start). Packed payload = quickbms `neptunia`: `0x1234` chunk header (0x20000 chunks) + per-chunk static byte Huffman (pre-order tree, MSB-first). Our encoder gives the same sizes but a different tree tie-break, so `repack` appends only replaced entries and keeps every other byte (no-op = byte-identical). The `.cpk` index maps names to entry indices only (no offsets/sizes), so append-repack keeps it valid |
| `tools/cl3.py` | CL3L sections FILE_COLLECTION (0x230 entries) / FILE_LINK (0x20). Two builder variants: data at 0x100 with 0x40 payload alignment, data at 0xE0 with 0x20 — detected per file, identity rebuild byte-exact. `CL3B` (big-endian, PS3 leftovers such as `global/choice.cl3`) is not parsed |
| `tools/gbnl.py` | GBNL/GSTL tables (neptools layout): u32 string offsets (0xFFFFFFFF = nil), `string_count` @0x28 = distinct pool strings (updated on build), GBN pools padded to 16, GST pools unpadded. Canonical pool order reproduces originals byte-exact |
| `tools/nep_stcm.py` | event `main.DAT` keeps the dialogue as ONE GBNL table in GLOBAL_DATA (data item header u32 0, 1, 1, length). The table start is found from the footer by that header AND the engine layout (rows at 0, types/pool 16-aligned, every string offset at a string start) — a row word equal to the length occurs (RB3 3709). Resizing relocates EXPORT/COLLECTION offsets, item length, call targets, every param word with tag (v>>30)==0 and 0xFFFFFF41 code refs, export addresses, COLLECTION_LINK tail + entry name offsets (name_0/name_1, e.g. `CueSheet_0.acb`); re-parse, per-action identity and collection names asserted |
| `tools/nep_adapter.py` | bulk_tool adapter class `Neptunia(pacs=[...])` + `unpack` / `build` / `mutation` CLI |
| `otomate/tools/stcm2.py` | STCM2L action parser/relocating string-record writer (`stcm2.ENC = 'cp932'` for Neptunia; COLLECTION_LINK entry names relocated). STCM string records are found by shape: short binary words can decode as cp932 (`鎗!`, `杦<`, PUA) → the adapter marks them `stcm;extract_only;suspect` |

Rows: dialogue `<cl3>`+`main.DAT#r<row>:32` (`msg`, real LF → `\n`), STCM string records with Japanese
`main.DAT@<addr>+<off>` (`stcm`: chapter-title include table repeated in every script), tables `r<row>:<field>` (`db`).
Dialogue rows carry no speaker string: speaker/name windows come from script actions and `strevent.gstr`
`IDS_EVT_TITLE_NAME_SUB_<n>` (name table).
Inline text: `stcharamonster*.gbin` (SYSTEM00000 + DLC) keep the monster name as a NUL-terminated `char[32]` at row
offset 8 (declared as one i8 field), not as a string pointer, so the GBNL reader never sees it. The names show in
battle (target/HP window) and on the world-map dungeon panel; RB2 Eden QA 2026-11-27 found them Japanese. Title
adapters pass `Neptunia(..., inline={r'(^|/)stcharamonster\d*\.gbin$': (8, 32)})` (same key `r<row>:8`, ≤ 31 bytes,
zero-filled in place). The original names contain rare kanji outside the pac corpus (RB2: 茄 垓 縞 = map slots), so
every such row must be translated (the build read-back fails otherwise). Re;Birth1 v0.0.1 predates this.

## Text rules

- Tokens: `#n` (in-text break in tables), `#FontColor[%u]…#FontColorB`, `#FontColorD[r,g,b]` (RB3), `#FontPos[..]`, `#FontScale[..]`,
  `#FontFade[..]`, `#Icon[%u]`, printf `%s %d %u %02d %f`; dialogue boxes ≤ 3 lines (real LF).
- Some tables split one paragraph over several fixed fields (e.g. `stcharaplayer.gbin` profile, ~25 full-width
  chars per field): translate field by field, keep the per-field width.
- Hangul is not encodable in cp932: `tools/sjis_remap.py` maps it onto spare kanji codes (below). The manifest
  stays Unicode Korean; the adapter encodes through the map (`Neptunia(..., remap=<map.tsv>)`).
- Korean text must not contain kana/kanji (leftover JP) nor any char that is neither cp932 nor in the map (emoji,
  rare symbols): `sjis_remap.py check` reports them; `extend` gives new chars (non-KS syllables, ♥, ·) a slot
  (≈450 spare after KS X 1001 on Re;Birth1). Prefer cp932 punctuation (`・ … ～ “ ” ！ ？ 「 」`) over `· ~` look-alikes.
- During translation run `scripts/bulk/bulk_tool.py check --adapter <title adapter> --charset ksx1001` so non-KS
  syllables surface per part, before the map check (spare slots are few; rephrase first, `extend` only what remains).
  Binary-misread rows the adapter's `_junk` missed (`鰊0`, `運2`) are listed by `bulk_tool.py suspect` (`--mark` after review).

## Fonts

`window/font/{adv,msg,sys}font.ffu` (SYSTEM00000.pac) = the Otomate FFU header family ('UF' + u16 range_count
0x5F, u32 glyph_count) without the palette: range table at 0x20 instead of 0x428; `otomate/tools/ffu.py` loads,
rebuilds (byte-exact) and edits both. 4bpp = white alpha (originals use 0 and 9-15), codes = SJIS ints (0x20-0x7E,
0xA1-0xDF, 0x8140…0xEAA4, 7110 glyphs). Cells: adv 32x42, msg 27x39 (oblique, slant dx/dy ≈ -0.12), sys 24x32
(Re;Birth2/3 sys 24x36; Re;Birth3 SYSTEM00000 has no msgfont). The renderer is SJIS-coded and the exefs UTF-8 UI
strings go through `nepCesUtf8StrToMbcsStr` (UTF-8 → SJIS) to the same fonts.

Hangul = glyph **replacement** at spare codes, never new codes: `sjis_remap.py init` picks JIS X 0208 kanji codes
present in every font, absent from the whole original corpus (`nep_adapter.py corpus` + exefs strings), with no
`[ \ ] { | }` trail byte; KS X 1001 (2,350 + 51 jamo) first, append-only `extend` for manifest extras. Untranslated
Japanese keeps rendering; font size/ranges/table are unchanged. `ffu.py remap <in> <out> <ttf> <map>` renders the
map chars (one common scale fitted on 口田目日, auto shear, alpha levels of the refs); OFL Noto Sans KR Bold.
exefs UTF-8 rows: write `Remap.to_slots(ko)` as UTF-8 (the slot kanji convert to the slot SJIS codes).

## exefs (A32)

`main` is 32-bit ARM (npdm flags 0x24: is_64bit = 0). `platforms/nsw/tools/nso_strings.py` detects it (Elf32
dynamic): R_ARM_RELATIVE pointers, `LDR Rd,[PC,#imm]` + `ADD Rd,PC,Rd` code refs, and fixed-stride inline
`char[N]` tables (chapter titles 182×0x100, DLC names/descriptions ×0x100/0x400, dungeon/character names) →
`extract --enc utf8`: Re;Birth1 505 rows (411 array elements, cap = stride), RB2 548, RB3 540. The ~37
unreferenced leftovers (PS3 save/HDD messages with `#FontType[0]`, `㙙` junk) stay untranslated.
RB2 also keeps the save-overwrite dialog in **cp932** (`このセーブデータに上書きしていいですか？` @39E9AC with no
LDR+ADD/pointer reference the extractor knows, `キャンセル` @3B1DC7): `extract --enc cp932` (68 rows, the rest binary)
+ a title-added in-place row flagged `manual` (verify keeps read-back and byte mask, skips re-extract). One exefs
table may mix utf8 and cp932 rows. Build note: RB2 sysfont has 4 kanji 25 px wide in the 24x36 cell (2 are map slots:
펐 확); `ffu.add(replace=True)` keeps a replaced glyph's own cell so the file size stays unchanged.

## Pac size

Entry index = (pac number << 16) | entry (GAME200001 starts at 65536); `.cpk` maps names to these. Append repack
keeps the index valid but LayeredFS must ship the whole pac (GAME00000.pac 865 MB). Untested option: a new small
`GAME00001.pac` holding only replaced entries + a rewritten `GAME.cpk` pointing those names at 0x10000+k (needs a
cpk encoder and a runtime check that the engine opens the extra pac).

## Use

```
python -I -X utf8 tools/nep_adapter.py unpack <title adapter> <P>               # pac -> 10_extract/pac/<stem>
python -I scripts/bulk/bulk_tool.py extract -p <P> --adapter <title adapter> --prefix XX
python -I scripts/bulk/bulk_tool.py roundtrip -p <P> --adapter <title adapter> --out <new dir>
python -I -X utf8 tools/nep_adapter.py mutation <title adapter> <P> <new dir>   # grow/shrink + pac repack
python -I tools/cl3.py roundtrip <P>/10_extract/pac ; python -I tools/gbnl.py roundtrip <db dir>
python -I tools/nep_stcm.py roundtrip <P>/10_extract/pac
python -I -X utf8 tools/nep_adapter.py corpus <title adapter> <P> <corpus_pac.txt>
python -I -X utf8 tools/sjis_remap.py init <map.tsv> --fonts <3 ffu> --corpus <corpus_pac.txt> <exefs corpus> <manifest>
python -I -X utf8 tools/sjis_remap.py extend|check <map.tsv> --manifest <manifest> [--col target_ko]
python -I -X utf8 ../otomate/tools/ffu.py remap <orig.ffu> <overlay>/pac/SYSTEM00000/window/font/<x>.ffu <NotoSansKR-Bold.ttf> <map.tsv>
python -I -X utf8 ../../platforms/nsw/tools/nso_strings.py extract <P>/10_extract/exefs/main <rows.tsv> --enc utf8
python -I -X utf8 tools/build_layeredfs.py <P> <title adapter with remap=> <out_name> <NotoSansKR-Bold.ttf> --exefs <exefs_rows.tsv>
    # fonts (map slots) + inject + pac repack + built-pac re-extract of every row + coverage + exefs apply/verify
    # -> <P>/40_build/<out_name>/atmosphere/contents/<TID>/{romfs,exefs}  (Re;Birth1 v0.0.1, 2026-11-27)
```
