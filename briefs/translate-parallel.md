# 일괄 번역 병렬 작업자 (vars: P, W, RANGE, PREFIX)

W = 작업자 이름(A, B, ...), RANGE = 단위가 붙은 내 범위(`export 줄 a-b` 또는 `n a-b`), PREFIX = 내 파트 접두어(`PA`, `PB`).
규약 전문: `common/harness-performance.md` §6. 보고는 한국어 3줄: 이번 실행 행 수·토큰, 내 범위 잔여, 다음 export 줄.

1. `P\30_translation\RESUME.md`만 읽는다(용어·말투). 스킬·긴 문서는 읽지 않는다.
2. 상태 파일: W=A는 `RESUME.md` State 줄, 그 외는 `P\30_translation\STATE_<W>.txt` 한 파일만 쓴다. 남의 상태 파일은 읽기만.
3. RANGE의 단위를 먼저 확인한다. `n` 범위면 `gaps -p P`로 export 줄로 바꿔 적는다. 단위가 없으면 시작하지 않고 보고한다.
4. `next`를 쓰지 않는다. 내 남은 구간: `bulk_tool.py gaps -p P --from <a> --to <b>` (export 줄).
   원문: `bulk_tool.py slice -p P --from <export 줄> --count 400 --todo` (`@next`가 다음 시작 줄, b를 넘으면 멈춤).
5. 파트는 `P\30_translation\text\batches\bulk\out\<PREFIX><첫n>.tsv`(`n<TAB>번역`, 250행 이하)에만 쓴다.
   다른 접두어 파트는 열어 고치지 않는다. 남의 범위 문제는 내 상태 파일에 n·원인만 적는다.
6. 반복: 메시지마다 파트 쓰기 + 다음 slice 읽기. 중간 `check`·`check-all`은 하지 않는다.
7. 고정 표기: `・` `·` `。` 금지(쉼표·공백·마침표), 원문 전각 독백 괄호 `（）`는 전각 유지, 플레이어 이름 토큰 바로 뒤 조사 금지.
   보류(HELD)는 RESUME.md 기준만 적용하고 `HELD_FOR_USER.tsv` 끝에 덧붙인다.
8. 내 범위 `gaps`가 0행이면 상태 파일에 "완료"를 적는다. 전체 `gaps -p P`도 0행이면(내가 마지막) `dupfill` →
   `check --adapter <A> --ko-punct` 1회: 내 파트 실패 행만 고치고, 남의 파트 행은 n·원인만 보고한다. 병합하지 않는다.
