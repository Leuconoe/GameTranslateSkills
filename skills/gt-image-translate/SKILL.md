---
name: gt-image-translate
description: "Translate text-bearing game textures, atlases, and raster labels through no-API built-in imagegen edits, multi-candidate selection, fail-closed provenance, source protection, and original typography, atmosphere, layout, alpha, material, and lighting preservation. Use after gt-image-analyze when game images require Korean localization."
---

# gt-image-translate — 이미지 브랜치 I2: 이미지 번역

`gt-image-analyze`가 확정한 대상만 처리한다. 이미지 안 텍스트는 text branch의 glossary와
STYLE을 따르고 `$GT_HOME/common/image-translation-contract.md`를 적용한다. 원어의 분위기·
스타일·위치·canvas·alpha·atlas·보존 픽셀 계약을 깨는 생성물은 완료로 처리하지 않는다.

## 입력 조건

- `PROJECT.md`, `IMAGE_ANALYSIS.md`, `IMAGE_SOURCE_INVENTORY.tsv`, `IMAGE_PLAN.tsv`
- `gt-text-review` handoff, `text_status=review_ready`, `font_status=verified`
- texture/atlas import contract, 원본 hash, byte-exact reference
- stable key별 atmosphere/style와 exact edit region·anchor

`image_scope=N/A`이면 가짜 후보를 만들지 않고 0건 근거와 `image_status=skipped`를 기록한 뒤
`gt-qa`로 이동한다. `required`인데 분석·text handoff·원본 hash가 없으면 `BLOCKED`다.

### 사용자 지정 2회 시도 후 직접 조판

사용자가 **해당 프로젝트에 명시적으로** `imagegen 2회 시도 후 실패하면 조판`을 지시하면
`$GT_HOME/common/image-translation-contract.md`의 프로젝트 한정 override를 적용한다.
기본 best-of-3 정책은 다른 프로젝트에 계속 적용된다. 원본 hash와 정확한 문구·편집
마스크를 잠근 뒤 같은 원본에 대한 독립 imagegen 편집을 최대 2회 평가한다. 과거에
독립 호출 2회 이상 실패했다는 파일·hash·판정 근거가 있으면 다시 호출하지 않는다.
둘 다 불합격이면 원본/reference를 보존하면서 **새 후보 경로**에 직접 조판한다.
글자와 그 효과만 제거하고 원본 배경·삽화·말풍선·alpha·영역 밖 RGBA를 보호한다.
폰트 파일/hash, 렌더러/설정, 지운 마스크, 전후 비교, 두 실패 판정, 원문 제거와
네이티브 import 왕복 결과를 기록한다. 배경·숨은 그림은 원상 pixel-exact 입증 대신
승인 S 안 재구성의 실제 시각 일관성과 U 밖·보호 G 불변으로 판정하며, 실제 시각 결함이나 보호 영역 훼손 시 품질 HOLD로 미해결 영역을 남긴다.

이 경로는 `origin=agent-typeset`로 기록한다. 조판물을 imagegen 결과나 기존 schema
3–5 엄격 PASS로 가장하지 않는다. 품질·구조 검증이 끝난 후보만 해당 프로젝트의
명시적 예외 판정으로 병합한다. 기술적 생성 실패는 기록하되 공급자의 안전 제한이나
이미 기록된 금지 범위를 회피하려고 재시도·재표현·직접 조판으로 우회하지 않는다.
실패한 호출을 성공한 출력으로 꾸며 세지 않는다.

### 조판 편집 박스와 원문 잔상

조판(`origin=agent-typeset`, 엔진 조판 도구 포함)의 지우기 박스·마스크는 눈대중 좌표가 아니라 **원문 glyph 픽셀
bounds + 여백**(외곽선·그림자·발광·AA 폭 이상)에서 만든다. 박스가 첫 글자 안쪽에서 시작하면 그 글자 획이 남는다.
Unity `unity_image.py`의 badge/page 모드는 spec `dilate` 열로 지우기 마스크를 키워 남은 발광·AA 테두리를 덮는다.
부드러운 발광(glow)이 있는 원본은 `glow=auto`(unity_image·typeset_spec)로 발광을 측정해 다시 그린다. 고정 색 띠로
흉내 내지 않는다. 기울어진 글자는 `rot`, 먹 블록 속 글자는 unity_image erase `ink`를 쓴다. 쌍둥이 언어판의 글자 없는 판은
`scripts/image/image_fx.py twinclean`, 흰 바탕 로고의 알파 마스크는 `image_fx.py logomask`로 만든다(타이틀용 임시 스크립트 금지).
렌더 뒤 마스크 밖에 원문 글자 픽셀이 남았는지 잔상 검사를 하고, 남으면 박스·`dilate`를 고쳐 다시 렌더한다.

- **원문 글자 폭 안에 넣기**: 일부 UI 스프라이트(옵션 항목·이름 라벨 등)는 게임이 원문 글자 폭만큼만 잘라 그린다.
  이런 텍스처는 한국어를 원본 알파의 가로 extent(알파>0 열 범위) 안에 맞춘다. 넘치면 화면에서 잘린다.
- **채널 순서 확인**: 헤더 플래그가 실제 바이트 순서와 다른 텍스처가 있다(예: TID가 RGBA로 표시돼도 ARGB로 저장).
  새 raw 포맷을 처음 디코드하면 색이 알려진 스프라이트로 확인하고, 틀리면 순서를 명시한다
  (`engines/vn-common/tools/tid_image.py ... --order argb`). 읽기·쓰기에 같은 순서를 쓴다.

### imagegen 할당량 대비

imagegen 대상은 분석 직후 한 job 파일(`IMAGEGEN_QUEUE.tsv`)에 **전부, 처리 순서와 함께** 먼저 올린다. 행마다 상태
(`queued/running/done/failed/typeset`)와 시도 횟수를 남겨 할당량 소진·세션 중단 뒤 다음 에이전트가 남은 행부터 이어
가게 한다. 결과를 기다리는 동안 imagegen이 아닌 대상은 조판으로 먼저 끝낸다. 마지막 라운드에 아직 `queued`/`running`인
행은 더 기다리지 않고 조판으로 마무리해 `origin=agent-typeset`로 기록한다.

## 실행 경로

| 환경 | 동작 |
|---|---|
| Codex + 내장 `$imagegen` | `view_image`로 local reference를 확인하고 `image_gen.imagegen`에 `referenced_image_paths`로 전달해 edit |
| 내장 imagegen 없음 | 계획·분석까지만 하고 `hold-for-imagegen-review`; API/CLI나 로컬 raster 생성기로 폴백하지 않음. 단, 작업장 지침(AGENTS.md 등)에 사용자의 "imagegen 2회 실패 시 조판" 규칙이 있고 사용자가 권장안 진행을 지시했다면 프로젝트 한정 override(`policies/user_instruction.json`, `prior_history/<key>.json`에 **0회 호출·도구 없음**을 사실대로 기록)를 만들고 `origin=agent-typeset`로 진행한다. validator의 시도 횟수 항목은 해소할 수 없으므로 `image_status=qa_ready_with_exception (agent-typeset, imagegen unavailable)`로 기록하고 픽셀·alpha·canvas 검사는 그대로 엄격히 통과시킨다. 시도 기록을 지어내지 않는다 |
| 다른 에이전트 세션 → Codex CLI 호출 | 로고·장식 글자처럼 조판이 어려운 대상만 `IMAGEGEN_QUEUE.tsv`에 넣고 `codex exec`를 비대화식으로 호출한다. 실행당 내장 imagegen edit 1회, 대상당 최대 2회, 2회 실패 시 조판으로 마무리. Codex 샌드박스는 대괄호(`[...]`)가 든 경로에서 셸을 띄우지 못하므로 대괄호 없는 스크래치 폴더에서 `--skip-git-repo-check`로 실행하고 결과를 바이트 그대로 타이틀 트리로 복사한다. 프롬프트가 비지 않았는지 확인한다. 이미지 생성 없이 끝난 실행은 시도로 세지 않고 `preflight-NN.*`로 따로 기록한다. 자기 PID만 기다리고 다른 codex 프로세스는 건드리지 않는다. 안전 시스템이 거부한 문구는 우회 재시도하지 않고 조판으로 마무리한다. **사용자용 imagegen 인계 문서(`IMAGEGEN_HANDOFF.md` 등)를 만들지 않는다.** 에이전트가 직접 호출해 끝낸다. 호출은 공용 브로커로만 한다(새 스크립트·브로커를 만들지 않는다). 브로커는 제공자를 `--providers codex,agy,unity` 순서로 시도하고, 이미지를 돌려주지 못한 제공자(사용 한도·로그인·미설치·지출 한도 없음)는 시도로 세지 않고 다음 제공자로 넘어간다. **Codex·agy 할당량이 모두 떨어져도 imagegen을 멈추거나 조판으로 바꾸지 않는다.** 지출 한도가 남아 있는 동안 Unity AI로 계속 진행한다. 조판으로 마무리하는 경우는 둘뿐이다: 이미지를 받았지만 불합격인 시도가 2회 쌓였을 때, 또는 세 제공자 모두 이미지를 돌려주지 못할 때(Unity AI 지출 한도 소진 포함). agy(Antigravity CLI 이미지 서브에이전트)는 할당량이 작아 로고·장식 글자에 우선 쓰고, Unity AI(`unity ai generate`, GPT Image 2.6 Sunburst)는 UI 글자 교체에 강하며 사용자가 정한 `unity ai consent set` 지출 한도 안에서만 실행된다: `npm run image:codex -- --src <원본 crop.png> --out <결과.png> --ja "<원문>" --ko "<한국어>" [--style "<채움·외곽선·그림자>"] [--region x,y,w,h [--crop-margin <px>]] --receipt <...>/imagegen/IMAGEGEN_RECEIPT.jsonl --attempt <1|2>`. 대괄호 없는 임시 폴더 실행, 프롬프트 템플릿(`-i`가 가변 인자라 프롬프트를 앞에 둔다), 캔버스 맞춤(Codex·agy는 1:1·3:2·2:3이 아닌 원본을 가장 가까운 비율로 가장자리 반복 패딩 후 같은 상자를 잘라 돌려받아 찌그러지지 않음; `--pad off`는 예전 늘이기), 영역 밖 원본 보존, 출처 기록을 브로커가 처리한다. 스프라이트가 여러 개 든 아틀라스는 `--region`과 `--crop-margin`을 함께 줘서 영역(+여백)만 보낸다 — Unity AI는 캔버스 전체를 다시 그려 다른 스프라이트까지 바뀐다. `--region` 없는 실행은 영수증에 `full_canvas: true`로 남고 글자 밖 픽셀을 보호하지 않는다. 종료 코드 1(이미지 없음)은 시도로 세지 않는다. Unity AI를 쓴 배치가 끝날 때마다 `unity ai credits`로 이번 배치에 쓴 크레딧과 남은 크레딧을 확인해 보고·`IMAGEGEN_RECEIPT` 옆 기록에 남긴다. 컨텍스트가 모자라면 큐 상태만 남기고, 다음 에이전트가 이어서 직접 호출한다 |
| 사용자가 ChatGPT UI 결과를 제공 | `origin=user-supplied`로 검증하며 agent-generated tool call로 가장하지 않음 |
| 프로젝트별 2회 후 조판 명시 | 안전상 허용된 대상에서만 두 독립 실패 증거를 확인한 뒤 `origin=agent-typeset`로 새 후보 조판·검증 |

내장 호출은 API 키를 요구하지 않는다. 현재 tool surface는 GPT Image 모델과 quality를 노출하지
않으므로 `model=provider-selected`, `quality=provider-managed`로 기록한다. `gpt-image-2/high`를
증거 없이 주장하지 말고 결과 합격률로 품질을 통제한다.

## 절차

아래 번호 절차는 기본 best-of-3 경로다. 위 프로젝트별 override에는 그 절차의
3–4회 호출·imagegen 전용 생성/receipt 제한 대신 override 조항을 우선 적용한다.

1. 범위·경로·원본/reference hash·stable key·glossary·분위기·스타일·edit region/anchor를
   재확인한다. 기존 canonical candidate에 다른 hash가 있으면 덮어쓰지 않고 `BLOCKED`다.
2. local reference를 `view_image`로 직접 확인한다. reference가 없거나 분석 hash와 다르면
   생성하지 않는다.
3. `prompts/<stable-key>.txt`에 계약의 exact prompt를 기록한다. 최소한 다음을 구체화한다.
   - `Image 1 = edit target`, `tool: image_gen.imagegen`, `chatgpt-built-in`
   - `candidate_policy: best-of-3-fail-closed`, `minimum_candidates: 3`
   - 제거할 원문, `remove_source_text: complete`, `no_overlay: true`, 정확한 한글
   - 분위기, 서체 인상/굵기/획 끝, 색/그라데이션, 외곽선/그림자/발광, 질감/재질/광원,
     자간/행간/baseline/정렬
   - `preserve_layout: exact`, alpha policy, exact edit regions, 영역 밖 픽셀 exact

   `same`, `original`, `N/A` 같은 대체값과 text-to-image 재생성을 금지한다. 원문 glyph·외곽선·
   그림자·발광·안티앨리어싱을 먼저 완전히 제거하고 배경을 복원한 뒤 한글을 한 번만 렌더링하도록
   명시한다.
4. 같은 byte-exact reference와 같은 prompt로 `image_gen.imagegen`을 **별도 호출 3회** 실행한다.
   각 tool result의 generated artifact를 픽셀 변환 없이 새
   `for_translation/attempts/<stable-key>-attempt-<NN>` 파일로 byte-copy한다. 한 호출의 여러 출력,
   이미 저장한 output의 복제, 이전 후보의 rename은 독립 시도로 세지 않는다. 매 호출은 이전
   후보가 아닌 같은 reference에서 시작해 선언된 모든 영역만 편집한다. 영역이 너무 조밀해 한
   호출로 안전하게 처리할 수 없으면 추적되지 않는 연쇄 편집 대신 분석 계획을 분할하거나
   `BLOCKED`로 둔다.
5. source/reference/기존 candidate를 생성 도구로 직접 덮어쓰지 않는다. Python/Pillow/OpenCV,
   ImageMagick, SVG/HTML/canvas 또는 임의 스크립트로 글자·배경·alpha를 생성·삭제·합성하지
   않는다. 내장 도구 반환 파일의 byte-copy와 읽기 전용 decoder/probe만 허용한다. 예외는 아래
   `image:normalize-size`와 `image:compose-alpha` 게이트뿐이다.
6. 세 후보를 모두 before/after로 검사한다. 원문 흔적/no-overlay, 정확한 한글, 원본 분위기·서체·
   색·외곽선·재질·광원·자간/baseline, canvas/layout/alpha와 영역 밖 변형을 각각 판정한다.
   - 전 항목 통과: `qualified`
   - 가장 우수한 합격 후보 하나: `selected`
   - 한 항목이라도 실패: `rejected`와 구체적 사유

   첫 결과를 자동 채택하지 않는다. 3개가 모두 실패하면 필요할 때 네 번째 독립 호출까지만
   허용하고, 그래도 실패하면 `hold-for-imagegen-review`로 멈춘다. 선택 output은 비어 있는
   canonical 경로로 byte-preserving rename하고 기존 파일은 절대 교체하지 않는다.
7. 동일 decoder로 source/선택 후보의 header 없는 RGBA8 probe를 만들고 receipt schema 3와
   `IMAGE_GENERATION_MANIFEST.tsv`를 작성한다. receipt는 `image_gen.imagegen`,
   `chatgpt-built-in`, `provider-selected`, `provider-managed`, `best-of-3-fail-closed`, 모든 시도
   path/hash/QA 상태, 정확히 하나의 `selected_attempt`를 포함해야 한다. 이 상태에서 validator의
   유일한 오류가 canvas width/height이고 PNG/RGBA8 및 종횡비가 exact이면 다음을 dry-run한다.

   ```bash
   npm run image:normalize-size -- \
     --project-root "<프로젝트 루트>" \
     --manifest "<프로젝트 루트>/30_translation/image_translation/IMAGE_GENERATION_MANIFEST.tsv" \
     --stable-key "<stable-key>"
   ```

   `ELIGIBLE`일 때만 `--apply`를 추가한다. 이 명령은 raw candidate/probe/schema 3 receipt를
   보존하고 `normalized/`의 새 PNG·probe와 schema 4 receipt를 만든다. crop/pad/종횡비 변경,
   PNG 외 포맷, 다른 validator 오류가 있으면 실패하며 resize 뒤 alpha·영역 밖 RGBA·영역 안 변경
   검사를 다시 통과하지 못해도 실패한다.
   alpha를 잃은 `edit-region-only` 후보는 같은 후보와 exact alpha-mask prompt로 imagegen을 3회
   독립 호출한다. grayscale/white-opaque mask의 edge·transparency intent를 전수 QA하고 mask
   schema 1 receipt에서 하나만 selected로 기록한 뒤 다음을 dry-run한다.

   ```bash
   npm run image:compose-alpha -- \
     --project-root "<프로젝트 루트>" \
     --manifest "<프로젝트 루트>/30_translation/image_translation/IMAGE_GENERATION_MANIFEST.tsv" \
     --stable-key "<stable-key>" \
     --mask-receipt "30_translation/image_translation/receipts/alpha_masks/<stable-key>.json"
   ```

   `ELIGIBLE`일 때만 `--apply`를 추가한다. 합성기는 candidate RGB를 바꾸지 않고 edit region 안
   alpha만 mask Rec.709 luminance로 교체하며 영역 밖 alpha는 source에서 exact 복구한다. 영역 밖
   RGB drift, 다른 QA 오류, mask canvas/opacity/grayscale/provenance 오류는 `BLOCKED`다.
8. 다음 검증을 실행한다.

   ```bash
   node "$GT_HOME/scripts/validate-image-translation.mjs" \
     --project-root "<프로젝트 루트>" \
     --manifest "<프로젝트 루트>/30_translation/image_translation/IMAGE_GENERATION_MANIFEST.tsv"
   ```

   alpha policy, 영역 밖 decoded RGBA diff 0, canvas/format/color mode·anchor·atlas rect exact,
   원문 완전 제거, no-overlay, 원본 느낌과 한글 상태가 모두 통과해야 한다. `Issues: 0` 없이
   manifest를 수동으로 `verified`로 바꾸지 않는다.
9. extract→import→re-extract 왕복을 검사한다. 전 행의 현재 manifest/receipt/probe가 검증된
   뒤에만 `image_status=translated`를 기록하고 `gt-image-qa`로 진행한다.

## 산출물

- `IMAGE_PLAN.tsv`, `IMAGE_GENERATION_MANIFEST.tsv`
- `reference/`의 원본 이미지와 atlas map
- `for_translation/attempts/`의 3–4개 독립 출력과 선택된 canonical 후보
- `prompts/`, `receipts/`, `probes/`의 prompt·내장 imagegen provenance·decoded RGBA 증거

## 완료 기준

- [ ] required 대상에 누락·추가·중복이 없음
- [ ] 모든 agent-generated 대상에 schema 3, 검증된 size-normalization schema 4, 또는 alpha-mask composition schema 5 best-of-3 receipt와 정확히 하나의 합격 선택 후보가 있음
- [ ] 기본 경로에서는 API/CLI/Python raster 생성 0건; 사용자 지정 조판 경로는 명시적 범위·시도·도구 provenance와 원본/reference/기존 candidate 비덮어쓰기를 확인
- [ ] 원문 흔적·겹쳐쓰기 0건, 정확한 한글과 원본 시각적 정체성 검사 통과
- [ ] canvas·format·alpha·atlas·anchor·보존 영역 검사와 validator `Issues: 0`
- [ ] 왕복 결과가 허용 목록과 일치하고 `image_status=translated`가 현재 hash에 귀속됨
