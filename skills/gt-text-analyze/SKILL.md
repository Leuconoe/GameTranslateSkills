---
name: gt-text-analyze
description: "Text branch analysis for game localization: inventory every text source, stable key, encoding, control token, language slot, and round-trip constraint before translation. Use when starting or resuming text analysis."
---

# gt-text-analyze — 텍스트 브랜치 T1: 텍스트 분석

전체 파일 분석 뒤 텍스트만 별도로 확정한다. 이 단계는 번역을 수행하지 않고, 번역 가능한
정확한 입력 manifest와 재현 가능한 변환 계약을 만든다.

> 시작 전에 common/SAFETY.md, common/project-structure.md, common/preflight-checks.md,
> 플랫폼 어댑터의 텍스트 추출 문서, 엔진 모듈을 읽는다. 문서와 실제가 다르면
> PROJECT.md와 HANDOFF.md에 기록하고 추측으로 진행하지 않는다.

## 입력 조건

- gt-analyze의 ANALYSIS.md와 추출 결과
- 프로젝트의 PROJECT.md, WORK_LOG.md, Title ID, target_language_slot
- 플랫폼 어댑터와 엔진 모듈의 텍스트 추출·역변환 계약
- 원본 인벤토리의 최신 경로·크기·SHA-256

## 절차

0. **사전 경고 게이트**: 프로젝트·입력·출력 경로를 literal로 확정하고 현재 해시와
   git status를 기록한다. 대상 파일을 확정하지 못하면 WARN 또는 BLOCKED로 남긴다.
1. **텍스트 소스 전수 목록**: 대사·UI·시스템·메뉴·선택지·저장/설정 텍스트를
   컨테이너와 엔트리 단위로 열거한다. source_file, source_key, 안정 ID 또는 오프셋,
   인코딩, 길이 단위, 제어 토큰, 개행, 보호 영역을 기록한다.
2. **언어 슬롯 확정**: 원본·대상 슬롯과 교체 방식의 증거를 기록한다. 슬롯이 확인되지
   않으면 pending으로 두고 번역을 시작하지 않는다.
3. **왕복 계약 검증**: 플랫폼·엔진 변환기로 원문을 추출하고 역변환한 뒤 원문과
   byte 또는 구조가 동일한지 확인한다. 대표 파일만 통과한 경우 전체 통과로 표시하지 않는다.
4. **manifest 작성**: 30_translation/text/translation_manifest.tsv를 생성한다.
   최소 컬럼은 id, source_file, source_key, 원문, 참고 언어, target_ko, status, notes다.
   시작 상태는 new이며 누락·중복·불안정 행 번호를 허용하지 않는다.
5. **분류·범위 기록**: 번역 대상, 보호 대상, 미확인 컨테이너, 이미지 안의 텍스트를
   분리해 TEXT_ANALYSIS.md에 기록한다. 이미지 안의 텍스트는 image-analyze 입력으로
   넘기고 텍스트 manifest에 중복 등록하지 않는다.

## 알려진 커버리지 함정 (실증)

- **DB 바이너리의 고정 길이 inline 필드**: 테이블 추출기(문자열 풀·포인터 기반)는 레코드 안 NUL 종료 `char[N]`
  필드(몬스터·아이템 이름 등)를 놓친다. 런타임에서야 드러나므로, 레코드 stride 안의 원문 언어 바이트를 스캔해
  manifest에 없는 문자열을 찾고 엔진 adapter의 inline 필드 옵션으로 추가한다(길이 한도는 바이트 기준).
- **exefs 문자열 인코딩 혼재**: 한 실행 파일에 UTF-8과 cp932(레거시) 문자열이 함께 있을 수 있다. 두 인코딩 모두
  스캔한다. 참조 스캐너는 아키텍처마다 다르다(A32 `LDR/ADD PC` + `R_ARM_RELATIVE` vs AArch64 `ADRP/ADD`;
  `platforms/nsw/tools/nso_strings.py`). 확인창·세이브 덮어쓰기 문구가 흔히 여기에 있다.
- **바이너리 오독 행**: 레거시 인코딩 스캔은 데이터 바이트를 짧은 문자열(`鰊0` `デ[` `點`)로 읽는다.
  `bulk_tool.py suspect`로 목록을 보고 검토 후 `--mark`(notes `extract_only;suspect`, 원문 바이트 유지)한다.
- **화자명 바이트 잘림**: 백로그·세이브가 이름을 고정 바이트 수(예: 15바이트)로 자르면 UTF-8 한글이 중간에서
  깨진다. exefs 절단 루틴 또는 런타임 백로그로 확인한다. 해당되면 화자 행은 3바이트 문자만 쓴다
  (공백 → U+2002, ASCII → 전각) 그리고 폰트에 U+2002 글리프를 넣는다(보통 공백 글리프 복사).
- **폰트 리맵 엔진**(한글을 레거시 코드 슬롯에 매핑): 번역 가능 문자 집합을 TEXT_ANALYSIS.md에 적고
  `check --charset ksx1001`을 RESUME 명령에 넣는다(`gt-text-qa` 폰트 슬롯 리맵).

## 산출물

- 30_translation/text/TEXT_ANALYSIS.md
- 30_translation/text/TEXT_SOURCE_INVENTORY.tsv
- 30_translation/text/translation_manifest.tsv
- 재현 가능한 추출·역변환 명령과 round-trip 증거

## 완료 기준

- [ ] 텍스트 대상이 전수 목록화되고 안정 ID·원문·경로가 exact 일치함
- [ ] target_language_slot과 변환 계약이 증명됨
- [ ] 누락·중복·보호 영역·미확인 컨테이너가 별도 상태로 기록됨
- [ ] 역변환 round-trip과 입력 해시가 통과함

완료 시 gt-text-translate로 진행한다. 사용자 승인을 기다리는 단계가 아니다.
