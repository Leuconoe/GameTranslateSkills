# otomate (CRI CPK + STCM2L + GBIN/GSTR + FFU) — Idea Factory / Otomate NSW ADV

First seen: Glass Heart Princess (01002AB02254C000, title-local tools 2026-11-25); promoted to shared 2026-11-26 for
VARIABLE BARRICADE NS (010045C0109F2000). GHP keeps its own copies; new titles use this folder.

## Identification (signatures, not titles)

- RomFS `CONTENTS/*.cpk` or `*.CPK` (CRI CPK, `CPK ` + @UTF TOC, optional CRILAYLA entries), `SaveUtil/*.png`.
- Scripts `SCRIPT/*.DAT` (+ `SCRIPT/init/`) with header `STCM2L <build date>`, markers `GLOBAL_DATA`, `CODE_START_`,
  `EXPORT_DATA`, `COLLECTION_LINK`.
- DB `DATABASE/*.gbin` (GBNL footer) / `*.gstr` (GSTL header); fonts `WINDOW/FONT/advfont.ffu`, `sysfont.ffu` (magic `FU`/`UF`).

## Formats (see each tool's docstring)

| Tool | Format notes |
|---|---|
| `tools/cpk.py` | list/extract (TOC, CRILAYLA), `repack` (TOC-only CPK: replaced files appended uncompressed, ETOC moved last; no-op = byte-identical), `verify` |
| `tools/stcm2.py` | actions + local string records; relocating rebuild (call/global/export pointers). Title variants: GLOBAL_DATA size varies (CODE_START_ searched up to exports_pos); optional `ID_TEXT` label block after COLLECTION_LINK (`'ID_TEXT\0'`, u32 count, table at +0x88 of absolute offsets into a NUL pool to EOF, header u32@0x3C = table) is relocated |
| `tools/sysdb.py` | GBIN/GSTR exact string-pool rebuild; keys `r<row>:<field off>` / `id<id>` |
| `tools/ffu.py` | 4bpp palette bitmap font; `add` renders TTF glyphs with one common scale fitted on 国口漢一; glyph `size` may exceed `stride*h` (pad kept verbatim, VB U+3000). `fit_ttf=` fits a Hangul-only face (NanumSquareRound has no 国口漢一) through a CJK font and matches its Hangul ink box; `scale=` grows the Hangul ink box about its centre. Outline radius is measured on palette alpha > 0 (Sullyland palettes put opaque black at idx 0 / transparent at 15) |
| `tools/build_layeredfs.py` | integrated LayeredFS: N Hangul FFU (`--font face=ttf`, KS X 1001 + every char of the rows built) + CPK repack + optional exefs; asserts re-extract (replaced entries), untouched-raw, glyph, readback; `--manifest` dry builds of partial parts (with `bulk_tool preview`) |
| `tools/otomate_adapter.py` | generic bulk_tool adapter class `Otomate(...)` + `survey` / `mutation` CLI. DB real LF ↔ manifest `\n`; exefs/main UTF-8 literals in place (byte cap) when `exefs=True` |

## Text

- Strings are classified by callee fingerprint (first 8 opcodes of the called routine, param count, param index).
  The table is per title: run `survey`, inspect unique strings per key, then write `kind`/`internal` in the title adapter.
  Observed shared keys: msg `C,0,17,4294967060,550,18,0,17`/1/0, chapter `521,521,0,522,0,522,0,522`/2/0;
  name-variant messages (`C,3,...,6`) pair a default-name literal with a `#Name[n]` copy.
- Internal strings (flag/variable names, labels, password answers compared with kana input) must stay out of the manifest.
  A key that mixes display text and flag names (Sullyland `810,0,810,0,…`/1/0) uses `Otomate(internal_re={key: regex})`.
- Fingerprints differ per title even for msg/speaker (Sullyland msg `C,0,C,0,17,4294967060,580,18`/1/0, speaker
  `C,C,0,C,0,17,17,17`/2/0); never copy another title's table without the survey.
- Tokens: `#Color[n]` `#Name[n]` `#n` `#Scale[..]` `#Speed[..]` `#FontPos[..]` `#Pos[..]` `%s`, DB `\n`;
  Sullyland adds `#Type[n]` (text style; a third font `advfont2.ffu` exists), `#SwitchTxt[n]` (dbSwitchTxt wording swap) and
  `#Ruby[base,reading]` (bulk_tool drops it in Korean like other ruby forms).
- GAME TIDs may carry cp932 names (tid_image falls back); UI text also lives in `ADV/EFFECT/*.CL3` sub-TIDs and some `ADV/BG` ids.
- `cpk.py extract` of a CRILAYLA-heavy GAME.cpk runs ~2 s/file: extract the UI dirs by filter first, art later.
  Speaker names colour the given name's first char (`光森#Color[12]壱#Color[10]哉`).

## Use

```
python -I -X utf8 tools/otomate_adapter.py survey <P>/10_extract <script dir rel>       # fingerprint table
python -I scripts/bulk/bulk_tool.py extract -p <P> --adapter <P>/90_tools/scripts/<title>_adapter.py --prefix XX
python -I scripts/bulk/bulk_tool.py roundtrip -p <P> --adapter <title adapter> --out <new dir>
python -I -X utf8 tools/otomate_adapter.py mutation <title adapter> <P> <new dir>       # length-changing proof
```

## Selftests (data-driven; no synthetic fixtures)

```
python -I tools/stcm2.py roundtrip <SCRIPT dir>     # every DAT: no-op byte-identical + grow-edit read-back + ID_TEXT intact
python -I tools/sysdb.py roundtrip <DATABASE dir>
python -I -X utf8 tools/ffu.py roundtrip <font.ffu>
python -I tools/cpk.py verify <cpk> <root> [...]
```
2026-11-26: VB 95 DAT / 236,363 strings, 31 DB, both FFU identical; GHP STORY_02 68 DAT / 95,826, DB 67, advfont identical (shared versions).

## Variant: advGame (scr.pack) — older Otomate ports (first seen NORN9 LOFN 01001A500AD6A000, 2026-11-27)

- Identification: RomFS root `scr.pack` (+ minigame `nqscr.pack`/`nq2scr.pack`), lower-case `system/game/thumb/sound/vo.cpk`
  (ID-only ITOC CPKs, no file names), KTX textures; exefs strings `advGame/.../script/script.cpp`, `rom:/scr.pack`. No STCM2L/GBIN/FFU.
- `tools/advscr.py`: pack (u32 count, u32 align, (sector,size)×n) + byte-opcode bytecode with inline UTF-8 strings and absolute
  jumps; relocating rebuild (labels = leading run of header words that are instruction starts; call op 02 = (entry, label idx)).
  `python -I -X utf8 tools/advscr.py roundtrip <scr.pack>` = selftest. Opcode table from a full sweep of NORN9; another title may
  need new OPS entries (decode fails closed on an unknown opcode / bad jump target).
- Adapter: `otomate_adapter.AdvGame(packs=[...], skip={pack: regex '<entry>:<kind>'}, exefs=True, exefs_debug=regex)`.
  Tokens `%N %h %Sxxxx %Cxxxxxx %Exxxxxx %Def[n]`; window 0x46 = novel text (msg without id).
- `tools/cpk.py repack` handles ITOC CPKs (content rewritten in ID order; DataL u16 / DataH u32 sizes).
- Minigame packs: `advscr.DIALECTS` 'nq' (`nqscr.pack`, text op 05) / 'nq2' (`nq2scr.pack`, text op 16), chosen by file name;
  rows kind `nqmsg`. Packs found after the canonical manifest froze go to a supplement:
  `bulk_tool supp-extract --adapter <A> --files romfs_original/nqscr.pack,romfs_original/nq2scr.pack --prefix NQ`
  -> `text/supplement/SUPP_MANIFEST.tsv` + `SUPP_SOURCE.txt`; answers `supplement/out/*.tsv`; `supp-merge --adapter <A>`.
- Font (`tools/advfont.py`): no FFU. UTF-8 -> 64K U->SJIS table (.rodata) -> JIS cell -> KTX RGBA8 atlas cell (system.cpk
  pages, 32 cells/row); cell->U table beside it (NORN9 @0x46840 / @0x66870, found by signature). Fixed advance per face;
  single-byte SJIS = half-width cells with half advance (ASCII ku 9, 0x5C draws ¥, half kana ku 10). Channels R fill,
  A fill+2 px outline, G 255 under A. Hangul = compileheart `sjis_remap` pool/map (spare kanji codes unused by the original
  corpus, append-only TSV) -> both exefs tables patched + slot cells redrawn (one fitted scale per face; Noto Sans KR
  Medium matched NORN9 ink). Scripts keep real UTF-8 Hangul. `advfont.py selftest <exefs/main> <ktx...>`.
- Build: `tools/build_advgame.py <P> <title adapter> <out name> [--rows tsv]` (title adapter `A` + `FONT` config) ->
  packs + font CPK + exefs/main (original NSO header, LZ4 + hash flags kept, hashes recomputed); proofs as in its docstring.
  `--images <dir>`: translated UI texture entries (`<entry name>` files, e.g. `00224.bin`) replace whole font-CPK entries;
  a name must exist in the CPK and must not be a glyph page (sha256 per entry in the build report).
- Save/load preview truncation counts UTF-8 characters (no VB-style byte cut).
- Runtime trap (NORN9 Eden r1, 2026-11-27): besides the patched U->SJIS table, every text path (layout, name plate,
  name entry) also converts each char through the SDK (UTF-8 -> UTF-16 -> SJIS with the SDK's own JIS table) only to
  classify single/double byte, and calls nn::diag abort when that fails - i.e. on the first Hangul glyph. Static
  builds pass; fix = the failure blocks after each caller of the SDK UTF-16->SJIS routine store a double-byte lead
  (0x81) and continue (NORN9: 4 callers, title `EXEFS_PATCH`). Check this before the first Eden run of any advGame title.
- Code-level exefs edits: title adapter `EXEFS_PATCH = '<P-relative TSV>'` (otomate_adapter.exefs_patch_load/apply;
  seg/off/old/new hex, fail closed on old bytes; an empty-old row at the .rodata end appends into the page gap,
  nso_save grows the segment size). Generate it per title from a disassembly script (NORN9:
  `90_tools/scripts/norn9_exefs_patch.py`: speaker-name emblem/initial tables matched against scr speaker strings
  with std::string::compare length immediates, default heroine names, the SJIS fallback above).

## Open items

- Runtime acceptance of repacked CPK + Hangul FFU proven on Eden for GHP only; each title needs its own QA.
- `build_layeredfs.py` takes any font set since 2026-11-30: Sullyland `--font advfont=… --font advfont2=… --font sysfont=…`;
  Collar x Malice (01002B400E9DA000) will pass `--font font_Normal=… --font font_Mail=… --font sysfont=…` (two games in one RomFS:
  `STORY_01/02`, `GAME_01/02`, `*_01/_02.gbin`; one adapter with two script dirs). The legacy positional
  `<advfont_ttf> <sysfont_ttf> [<image_dir>]` form still works (VB advfont/sysfont rebuilt byte-identical with the new ffu.add).
- Weight check before the first build (`ffu.py weight <ffu> <ttf>[@scale] ...` since 2026-12-01; Piofiore advfont orig 2.32 → Noto Serif KR wght400 static instance 2.40): compare a stroke proxy (2 x mean EDT of fill pixels) of original kana/kanji vs added Hangul per
  candidate weight and keep the closest (Sullyland: advfont Noto Regular x1.06, advfont2 NanumSquareRound B x1.06 fitted via Noto
  Regular, sysfont Noto Bold; Bold on advfont read too heavy).
- A 7,000-entry CRILAYLA GAME.cpk needs no full extract for the build: only replaced entries are re-extracted and compared, the rest
  are proven raw byte-identical to the source CPK.
- Name entry / password input tables (dbWordInput, dbExTextEntry) stay kana.
- Build driver promoted 2026-11-27 (second title VB): `tools/build_layeredfs.py <P> <title adapter> <verify dir> <out name>
  --font <face>=<ttf> ... [--font-scale <face>=<x>] [--font-fit <face>=<cjk ttf>] [--images <dir>] [--manifest <rows.tsv>]`
  (selftest: `build_layeredfs.py selftest`). Dry build while translating: `bulk_tool preview --out <dir>/rows.tsv` (check-clean
  parts + in-memory dup fills, never the canonical manifest) → `bulk_tool verify --rows <dir>/rows.tsv` → build with `--manifest`. CPKs come from the verify overlay (`cpk/<stem>`) + the FFU host CPK; output keeps
  the original romfs path/case (`CONTENTS/STORY.cpk`); exefs only when the overlay changed it. Base = `10_extract/romfs_original`
  (extract it with the update applied, so update-provided CPKs are the patch base). GHP keeps its title-local copy.
- Some UI names are textures, not strings (VB: WHIS sender names in GAME `ADV/PARTS/RABI_WHIS/RABI_WHIS01.tid`, tutorial
  popups, option labels); they belong to the image scope.
