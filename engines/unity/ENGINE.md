# Unity 엔진 한글화 노하우

> 출처: 실전 한글화 작업 노하우에서 일반화 이식 (2026-08)

## 도구

| 도구 | 경로 규약 | 용도 |
|---|---|---|
| UABEA | `$GT_TOOLS/UABEA/` | 에셋번들/serialized file 검사·에셋 교체·리빌드 |
| Il2CppDumper | `$GT_TOOLS/Il2CppDumper/` | IL2CPP 빌드의 메타데이터 덤프 — 클래스·필드 구조 파악, type tree 보조 |
| Switch Toolbox | `$GT_TOOLS/Switch-Toolbox/` | 플랫폼 텍스처 포맷 검사 보조 |

- Il2CppDumper에는 실행 파일과 `global-metadata.dat`가 필요하다. 도구가 요구하는 전처리(실행 파일 압축 해제 등)는 한 번만 검증하고, 실패 시 입력을 계속 변형하지 말고 버전·입력 해시·오류를 고정해 기록한다.
- 문자열 테이블 주입용 매니페스트는 **type tree/스키마 파싱**으로 만든다. 길이 접두 문자열 스캔·인접 언어 휴리스틱은 inventory 후보 수집용일 뿐, raw 후보 보고서를 canonical 번역표로 승격하지 않는다.

## 텍스트 원천 전수 (시나리오 밖 문자열)

시나리오·TSV만 추출하면 UI가 일본어로 남는다. 분석 단계에서 아래 원천을 모두 inventory한다.

| 원천 | 비고 |
|---|---|
| 시나리오·TextAsset·TSV/마스터 데이터 | 보통 첫 manifest에 들어감 |
| UI 프리팹 문자열(`data.unity3d`, 씬·프리팹의 Text/TMP 컴포넌트) | MonoBehaviour typetree가 제거된 빌드가 많음 |
| I2 Localization 등 로컬라이즈 에셋 | 언어 열 구조를 확인해 슬롯 결정 |
| IL2CPP 코드 리터럴(`global-metadata.dat`) | 우선 추출만(extract-only) 하고 주입 여부는 별도 판단 |

- **typetree가 제거된 번들**: Il2CppDumper로 DummyDll을 만들고 TypeTreeGeneratorAPI로 typetree를 생성해 MonoBehaviour를 읽는다.
  Il2CppDumper auto 모드가 정적 CodeRegistration을 못 찾으면 실패할 수 있다. 이때는 CodeRegistration을 보강한 합성 NSO로 덤프하고, 사용한 입력·도구 버전을 기록한다.
- 보충 원천을 나중에 추가할 때는 canonical manifest를 바꾸지 않고 별도 보충 manifest로 두며, 기존 행과 겹치는 원문은 표시한다.
- 게이트: 무수정 재기록 시 대상 번들 전 객체 raw-identical, 한국어 probe 주입 → 재추출 mismatch 0.
- **조회 키로 쓰이는 MonoBehaviour 필드는 원문 유지.** 화면에 보이는 문자열처럼 생겨도 게임이 그 값으로 데이터를 찾으면
  번역 시 해당 화면이 무한 로딩된다(예: `ChapterListNode._chapterName`/`_chapterNum` → 이벤트 탭 무한 LOADING).
  `supp_text.py`의 `KEY_FIELDS`가 기본 제외하고, 타이틀별로 `extract --key-fields Class.field,...`로 늘린다.
  이미 만든 보충 manifest의 해당 행은 `status=translated`, 빈 `target_ko`, notes `;keep_source;key_field`로 되돌린다.
  화면이 멈추면 원본 → 파일 → 클래스(`cls=` notes) 순으로 bisect해 원인 클래스를 좁힌다.
- **I2 읽기(가나) 필드는 원문 유지.** `Tutorial/LabelInitialLastNameKana`·`…FirstNameKana`처럼 이름 입력의 읽기 값을
  담는 term은 게임이 가나인지 검증하므로, 한국어로 바꾸면 입력 확인이 통과하지 않는다. `supp_text.py`의
  `KEY_I2_TERMS`(term 이름이 `Kana`/`Furigana`/`Yomi`로 끝남)가 기본 제외하고, 다른 term은 `--key-fields I2.<term>`로 늘린다.
- **IL2CPP 리터럴은 xref로 표시 전용이 증명된 것만 주입한다.** 같은 리터럴이 비교·사전 키·리소스 경로·enum 이름·
  저장 키로도 쓰이면(lookup key) 원문을 유지한다. `lit_keep` 휴리스틱 통과나 "화면에 보임"은 증명이 아니다. 화면에 보이는
  반각(ｶﾀｶﾅ) 변형이 별도 리터럴로 있을 수 있으므로, 표시가 증명된 변형만 따로 보충 행으로 두고 safety TSV에 `safe`로 올린다.

## TMP/SDF 한글 폰트 주입

TextMeshPro 폰트 에셋(SDF 아틀라스 + glyph/character 테이블)에 한글을 주입할 때:

1. 런타임이 실제로 읽는 TMP Font Asset과 폴백 체인을 먼저 확인한다. 한국어 포함 여부만으로 후보 폰트를 결정하지 말고, 보존할 일본어/영어를 포함한 전체 가시 코드포인트로 평가한다.
2. **원본 face metrics(ascent/descent/line height/baseline 등)와 기존 character/glyph metrics를 보존한다.** 원본 폰트 에셋의 face info를 새 폰트 값으로 통째로 교체하면 기존 레이아웃이 흔들린다.
3. 새로 추가하는 한글 glyph의 크기 보정은 **공통 스케일 1개**로만 적용한다. 원본 폰트와 주입 폰트의 UPM·렌더 크기 차이는 전체 한글에 동일한 배율로 보정한다.
4. **per-character 스케일 조정은 금지한다.** 글자마다 다른 스케일을 넣으면 자간·베이스라인이 불규칙해지고 이후 재주입·검증이 불가능해진다. 공통 스케일로 해결되지 않으면 SDF 생성 파라미터(샘플링 크기, padding)를 원본과 맞춰 다시 굽는다.
5. SDF 아틀라스 텍스처를 교체하면 glyph rect·atlas 크기·padding 값이 테이블과 정확히 일치해야 한다. 텍스처만 바꾸고 테이블을 방치하지 않는다.
6. QA는 재패킹된 번들에서 폰트 데이터를 다시 꺼내 전체 가시 코드포인트를 렌더링해 tofu·빈 outline 0건을 확인한다. 완성형 한글 범위, 작은 글자, 행간, 루비 위치, 메뉴 선택·비활성 상태를 실기/에뮬레이터에서 확인한다.

## 폰트 아틀라스 강제 검증

`gt-text-qa`는 아래 파일을 만들고 `$GT_HOME/common/font-atlas-contract.md`를 적용한다.

```text
30_translation/text/FONT_COVERAGE.tsv
30_translation/text/FONT_ATLAS_MANIFEST.tsv
30_translation/text/FONT_ATLAS_QA_REPORT.md
```

아틀라스 텍스처만 바꾸는 패치는 금지한다. 원본과 후보의 codepoint→glyph ID, atlas page,
rect, UV 원점, padding, bearing, advance, baseline, face metrics를 비교하고 기존 언어
glyph·비대상 glyph는 exact로 보존한다. 좌표가 뒤집히거나 글리프가 위아래로 밀리면
per-character offset을 임의로 넣지 말고 import/export 좌표계·padding·공통 scale·font
asset reference를 다시 증명한다. 재패킹 후 독립 재추출과 render probe가 통과하기 전에는
`font_status=verified` 또는 `text_status=review_ready`를 기록하지 않는다.

일반 폰트(TTF/OTF 직접 참조)의 경우: 전면 교체가 기존 언어 glyph를 잃거나 outline 형식(`glyf`/CFF)이 달라 병합할 수 없으면, 원본 glyph를 유지한 채 호환 TrueType glyph를 추가하는 방식을 우선한다. composite glyph 이름, `cmap`/`hmtx`/`maxp` 갱신, 원본 glyph 무변경을 검증한다.

## 에셋번들 리빌드

- **대상 정규화와 비대상 회귀를 분리한다.** 쓰기 전에 객체 수·type·안정 ID/path ID·리소스 소유 관계를 inventory하고, 쓰기 뒤 새 번들을 **독립 프로세스에서** 다시 연다. 대상 객체는 크기·mip·alpha·표시 픽셀과 사전에 선언한 형식 정규화만 허용하고, 비대상 객체의 raw/typetree와 외부 resource payload는 exact로 비교한다.
- writer가 스트리밍 데이터를 inline으로 바꾸거나 압축 형식을 동등 포맷으로 바꾼다면 그 변화만 명시적 allowlist에 두고, 다른 메타데이터 변화는 실패시킨다.
- **직렬화 자산 교체에서는 payload뿐 아니라 객체 정체성과 스키마 메타데이터를 보존한다.** 안정 ID/path ID, 객체명·해시, `m_Script` 등 PPtr, externals/dependencies, 예상 type tree를 전후 비교하고 사전 allowlist의 payload 필드만 변경한다. 번들이 다시 열리고 데이터가 들어 있어도 **스크립트 참조가 사라지면 런타임에 아무것도 표시되지 않는다.** 객체 inventory와 외부 참조 테이블 검증을 별도 게이트로 둔다.
- 언어별 슬롯 주입 시 깨끗한 원본의 source identity와 현재 대상 값을 먼저 assert하고, 재로드 후 수정 슬롯 전수 일치와 보존 슬롯 byte/text exact를 별도 검증한다.

## Addressables

- **번들 교체 전에 카탈로그의 로컬 로드 정책을 확인한다.** 번들 CRC, 로컬/원격 provider, URL 방식, 파일 크기 제한을 읽고 카탈로그 패치 필요 여부를 결정한다. 대상 카탈로그를 얻지 못해 유사 프로젝트를 참고했다면 `inference`로 명시하고 실기 검증을 `PENDING`으로 유지한다.
- **카탈로그의 Hash/CRC를 압축 번들 파일 해시로 추정하지 않는다.** 먼저 깨끗한 번들로 기존 카탈로그의 Hash128·CRC·size를 전수 재현해 알고리즘을 증명한다. serialized payload와 외부 resource stream의 순서·범위, content hash 결합, 재귀 dependency closure의 dedupe·정렬 등 실제 빌드 파이프라인 입력을 확인한 뒤 재빌드 메타데이터를 계산한다. 카탈로그는 대상 옵션의 Hash/CRC/size만 패치하고 전체 옵션 이름·개수와 비대상 레코드를 exact로 잠근 뒤, 저장본을 다시 파싱하고 엔진 로더로 연다.
- 깨끗한 Addressables 원본에서 내부 identity와 외부 파일명이 원래 다르면 두 값의 문자 동일성을 강제하지 말고, 동일 외부 파일의 원본 identity 보존을 검증한다.
- 내부 파일명·Addressables 키·의존성 문자열로 잃어버린 경로를 복구할 수 있으나, 여러 자산에서 일관된 규칙 검증 없이 단독 증거로 쓰지 않는다.

## 이미지·아틀라스 처리

- 깨끗한 원본 아카이브에서만 참조용으로 익스포트한다. 아틀라스 매니페스트에 원본 아카이브, 텍스처 키, x/y, 폭/높이, 언어, 해시, 원문, 한국어, 상태를 기록하고, 모든 수정 크롭에 매니페스트 행이 있을 때만 재조립한다.
- **SpriteAtlas 좌표는 추측하지 않는다.** packed sprite의 공개 rect가 `0,0`으로 보이면 `Sprite.image`, atlas render-data map 또는 동등한 내부 매핑으로 실제 위치를 구한다.
- **압축 재인코딩의 간접 효과를 고려한다.** Crunch 등으로 압축된 아틀라스는 한 스프라이트 수정만으로 전체 텍스처가 재인코딩되어 비대상 스프라이트에도 edge pixel 차이가 생긴다. byte exact만 강제하지 말고 대상용 alpha/pixel 허용치와 비대상용 회귀 허용치를 분리하고 시각 비교를 병행한다. 스프라이트 추가·삭제, 내부 ID 변경, 겹침은 허용하지 않는다.
- **공유 스프라이트 참조는 그래프 갱신으로 취급한다.** 여러 언어 프레임이 하나의 source crop을 가리키면 의도한 모든 대상 참조를 갱신하거나 새 리소스로 명시적으로 분리한다. 재컴파일 후 모든 언어 변형을 검증하고 보존 언어 프레임이 원래 픽셀을 계속 가리키는지 확인한다.
- **언어별 프레임 계열을 전부 열거한다.** 중첩 컨테이너에는 이름이 거의 같은 병렬 계열이 존재할 수 있고 OCR이나 첫 manifest가 그중 하나만 다룰 수 있다. 전체 객체 그래프를 순회해 언어 접미사·런타임 부모 경로별로 프레임을 묶고, 런타임 화면의 모든 라벨과 정적 인벤토리를 대조하기 전에는 UI 커버리지를 완료로 처리하지 않는다.
- **추가한 텍스처는 모든 리소스 표에 등록한다.** 컴파일러가 sidecar 리소스 맵(예: `.resx.json`)도 읽는다면 디컴파일 메타데이터에 노드를 추가하는 것만으로는 불완전하다. 메타데이터 인덱스와 sidecar를 동기화하고, 컴파일 후 독립적으로 재디컴파일해 추가 텍스처마다 크기·픽셀/알파 해시 일치를 요구한다.
- **번역 라벨이 안전하게 들어가지 않으면 전용 고정 크기 텍스처를 사용한다.** 원문 슬롯이 좁다고 라벨을 읽을 수 없게 축소하거나 무관한 아틀라스 슬라이스를 이동하지 않는다. 전용 텍스처를 할당하고 의도한 프레임만 재지정하며, 기존 아틀라스 크기·좌표를 보존하고 선언한 슬라이스 밖의 원본 픽셀 동일성을 증명한다.
- 부분 문구 교체는 각 교체 영역의 `clear_bbox`와 렌더 clip을 명시하고, 영역이 비어 있거나 캔버스 밖이거나 겹치면 renderer가 즉시 실패하게 한다. 보존 픽셀은 identity region으로 잠그고 clear 영역 밖이 decoded RGBA 기준 원본과 exact인지 독립 diff로 확인한다. pixel exact를 PNG 압축 바이트 동일성과 혼동하지 말고 canvas/mode/헤더/chunk를 별도 검증한다.
- 구조적 QA PASS(주입·리로드·해시 통과)와 **원본 스타일 일치는 별도 게이트다.** 로고 구성, 서체 계열, 장식, 질감, 여백, active/inactive 관계를 원본/후보/실제 주입 크롭 나란히 비교로 확인하고, 시각 언어가 어긋난 결과는 기술적으로 정상이어도 폐기한다.
- 원본을 최대한 재사용한다. 비활성 상태는 별도 생성하기보다 원본의 active→inactive 색·alpha 변환에서 파생한다.

## Tools (`engines/unity/tools/`)

Unity 2021.3 IL2CPP + Utage 계열에서 일반화한 공용 도구. 모두 `python -I <file> selftest`로 타이틀 데이터 없이 자가검증한다.
UnityPy 경로는 `$GT_PYLIB`(기본 `E:\NSW\_tools\python`), TypeTreeGeneratorAPI는 `$GT_TTGEN`, typetree가 제거된
`data.unity3d`용 DummyDll은 `$GT_UNITY_DUMMYDLL`(기본 `10_extract/decompiled/*/out/DummyDll`).

| 파일 | 용도 |
|---|---|
| `unity_adapter.py` | `scripts/bulk/bulk_tool.py --adapter`용 어댑터(SRC_REL=`10_extract/romfs_original`). TSV·시나리오·공유 설정·보충 클래스·IL2CPP 리터럴 행을 키로 주입/재판독. 기존 두 manifest 키 형식(`L<n>:C<c>`, `<pid>\|import<g>:r<r>:c<c>` / `T\|…`, `S\|…`, `G\|…`)을 그대로 읽음. 임의 manifest용 `inject\|verify --manifest` CLI 포함 |
| `unity_csv_adapter.py` | TextAsset 하나에 든 CSV 언어표(`ID,<언어>,…`, 예: `Message00`)용 bulk 어댑터. 설정 `30_translation/text/csv_table.json`(file·textasset·source_cols·ref_col·target_col·comma 대체 문자). 첫 비어 있지 않은 source 열이 원문, ref 열은 manifest `en`, target 열(게임 기본 표시 슬롯)에 주입. 따옴표 형식을 바이트 단위로 재현 검증하고 `"`·탭·개행 값은 거부, `noop`으로 재저장 raw-identical 확인 |
| `utage_text.py` | 마스터 TSV + Utage 시나리오 번들 추출 규칙. 타이틀별 차이(제외 열/테이블, 최소 열, 셀 수 엄격 검사, Arg 표시 명령)는 `$GT_UTAGE_CFG` JSON으로 덮어씀 |
| `supp_text.py` | 보충 클래스(ui_prefab, u3d_ui, u3d_i2, textasset, il2cpp_literal) 추출 → `supplement/SUPP_MANIFEST.tsv` + 번역용 `SUPP_SOURCE.txt`(n<TAB>원문, (class, 원문) 고유 첫 행, extract_only 제외), 무수정 raw-identical noop |
| `meta_literals.py` | `global-metadata.dat` v24(Unity 2017.4/2018)~v31 리터럴 추출/주입/검증. v35~v39(Unity 6000.x, v39 = 6000.3 실측)는 헤더가 (offset,size,count) 3개조이고 리터럴 표가 n+1개 uint32 데이터 오프셋이라, 주입 시 표 전체를 제자리에서 다시 쓰고 재구성한 데이터 blob 하나를 파일 끝에 붙인다(다른 섹션 byte-identical; Il2CppDumper 6.7.46은 v39 미지원). header는 sanity·version 뒤 (offset,size) 쌍만 있고 [8..24)가 리터럴 테이블/데이터 슬롯인 것을 버전별로 확인(v24 = 33쌍 272바이트), 모든 쌍이 header 뒤·파일 안인지 검사. 주입은 어떤 섹션도 옮기지 않고 기존 blob + 새 문자열을 파일 끝(8정렬)에 추가하고 [16]/[20]과 바뀐 리터럴 엔트리만 갱신 → 인덱스 불변, 리터럴 데이터 뒤 섹션(v24 identifier 문자열 등) byte-identical, v29 출력은 이전 버전과 동일. 리터럴은 타이틀별 사용처 검토(코드 xref: 표시 sink vs Debug/Log·비교·키) 후 safety TSV(`$GT_UNITY_LITERAL_SAFETY`)의 `safe` id만 주입. 자체 어댑터를 쓰는 타이틀은 검토 통과 행의 `extract_only`를 `bulk_tool.py unflag`로 제거해 verify가 한국어를 기대하게 한다 |
| `unity_font.py` | Unity 동적 Font(내장 CID CFF 또는 TrueType glyf)에 한글을 추가(CFF: 새 CID, glyf: 원본 글리프 순서 뒤 `ko<HEX>`; 원본 glyph·metrics exact, 소스별 공통 scale 1개) → build/verify/noop/coverage/manifest(가상 em 격자 FONT_ATLAS_MANIFEST). 동적 TMP FontAsset(`m_AtlasPopulationMode=1`)의 폴백 체인이 가리키는 Font에 넣으면 런타임 아틀라스가 한글을 굽는다. 한자가 없는 라틴 base는 `--scale <base upm/source upm>`, 한글·기호만 넣을 때 `--extra symbols`. TMP SDF 정적 아틀라스는 대상 아님. 번들이 수만 개인 Addressables 트리는 `inventory --files F1,F2|@목록`(unity_inventory.tsv의 Font 보유 파일)으로 범위를 좁힘. TTC(`ttcf`) m_FontData는 `--face N`(기본 0)으로 열고 그 face 하나를 TTF로 저장. `build/verify --fill-empty 이름`: 데이터 없는 Font(OS 폰트 이름 참조, 콘솔에서는 정적 베이크 아틀라스 `m_ConvertCase -1`인 경우 많음 — 한글이 안 보이면 Text가 어느 Font를 쓰는지부터 확인)에 병합 프로그램을 넣고 동적(-2, rect 비움)으로 전환 |
| `unity_json_dict_adapter.py` | `Resources.Load` 경로(ResourceManager container, 예 `data/localization/en/`)로 찾은 언어별 평면 JSON 문자열 사전 TextAsset(Newtonsoft compact, byte-exact 재덤프 강제)의 bulk 어댑터. 한 언어 접두를 제자리 교체, `json_dict.json`의 `token` 정규식이 bulk_tool TOKEN이 된다 |
| `unity_tmp_font.py` | 구형 TMP(≤1.3, `m_glyphInfoList`) SDF 폰트 에셋에 현재 번역문이 쓰는 누락 글자만 추가. 원본 glyph 항목·face info·아틀라스 픽셀 exact(Alpha8 아틀라스를 아래로만 확장 → 기존 바이트가 새 inline 데이터 끝에 그대로, 머티리얼 `_TextureHeight` 동기화), 소스별 공통 scale 1개, 8배 슈퍼샘플 EDT SDF(`_GradientScale`). `--link`로 같은 파일의 다른 폰트 에셋 fallback에 연결 → build/verify(재렌더 셀 일치·겹침·커버리지·render probe·FONT_ATLAS_MANIFEST)/noop. TMP 3.x FontAsset(`m_GlyphTable`, static, 아틀라스 1장)은 rect가 bottom-left라 아틀라스를 위로 확장(기존 바이트가 데이터 앞부분에 그대로)하고 m_Index·m_CharacterTable 추가. Switch blob(Alpha8)은 GOB 규칙 검사 후 재스위즐·blob[8:12]/크기 갱신(blob 없는 Unity 2017 Switch 텍스처는 선형 그대로). `--extra 문자셋.txt`로 번역 진행 중에도 KS X 1001 2,350자·문장부호를 미리 추가(소스에 없는 extra 글자는 건너뛰고 기록, verify는 사용 글자+extra 기준), `--ref`로 기준 한자 지정(국語東京会가 없는 에셋; 형제 에셋과 공유하는 한자를 골라 point size당 scale을 맞춤), `--packer original`로 원본 번들 압축 유지. mip·비Alpha8·dynamic 신형 에셋은 거부. `settings --asset REL:PID --set FIELD=INT`는 MonoBehaviour 정수/불 필드만 바꾸고 나머지 객체 raw-exact를 재로드로 검증(예: TMP_Settings `m_UseModernHangulLineBreakingRules=1` → 한글을 음절이 아니라 공백 단위로 줄바꿈). `pptr --asset REL:PID --from FID:PID --to FID:PID`는 typetree 없는 MonoBehaviour의 PPtr 하나를 raw로 바꿈(옛 PPtr가 객체 안에 정확히 1회, 새 대상 존재, 바뀐 바이트 ≤12, 나머지 객체 raw-exact) — 예: 게임 스크립트가 기본 에셋의 폴백 표를 런타임에 덮어써 한글이 □로 나올 때 TMP_Settings `m_defaultFontAsset`을 한글 동적 폴백 에셋으로. `refs --asset REL:PID [--files ..]`는 그 에셋을 가리키는 PPtr를 raw 바이트로 찾아(typetree 없어도 됨) TMP 텍스트·TMP_Settings·폴백 표 목록을 `TMP_FONT_REFS.tsv`로 남김(12바이트 일치라 고치기 전에 확인). typetree 없는 객체(Unity 6 il2cpp)는 `settings --raw-int OFF=INT [--raw-prev FID:PID]`(int32, 음수 OFF는 끝에서; `--raw-prev`로 바로 앞 PPtr를 확인, 예: TMP_Settings 한글 줄바꿈 = `--raw-int -4=1 --raw-prev 0:<m_followingCharacters id>`; 바뀐 바이트는 그 4바이트 창 안만). `m_Material`이 null인 static 에셋은 같은 파일에서 아틀라스를 샘플하는 머티리얼 1개로 해석(0개·2개 이상이면 거부), 머티리얼 `_TextureHeight`가 아틀라스보다 낡았으면 `build --stale-material-height`로 받아들이고 새 높이로 덮어씀(build_meta에 옛 값 기록) |
| `aa_catalog.py` | Addressables 1.x `catalog.json`: `prove`(깨끗한 번들로 m_Crc=무압축 블록 CRC-32·m_BundleSize 전수 재현) → `patch --overlay`(overlay에 있는 번들의 두 값만 갱신, extra-data 오프셋 이동 반영, base64 두 문자열만 교체) → `verify`(비대상 엔트리·객체·최상위 필드 exact). 2.x 바이너리 `catalog.bin`(`--catalog` 생략 시 json 없으면 자동): 깨끗한 번들마다 인접 LE uint32 (m_Crc, m_BundleSize) 쌍이 파일 안에 정확히 1회 있어야 함(CRC 꺼진 번들은 (0, size)) → patch는 그 8바이트만 덮어씀 → verify는 대상 슬롯 밖 바이트 변경 0 |
| `unity_image.py` | Texture2D 라벨 조판·로고/패치 교체(spec `IMAGE_TEXT_INVENTORY.tsv` + `image_config.json`). 형식·크기·m_PlatformBlob 유지, 편집 픽셀이 있는 블록만 재인코딩해 제자리 splice(Switch swizzle 포함) → `--round rN` 독립 overlay build/verify/noop. 같은 spec을 쓰는 자매 타이틀은 `primary_root` + `locate`(template match). 후속 라운드는 `--spec 이전.tsv,추가.tsv`(순서대로 적용, key 중복 거부)로 이전 편집을 포함한 단독 overlay를 만들고, 아직 없는 imagegen PNG 행은 `render --skip-missing`으로 pending 처리(render_log.json). 번들이 아닌 loose `sharedassetsN.assets`+`.resS`는 외부 .resS에 splice하고(`--base` overlay에 .resS가 없으면 romfs_original에서 읽음) .assets는 바이트가 바뀔 때만 다시 쓴다. 스위즐 없는 RGBA32/RGB24는 패딩 없는 w×h×4 / w×h×3 저장이라 1×1 블록으로 다룬다(RGB24는 알파를 저장하지 않음; 스위즐된 RGB24는 RGBA32로 저장됨). `sprites <fk>`: SpriteAtlas render-data 맵으로 packed sprite 상자(top-down)·크롭을 `sprites_<fk>.tsv`로 출력. erase `col`(가로 그라데이션 띠; 전부 가려진 줄/열은 이웃 줄의 판 색을 보간), 반투명 글자는 원본 알파를 유지. spec 선택 열: `glow`(`auto` = 원본의 부드러운 발광을 측정해 단단한 코어로만 fill/bands를 맞추고 발광을 다시 그림 — 링 분석이 발광을 단단한 띠로 읽던 문제; 빈 칸이면 기존 동작이고 render_log에 `glow_hint`), `rot`(반시계 각도, `auto`/`auto:DEG` = 지우기 마스크의 최소 사각형 각도·글줄 상자), erase `ink[:#색]`(투명 위 먹 블록 속 글자를 먹 색으로 채운 뒤 조판). DXT1Crunched/DXT5Crunched 대상은 제자리 splice가 불가능해 기본 거부되고, `build --crunched-to dxt5|dxt1|rgba32`(opt-in)로 텍스처 전체를 일반 포맷으로 재인코딩해 inline 저장(m_StreamData 비움; .resS의 기존 crunch 바이트는 참조만 끊김)한다. Switch에서는 swizzle + m_PlatformBlob 재계산(블록 높이 [8:12], 크기) + m_IsPreProcessed=1, UnityPy 재디코드 premul MAE ≤ 6 게이트, verify는 변환 대상을 별도 검사(mip 있는 crunched는 거부). erase `alpha`(투명 위 육각·기울어진 태그: 마스크 밖 불투명 픽셀의 볼록 껍질 안만 RGB inpaint·알파 유지, 껍질 밖으로 삐져나온 글자는 투명, 알파 0은 채우지 않음), `fill=ink`(작거나 발광하는 글자: 원본 잉크 코어 색), `align=right`. 작은 라벨 다수는 `scripts/image/image_fx.py snapspec`(검색 상자 → 잉크 bbox·크기·색, `|`로 나눈 라벨은 잉크 run 순서로 짝지음)으로 spec 행을 일괄 생성하고, 불투명 판 위 글자 위치는 `image_fx.py segments`로 찾는다 |
| `unity_textasset_adapter.py` | TextAsset 원문을 제자리 편집하는 bulk 어댑터. 설정 `30_translation/text/textasset_table.json`의 `sources`가 파일·container 경로 정규식(AssetBundle m_Container 또는 data.unity3d ResourceManager 경로)·codec을 지정. `kag`: KAG/吉里吉里 계열 시나리오(`;` 주석, `*` 라벨, `[...]`/`@...` 명령, `【이름/꼬리】` 화자, 그 외 연속 줄 = 대사 블록 `\\n` 결합; `kag.attrs`의 명령 속성(seladd text 등)) — 키가 줄 번호가 아니라 순번(msg:k/spk:k/tag:k)이라 줄 수가 바뀌어도 재판독되며, 구조를 바꾸는 값(빈 줄, 줄 머리 `[ ; * @ 【`, 따옴표 속성의 `"`/`]`, 따옴표 없는 속성의 공백)은 거부. `json`: 필드명 허용 목록의 문자열 값을 제자리 치환(raw CRLF/TAB이 든 리터럴은 `\\n`/`\\t`로 보이고 raw로 복원, 나머지는 JSON 이스케이프 유지·검증, 저장 후 재파싱). `tsv`: 열 지정. `segments`로 notes `seg=`(한 번들에 여러 게임이 든 합본 구분). 보충 행(supp_text 클래스)은 unity_adapter로 같은 파일에 이어 적용(`--merged`). `inventory`(선택/미선택 TextAsset 목록)·`noop`(전 객체 raw-exact)·`mutation`(전 행 한글 probe→재판독). 기본은 모든 `[...]`가 태그(TOKEN)라 화면에 보이는 괄호 라벨(`[인형]` 등)을 번역할 수 없다. `textasset_table.json`에 `"bracket_tags": "主人公|主人公愛称"`처럼 태그 이름(괄호 안 정규식)만 적으면 그 이름만 태그가 되고 나머지 괄호 글자는 번역 대상이 된다(bulk_tool은 어댑터 `configure` 훅으로 읽음). kag 메시지 줄 맨 앞 `[`는 여전히 명령 줄이다 |
| `vridge_adapter.py` | VRIDGE 계열(Unity 2020.3 IL2CPP + CRIWARE) bulk 어댑터. `StreamingAssets/scrpt.cpk`의 JSON 시나리오(반복 XOR 키 `hogehoge66`, 키와 같은 바이트는 그대로 저장; `json.dumps(indent=2, ensure_ascii=False)`+CRLF로 byte-identical 재직렬화)에서 XMESS(줄을 `\n`으로 합침)·공유 화자명·MRND 선택지(`右＠` 방향 접두와 명령 꼬리는 원문 유지)·XPLACE/XBGTEXT 행을 만들고, `Switch/AssetBundles` 번들과 typetree가 제거된 `level*`/`sharedassets*`의 MonoBehaviour 일본어 문자열(`Language`는 texts/words[0]만)을 typetree 경로 키로 다룬다. 생성기가 못 만드는 클래스는 번들의 같은 클래스 node를 빌리고(donor), 그것도 없으면 길이 접두 문자열(raw#k)로 처리. 쓰기 전 객체별 raw 재직렬화 일치를 강제. `noop`(전 객체 raw-exact)·`mutation`(전 행 한글 probe 주입→재판독) 포함. CPK 재패킹은 `engines/otomate/tools/cpk.py`(암호화 @UTF 테이블 unmask→patch→re-mask) |
| `studio51_table_adapter.py` | Studio51(PinkLady 엔진, Unity 6000.x) `Studio51.Localization.Table` MonoBehaviour(typetree 제거)를 raw로 읽는 bulk 어댑터. 형식 = m_Name, 표 id, int32 개수, 개수×(키, 언어 문자열 N개), 각 문자열 int32 길이+UTF-8+4정렬; 표마다 정확히 소비·재인코딩 byte-identical을 강제. 설정(선택) `30_translation/text/studio51_table.json`(file·langs·src_col·ref_col·target_col, 기본 globalgamemanagers.assets·2·0·1·0). 셀 안 실제 개행은 manifest `\n`(notes `esc`), `Speaker` 표는 키가 조회용 일본어 이름이라 값만 번역. `noop`(전 객체 raw-exact; UnityPy가 객체 padding을 다시 배치해 파일 크기는 달라짐)·`mutation`(전 행 한글 probe→재판독·토큰 보존) 포함. 첫 사용: 낙원추방 -The Stellar Angel- (121표 5046행). 이 타이틀의 Addressables 번들은 자체 암호화(AssetBundleCryptoProvider)라 미해독 |
| `unity_l10n_adapter.py` | key/value 현지화 저장소 bulk 어댑터(설정 `30_translation/text/unity_l10n.json`, 섹션별 선택). `articy`: articy:draft `ArticyLocalizationPackage` MonoBehaviour(typetree 제거, raw = head·m_Name `loc_<package>_<lang>`·keys 목록·values 목록·tail; m_Script→MonoScript로 클래스 확인, 외부 globalgamemanagers.assets 포함)에서 src/ref/target 언어 인덱스 선택, target 값만 덮어씀. `<lang>` 인덱스는 타이틀마다 샘플 값으로 확인. `speaker_classes`를 주면 DialogueFragment raw의 캐릭터 articy id(m_Name 뒤 uint64) 단일 일치로 notes `spk=`(주입 미사용). `st`: Unity Localization StringTable(번들 typetree) `m_TableData[].m_Localized`, ref는 (SharedTableData path id, m_Id). `srt`: TextAsset SubRip 자막 cue 단위(번호·시간줄 보존, 빈 줄 금지). metadata v39(Il2CppDumper·TypeTreeGeneratorAPI 미지원)에서도 덤퍼 없이 동작. `noop`·`mutation [--limit N]`·`selftest`. 번들 교체 시 카탈로그 CRC 확인 필요(`aa_catalog.py`: 1.x json·2.x `catalog.bin`). 첫 사용: The Witch's Bakery(15,821행) |
| `msgpack_dict_adapter.py` | 언어별 폴더의 문자열 사전 파일(`<dir>/<lang>/<name>`, 예: Spike Chunsoft `StreamingAssets/Text/{ja,en,zh_CN,zh_TW}`)용 bulk 어댑터. 파일마다 자동 판별: MessagePack 사전(평문 또는 MessagePack-CSharp Lz4BlockArray ext 98: fixarray[fixext/ext8(블록 길이들), bin32 블록…]) / ZeroFormatter `Dictionary<string,string>`(첫 int32 = 파일 크기, buckets + entries hash·next·key·value). 설정 `30_translation/text/msgpack_dict.json`(dir·source·ref·slots·token): source 열을 원문, ref를 manifest `en`, `slots` 전부에 같은 한국어를 씀. 다른 슬롯에 파일이 없거나 ZF 슬롯에 키가 없으면 건너뛰고(개수 출력) msgpack 슬롯은 키를 추가. `noop`(전 언어 byte-exact 재인코딩)·`mutation`(전 행 한글 probe, 슬롯별 재판독) 포함. 첫 사용: No Sleep For Kaname Date, AI: nirvanA Initiative (2026-12-01) |
| `unity_inventory.py` | romfs `Data` 아래 모든 serialized file·번들의 Texture2D(크기·포맷)/Sprite/Font/TMP FontAsset(family·glyph 수)/TextAsset 전수 목록 TSV(Addressables container 경로 포함, 이름 기반 `text_hint`). 읽지 못한 파일은 `ERROR` 행으로 남김(UnityPy 1.25.2는 Unity 6000.0의 `globalgamemanagers.assets`·`level0`·`resources.assets`에서 실패). typetree가 제거된 loose `levelN`/`sharedassetsN`/`resources.assets`는 `ucommon.load_env`(DummyDll 생성기)로 읽고, 읽지 못한 MonoBehaviour 하나가 파일 전체를 ERROR로 만들지 않는다. `py -3.13 -I` 실행 |
| `knf2_utxt.py` | Cybird Knf2/UniScript 대사 표(`*_text_*.bytes`, magic `UTXT`) 코덱: `UTXT`+u32 version·time·body_start + BE 7비트 varint(최대 4바이트) 개수·바이트 길이 표 + `TEND` + body, 문자열 = varint 열(0=`\n`, v=TextAsset `chartable`[v-1], 1-based). 한글은 chartable 끝에 덧붙이고 표·길이 재구성. `decode`/`encode`/`noop`(byte-identical)/`mutation`(전 문자열 한글 probe, chartable TextAsset 저장·재로드·나머지 객체 raw-exact)/`setct`/`selftest`. 이름표 `knf_*_name_*.txt`는 CRLF 평문(`========` 뒤 culture 정렬 사본). 첫 사용: Ikemen Sengoku (2026-12-02) |

- typetree 생성기(TypeTreeGeneratorAPI)는 Unity 2020.3 loose 파일에서 `m_Enabled` 정렬을 빠뜨려 `m_Script`가 바이트 순서가 뒤집힌 값으로 읽힌다(뒤 문자열 정렬로 재동기화되어 재직렬화는 일치). 클래스명은 `parse_monobehaviour_head()`로 얻고, loose 파일은 `globalgamemanagers.assets`와 함께 로드해야 m_Script를 따라갈 수 있다.

```text
python -I scripts/bulk/bulk_tool.py roundtrip -p <_work/TID> --adapter engines/unity/tools/unity_adapter.py --out <새 디렉터리>
```
