---
name: gt-project-cleanup
description: "Archive exact cleanup candidates for one game title project, fully re-review and report them, then move separately approved files only to the recoverable operating-system Trash. Use when cleaning a title's _work project after QA/release or when stale session and duplicate artifacts are consuming storage."
---

# gt-project-cleanup — 타이틀 프로젝트 정리

하나의 canonical `<타이틀 루트>/_work/<프로젝트 ID>`만 대상으로 Handoff·manifest·세션
상태를 추론한다. 정리는 `계획 → 아카이브 이동 → 전체 재검토·사용자 상세 보고 → 이후
별도 승인에 따른 운영체제 휴지통 이동` 순서로만 수행한다. 원래 위치나 아카이브의 파일을
영구 삭제하지 않는다.

## 읽기 순서와 보존 anchor

먼저 `$GT_HOME/common/SAFETY.md`, `project-structure.md`, `cleanup-contract.md`,
`artifact-layout-contract.md`,
`workspace-boundary-contract.md`,
`qa-session-rules.md`와 프로젝트의 `PROJECT.md`, `WORK_LOG.md`, `HANDOFF.md`를 읽는다.
다음 항목은 참조가 줄어도 기본 보존한다.

```text
PROJECT.md / WORK_LOG.md / HANDOFF.md
00_source/ inventory
30_translation/ manifest·glossary·STYLE·분석·QA 보고서·폰트/이미지 보고서
40_build/ BUILD_MANIFEST.tsv·현재 staging·canonical release
50_test/ TEST_LOG.md·screenshots·logs·emucap 증거
50_test/eden/SESSION.json·ARTIFACT_MANIFEST.tsv
90_tools/ 재현 스크립트·환경 선언·cleanup-archive
90_tools/PROJECT_ARTIFACT_MANIFEST.tsv 및 lifecycle=canonical/evidence 항목
```

Handoff의 `open` evidence, manifest가 참조하는 파일, 현재 active session이 사용하는
파일은 후보로 만들지 않는다. `applied`/`rejected`도 참조·해시 재확인 전에는 보존하거나
`WARN`으로 둔다.

## 1. 정리 계획 생성

1. 프로젝트 경로가 플랫폼 canonical ID인지 확인한다(NSW 16-hex, Steam `steam-<APP_ID>`,
   다른 PC 배포판 `pc-<safe-slug>`). 다른 프로젝트를 순회하지 않는다.
2. `SESSION.json`과 remote 상태를 비교한다. active/pending/소유권 불명 세션의 파일은
   `BLOCKED`로 둔다. 이전 세션은 `last_session_id`와 `remote_close_session_id`가 exact
   일치하기 전까지 승인하지 않는다.
3. MCP `50_test/eden/ARTIFACT_MANIFEST.tsv`와 프로젝트 전체
   `90_tools/PROJECT_ARTIFACT_MANIFEST.tsv`, Handoff, PROJECT, WORK_LOG, QA·릴리스 문서와
   파일 해시를 대조해 exact 파일 후보와 보존 anchor를 나눈다. project artifact manifest의
   `canonical`·`evidence`는 보존하고, 실제 hash가 일치하는 `reproducible`·`disposable`만
   후보로 삼는다. 미등록 managed-root 파일은 `BLOCKED`다. 디렉터리·glob은 승인하지 않는다.
   `LOG`·`REPORT` 같은 이름이어도 비정상적으로 큰 binary/runtime 파일을 제어 문서로
   통째로 읽지 않는다. 크기와 경로를 별도 경고로 기록하고 artifact lifecycle을 먼저 확정한다.
4. 다음 명령으로 canonical 계획과 지시서를 생성한다.

   ```text
   npm run project:cleanup -- --project-root "<프로젝트 루트>"
   ```

   이 명령은 `90_tools/CLEANUP_PLAN.json`과 `CLEANUP_INSTRUCTIONS.md`만 갱신하며 파일을
   이동하거나 삭제하지 않는다. 모든 후보는 기본 `approved=false`다.

## 2. 승인 후보 아카이브

사용자가 정리 범위를 승인하면 지시서의 exact 파일만 `approved=true`로 바꾸고 현재 plan
SHA-256과 함께 다음을 실행한다.

```text
npm run project:cleanup -- --project-root "<프로젝트 루트>" --plan "<CLEANUP_PLAN.json>" --apply --plan-sha256 "<SHA-256>"
```

`--apply`는 삭제 옵션이 아니다. 각 파일을 프로젝트의
`90_tools/cleanup-archive/<transaction>/files/`로 복사하고 원본·사본 SHA-256과 크기를
검증한 뒤 원래 위치에서 이동 처리한다. 이어서 다음 증거를 만든다.

- `ARCHIVE_MANIFEST.json`: 원래 경로, 아카이브 경로, 크기, SHA-256
- `CLEANUP_ARCHIVE_REVIEW.md`: 아카이브 무결성, 원래 위치 부재, Handoff·세션·보존
  anchor·남은 후보를 다시 조사한 상세 보고서
- `TRASH_PLAN.json`: 휴지통 이동을 위한 별도 계획. 모든 승인 필드는 기본 `false`

아카이브 경로는 후속 cleanup inventory에서 보존 영역으로 취급한다. 아카이브가 완전한
복구본임을 증명하지 못하면 `BLOCKED`로 중단하고 삭제 단계로 이동하지 않는다.

## 3. 전체 재검토와 사용자 상세 보고

아카이브 후 전체 프로젝트를 다시 inventory하고 문서 해시, Handoff 상태, 세션 상태,
보존 경로, 남은 후보, 원래 위치 부재, 아카이브 파일의 크기·SHA-256을 전수 확인한다.
상태가 바뀌었거나 재검토가 필요하면 다음 명령을 사용한다.

```text
npm run project:cleanup -- --project-root "<프로젝트 루트>" --review-archive --archive-manifest "<ARCHIVE_MANIFEST.json>" --archive-manifest-sha256 "<SHA-256>"
```

재검토는 `CLEANUP_ARCHIVE_REVIEW.md`와 `TRASH_PLAN.json`을 다시 만들며 모든 휴지통 이동 승인을
초기화한다. 보고서의 파일별 원래/아카이브 경로·크기·해시, 차단 항목, 남은 후보, 복원
방법을 사용자에게 상세히 보고한 뒤 현재 turn을 종료한다. 같은 사용자 요청/turn에서
아카이브와 휴지통 이동을 연속 실행하지 않는다.

## 4. 별도 승인 후 휴지통 이동

사용자가 상세 보고를 받은 뒤 **새로운 명시적 요청으로** 아카이브 파일의 휴지통 이동을 승인한
경우에만 진행한다. 에이전트가 승인 의사를 추론하거나 미리 표시하지 않는다.

1. `TRASH_PLAN.json`의 `review_reported_to_user=true`, `user_trash_approval=true`를
   기록하고 모든 exact 항목을 다시 확인해 각 `approved=true`로 바꾼다.
2. 현재 trash-plan SHA-256을 계산한다.
3. 다음 명령만 사용한다. `Remove-Item`, `rm`, glob, 재귀 삭제나 영구 삭제 API로 우회하지 않는다.

   ```text
   npm run project:cleanup -- --project-root "<프로젝트 루트>" --trash --trash-plan "<TRASH_PLAN.json>" --trash-plan-sha256 "<SHA-256>" --user-confirmed-trash
   ```

`--trash`는 승인된 아카이브 exact 파일만 Windows 휴지통, macOS 휴지통 또는 Linux GIO
휴지통으로 보낸다. 휴지통을 지원하지 않는 볼륨·플랫폼이거나 명령이 실패하면 파일을
그대로 보존하고 `BLOCKED`로 중단하며 영구 삭제로 폴백하지 않는다. 보고 이후 프로젝트
상태·문서·아카이브 해시가 바뀌면 거부하고 3단계부터 다시 수행한다. 완료 후
`TRASH_RECEIPT.json`의 backend·원래 아카이브 경로·개수·해시·복구 지침을 보고하고
플랫폼 구조 검증(NSW `project:validate -- --strict`, Steam/PC
`project:validate:steam -- --strict`)을 재실행한다. 예전 `--purge`와 `DELETE_PLAN.json`은 호환
입력일 뿐이며 실행 결과는 동일한 휴지통 이동이다.

## 5. 완료 타이틀 최종 정리 (여러 타이틀, 사용자 선택 모드)

사용자가 완료한 타이틀들을 "최종 패치만 남기고 반복 작업 정리"하라고 하면
`common/cleanup-contract.md` §6을 따른다. 요약:

1. **먼저 묻는다**: 남길 범위, `10_extract` 처리, 처리 방식(휴지통 직행/표준 아카이브/영구 삭제),
   휴지통 한도 초과분 처리, 핸드오프 위치. 보호 타이틀과 프로젝트 밖 형제 폴더는 따로 묻는다.
2. **타이틀별 판단 계획**: 자동 계획기는 큰 반복 작업(staging 후보, 시험용 payload·프로필·NAND
   사본, work 캐시)을 놓치므로, 문서를 읽어 최종본을 확정하고 `FINAL_HANDOFF.md`,
   `FINAL_CLEANUP_PLAN_<날짜>.tsv`, `FINAL_KEEP_<날짜>.tsv`를 만든다. 최종 ZIP SHA-256을 재계산해 대조한다.
3. **실행 전 전수 검증**: 경로·종류·링크·보존 겹침·중첩·현재 크기·패키지/티켓·키 사본(원본과 hash
   동일할 때만) 검사. 하나라도 걸리면 그 프로젝트는 건너뛴다.
4. **휴지통 한도 확인 후 실행**: `한도 × 0.95 − 현재 사용량` 안에서 다시 만들기 어려운 항목부터
   휴지통으로, 초과분은 사용자가 정한 방식(영구 삭제라면 `10_extract`부터)으로 처리하고 항목별 receipt를 남긴다.
5. **기록**: `FINAL_HANDOFF.md`에 실제 결과를 덧붙이고 `HANDOFF.md`에 링크 한 줄을 남긴다.

## 6. 릴리스 최종본만 유지 (사용자 opt-in, 영구 삭제)

사용자가 디스크 확보를 위해 "릴리스 최종본만 남기고 영구 삭제"를 명시적으로 고른 경우에만 적용한다(이 선택이 없으면
위 아카이브·휴지통 절차가 기본이다). 휴지통은 공간을 비우지 않으므로 이 모드는 영구 삭제다.

- **언제**: 새 릴리스 ZIP이 `release:validate:*`로 검증된 직후, 그 타이틀만.
- **삭제 대상**: 그 타이틀의 이전 버전 릴리스 ZIP(`_release`의 낮은 버전·`_release/superseded`), `40_build/superseded|retired`의
  옛 빌드 ZIP, 최종 ZIP과 SHA-256이 같은 작업 사본. 해시가 다른 ZIP은 용도를 확인하기 전에는 남긴다.
- **원본 압축본**(NSP/XCI를 담은 zip·z01·7z·rar): 풀린 NSP/XCI의 CRC-32가 압축 엔트리 CRC(`unzip -v`, 7-Zip
  `l -slt`)와 같을 때만 지운다. 분할 압축은 조각 전부를 함께 지운다.
- **툴 사본**(타이틀 안의 에뮬레이터 빌드·zip, venv·런타임, 추출 툴 배포본, 공용 스크립트 복사본): 원본이 워크스페이스
  `_tools/`나 이 저장소에 있고(해시·버전 확인) `HANDOFF.md`에 "꼭 필요" 사유가 없으면 지운다. 타이틀 전용으로 패치한
  빌드처럼 원본이 없는 것은 남기고 목록으로 보고한다.
- **절대 지우지 않음**: NSP/XCI/NSZ 자체(유일한 사본일 수 있음), 보호 타이틀·다른 작업자가 맡은 타이틀, active Eden load
  트리, 번역 원본·manifest·QA/cleanup 증거.
- **기록**: 지운 목록(경로·크기·SHA-256 또는 CRC·사유)을 `<titles root>/_manage/CLEANUP_DELETED_<title>-<YYYYMMDD>.tsv`에
  UTF-8로 쓴다(Python은 `PYTHONIOENCODING=utf-8`; cp949 콘솔 출력을 리다이렉트하면 다시 읽을 수 없다). 확보 용량을
  보고한다. `_manage` TSV 로그는 공용 도우미로만 덧붙인다:
  `python -I scripts/lib/tsv_log.py append <titles root>/_manage/<LOG>.tsv --header "<열1>\t<열2>..." --rows <rows.tsv>`
  (새 파일은 UTF-8 BOM·CRLF·헤더, 기존 파일은 그 BOM·줄 끝을 유지하고 헤더가 다르면 거부). 콘솔 출력 리다이렉트나
  타이틀별 기록 스크립트로 쓰지 않는다.
- 작업 파일 일반 규칙(삭제 대신 `superseded/`)은 그대로다. 이 절은 릴리스 ZIP·원본 압축본·툴 사본에만 해당한다.

## 완료 기준

- [ ] 기본 실행은 파일 이동·삭제 없이 계획만 생성함
- [ ] PROJECT_ARTIFACT_MANIFEST.tsv의 경로·lifecycle·producer·재생성 명령·SHA-256을 전수 검증함
- [ ] `--apply`는 exact 승인 파일을 아카이브하고 영구 삭제 0건을 보고함
- [ ] 아카이브 전체와 프로젝트 전체를 다시 검사한 상세 보고서가 생성됨
- [ ] 상세 보고를 사용자에게 전달한 뒤 같은 turn에서 멈춤
- [ ] 휴지통 이동은 이후 사용자의 별도 명시적 승인과 현재 trash-plan SHA-256으로만 수행됨
- [ ] 변경 감지 시 휴지통 이동 승인이 초기화되고 재검토됨
- [ ] 승인 파일은 영구 삭제되지 않고 복구 가능한 운영체제 휴지통으로만 이동함
- [ ] 이동했다면 `TRASH_RECEIPT.json`과 backend·복구 경로·검증 결과가 남음
