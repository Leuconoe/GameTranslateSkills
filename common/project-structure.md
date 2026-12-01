# 프로젝트 구조와 작업 규율 (공통)

> 출처: 실전 한글화 작업 노하우에서 일반화 이식 (2026-08)

플랫폼·엔진과 무관하게 모든 게임 번역 프로젝트에 적용하는 격리·구조·동시 작업·커밋 규칙이다.

## 1. 프로젝트 격리 원칙

정확한 경계와 기능별 write root는
[`workspace-boundary-contract.md`](workspace-boundary-contract.md)를 적용하고, 파일 생성 전
`project:boundary --stage <stage> --assert-output <path>`로 모든 output/temp/cache 경로를
검증한다.

- 프로젝트의 식별자는 플랫폼별 고유 ID(예: NSW의 베이스 Title ID)다. 생성물은 반드시 `<릴리스 폴더>/_work/<프로젝트 ID>/` 아래에만 둔다.
- 실제 타이틀 루트는 플랫폼 원본이 직접 존재하는 폴더로 확정한다. NSW는 `.nsp`/`.xci`,
  Steam/PC는 실제 게임 EXE와 배포 build 증거가 있는 설치 폴더다. 컨테이너 안에 원본 없는
  `title`·`game`·`output` 폴더를 새로 만들지 않고 실제 원본 폴더의
  `_work/<프로젝트 ID>/`를 canonical로 사용한다.
- 워크스페이스 루트는 항상 깨끗하게 유지한다. 추출물, 참고 자료, 번역 배치, 빌드, 시험 증거, 보고서, 로그, 캐시, 임시 파일 — 모든 타이틀별 작업물은 해당 타이틀의 `_work/<프로젝트 ID>/` 하위에 생성한다. 도구가 현재 디렉터리·OS 임시 폴더·공용 MCP 작업 디렉터리에 기본 출력하면 실행 전에 프로젝트 내부 단계별 폴더나 `90_tools/tmp-<purpose>`로 출력 경로를 명시한다.
- 워크스페이스 루트나 타이틀 루트에 `data`, `output`, `temp`, `romfs` 같은 공용 작업 폴더를 만들지 않는다.
- 작업 중 생성되는 임시 파일·중간 아티팩트·도구 출력은 `$GT_TOOLS`, 저장소 루트, `%TEMP%`, MCP 서버의 현재 디렉터리에 만들지 않는다. 반드시 현재 타이틀의 `_work/<프로젝트 ID>/` 아래에 생성한다.
- 삭제 가능한 임시 항목은 `tmp-<단계>-<목적>`, `tmp_<단계>_<목적>` 또는 파일명 끝의 `.tmp` 규칙으로 이름을 붙인다. 최종 manifest·보고서·릴리스·QA 증거에는 `tmp` 이름을 사용하지 않는다.
- 같은 게임이라도 프로젝트 ID, 이식 방식, 지역, 엔진이 다르면 **별도 프로젝트**다. 한 릴리스 폴더에 이식판과 네이티브판이 함께 있으면 각각 `_work`를 만든다.
- 다른 프로젝트의 추출물, 번역표, 폰트, 아틀라스, 패치 폴더를 복사해서 시작하지 않는다. **다른 게임에서 성공한 주입 방식·언어 슬롯·폰트 이름을 새 게임에 그대로 적용하지 않는다.**
- 원본 패키지는 릴리스 폴더에 유지하고, 추출 이후의 결과만 `_work`에 둔다. 임시 파일과 도구 캐시도 프로젝트의 `90_tools` 또는 해당 단계 폴더 아래에 만든다.
- 공용 실행 도구는 워크스페이스 공용 폴더(`$GT_TOOLS`)에만 두고, 도구가 게임 산출물을 그 안에 만들지 않게 한다.

### 경로 취급 주의

- 폴더명에 대괄호가 있으면 셸이 wildcard로 해석할 수 있다. 경로 인자는 literal 경로 지정(-LiteralPath 등) 또는 프로젝트 ID로 확정한 절대 경로를 사용한다.
- 유사한 폴더가 여러 개일 때 접두 일치나 부분 glob으로 프로젝트를 고르지 않는다. 전체 폴더명과 프로젝트 ID를 literal로 지정한다.
- 터미널 인코딩 문제로 폴더명이 깨져 보여도 경로가 바뀐 것으로 단정하지 말고 절대 경로·파일 해시로 재확인한다.
- 폴더 rename 뒤에는 `PROJECT.md`, 인벤토리, manifest, 보고서의 경로를 새 이름으로 다시 대조한다.

## 2. 표준 폴더 구조

```text
<타이틀 루트>/_release/    릴리스 폴더(프로젝트 밖, `_work/` 옆): `<한국어 제목> - <ID> - <패치 버전>.zip` / RELEASE_NOTES.md /
                           INSTALL.md / SHA256SUMS.txt / RELEASE_PACKAGE.json / screenshots/NN_<what>.png / superseded/
_work/<프로젝트 ID>/
  PROJECT.md               타이틀·버전·엔진·정책
  WORK_LOG.md              명령·오류·검증의 단일 작업 로그
  00_source/               원본 인벤토리 (SOURCE_INVENTORY.tsv: 크기·SHA-256)
  10_extract/              추출물 (romfs_original 등, 읽기 전용 취급) / decompiled
    exports/               추출기·엔진 export (`source-export`)
  20_reference/            읽기 전용 참고 자료 (외부 패치, 폰트, 문서)
  30_translation/          ANALYSIS.md (공통 분석: 엔진·언어 슬롯·번역 대상 분류·재현 명령)
                           text(manifest, glossary, STYLE, batches, reports, reviews, font QA)
                           image_translation(IMAGE_GENERATION_MANIFEST.tsv, reference,
                             for_translation, prompts, receipts, probes, reports)
                           text(glossary, manifest, batches, reports) / image_translation
    exports/source/        번역 입력용 export (`translation-source`)
    exports/translated/    번역 완료 export (`translation-output`)
  40_build/                staging / 패치 트리 / BUILD_MANIFEST.tsv
  50_test/                 TEST_LOG.md / screenshots / logs / emucap(선택적 원장·증거)
                           eden/SESSION.json / ARTIFACT_MANIFEST.tsv (양쪽 MCP 공유, 각각 1개)
                           RELEASE_RUNTIME_QA.json / release-runtime/ACTIVE_MOD_MANIFEST.tsv
    artifacts/             덤프·probe·비교 결과 (`test-artifact`)
  90_tools/                게임별 scripts / environment / cleanup-archive(정리 복구 영역)
    PROJECT_ARTIFACT_MANIFEST.tsv  export·중간물·테스트 도구의 소유권·수명·hash 원장
    scripts/test/          타이틀별 테스트 스크립트 (`test-script`)
    work/<stage>/          extract/translation/build/test 중간물·cache
```

- `20_reference`는 읽기 전용 원본과 재조립 정보만. 직접 수정하는 이미지는 `30_translation/.../for_translation`에만.
- export·번역 중간물·테스트 산출물/스크립트는
  [`artifact-layout-contract.md`](artifact-layout-contract.md)의 class별 managed root와
  `90_tools/PROJECT_ARTIFACT_MANIFEST.tsv`에 함께 등록한다. `canonical`·`evidence`는 보존하고,
  검증된 `reproducible`·`disposable`만 cleanup 후보가 된다. managed root의 미등록 파일은
  이름과 무관하게 `BLOCKED`다.
- 실패한 빌드·조사용 출력물을 최종 패치 트리에 섞지 않는다.
- `PROJECT.md`에는 이미지 범위 정책 `image_scope`를 처음에는 `pending`으로 두고, 전체
  inventory 후 `required` 또는 `N/A`로 확정한다. `N/A`인 프로젝트는 `ANALYSIS.md`에 0건
  inventory와 판정 근거를 남긴 뒤 이미지 브랜치 네 단계를 생략하고 QA로 진행할 수 있다.
  이 생략은 이미지 표시 자체의 QA를 면제하지 않는다.
- 번역 기준 데이터는 `30_translation/text/translation_manifest.tsv`이며 최소 스키마는 `id, source_file, source_key, 원문, (참고 언어), target_ko, status, notes`. 상태값은 `new / translated / reviewed / injected / device_verified / blocked`로 통일한다.
- 용어집의 canonical 경로는 `30_translation/text/glossary.tsv`다. 프로젝트 문서·스크립트·검수 시트에서 대문자 `GLOSSARY.tsv`나 다른 상대 경로를 새로 참조하지 않는다.
- 텍스트 QA의 canonical 폰트 산출물은 `30_translation/text/FONT_COVERAGE.tsv`,
  `FONT_ATLAS_MANIFEST.tsv`, `FONT_ATLAS_QA_REPORT.md`다. glyph table·atlas·metrics가
  서로 다른 staging에 있으면 후보를 만들지 않는다.
- 이미지 번역의 canonical provenance는
  `30_translation/image_translation/IMAGE_GENERATION_MANIFEST.tsv` 하나다. `$imagegen`의
  exact prompt는 `prompts/`, 내장 `image_gen.imagegen`의 best-of-3 edit receipt는
  `receipts/`, 모든 독립 출력은 `for_translation/attempts/`, 동일 decoder의
  source/candidate RGBA8 probe는 `probes/`에 둔다. 원문 제거와
  no-overlay, 원본 서체·색·외곽선·질감·광원·간격 및 원본/reference/candidate와 이 증거의
  현재 hash를 `common/image-translation-contract.md`로 검증하지 않은 후보는 사용하지 않는다.
- 행 번호가 아닌 **안정적인 키·리소스 ID·오프셋 조합**으로 원문과 번역을 연결한다.

### Canonical 생성·세션 재사용 게이트

- 생성 전 `artifact_key=<프로젝트 ID>/<단계>/<logical_name>`와 canonical 경로를 먼저
  예약한다. 같은 키·같은 해시면 기존 파일을 재사용하고, 다른 경로의 중복 파일이나
  `-1`·`(1)`·날짜·세션 ID 복사본을 만들지 않는다.
- 기존 canonical 파일을 갱신할 때는 같은 디렉터리의 `tmp-*` 파일에 완성·검증 후 원자적
  rename/replace한다. 중간 파일은 프로젝트 `_work` 밖에 만들지 않는다.
- NSW 기본 smoke QA는 `common/qa-session-rules.md`를 따른다. 경로 이름과 관계없이
  Eden-MCP/Ryubing-MCP가 `50_test/eden/SESSION.json`과 `ARTIFACT_MANIFEST.tsv`를 공유하며,
  양쪽 inventory를 합쳐 타이틀당 live 세션을 최대 하나만 유지한다. 기본은 Eden을 재사용하고
  Ryubing 또는 두 번째 세션에는 구체적 예외 사유와 이전 exact close 증거가 필요하다.
- `project:qa-session`은 이 local guard만 갱신한다. remote close 성공을 확인하지 않은
  상태에서 local `closed`로 바꾸지 않으며, 소유권을 증명할 수 없는 세션은 `BLOCKED`로 둔다.
- 최종 QA는 MCP 원장과 분리한다. 공식 사이트 배포 릴리즈 바이너리를 직접 실행하고
  `50_test/RELEASE_RUNTIME_QA.json`을 `common/release-runtime-contract.md`로 검증한다.

### 단계 실행 정책과 경고 게이트

- 각 프로젝트의 `PROJECT.md`에는 `batch_size`(공통 기본값 80), `runtime_policy`(`static-first` 기본),
  `target_language_slot`, `image_scope`(`pending` → `required` 또는 `N/A`),
  `image_model=provider-selected`, `image_quality=provider-managed`,
  `image_input_fidelity=provider-managed`,
  `text_review_policy`, `image_review_policy`, 해당 approval 필드, 플랫폼별 `basic_test_backend`
  (NSW `eden-mcp`, Steam/PC `direct-native`)와 `mcp_session_scope`(각각 `one-per-title`, `none`),
  `final_qa_runtime=official-distribution-release`,
  `final_qa_mcp_allowed=false`, `release_contract`를 기록한다.
  80행이 아닌 배치는 근거가 있는 명시적 타이틀별 override로만 허용한다.
- 단계별 스킬을 직접 호출하는 경우에도 [`preflight-checks.md`](preflight-checks.md)를 먼저 읽는다.
  문서 간 숫자·경로·상태·승인 조건이 충돌하면 추측하지 않고 `WARN`/`BLOCKED`를 기록하며,
  `HANDOFF.md`에 불일치를 append-only로 남긴다.
- 정적/bench PASS, MCP smoke PASS, 공식 배포 릴리즈 런타임 PASS, 실기 PASS, 사용자 승인,
  릴리스 완료는 서로 다른 상태다.
  `qa_ready`, `review_ready`, `user-approved`, `PASS (runtime)`도 서로 대체하지 않는다.
  한 상태를 다른 상태의 증거로 승격하지 않는다.

### Handoff 기반 정리·완료 후 청결화 게이트

1. `PROJECT.md`가 `released` 또는 사용자가 지정한 완료 상태인지 확인하고, 실행 중인 도구·에뮬레이터가 정리 대상 파일을 사용하지 않는지 확인한다. MCP를 사용했다면 양쪽 inventory, exact remote close, `SESSION.json=closed`, 마지막 ID 귀속을 확인한다.
2. `gt-project-cleanup` 또는 `npm run project:cleanup -- --project-root "<타이틀 루트>/_work/<프로젝트 ID>"`로 Handoff·PROJECT·WORK_LOG·manifest·QA·release 참조를 추론해 `CLEANUP_PLAN.json`과 `CLEANUP_INSTRUCTIONS.md`를 생성한다.
3. `tmp` 이름은 후보 근거 중 하나일 뿐이다. open Handoff evidence, canonical manifest, 현재/소유권 불명 세션, 링크/reparse point, 활성 staging·릴리스·QA 증거는 보존하거나 `BLOCKED`로 둔다.
4. 지시서의 exact 파일만 `approved=true`로 표시하고 계획 SHA-256을 확인한 뒤 `--apply --plan`으로 `90_tools/cleanup-archive/<transaction>/`에 이동한다. 계획 밖 경로·glob·워크스페이스 전체 재귀 삭제·프로세스 이름 기반 세션 종료는 금지한다.
5. `ARCHIVE_MANIFEST.json`의 모든 파일과 원래 위치, Handoff·세션·문서 해시·보존 anchor·남은 후보를 처음부터 다시 검사한다. `CLEANUP_ARCHIVE_REVIEW.md`의 전수 목록·해시·차단 항목·복원 방법·영구 삭제 0건을 사용자에게 상세히 보고하고 같은 turn에서 멈춘다.
6. 이후 사용자가 별도 요청으로 휴지통 이동을 승인한 경우에만 `TRASH_PLAN.json`의 보고·사용자·항목별 승인을 기록하고 현재 SHA-256과 `--trash --user-confirmed-trash`를 사용한다. 상태가 달라졌으면 `--review-archive`로 재검토하고 승인을 초기화한다.
7. 휴지통 이동 후 `TRASH_RECEIPT.json`, backend·원래 아카이브 경로·개수·시각·해시·복구 지침을 `WORK_LOG.md`에 기록하고 플랫폼 구조 검증(NSW `project:validate -- --strict`, Steam/PC `project:validate:steam -- --strict`)을 실행한다. 휴지통 실패 시 영구 삭제로 폴백하지 않는다. 최종 릴리스·로그·QA·폰트·cleanup evidence는 삭제하지 않는다.

### 실행 환경

- 공통 핵심 의존성은 `$GT_TOOLS/requirements.txt`와 `$GT_TOOLS/.venv`에서 관리한다.
- 진행 중인 프로젝트의 실제 작업은 그 프로젝트의 `90_tools` 스크립트와 기존 실행 환경을 계속 사용한다. 기존 환경을 임의로 새 venv로 교체하거나 스크립트를 공용 폴더로 이동하지 않는다. 환경 교체가 필요하면 별도 staging에서 결과·해시를 먼저 비교한다.

## 3. 동시 에이전트 동기화 규칙

여러 에이전트/세션이 같은 워크스페이스에서 작업할 때:

- 지침·스크립트·manifest를 수정하기 **직전에** 현재 파일을 다시 읽고 `git status`, 최근 수정 시각·해시, 실행 중인 관련 프로세스, 최신 보고서·manifest 상태를 확인한다. 이전 대화 내용이나 캐시한 파일 내용을 최신으로 간주하지 않는다.
- 다른 세션이 같은 프로젝트에서 작업 중이면 배치 ID, 출력 파일, staging 폴더를 중복 할당하지 않는다. 이미 예약되었거나 출력이 생성된 배치는 재실행하지 않는다.
- **번역 작업은 서브에이전트에 위임하지 않는다.** 메인 에이전트가 manifest의 미예약 행을 chunk 단위로 예약하고 한 chunk씩 직접 `번역 → 원문 재독 검수 → 제어 토큰·줄바꿈·ID 검증 → 병합 → 로그 기록` 순으로 처리한다. 예약 chunk와 번역 배치는 같은 단위이며, **배치 크기는 `PROJECT.md`에 기록한 유효값을 사용한다**(override가 없으면 80행, 전체 잔여분이 그 미만일 때만 마지막 chunk를 잔여 수로 구성). 여러 chunk 병렬 번역은 금지한다.
- manifest 갱신 작업은 한 번에 하나만 수행한다. 현재 chunk의 번역·재검수·QA가 모두 끝난 뒤에만 상태 병합과 최종 기록을 **단일 단계**로 수행한다.
- 배치 행 ID가 `not found in manifest`·중복·해시 불일치로 거부되면 번역문을 추측해 고치지 않는다. 원본 manifest의 전체 ID·source_key와 대조해 오타를 격리 배치에서 수정하고, 전체 parse와 전체 Merge를 다시 통과시킨 뒤에만 상태를 갱신한다.
- 공통 지침 수정은 통째로 덮어쓰지 말고 **최소 패치로 추가**한다. 수정 직후 diff·링크·경로·문법을 재확인하고 변경 이유를 작업 로그에 남긴다.
- 다른 에이전트의 변경이 확인되면 되돌리거나 재생성하지 말고 현재 결과를 기준으로 이어서 작업한다. 충돌 시 최신 내용을 다시 읽고 필요한 부분만 조정한다.
- 에이전트가 아직 쓰는 중인 파일은 완료 알림 또는 안정된 파일 크기·해시를 확인하기 전에 병합하지 않는다. 동일 파일의 동시 수정이 발견되면 원본·갱신본을 보존하고 확인 후 통합한다.

### 서브에이전트 heartbeat 프로토콜

- 서브에이전트는 작업 중 **10초마다** `현재 범위 / 진행률 / 다음 단계 / 마지막 성공 지점 / stuck 여부`를 부모에게 보고한다.
  - 권장 형식: `HH:MM:SS|<범위>|<배치>|<진행 n/m>|<현재 단계>|last_ok=<지점>|stuck=false`
- heartbeat가 2회 연속 누락되면 부모는 즉시 상태를 요청하고, 추가 10초 안에도 응답이 없거나 같은 단계 보고만 반복되면 마지막 검증 지점을 기록한 뒤 중단·재할당한다.
- 중단된 에이전트의 미완성 초안은 원본 대조·구조 감사와 부모의 직접 재검토 없이 산출물로 채택하지 않는다.

## 4. 누적 작업의 단일 커밋 원칙

- 번역 배치·검수·병합 검증이 끝날 때마다 커밋하지 않는다. 같은 사용자 요청·같은 타이틀에서 이어지는 검증 완료 변경은 작업 로그와 버전별 staging으로 보존하며 누적하고, **사용자가 커밋을 요청하거나 요청의 전체 범위가 완료된 시점에 한 번만** 커밋한다.
- 각 에이전트는 본인이 명시적으로 담당한 `_work/<프로젝트 ID>/` 내부만 커밋한다. 담당 폴더 밖 파일, 다른 에이전트의 작업 폴더, 타이틀 루트 전체, 워크스페이스 루트는 커밋 범위에 넣지 않는다.
- 커밋 직전 `git diff --cached --name-only`로 모든 staged 경로가 담당 폴더 접두사로 시작하는지 검증한다. `git add -A`, `git add .`, `git commit -am`처럼 범위를 자동 확장하는 명령은 사용하지 않고, 완료된 파일만 명시적 경로로 staging한다.
- 공통 지침·공용 도구처럼 담당 폴더 밖의 파일은 사용자가 그 파일의 갱신을 명시적으로 지시한 경우에만 최종 커밋에 포함한다.
- 완료 알림·안정된 크기·해시가 없는 진행 중 산출물은 스테이징하지 않는다.
- 다중 세션으로 다른 작업의 staged 경로가 이미 있으면 unstage하거나 일반 `git commit`에 섞지 않는다. 내 완료 경로만 exact pathspec으로 `git add`한 뒤 전체 cached 목록을 기록하고, `git commit --only -- <내 exact paths>`로 해당 경로만 커밋한다. 커밋 직후 `git show --name-only`로 실제 커밋 경로를 확인하고 다른 세션의 staged 경로가 보존됐는지 재검사한다.
- `.git/index.lock` 경쟁이 발생하면 lock 파일을 즉시 삭제하거나 add/commit 성공으로 간주하지 않는다. 다른 Git 프로세스 종료와 lock 해제를 기다린 뒤 HEAD·cached 목록·scoped status를 처음부터 다시 읽고 exact `git add`를 재실행한다. 특히 신규 untracked 파일은 add 실패 시 후속 `commit --only`가 pathspec 오류로 끝나므로, 이를 커밋 완료로 오인하지 말고 재등록 후 staged 목록과 커밋 경로를 다시 증명한다.
- 중첩 작업 디렉터리에서 `git commit --pathspec-from-file`을 쓸 때는 현재 cwd 기준 상대 pathspec과 NUL 구분을 사용해 다른 세션의 staged 경로를 보존한다.
- 커밋 메시지에는 작업 범위와 검증 결과가 드러나게 쓰고, 커밋 후 `git status`로 남은 변경이 다른 작업자의 소유인지 확인한다. 다른 작업자의 변경을 임의로 포함·되돌리지 않는다.
- 실패·차단 상태도 원인과 재현 조건을 작업 로그에 즉시 기록하되, 중간 커밋을 만들지 않고 같은 최종 누적 커밋 게이트를 따른다.

### ignore 판정과 추적 판정의 분리

- `.gitignore`에 맞는 경로도 과거에 등록됐다면 tracked일 수 있다. `git check-ignore`나 ignore 규칙만으로 미추적이라고 결론내리지 말고, 삭제 직전에 exact path로 `git ls-files`와 `git status --short`를 모두 확인한다. tracked 산출물이 섞여 있으면 삭제 목록·재생성 명령·보존 근거·문서의 경로 참조를 재감사한 뒤 관련 삭제와 기록을 최종 누적 커밋 범위에 포함한다.

## 5. 배치 파일 취급 (원자성)

- 배치 JSON/TSV는 같은 디렉터리의 `tmp-<purpose>.<ext>` 파일에 완성한 뒤 **원자적으로 교체**한다(backup → same-dir tmp+fsync → rename → field-only diff assert). 불완전하거나 잘린 출력이 존재할 때 전체 Merge를 실행하지 않는다. 전역 Merge는 단 하나의 임시 배치 오류에도 실패할 수 있다.
- 병합 오류가 특정 행 ID 하나 때문이어도 전체 배치를 무시하지 말고, 오타·중복만 격리 수정한 뒤 전체 parse → Review → Merge → Sync를 순서대로 재실행해 오류 0을 기록한다.
- 배치 출력의 행 ID 목록은 입력과 **동일한 순서**를 유지해야 한다. 순서 오류가 나면 기준 TSV를 수정하지 말고 실패한 배치만 재실행한다.
- 값 안에 따옴표·태그가 포함될 수 있으므로 패치 후 JSON 파싱을 먼저 실행하고, 파싱 오류 상태에서는 상태 변경·Review·Merge를 진행하지 않는다. 줄바꿈은 escape 문자 리터럴이 아닌 실제 개행으로 기록하고, 원자 교체 전에 parse와 행 수를 확인한다.
- 수정 반영 시 대상 필드만 바뀌었다고 눈으로 가정하지 않는다. 수정 전후의 불변 필드(`id`·`source_file`·`source_key`·원문·`status`·`notes`)를 필드별 exact 비교하는 **immutable-field 회귀**가 0건이 되기 전에는 QA 완료로 인정하지 않는다.
- Merge 후 manifest 비교는 원시 문자열이나 임의의 단발 파싱으로 판정하지 말고, 실제 병합기가 사용하는 디코드 규칙을 그대로 재사용한다.
- 배치별 입력, 원출력, 검증 로그, 병합 결과를 보존해 중단 후 미완료 배치만 재개할 수 있게 한다.
