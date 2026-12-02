---
name: gt-nsw-build
description: "Create or validate the one canonical NSW LayeredFS ZIP with RomFS and optional ExeFS main when the user asks for 빌드 생성, 패치 생성, an NSW build, or a Title-ID patch archive."
---

# gt-nsw-build — NSW canonical 패치 빌드 전담

NSW 패치의 입력·출력·ZIP root를 하나의 계약으로 강제한다. 이 스킬은 패키징만 담당하며,
통합 QA와 정식 릴리스 판정은 `gt-qa`와 `gt-release`가 담당한다.

> `$GT_HOME`은 이 스킬이 설치된 플러그인 루트다. 시작 전에
> `$GT_HOME/common/SAFETY.md`, `$GT_HOME/common/project-structure.md`,
> `$GT_HOME/common/preflight-checks.md`, `$GT_HOME/common/pipeline-contract.json`,
> `$GT_HOME/platforms/nsw/release.md`를 읽는다.
> 프로젝트의 `PROJECT.md`, `HANDOFF.md`, `WORK_LOG.md`와 canonical Title ID를 확인한다.
> 문서·실제 파일·Title ID가 충돌하면 빌드하지 않고 `BLOCKED`와 근거를 `HANDOFF.md`에
> append-only로 기록한다.

## 호출 조건과 책임 경계

- 사용자가 NSW 프로젝트에서 **`빌드 생성`** 또는 **`패치 생성`**이라고 하면 이 스킬을
  직접 사용한다. `gt-release`의 일반 패키징 절차나 임의 ZIP 제작으로 대체하지 않는다.
- `NSW 빌드`, `LayeredFS ZIP`, `Title ID/romfs ZIP`, 설치용 모드 ZIP 생성·검증 요청도
  이 스킬의 범위다.
- 이 스킬의 성공은 `review_candidate` 패키지 생성을 뜻할 수 있다. 그 자체로
  `release_status=released`, QA 통과, 실기 검증 완료를 선언하지 않는다.
- 정식 릴리스 요청이면 canonical ZIP을 만든 뒤 `gt-release`로 돌아가 runtime receipt,
  문서, 해시, 상태 게이트를 계속 검증한다.

## 유일한 패키지 계약

| 항목 | exact 값 |
|---|---|
| 프로젝트 루트 | `<타이틀 루트>/_work/<BASE_TITLE_ID>` |
| 유일한 입력 | `40_build/layeredfs/<BASE_TITLE_ID>/romfs/`, 선택적 `exefs/main`. 엔진 빌드 도구가 build-id 하위 폴더에 쓰면 `--source-dir <40_build 안의 폴더>`(그 아래 `romfs/`·`exefs/`)를 생성기와 검증기에 똑같이 넘긴다. `40_build` 밖이나 payload 없는 폴더는 거부된다 |
| 유일한 ZIP | `<타이틀 루트>/_release/<한국어 제목> - <BASE_TITLE_ID> - <패치 버전>.zip` (기본값. `<BASE_TITLE_ID>.zip`은 `--legacy-name`일 때만) |
| ZIP entry | `atmosphere/contents/<BASE_TITLE_ID>/romfs/<패치파일>`, 선택적 `atmosphere/contents/<BASE_TITLE_ID>/exefs/main` |
| 생성기 | `$GT_HOME/scripts/create-nsw-release.mjs` |
| 검증기 | `$GT_HOME/scripts/validate-nsw-release.mjs` |

`BASE_TITLE_ID`는 대문자 16자리 hex여야 한다. ZIP 이름은 기본 `<한국어 제목> - <BASE_TITLE_ID> - <패치 버전>.zip`이다(예: `지뢰계 마법소녀 사쿠라 - 01006D202294E000 - v0.0.1.zip`). 한국어 제목은 `--korean-title` → 타이틀 루트의 빈 한국어 라벨 폴더(`<타이틀 루트>/<한국어 제목>/`, `_work` 옆) → `PROJECT.md`의 `- Korean title:` 순서로 정하고, 어느 것도 없으면 패키징하지 않는다(fail closed). `[Title ID]` 표기·Windows 금지 문자(`\ / : * ? " < > |`)·제어 문자는 지우고 `~ ∬ ,` 같은 나머지 문자는 그대로 둔다. Title ID 접미사는 필수이며 검증기가 프로젝트 Title ID와 대조한다. 예전 `<BASE_TITLE_ID>.zip`은 `--legacy-name`을 명시할 때만 쓴다. 패치 버전(사용자 규칙 2026-11-19, 필수)은 `--patch-version vX.Y.Z` → `_release/RELEASE_NOTES.md`의 `3. 패치 버전 - vX.Y.Z` 순서로 정하고 없으면 fail closed다(릴리스 노트를 먼저 쓴다). 이전 버전·규칙 이전 이름(`<한국어 제목> - <ID>.zip`)의 ZIP은 `superseded/`로 옮겨진다.
릴리스 폴더는 타이틀 루트의 `_release/`(`_work/` 옆, 프로젝트 루트 `<타이틀 루트>/_work/<BASE_TITLE_ID>` 기준 `../../_release`)다. ZIP·`RELEASE_NOTES.md`·`INSTALL.md`·`SHA256SUMS.txt`·
`RELEASE_PACKAGE.json`을 그 바로 아래에 둔다. 교체된 ZIP은 `_release/superseded/`로 옮겨 보존되고, 대표 캡처는 `_release/screenshots/`에 둔다(`gt-release` 규칙).
예전 위치(`_work/<ID>/60_release/`, `_work/<ID>/40_build/releases/`)는 legacy로, 검증기가 `_release/`를 먼저 찾고 없을 때만 경고와 함께 읽는다. legacy 프로젝트는 다음 릴리스 때 `_release/`로 옮긴다. update/DLC Title ID, NSP 파일명에서 추측한 다른 ID,
빌드 번호(r11 등), 날짜, `candidate`를 ZIP 이름이나 중간 출력 폴더에 넣지 않는다(ZIP 이름의 버전은 위의 `<패치 버전>` 하나뿐).

다음은 패치 산출물이 아니므로 입력·ZIP 어디에도 허용하지 않는다.

- `apply_patch.py`, `*.gldelta` 또는 다른 별도 적용기/델타 묶음
- `*.nsp`, `*.xci`, `*.keys`, prod/title keys, 펌웨어
- symlink, junction, reparse point, canonical LayeredFS 밖에서 끌어온 파일
- `_release/v*/...`, `*-candidate/...`, Title ID 없는 게임명 ZIP, `<UPDATE_TITLE_ID>.zip`
- `romfs/<패치파일>`나 `<BASE_TITLE_ID>/romfs/<패치파일>`처럼 SD 루트의 `atmosphere/contents/`가 빠진 ZIP entry

## 절차

1. **Preflight**
   - 플랫폼이 NSW인지, 프로젝트 디렉터리명·`PROJECT.md`·LayeredFS 경로의
     `BASE_TITLE_ID`가 exact 일치하는지 확인한다.
   - canonical RomFS가 존재하고 실제 패치 파일이 하나 이상인지 확인한다. ExeFS를 쓰면 같은 Title ID의 canonical `exefs/main`만 허용하고 NSO0와 원본/후보 해시·의존성을 확인한다.
   - 원본 NSP/XCI를 nstool로 다시 확인할 때 Git Bash에서는 `MSYS_NO_PATHCONV=1`을 붙인다(가상 경로 `/1` 변환으로 빈 추출이 종료 코드 0으로 끝난다). PowerShell 실행이 기본이다.
   - NSP/XCI·키·펌웨어 등 금지 payload, link/reparse point, 다른 Title ID staging이 하나라도 있으면
      `BLOCKED`로 중단한다. 임의 후보 폴더에서 파일을 복구하거나 추측해 패키징하지 않는다.
   - 타이틀별 사용자가 전체 컨테이너 교체를 명시적으로 허용했다면, 수정된 RomFS
     컨테이너 안의 원본과 동일한 멤버만을 이유로 패키징을 거부하지 않는다.

2. **생성**
   - `$GT_HOME`에서 아래 공용 생성기만 실행한다. 처음에는 `--replace`를 붙이지 않는다.

     ```text
     npm run release:package:nsw -- --project-root "<타이틀 루트>/_work/<BASE_TITLE_ID>"
     ```

   - 기존 canonical ZIP과 입력이 byte-identical이면 생성기가 이를 재사용한다. 이름 형식이 바뀐
     경우(`<BASE_TITLE_ID>.zip` ↔ `<한국어 제목> - <BASE_TITLE_ID> - <패치 버전>.zip`) `_release/`에 다른 형식의 ZIP이 하나 있고 bytes가 같으면
     새 이름으로 바꿔 재사용한다. 한국어 제목을 정할 수 없으면 `--korean-title "<한국어 제목>"`을 넘긴다. bytes가 다르면 아래 `--replace` 절차를 따른다.
   - 기존 ZIP의 bytes가 다르면 자동 덮어쓰지 않는다. 기존
     `RELEASE_PACKAGE.json`·`SHA256SUMS.txt`와 현재 RomFS/ExeFS 차이를 확인하고 `HANDOFF.md`에
     기록한다. 사용자의 현재 빌드/패치 생성 요청 범위 안에서 교체가 맞다는 근거가
     확인된 경우에만 다음을 실행한다.

     ```text
     npm run release:package:nsw -- --project-root "<타이틀 루트>/_work/<BASE_TITLE_ID>" --replace
     ```

3. **독립 검증**
   - 생성 직후 반드시 공용 검증기를 별도로 실행한다.

     ```text
     npm run release:validate:nsw -- --project-root "<타이틀 루트>/_work/<BASE_TITLE_ID>"
     ```

   - ZIP entry 전수 목록, CRC-32, SHA-256, canonical RomFS/ExeFS bytes, `RELEASE_PACKAGE.json`,
     `SHA256SUMS.txt`가 일치해야 한다.
   - `_release/` 아래(superseded/ 제외) 다른 `.zip`이나 version/candidate 하위 ZIP이 있으면 이를
     별도 산출물로 인정하지 않는다. 경로와 해시를 보고하고 canonical 선택이 모호하면
     `BLOCKED`로 남긴다. 사용자의 명시적 정리 승인 없이 삭제하지 않는다.

4. **기록과 인계**
   - 실행 명령, BASE_TITLE_ID, 입력/ZIP 경로, entry 수, SHA-256, 검증 결과,
     reused/replaced 여부를 `WORK_LOG.md`와 `HANDOFF.md`에 기록한다.
   - QA/정식 릴리스 게이트가 끝나지 않았으면 `release_status`를 변경하지 않고
     `review_candidate`라고 명시한다.
   - 정식 릴리스 흐름이면 `gt-release`에 canonical ZIP과 검증 receipt를 인계한다.

## 완료 기준

- [ ] 산출물이 정확히 `<타이틀 루트>/_release/<한국어 제목> - <BASE_TITLE_ID> - <패치 버전>.zip`
- [ ] 모든 ZIP entry가 `atmosphere/contents/<BASE_TITLE_ID>/romfs/<패치파일>` 또는 선택적 `atmosphere/contents/<BASE_TITLE_ID>/exefs/main`임
- [ ] `apply_patch.py`, `*.gldelta`, NSP/XCI/keys/firmware, link가 없음
- [ ] `release:validate:nsw` PASS 및 manifest/hash 동기화
- [ ] 기존 noncanonical ZIP을 성공 산출물로 보고하거나 임의 삭제하지 않음
- [ ] `HANDOFF.md`에 패키징 증거와 남은 QA/릴리스 상태를 기록
- [ ] `gt-release` 게이트 전에는 `release_status=released`를 선언하지 않음
