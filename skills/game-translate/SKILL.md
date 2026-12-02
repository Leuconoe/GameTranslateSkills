---
name: game-translate
description: "Orchestrate a fail-closed Korean game-localization workflow across overall analysis, text analyze/translate/QA/review, conditional image analyze/translate/QA/review, integrated QA, and release. Review stages prepare emulator-ready handoffs by default and wait for user approval only when the project explicitly sets user-gate. Use when starting, resuming, or reconciling a NSW/SFC/PS1/PS2/Steam game translation project."
---

# game-translate — 게임 한글화 오케스트레이터

사용자가 합법적으로 보유한 게임의 번역 패치를 지휘한다. 원본 NSP/XCI·콘솔 키·
펌웨어는 배포 산출물에 포함하지 않는다. 타이틀별 명시적 사용자 지시가 있는 NSW
전체 컨테이너 LayeredFS 교체는 원본과 동일한 내부 멤버를 허용한다. 단계·상태·정리 규칙은
`$GT_HOME/common/pipeline-contract.json`과 `pipeline-contract.md`를 기준으로 한다.

## 토큰 낭비 방지 (최상위, 반복 관측된 낭비)

아래 낭비는 여러 배치에서 반복됐다. 코디네이터·모든 서브에이전트에 적용한다(자세히: `common/harness-performance.md`).

| 낭비 | 대신 할 것 |
|---|---|
| 타이틀마다 스크립트를 다시 씀: 미번역 slice 스크립트 사본, 타이틀별 사용자 빌드 스크립트, 스크래치패드의 즉석 커버리지·괄호 수정·리플로 스크립트 | 공용 도구만: `bulk_tool.py slice`/`gaps`/`check [--ko-punct]`/`review-apply`, 빌드는 `bulk_tool.py inject --rows <manifest>` + `gt-nsw-build`. 모자라면 공용 도구를 고치고 테스트를 붙인다 |
| 배치 중간에 전체 `check --all`·`check-all`을 반복 | 이어하기 중에는 검사하지 않는다. 타이틀 끝에 1회(병렬이면 마지막에 끝난 작업자가 1회) |
| 이어하기 실행에서 스킬·긴 문서를 다시 읽음 | `RESUME.md`와 원문 slice만 읽는다 |
| 작업자가 구간 단위(export 줄 vs n)를 잘못 읽음 | 구간은 항상 `export 줄 a-b` 또는 `n a-b`로 쓴다. 모르면 `bulk_tool.py gaps`로 확인 |
| 작업자가 다른 작업자의 파트를 고침 | 자기 범위·자기 접두어 파트만 쓴다. 남의 범위 문제는 자기 State 줄에 적고 넘긴다 |
| 병렬 모드에서 `next` 실행(남의 범위 빈칸을 가리킴) | `gaps --from <a> --to <b>`로 자기 범위만 본다 |

## 최상위 규칙: 공용 도구만 쓴다

이 규칙은 아래 모든 절과 단계 스킬보다 우선한다.

- 반복 작업은 GameTranslateSkills 공용 도구로만 한다. 에이전트가 타이틀 안에 같은 기능의 스크립트·브로커를 새로
  만들거나 다른 타이틀에서 복사해 오지 않는다. 매번 새로 만드는 비용이 가장 큰 토큰 누수였다.
  | 작업 | 공용 도구 |
  |---|---|
  | imagegen 편집 1회 (Codex → agy → Unity AI 폴백, `--providers`로 순서 지정; 이미지를 못 받은 제공자는 시도 횟수에 넣지 않음. agy는 할당량이 작아 로고에 우선 쓰고, Unity AI는 `unity ai consent set` 지출 한도 안에서만 실행. Codex·agy가 소진돼도 멈추지 말고 Unity AI로 계속) | `npm run image:codex` (`scripts/codex-imagegen.mjs`) |
  | Eden MCP 브로커·호출·입력+캡처·패치 게시 | `scripts/eden/eden_tools.py` `broker` / `call` / `step` / `publish` (eden-mcp venv python으로 실행) |
  | Eden 경로 기록·재생 (재검수 시 탐색 생략) | `eden_tools.py record` / `route` + 타이틀별 `50_test/eden/ROUTE.json` |
  | 릴리스 패키징·검증 | `npm run release:package:nsw` / `release:validate:nsw` |
  | 릴리스 노트 생성 (7항목·출시일 `*`·exFAT 자동) | `npm run release:notes` (손으로 쓰거나 다른 노트 복사 금지) |
  | 서브에이전트 브리프 | `briefs/<template>.md` + 변수만 전달 (긴 브리프 새로 작성 금지) |
  | 폰트 아틀라스·이미지·레지스트리 검증 | `npm run font:validate` / `image:validate` / `registry:check` |
  | 일괄 번역 export·재개·dupfill(화자·TM)·검사·세그먼트 TM·병합·HELD 반영·RESUME.md | `python -I scripts/bulk/bulk_tool.py <cmd> -p <_work/TID>` (엔진은 `--adapter engines/<engine>/tools/*_adapter.py`) |
  | 미번역 구간·원문 slice (타이틀별 slice 스크립트 사본은 폐기) | `bulk_tool.py gaps [--from --to]` / `slice --from <export 줄\|n:N> --count 400` + 미번역만 옵션 (`briefs/translate-continue.md`) |
  | `_titles/_manage` TSV 로그 덧붙이기 (UTF-8 BOM·CRLF·헤더 일치) | `python -I scripts/lib/tsv_log.py append <log.tsv> --header ... --rows <rows.tsv>` |
  | Unity/Utage 텍스트(TSV·시나리오 번들)·보조 클래스·TMP 폰트·il2cpp 리터럴 | `engines/unity/tools/` `utage_text.py` / `supp_text.py` / `unity_font.py` / `meta_literals.py`, bulk 어댑터 `unity_adapter.py` |
  | M2(PSB/mdf) 아카이브·PSB·텍스트·이미지 | `engines/m2-psb/tools/` `m2arc.py` / `psb.py` / `m2img.py`, bulk 어댑터 `m2_adapter.py` (키는 경로로만 전달) |
  | 타이틀 존 이동 (재분석 지점 검사·같은 볼륨 이동·레지스트리 경로/상태 갱신·registry:check) | `npm run title:move -- --titles-root <_titles> --tid <TID> --to _complete --status complete` |
  | 타이틀 현황 한 줄 요약 (번역 행·재개 지점·최신 빌드·Eden 판정·릴리스 ZIP hash8) | `npm run project:status -- --titles-root <_titles> [--zone _working]` |
  | 추출 RomFS와 nstool 목록 대조 (키 내용 출력 안 함) | `npm run nsw:romfs-verify -- --extract <dir> --listing <fstree.txt>` 또는 `--nca <nca> --keys <prod.keys>` |
  | 파일 SHA-256 캐시 (path+size+mtime) | `scripts/lib/hash-cache.mjs` / `hash_cache.py` (릴리스 패키징·검증·`eden_tools publish`가 자동 사용) |
  | 한국어 TTF 글리프 추가 (원본 glyf 바이트 보존·공통 배율) / 비트맵 글리프 렌더 (공통 배율·베이스라인) | `python -I scripts/fonts/ttf_append.py build|verify` / `scripts/fonts/glyph_render.py render`; 엔진 직렬화는 `engines/<engine>/tools/` (M2: `m2font.py`) |
- 공용 도구가 없거나 모자라면 타이틀 전용 우회 스크립트를 만들지 않는다. 공용 도구를 고치고 테스트를 붙여 커밋한 뒤 쓴다.
- 엔진 포맷 도구(아카이브·폰트·이미지 코덱)는 처음에는 타이틀 `90_tools/`에 둘 수 있다. 두 번째 타이틀에서 쓰게 되면
  복사하지 말고 `engines/<engine>/tools/`로 옮겨 공용화한다.
- 코디네이터 브리프에는 공용 도구 이름과 명령만 넘긴다. 다른 타이틀의 스크립트 경로를 복사 원본으로 주지 않는다.
- 툴 사본을 타이틀 안에 두지 않는다. 에뮬레이터 빌드·zip, Python venv·런타임, 추출 툴 배포본(hactool·nstool·
  UABEA·AssetStudio 등), 공용 스크립트 복사본은 원본 위치(워크스페이스 `_tools/`, 이 저장소)에서 경로로 실행한다.
  꼭 필요한 경우(타이틀 전용으로 패치한 빌드가 런타임 증거인 경우 등)에만 사본을 두고, 이유·원본 경로·SHA-256을
  타이틀 `HANDOFF.md`에 적는다. 그 필요가 끝나면(릴리스 후) 정리 대상이다.
- 타이틀을 옮기기 전에 그 타이틀 안으로 `cd`하지 않는다. 에이전트·세션·터미널의 현재 폴더나 열린 탐색기 창이 타이틀
  안에 있으면 `title:move`가 EPERM으로 실패한다. 실패하면 도구가 원인과 파일을 잡은 프로세스(Restart Manager)를 출력한다.

## 0. 환경과 안전

| 변수 | 의미 |
|---|---|
| `GT_HOME` | `.codex-plugin/`, `skills/`, `common/`이 함께 있는 설치 플러그인 루트 또는 Claude의 `${CLAUDE_PLUGIN_ROOT}` |
| `GT_WORKSPACE` | 게임 데이터·타이틀 작업장 루트 |
| `GT_TOOLS` | 공용 도구 폴더. 게임 산출물은 만들지 않음 |

시작 전에 다음을 읽는다.

1. `$GT_HOME/common/SAFETY.md`
2. `$GT_HOME/common/project-structure.md`
3. `$GT_HOME/common/workspace-boundary-contract.md`
4. `$GT_HOME/common/preflight-checks.md`
5. `$GT_HOME/common/pipeline-contract.md`와 `pipeline-contract.json`
6. 플랫폼 어댑터 `platforms/<platform>/PLATFORM.md`와 현재 단계 문서
7. 엔진을 식별한 뒤 `engines/<engine>/ENGINE.md`

도구를 실행하거나 재시도하기 전에는 `common/preflight-checks.md`의
**도구 호출 중복 방지**를 적용한다. 완료 결과와 실행 중인 세션을 재사용하고,
같은 실패 호출을 원인 변경 없이 반복하지 않는다.

타이틀 루트는 플랫폼 어댑터가 증명한 원본이 직접 있는 실제 폴더다(NSW는 `.nsp`/`.xci`,
Steam/PC는 실제 게임 EXE가 있는 설치 폴더). 작업물·임시 파일·staging·
런타임 증거는 그 폴더의 `_work/<프로젝트 ID>/` 아래에만 둔다. `GT_HOME`, 저장소 루트,
OS 임시 폴더, 공용 MCP 디렉터리, 임의 `title`/`output`/`temp` 폴더를 출력 경로로 쓰지
않는다. 프로젝트·플랫폼·엔진·Title ID·정책을 확정하지 못하면 변경·삭제·런타임을 하지
않고 `WARN`/`BLOCKED`와 Handoff만 기록한다.

워크스페이스 최상위도 구역이 고정되어 있다(`workspace-boundary-contract.md`의 **워크스페이스 최상위
구역**·**타이틀 폴더 중복 방지**). 루트에 파일을 쓰지 않고, `titles/`·`undefined/` 같은 비슷한 최상위
폴더나 공용 임시 폴더에 타이틀 산출물을 남기지 않으며, 타이틀 루트는 Title ID로 찾아 재사용한다.
`’`/`'` 같은 특수문자 차이로 같은 게임의 루트를 둘 만들지 않는다. 단계·세션 종료 시 루트와
`_titles/` 최상위의 새 항목을 점검한다.

도구가 만드는 export·번역 중간물·테스트 산출물/스크립트는
`$GT_HOME/common/artifact-layout-contract.md`의 class별 managed root에 두고
`90_tools/PROJECT_ARTIFACT_MANIFEST.tsv`에 artifact key, producer, reproduce command,
lifecycle, status, SHA-256을 기록한다. 기존 프로젝트는 작업 전
`npm run project:artifacts -- --project-root "<프로젝트 루트>" --init`으로 하네스를 만든다.
managed root의 미등록 파일이나 hash drift가 있으면 해당 단계는 `BLOCKED`다.
같은 작업을 다시 실행하기 전에는 반드시 `--reuse-check`로 기존 완료 산출물을 조회하고
`REUSE`면 재사용한다. 같은 내용의 사본 등록과 같은 작업의 active 중복은 하네스가 거부한다.
빌드는 canonical LayeredFS 한 벌을 원자 교체하고, 시험은 canonical ZIP을 hash로 참조해
`50_test`에 로그·캡처·receipt만 남긴다(`artifact-layout-contract.md` **반복 작업 방지**).
모든 쓰기 명령 전에는 `npm run project:boundary -- --project-root "<프로젝트 루트>"
--stage <기능> --assert-output "<output/temp/cache>"`로 각 경로를 검사한다. 하나라도 프로젝트
밖이거나 기능별 canonical root 밖이면 명령을 실행하지 않는다.

## 0.1. 타이틀 언어·지역판·기존 작업 이력 사전조사

대량 추출·번역·폰트/이미지 수정 전에
[`common/language-preflight.md`](../../common/language-preflight.md)를 적용한다. 새 프로젝트
생성 전에 이전 세션·기존/완료 타이틀의 번역 이력을 확인하고, 같은 게임이나 유사
제목의 기록이 있으면 버전·범위·상태·결과물 및 이번 대상과의 관계를 먼저 알린다.
같은 게임은 기존 결과 재사용/차이 작업을 기본으로 하며 전체 재번역을 자동 시작하지
않는다. 공식
스토어·개발사/배급사 자료에서 UI·자막·음성 언어와 동일 게임의 지역판 관계를 조사하고,
보유 입력/업데이트의 최소 메타데이터와 교차 확인한다. 공식 한국어 지원판이 있으면
먼저 사용자에게 안내하고, 기존 지시 또는 확인된 보완 범위에 맞춰 분기한다.
한국어 사용 안내로 목적이 충족되면 번역 브랜치를 자동 시작하지 않는다. 재개/개별 단계
호출도 조사 누락·입력 변경을 점검하며 유효한 기존 근거는 재사용한다.

## 1. 실제 단계 흐름

| 순서 | 단계 | 스킬 | 완료 상태 |
|---:|---|---|---|
| 0 | 기존 번역 이력·공식 언어·지역판 조사 및 작업 범위 결정 | `gt-analyze` / 공통 preflight | 조사 근거·분기 기록 |
| 1 | 원본 부팅 검증(공식 한국어판 없음 확인 뒤, 추출 직전: Eden, 실패 시 Ryubing; 둘 다 실패하면 `blocked`로 두고 추출·번역하지 않음) → 공통 파일·엔진·언어 슬롯 분석 | `gt-analyze` | `50_test/BASE_BOOT_CHECK.md`, `project_status=analyzed` |
| 2 | 텍스트 대상·왕복 계약 분석 | `gt-text-analyze` | text `analyzed` |
| 3 | 텍스트 번역·용어집 누적 | `gt-text-translate` | text `translated` |
| 4 | 텍스트·폰트 기술 QA·후보 생성 | `gt-text-qa` | text `qa_ready`, `font_status=verified` |
| 5 | 텍스트 검수 handoff·에뮬레이터 준비 | `gt-text-review` | text `review_ready` |
| 6 | 이미지 대상·atlas 계약 분석 | `gt-image-analyze` | image `analyzed` |
| 7 | 이미지·텍스처 번역 | `gt-image-translate` | image `translated` |
| 8 | 이미지 기술 QA·주입 후보 생성 | `gt-image-qa` | image `qa_ready` |
| 9 | 이미지 비교·검수 handoff | `gt-image-review` | image `review_ready` |
| 10 | 텍스트·폰트·이미지 통합 빌드·실행 QA | `gt-qa` | `qa_status=passed` |
| 11 | 플랫폼 배포 패키징 | `gt-release` | `release_status=released` |

번역이 필요한 것으로 결정된 경우의 기본 실행 순서는 표와 같으며, 공통 분석 뒤
텍스트 브랜치를 먼저 끝내 이미지 안의
문자에 glossary·STYLE을 공급한다. 프로젝트가 읽기 전용 병렬 분석을 허용해도 같은
manifest·번역표·staging을 동시에 쓰지 않는다.

### 여러 타이틀 병렬 오케스트레이션 (사용자가 요청한 경우)

- 서브에이전트 1개 = 타이틀 1개. 같은 타이틀에 두 에이전트를 동시에 배정하지 않는다. 동시 개수는
  사용자가 정한 수를 따른다.
- 병렬·일괄 실행 전에 `common/harness-performance.md`를 따른다: 번역 전 말투·보류·추출 범위 고정, 준비/번역
  에이전트 분리, 시리즈 공유 TM, `.owner` 소유권, 단계별 체크포인트, 파일 브리프와 짧은 보고, 무거운 단계 동시 2개 이하.
- 브리프에는 타이틀 경로(경계), 엔진, 단계 스킬, 완료된 다른 타이틀의 도구 경로(읽기 전용 참고),
  산출물 목록, 금지 사항(에뮬레이터·git·삭제·레지스트리/AGENTS/메모리 수정 금지)을 넣는다.
- `GAME_REGISTRY.tsv`·메모리는 코디네이터만 갱신한다. 완료 보고를 받으면 핵심 수치(행 수, manifest 해시,
  재추출 불일치 수)를 직접 재확인한 뒤 반영하고, 빈자리에 다음 타이틀·다음 단계를 배정한다.
- 타이틀 폴더 이동·이름 변경·삭제·구역 변경(`_waitng`→`_working`→`_complete`) 뒤에는 같은 턴에 레지스트리
  행을 고치고 `npm run registry:check -- --titles-root <titles root>`가 0 error인지 확인한다
  (상태값 규약: `platforms/nsw/PLATFORM.md` "status 상태값과 폴더 구역").
- 진행 확인은 에이전트 transcript가 아니라 타이틀 산출물(파트 파일 행 수·갱신 시각)로 한다.
- 이어하기 번역 에이전트의 브리프에는 `30_translation/RESUME.md` 경로와 담당 구간만 넣는다. 스킬 재독·
  파트별 검증·WORK_LOG 추가를 지시하지 않는다(`common/glossary-rules.md` "일괄 번역 이어하기 하네스").
- 서브에이전트 하네스는 새 `.md` 보고서 파일(예: `30_translation/ANALYSIS.md`) 생성을 막을 수 있다. 에이전트는 막히면
  같은 내용을 `WORK_LOG.md`와 완료 보고에 넣고, 코디네이터가 보고를 받아 해당 `.md`를 만든다. 산출물 누락으로 단계를
  멈추지 않는다.
- 세션이 끊기거나 에이전트가 강제 종료된 뒤 재개할 때는, 병합 전에 진행 중이던 파트 파일·tmp 파일을 검사한다
  (전부 NUL 바이트, 중간에서 잘린 줄, 행 수 부족). 손상본은 `superseded/`로 옮기고 해당 파트만 다시 생성하며,
  남은 `*.tmp.*`도 같은 곳으로 옮긴다. `PROJECT.md` 상태 필드는 재개 시점 실제 산출물 기준으로 고친다.
- 브리프의 경로가 실제 프로젝트와 다르면(예: `_working`에 빈 껍데기 폴더만 있고 본체는 다른 곳)
  에이전트는 실제 위치를 보고하고, 코디네이터는 레지스트리와 폴더 위치를 하나로 정리한다.
- 보류(HELD) 행은 `gt-text-translate`의 "보류 후 2회 재검토"를 마친 뒤 확정한다. 1차는 새 작업자가
  행 단위로 재판정하고, 2차는 코디네이터가 원문으로 직접 확인한다. 확정한 뒤 사용자에게 알리고,
  `gt-text-translate`의 HELD 인계 절차를 따른다(사용자가 돌려준 번역은 6번 "사용자 번역 재검수"와 7번 "사용자 번역 윤문" 후 반영). 보류가 있어도 **멈추지 않는다**: 상태값을
  `translated_with_held`로 바꾸고 해당 타이틀의 다음 단계와 다음 게임 번역을 바로 배정한다.
  사용자가 보류 행 번역을 돌려주면 그때 `import-held`로 병합하고 재검증·재패키징한다.
- 사용자 결정이 필요한 선택지(용어·호칭·로고 유지 여부 등)는 권장안을 바로 적용하고 기록한 뒤
  진행한다. 사용자는 나중에 바꿀 수 있다.

## 2. 검수·사용자 대기 정책

`text-review`와 `image-review`의 “검수”는 기술 QA 결과, 전체 시트, 비교 자료, hash,
canonical staging, handoff를 만들어 다음 단계가 실행 가능하게 준비하는 뜻이다.

- 기본 `text_review_policy=prepare-only`, `image_review_policy=prepare-only`: 산출물을
  완성하고 `review_ready`로 자동 진행한다. 사용자 허락을 묻거나 대기하지 않는다.
- 프로젝트에 `text_review_policy=user-gate` 또는 `image_review_policy=user-gate`가
  명시된 경우에만 해당 시트를 제출하고 사용자의 명시적 완료를 기다린다.
- `review_ready`는 사용자 승인·`PASS (runtime)`·릴리스 완료가 아니다.
- 사용자가 나중에 수정안을 제공하면 해당 행/이미지만 branch QA부터 다시 실행한다.

`runtime_policy`는 review policy와 별개다. `static-first`에서는 사용자의 명시적 실행
요청 전까지 bench와 `PENDING_RUNTIME`만 기록한다. 이 정책은 중간 실행 빈도만 조절하며,
릴리스 전 공식 배포용 릴리즈 에뮬레이터의 non-MCP 직접 실행을 생략하지 않는다.

## 3. 이미지 범위

- `image_scope=pending`이면 이미지 단계를 생략하지 않는다.
- `gt-image-analyze`가 전수 inventory·시각/metadata 근거를 남긴 뒤 `required` 또는
  `N/A`로 확정한다.
- `required`면 이미지 4단계를 모두 실행한다. `N/A`면 계획·가짜 이미지·검수 행을 만들지
  않고 `image_status=skipped`, 0건 근거, 생략 사유를 기록한 뒤 `gt-qa`로 이동한다.
- `N/A`여도 통합 QA에서 원본 이미지·atlas가 정상 표시되는지는 확인한다.

## 4. 공통 preflight와 상태

각 단계를 직접 호출할 때도 `PROJECT.md`, `WORK_LOG.md`, `HANDOFF.md`, 입력 manifest·
출력 경로의 수정 시각/크기/SHA-256/`git status`를 읽는다. 정책 필수값은
`batch_size`, `glossary_path`, `runtime_policy`, `runtime_authorization`,
플랫폼별 `basic_test_backend`와 `mcp_session_scope`(NSW는 `eden-mcp`/`one-per-title`,
Steam/PC는 `direct-native`/`none`),
`final_qa_runtime=official-distribution-release`, `final_qa_mcp_allowed=false`,
`target_language_slot`, `image_scope`, `image_model=provider-selected`,
`image_quality=provider-managed`, `image_input_fidelity=provider-managed`,
`text_review_policy`, `image_review_policy`,
`text_review_approval`, `image_review_approval`, `font_status`, `release_contract`다.

행 상태, 브랜치 상태, QA 상태, 사용자 승인, 런타임 상태, 릴리스 상태를 한 값으로 합치지
않는다. `qa_ready ≠ review_ready ≠ user-approved ≠ PASS (runtime) ≠ released`다.

문서·manifest·세션·파일 해시가 충돌하면 추측하지 않는다. `HANDOFF.md`에 append-only로
관찰·영향·결정·증거·상태를 기록하고 현재 branch를 `blocked`로 유지한다.

## 5. 폰트와 런타임 안전 게이트

`gt-text-qa`는 `$GT_HOME/common/font-atlas-contract.md`에 따라 전체 가시 코드포인트,
실제 font consumer/fallback, glyph ID·atlas rect·UV 원점·padding·bearing·advance·
baseline·line metrics, 기존 glyph 보존, 왕복 추출, render probe를 증명한다. 이 증거가
없거나 `font_status=verified`가 아니면 text review-ready나 통합 QA로 진행하지 않는다.

`gt-qa`는 깨끗한 원본에서 한 번만 통합한다. NSW 기본 smoke는 Eden-MCP의 단일 title 세션을
재사용하고, Steam/PC는 설치 게임의 `direct-native` smoke를 사용하지만 어느 쪽도 그 결과를
최종 PASS로 쓰지 않는다. 최종 QA는 플랫폼 allowlist의 공식 배포 릴리즈/설치본을 MCP 없이
직접 실행하고 입력 경로·project/Title ID·active mod 전수 hash·
binary/build hash·화면 전이·로그/캡처를 `RELEASE_RUNTIME_QA.json`에 귀속한다. 로더 생존·
종료 코드·패치 적용 로그만으로 PASS하지 않는다.

이미지 branch는 `$GT_HOME/common/image-translation-contract.md`를 적용한다. 에이전트가
만든 raster 후보는 API 키 없는 `$imagegen` 내장 `image_gen.imagegen`을 같은 byte-exact
reference·prompt로 최소 3회 독립 호출한 schema 3 receipt(canvas-size-only 정규화 schema 4 또는
best-of-3 alpha mask composition schema 5 포함)와 정확히 하나의 합격 선택 후보가
있어야 하고,
`IMAGE_GENERATION_MANIFEST.tsv`에 대해 `validate-image-translation.mjs`가 source/reference
비덮어쓰기, 원문 완전 제거와 no-overlay, 원어의 서체 인상·색·외곽선·질감·재질·광원·
자간/baseline·분위기, anchor/atlas rect·canvas/format, 선언된 alpha policy, edit region 밖
decoded RGBA diff 0을 증명해야 한다. 내장 surface가 노출하지 않는 모델/quality를 주장하거나
API/CLI, Python/Pillow/OpenCV/임의 스크립트 raster 생성물, 검증기 `Issues: 0`이 없는 후보는
이미지 번역·QA 완료로 승격하지 않는다. 합격 후보가 없으면 `hold-for-imagegen-review`로 멈춘다.

## 6. 세션·중복 파일 방지

NSW 기본 smoke는 Eden-MCP다. Eden-MCP와 Ryubing-MCP는 프로젝트당
`50_test/eden/SESSION.json`과 `ARTIFACT_MANIFEST.tsv` 하나를 공유한다. 실행 전에 양쪽
capability와 같은 Title ID의 remote session 목록/status를 조회한다.

- 같은 session key면 새 세션을 만들지 않고 재사용한다.
- 양쪽을 합쳐 active/pending 세션이 둘 이상이면 `BLOCKED`다. Ryubing이나 두 번째 generation은
  구체적 예외 사유와 이전 exact close 증거가 있을 때만 허용한다.
- `pending` 상태에서 create를 재호출하지 않는다. remote를 재조회하고 `BLOCKED`로 조정한다.
- 이전 `last_session_id`가 있으면 exact remote close와 local `close` 기록을 먼저 증명하고,
  새 prepare에는 `--previous-session-id <동일 ID>`를 전달한다.
- 세션·런 폴더, timestamp/session/copy 파일, 다른 Title ID의 staging·로그를 만들지 않는다.
- create/launch 실패 후 status 재조회 전 재호출하지 않는다. 종료 시 현재 ID만 close한다.
- 동일 `artifact_key`·canonical path가 있으면 hash를 비교해 재사용/원자 교체하고 복사본을
  만들지 않는다.

`qa-session` guard는 원격 MCP 세션을 직접 삭제하지 않는다. remote close 성공을 확인한 뒤에만
local `--action close --remote-closed`를 실행한다. 소유권을 증명할 수 없는 세션은 삭제하지
않고 `BLOCKED`다.

## 7. PDCA와 재개

- **Plan**: 단계 입력 범위·정책·완료 기준·artifact key를 `PROJECT.md`에 기록
- **Do**: 해당 스킬 실행. 번역 manifest는 단일 메인 에이전트가 직렬 갱신
- **Check**: 전수 구조·hash·왕복·폰트/이미지/런타임 증거를 완료 기준과 대조
- **Act**: 실패한 배치·행·폰트 asset·이미지만 깨끗한 원본에서 재작업하고 해당 branch부터 반복
- **Handoff**: 문서 drift·우회·미해결 제한·세션 문제를 즉시 append-only 기록

재개 시 `PROJECT.md`의 마지막 미완료 단계와 실제 manifest/hash를 다시 읽는다. 완료된
단계를 의도 없이 전체 재실행하거나, 이전 candidate·이전 세션을 새 산출물로 복제하지 않는다.

## 8. 작업장·타이틀 정리

정리는 `tmp` glob 삭제가 아니다. `$GT_HOME/common/cleanup-contract.md`와 다음 스킬을
사용한다.

- `gt-project-cleanup`: 하나의 타이틀 `_work/<ID>`에 대해 Handoff·manifest·세션·참조를
  추론하고 `PROJECT_ARTIFACT_MANIFEST.tsv`의 lifecycle을 대조해 `CLEANUP_PLAN.json`과
  `CLEANUP_INSTRUCTIONS.md` 생성
- `gt-workspace-cleanup`: 작업장 루트의 타이틀 중복·미등록 폴더·세션 잔재를 Handoff와
  프로젝트 상태로 대조해 외부 보고서/계획 생성

기본은 이동·삭제하지 않는다. `approved=true`인 exact 파일과 현재 plan SHA-256을 명시한
`--apply --plan`은 후보를 cleanup archive로 옮길 뿐 영구 삭제하지 않는다. 이어서 모든
아카이브 파일과 root/project·Handoff·세션·문서 해시를 다시 검사한
`CLEANUP_ARCHIVE_REVIEW.md`를 사용자에게 상세히 보고하고 그 turn을 종료한다.

휴지통 이동은 사용자가 보고 이후 별도 요청으로 명시적으로 승인한 경우에만
`TRASH_PLAN.json`의 보고·사용자·항목별 승인과 현재 SHA-256을 기록해
`--trash --user-confirmed-trash`로 아카이브 exact 파일에 수행한다. 운영체제 휴지통이
지원되지 않거나 실패하면 영구 삭제로 폴백하지 않고 `BLOCKED`로 중단한다. 보고 이후
상태가 바뀌면 `--review-archive`로 재검토하고 모든 승인을 초기화한다. active 세션·보존
anchor·link/reparse point·계획 밖 경로는 항상 거부한다.
`canonical`·`evidence` 아티팩트는 보존하고, hash가 일치하는 `reproducible`·`disposable`
exact 파일만 승인 후보로 삼는다. 미등록 managed-root 파일은 자동 삭제하지 않는다.

## 9. 신규 프로젝트·완료

작업을 시작하거나 재개할 때 `_titles/` 아래 타이틀 루트가 `_working` 밖(`_waitng`·`_hold`·
`_titles` 바로 아래 등)에 있으면, 파일을 쓰기 전에 루트 전체를 `_titles/_working/`으로 옮긴다.
작업을 끝내면 릴리스 완료는 `_complete`, 보류·차단은 `_hold`로 옮긴다. 이동 전 확인과 기록 방법은
`workspace-boundary-contract.md`의 **타이틀 상태 폴더와 `_working` 이동**을 따른다. Steam/PC 설치
폴더는 옮기지 않는다.

신규 프로젝트는 플랫폼 어댑터가 지정한 생성 명령을 사용한다. NSW는 실제 NSP/XCI 보유
폴더(`_working`으로 옮긴 뒤) 아래 `project:new -- --game-folder _working/<타이틀 폴더>`, Steam/PC는
실제 게임 EXE가 있는 설치 폴더 아래 `project:new:steam`으로 생성한다. 수동 generic `title` 폴더를
만들지 않는다.

완료는 `gt-qa`의 bench와 공식 배포 릴리즈 non-MCP runtime receipt, 별도 hardware 상태,
`gt-release`의 exact package 계약이 모두 충족될 때만 선언한다. 릴리스 후에도
`gt-project-cleanup`으로 정리 계획을
생성하고, Handoff·manifest·QA·release anchor를 보존한다.

## 10. 빌드·패치 생성 요청의 의미

사용자가 **“빌드 생성”** 또는 **“패치 생성”**이라고 요청하면 이를 중간 staging이나
진단 후보 생성으로 해석하지 않는다. 플랫폼 어댑터의 canonical 배포 패키지를 생성하는
요청으로 라우팅한다. NSW에서는 전담 `gt-nsw-build`와 `platforms/nsw/release.md`를 적용하여
`40_build/layeredfs/<BASE_TITLE_ID>/romfs/`와 선택적 `exefs/main`의 검증된 패치 파일을 입력하고,
`<타이틀 루트>/_release/<한국어 제목> - <BASE_TITLE_ID> - <패치 버전>.zip`(`_work/` 옆 `_release/`, 대표 캡처는 `_release/screenshots/`) 안에
`atmosphere/contents/<BASE_TITLE_ID>/romfs/<패치파일>` 및 선택적 `atmosphere/contents/<BASE_TITLE_ID>/exefs/main` 구조를 만든다. ZIP은 SD 카드 루트에 풀어 덮어쓴다. 별도 Python 적용기, `*.gldelta`,
버전/candidate 하위 폴더, Title ID 없는 게임명 ZIP은 허용하지 않는다(기본 이름은
`<한국어 제목> - <BASE_TITLE_ID> - <패치 버전>.zip`, 한국어 제목을 정할 수 없으면 fail closed). 릴리스 완료 게이트가 아직
충족되지 않았다면 같은 canonical 형식의 `review_candidate`로 만들 수 있지만 경로·이름·
ZIP root 계약은 완화하지 않고 `release_status`도 `released`로 올리지 않는다. 정식 릴리스
요청이면 `gt-nsw-build`가 검증한 canonical ZIP을 `gt-release`로 인계해 나머지 QA·문서·
상태 게이트를 수행한다.

Steam/PC에서 같은 표현은 `platforms/steam/release.md`의 canonical package 생성으로
라우팅한다. 입력은 재배포 원장이 검증한 `40_build/overlay/`, 출력은
`<설치 루트>/_release/<한국어 제목> - <project-id> - <패치 버전>.zip`, ZIP root는 `patch/`다. 다음 공용 명령을 사용하며 원본
게임 assembly/asset/archive/executable은 패키징하지 않는다.

```text
npm run release:package:steam -- --project-root "<install-root>/_work/<steam-APP_ID|pc-slug>"
npm run release:validate:steam -- --project-root "<install-root>/_work/<steam-APP_ID|pc-slug>"
```
