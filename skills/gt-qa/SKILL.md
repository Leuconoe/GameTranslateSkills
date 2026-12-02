---
name: gt-qa
description: "Integrated game-translation QA after text and conditional image review-ready handoffs: verify font coverage, structure, build, session ownership, emulator/runtime behavior, and logs/screenshots with fail-closed bench-versus-runtime evidence. Use for final patch QA, emulator testing, emucap evidence, or device verification."
---

# gt-qa — 통합 QA

텍스트·폰트·이미지 브랜치의 `review_ready` 후보를 깨끗한 원본에서 통합하고, 정적/bench
검증과 실제 실행 증거를 분리해 기록한다. review-ready는 사용자 승인이나 런타임 PASS가
아니며, 프로젝트 정책이 `user-gate`일 때만 해당 승인 증거를 추가로 요구한다.

## 입력 조건

시작 전 `PROJECT.md`, `WORK_LOG.md`, `HANDOFF.md`, 현재 manifest·staging hash와
`pipeline-contract.json`을 읽는다. 계약을 증명하지 못하면 `PROJECT.md`에 `BLOCKED`를 기록한다.

- `text_status=review_ready`, `text_review_approval=not_required|approved`,
  `font_status=verified`, `30_translation/text/reviews/TEXT_REVIEW_HANDOFF.md`
- `image_scope=required`이면 `image_status=review_ready`,
  `image_review_approval=not_required|approved`,
  `30_translation/image_translation/reports/IMAGE_REVIEW_HANDOFF.md`와
  이미지 build manifest. `image_scope=N/A`이면 0건 inventory와 `image_status=skipped`
- 현재 text/image candidate·manifest·hash, target language slot, platform/engine 계약
- `$GT_HOME/common/preflight-checks.md`, `qa-session-rules.md`,
  `release-runtime-contract.md`, `platforms/<platform>/runtime-emulators.json`,
  `emucap-integration.md`(사용 시), 플랫폼 build-test, 엔진 문서
- `text_review_policy=user-gate` 또는 `image_review_policy=user-gate`이면 각 시트 전 행과
  PROJECT 명시 승인 기록

입력 해시·Title ID·staging·세션이 다른 증거와 섞이면 `BLOCKED`다. 통합 후보를 만들기
전에 사용자 승인 여부를 추측하지 않는다.

## 절차

0. **소유권·세션 preflight**: literal 프로젝트 루트·Title ID·입력 파일·canonical
   staging을 inventory한다. Eden-MCP와 Ryubing-MCP의 같은 Title ID inventory를 모두
   `SESSION.json`과 비교하고 두 backend를 합쳐 live 세션이 하나인지 확인한다. active 세션의
   key가 다르거나 pending/소유권 불명/복수 live 상태이면 새 세션을 만들지 않는다. `eden` 아래의
   `sessions/`, `runs/`, `session-*`, `run-*`, `SESSION-2.json`, `(1)`·`copy` 산출물을
   발견하면 먼저 정리 계획을 만들고 QA를 중단한다.
1. **정책 게이트**: review policy가 `user-gate`이면 approval 필드가 `approved`이고 승인
   시각·시트 hash·전 행이 일치하는지 검증한다. `prepare-only`이면 approval이
   `not_required`이고 review handoff의 준비 증거만 요구해 자동 진행한다.
   어느 정책에서도 `review_ready`를 runtime PASS로 승격하지 않는다.
2. **깨끗한 통합**: 깨끗한 원본에서 승인/준비된 text·font·조건부 image를 한 번만
   재삽입한다. 기존 통합 트리나 이전 ZIP을 다시 패치하지 않으며 `artifact_key`와
   canonical 경로를 먼저 예약한다.
3. **폰트 재검증**: 최종 통합 입력의 전체 가시 코드포인트를 다시 추출하고
   `FONT_ATLAS_MANIFEST.tsv`·coverage·render probe hash와 대조한다. 실제 consumer에서
   한글·작은 글자·루비·active/inactive·행간·baseline·advance를 확인한다. mismatch면
   `font_status=blocked`로 되돌리고 텍스트 QA부터 재실행한다.
4. **정적 무결성**: 파일 수·구조·magic·컨테이너 parser·placeholder/control token·
   language slot·변경/비대상 diff·입출력 SHA-256을 전수 검사한다. 종료 코드 0이나
   로더 생존만으로 PASS하지 않는다.
5. **빌드**: 플랫폼 어댑터의 deterministic build를 실행해 `40_build/`와
   `BUILD_MANIFEST.tsv`를 만든다. stale 파일·다른 Title ID·중복 output·source overwrite가
   있으면 실패시킨다.
6. **플랫폼 기본 smoke**: `runtime_policy=static-first`이면 사용자의 명시적 실행 요청 전에는
   bench와 `PENDING_RUNTIME`만 기록한다. NSW는 Eden-MCP, Steam/PC는 설치 게임 EXE의
   `direct-native` 실행을 사용한다.
   - NSW는 `project:qa-session`에 양쪽 inventory 조회를 명시하고 같은 Title 세션을 재사용한다.
     Ryubing-MCP나 두 번째 세션은 구체적 예외 사유, 이전 exact close 증거가 있어야 한다.
   - create/launch 오류 뒤 양쪽 목록/status를 다시 읽기 전 재호출하지 않는다. 빌드 변경은
     새 세션이 아니라 같은 세션에서 title restart로 반영한다.
   - Steam/PC는 MCP 세션을 만들지 않고 현재 distribution build ID·game EXE hash·active patch를
     기록한다. 기본 smoke만으로 최종 `PASS (runtime)`로 승격하지 않는다.
   - MCP 결과는 `PASS (mcp-smoke)`로만 기록하며 최종 QA 또는 `PASS (runtime)`로 승격하지 않는다.
7. **공식 배포 릴리즈 최종 QA**: `qa_status=passed` 또는 릴리스로 진행하려면
   `release-runtime-contract.md`를 반드시 실행한다.
   - 플랫폼 allowlist의 공식 릴리즈 artifact 또는 공식 배포 설치본을 사용한다. NSW는 공식
     에뮬레이터 버전·URL·binary SHA-256, Steam은 appmanifest App ID/build ID·store page·
     game EXE SHA-256을 기록한다. nightly/dev/CI/MCP 번들·전용 빌드는 거부한다.
   - 별도 격리 프로파일과 현재 최종 mod를 사용해 바이너리를 **MCP 없이 직접** 실행한다.
     project/Title ID, build manifest, 활성 mod 전수 inventory, 한국 지역/언어, 로그와 타이틀/인게임
     화면을 현재 해시에 귀속한다.
   - `50_test/RELEASE_RUNTIME_QA.json`을 만들고 `npm run runtime:validate`를 통과시킨다.
     `mcp_used=true`, 출처/바이너리/빌드/mod/증거 drift는 모두 fail-closed다.
8. **화면·경로 검수**: 실제 입력·화면 전이·메뉴·설정·저장/불러오기·백로그·튜토리얼·
   매뉴얼·엔딩 경로에서 한글 렌더링, tofu, glyph 위치, baseline, 폭/잘림, 이미지 표시를
   캡처로 확인한다. 로더 생존·패치 적용 로그·프로세스 생존은 화면 PASS가 아니다.
   한국어 띄어쓰기가 화면에 그대로 나오는지 첫 대사에서 확인한다. 일본어 엔진 로더가 U+0020을
   버리는 경우(예: Unity 스크립트 로더)는 manifest는 일반 공백으로 두고 빌드 단계에서 표시 열만
   NBSP(U+00A0)로 바꾸는 스크립트를 두며, 키 열은 건드리지 않고 PROJECT.md에 필수 빌드 단계로 기록한다.
   사용자가 간략 검사를 지시한 경우 범위는 게임 실행(면책·언어 선택 포함), 극 초반부 대사(글리프·
   띄어쓰기·줄바꿈), 주요 UI(타이틀·메뉴/옵션·확인창·세이브→타이틀→로드)로 한정하고 `완수/미완수`를
   명시한다. 갤러리·엑스트라·후반부·장시간 플레이는 생략하고 도달 불가 화면에서 반복하지 않는다.
9. **갭 수정**: 문제를 배치·폰트·이미지·런타임·환경으로 분리하고 해당 branch로 되돌린다.
   런타임 실패는 깨끗한 원본에서 재빌드하며, 실패한 candidate/세션/로그를 새 복사본으로
   쌓지 않는다. 결과·제한·재시작 조건을 `HANDOFF.md`에 append-only로 남긴다.
   - **Eden 수정 루프**: 세션은 타이틀마다 따로 쓴다(다른 타이틀 세션 재사용 금지). 시험 candidate는 그 Title ID load
     root의 유일한 활성 항목이고 이전 항목은 `retired_load`로 옮긴다. 결함 → 해당 branch 수정 → 깨끗한 원본에서
     `integrated_r<N+1>` 빌드 → 같은 경로 재시험(r1→r2…)을 완수까지 반복한다. 정적 QA를 통과해도 화면에서만 드러나는
     결함(잘림·누락 텍스처·이름 바이트 절단)이 있으므로 릴리스 전 Eden 확인을 건너뛰지 않는다.
   - **패치를 탓하기 전에 항등 mod로 가른다**: 멈춤·파일 누락이 패치 탓인지 모르면 원본 파일 그대로(바이트 동일)를
     같은 경로에 넣은 항등 mod로 먼저 돌린다. 항등 mod에서도 같은 증상이면 에뮬레이터/LayeredFS 결함이다. 예: Eden의
     LayeredFS RomFS 재구성은 경로 해시를 signed char로 계산해 비ASCII(일본어 등) 이름 파일을 못 찾는다
     (`fsmitm_romfsbuild.cpp`) → 덮어쓴 파일이 든 디렉터리의 그런 파일이 사라져 처음 쓰이는 지점에서 멈춘다. 이 경우
     번역 결함으로 기록하지 말고 런타임 환경 제한으로 분리하며, 확인은 Ryubing이나 실기로 한다.
   - **판정 보고에 범위를 나눠 적는다**: 런타임으로 실제 본 화면과 정적 검증만 한 화면(갤러리·엔딩·도달 못 한 화면 등)을
     따로 나열한다. 정적만 본 화면을 런타임 PASS로 쓰지 않는다.
10. **상태 기록**: `QA_REPORT.md`, `50_test/TEST_LOG.md`, build/test manifest에
   `PASS (bench)`, `PASS (mcp-smoke)`, `PASS (official-release-runtime)`,
   `PENDING_RUNTIME`, `PENDING (hardware)`를 분리 기록한다. `PASS (runtime)`은 검증된
   공식 배포 릴리즈 직접 실행만 뜻한다.

## 산출물

- `40_build/`의 deterministic 통합 후보와 `BUILD_MANIFEST.tsv`
- `50_test/logs/`, `50_test/screenshots/`, `TEST_LOG.md`
- `50_test/eden/SESSION.json`, `ARTIFACT_MANIFEST.tsv`(프로젝트당 하나)
- `50_test/RELEASE_RUNTIME_QA.json`, `50_test/release-runtime/ACTIVE_MOD_MANIFEST.tsv`
- `30_translation/QA_REPORT.md` 또는 프로젝트가 지정한 canonical QA report
- 폰트·텍스트·이미지 manifest hash와 runtime 증거

## 완료 기준

- [ ] text/image 입력 정책과 현재 hash가 일치하며 폰트·구조·컨테이너 정적 QA 통과
- [ ] Eden/Ryubing MCP 전체에서 해당 Title의 live 세션이 최대 하나이며 기본 smoke는 Eden 세션을 재사용함
- [ ] 공식 사이트 배포용 릴리즈의 URL·버전·외부 바이너리 해시와 직접 실행(`mcp_used=false`)이 증명됨
- [ ] 현재 final build·활성 mod 전수 해시·실제 화면 전이·한글/glyph·로그/캡처가 receipt에 exact 귀속됨
- [ ] `npm run runtime:validate`가 0 issues이고, 실행하지 못했다면 `PENDING_RUNTIME`으로 남아 릴리스가 차단됨
- [ ] 중복 세션·artifact key·timestamp/copy 파일이 없음
- [ ] 모든 갭이 해결되거나 제한·재현·다음 조건과 함께 Handoff에 기록됨

통과 시 `gt-release`로 진행한다.
