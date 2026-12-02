# 일괄 번역 이어하기 (vars: P)

처리량만 목표로 한다. 보고는 한국어 3줄: 이번 실행 행 수·토큰, 누적/잔여, 다음 재개 지점.
작업자가 2명 이상이면 이 브리프 대신 `translate-parallel.md`를 쓴다.

1. `P\30_translation\RESUME.md`만 읽는다. 스킬·PLATFORM·ANALYSIS·WORK_LOG·전체 용어집은 읽지 않는다.
2. 재개 지점은 RESUME.md의 명령으로 `out/` 파트에서 구한다. 이전 실행이 끊겼어도 디스크에 있는 파트가 체크포인트다.
   구간 숫자의 단위(export 줄/n)를 RESUME에서 확인하고, 모르면 gaps로 확인한다
   (`bulk_tool.py gaps -p P`: `export a-b  n x-y`).
3. 원문은 `bulk_tool.py slice -p P --from <export 줄|n:N> --count 400 --todo`로 읽는다(마지막 줄 `@next`가 다음 시작
   export 줄). 타이틀별 `todo_slice.py` 사본은 폐기됐다. 새로 만들거나 복사하지 않는다.
4. 반복: 메시지마다 다음 `out/` 파트 쓰기 + 다음 원문 400~500행 읽기를 함께 한다. 파트별 검사·열람·재독·로그는 하지 않는다.
5. 수천 자짜리 템플릿 행이 이어지면 RESUME.md의 세그먼트 TM 절차(glossary-rules 규칙 10)를 따른다.
6. 보류(HELD)는 RESUME.md 기준만 적용한다. 새 보류 행은 `HELD_ROWS.tsv`와 `HELD_FOR_USER.tsv`(id, text 2열) 끝에
   덧붙이고, 기존 파일을 다시 쓰지 않는다. 보류가 0행이면 파일을 만들지 않는다.
7. 고정 표기: 가운뎃점·고리점(`・` `·` `。`)을 쓰지 않는다(쉼표·공백·마침표). 원문의 전각 독백 괄호 `（）`는 전각 그대로
   둔다. 플레이어 이름 토큰 바로 뒤에 조사를 붙이지 않는다(호칭·명사를 끼우거나 어순을 바꾼다).
8. 실행을 마치면 RESUME.md State 줄에 이번 실행 행 수·토큰·다음 지점(`export 줄 N`)을 적는다. `check`·`check-all`은
   실행마다 돌리지 않는다. 타이틀 전체가 끝났을 때(`next`가 all done)만 `dupfill` → `check --adapter <A> --ko-punct`
   1회(실패 행만 수정). 병합하지 않는다.
9. 컨텍스트가 부족하면 마지막 파트가 온전한지 확인하고 멈춘다.
