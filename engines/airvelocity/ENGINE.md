# AirVelocity 콘솔 이식 VN 엔진

> 첫 사례: 해피 위켄드(ハッピーウィークエンド, HOOKSOFT 원작, AirVelocity 발매) NSW 01007A3028968000 (2026-11-30).

## 식별

- RomFS 최상위 `script/ font/ visual/ sound/ movie/ cg_lib/ cg_src/ utility/`.
- `script/script.arc`: u32 data_start(= 8 + 72×n), u32 n, n×{이름[64] NUL + 0xFE 채움, u32 size, u32 offset}. 항목 뒤
  NUL 1바이트 + 0으로 8정렬(이미 정렬된 끝은 8바이트), 마지막 항목 뒤는 없음. `*.txt`(cp932, CRLF) + `00_info.bin`.
- 스크립트 한 줄 = `<tag arg>`: `text`, `name`, `keywait`, `select a,b,k:선택지,…,outline:`, `setdefaultname 0,성,이름`,
  `setsubstitutionname`, `setmainnameofline`, `bustshot`, `scene`, `voice`, `bgm`, `eval "[0032]=1"` 등.
- 본문 토큰: `#n` 줄바꿈, `$4..$4` 강조, `/ruby:본문&읽기/`, `/color:0xAARRGGBB/ … /color:-1/`, `#Add[0]`. 엔진 자동 줄바꿈.
- `script/*.mul`: UTF-8 메시지 표(NUL 없음). u8 nlang(4 = ja, en, zh-Hans, zh-Hant), u8 nsec, u16 0, u32 total,
  u32 sec_count[10](합 × nlang = total), total × {u32 offset, u32 size}(데이터 시작 기준, 순서대로 밀착), 문자열.
  `system_mes.mul` 57메시지(대화상자·세이브), `sysgra_mes.mul` 99메시지(메뉴 라벨·설정·캐릭터명·곡명).
- Eden(mcp-v0.4.0)은 `main`의 ZBIC 세그먼트를 못 풀어 **미패치 기본판부터 부팅 불가**(nso.cpp LZ4 assert → Unmapped Read).
  런타임 QA는 ZBIC 지원 에뮬레이터/실기가 필요하다.
- `visual/**/*.ext.gz`: gzip된 `EXT0` 래스터(0x100 헤더 + **BGRA**). `font/font_00.ttf.gz`: Noto Sans JP Medium TTF(OFL).
- exefs `main`(모듈명 `project_19`): NSO 플래그 0xBF, 세그먼트가 `ZBIC` 매직 압축(LZ4 아님) → `nso_strings.py` 불가.

## 한글화 주의

- 스크립트가 cp932라 한글은 그대로 저장되지 않는다. 런타임 probe로 UTF-8 스크립트 수용 여부를 먼저 확인하고, 안 되면
  `engines/compileheart/tools/sjis_remap.py` 슬롯 맵(KS X 1001) + TTF cmap 재지정(슬롯 한자 코드포인트 → 한글 글리프).
- `<name>` 값은 화자 표시명(키 아님). `setmainnameofline` 값은 조회값일 수 있어 사용처 확인 전 원문 유지.
- 첫 사례 채택안(정적 근거): font_00.ttf는 Unicode cmap만 있어 엔진이 cp932 → Unicode 변환 후 조회한다. 슬롯 맵은
  `sjis_remap.py init --fonts font_00.ttf.gz --corpus <스크립트+.mul 전체>`(2수준 한자 우선), 폰트는
  `ttf_append.py build --remap <map>`(Noto Sans KR Medium, 배율 1.0: Noto JP와 동일 설계·UPM). `.mul`은 번역 메시지를
  슬롯 한자의 UTF-8로 4개 언어 열 모두에 쓴다(엔진이 UTF-8/cp932 어느 경로든 같은 cmap 재지정 글리프를 본다).
- 이미지 gzip은 원본 member 헤더(FNAME·mtime)를 `ext0.gzip_like`로 유지한다.

## Tools (`engines/airvelocity/tools/`)

| 파일 | 용도 |
|---|---|
| `av_script_adapter.py` | `script.arc` bulk 어댑터(text/name/선택지/이름 입력/setmainnameofline 행, 화자 = 직전 keywait 이후 `<name>`). 아카이브 재구성 byte-identical `noop`, 임시 SJIS 슬롯 맵으로 한글 probe를 주입·재판독하는 `mutation`, `selftest`. 슬롯 맵 설정 `30_translation/text/av_script.json` {"remap": "<sjis_remap map.tsv>"} |
| `ext0.py` | EXT0 ↔ PNG(`info`/`topng`/`frompng`, BGRA, 헤더 보존, 원본 gzip 헤더 유지 `gzip_like`), `selftest` |

`av_script_adapter.py`는 `.mul` 행(`source_file` = .mul, `source_key` `M<n>`, notes `mul`)도 추출·주입·재판독한다
(`bulk_tool supp-extract --files script/system_mes.mul,script/sysgra_mes.mul` → `supp-merge` → `verify --merged`).
