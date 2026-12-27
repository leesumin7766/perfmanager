# 9단계 보고서: LLM 응답 비교 (서버) (상태: 검수 통과)

## 검수 (2026-12-27)

- 1차 검수에서 결함 12건을 찾아 돌려보냈고, 모두 고친 것을 확인했다. 1~7번과 9번은 같은 재현을 다시 돌려 확인했다(1번은 아래 실제 서버 확인으로).
- 전체 테스트(`tools/run_tests.py`): 375개 모두 1번 이상 통과, 건너뜀 0개, 첫 실행 통과 358개, 소켓 오류 실패 16번. 8단계에서 통과하지 못했던 `test_run_real.py`도 통과했다.
- 소켓 오류로 분류되지 않은 실패 1번: `test_three_consecutive_failures_halt_only_that_model`(요청 5개 중 4개만 도착). 다시 돌려 통과했다. 접속 하나가 소켓 오류로 실패한 것으로 추정하며, 테스트가 오류 문구를 남기지 않아 확정하지 못했다.
- 개발 담당이 남긴 의문(`test_stats_endpoint_matches_stored_values_by_hand`): 가짜 수집기가 20ms마다 값을 만드는데 테스트가 종료 전에 값이 없다고 가정했다. 제품 결함이 아니다. 테스트가 그 값을 먼저 지우도록 검수에서 고쳤다.
- DB 변경: 실제 DB와 진행 중인 24시간 측정 DB(값 39,890개)의 복사본으로 확인했다. 바꾸기 전과 후의 모든 행이 같고, 백업도 같고, 무결성 검사를 통과했다. 원본은 읽기만 했다.
- 실제 서버(8003, 임시 폴더, 따로 만든 HTTP/1.1 chunked 가짜 LLM): 등록, 연결 확인, 외부 서버 차단, Windows 측정과 함께 두 모델 비교, 자동 완료, 통계, 엑셀, 답변 도중 종료(0.2초)를 확인했다. API 키는 데이터 폴더, 로그, 엑셀에 없었다.
- 확인하지 못한 것: 실제 Ollama와 실제 OpenAI 호환 서버, https 서버.

---

# 개발 담당 기록

2026-12-27, 브랜치 `feature/09-llm` (commit 하지 않음). 서버 기능은 모두 구현했고, 실제 서버에서 등록부터 엑셀 저장까지 확인했다. 전체 테스트는 아직 한 번도 통과하지 못했다. 이유는 `test_app.py::test_tables_and_data_survive_restart`가 항상 실패하기 때문이다(아래 "승인 요청").

## 만든 것

- **DB** (`db.py`): `runs.job` 열, `run_targets.kind`에 `llm`과 `load` 추가, `llm_models`와 `llm_answers` 표. `PRAGMA user_version`으로 판을 구분한다(0 = 9단계 이전, 1 = 지금). 0판 DB는 `perfmanager.v0.bak`(번호 붙임, 덮어쓰지 않음)으로 백업한 뒤 한 트랜잭션으로 바꾼다. `run_targets`는 새 표로 옮기고 `rowid`를 그대로 옮긴다. 1판보다 새 DB는 아무것도 바꾸지 않고 한국어 오류로 멈춘다.
- **LLM 통신** (`llm_client.py`): Ollama(`/api/chat`)와 OpenAI 호환(`/chat/completions`) 스트리밍. 리다이렉트를 따르지 않고, 연결 10초, 답변 전체는 `timeout_sec`, 한 줄 4MB, 답변 2,000,000자 제한. 취소는 0.2초 간격으로 확인한다. 오류 문구는 API 키를 `***`로 바꾼 뒤 300자로 자른다. 외부 주소 판정은 루프백, 사설 IP, `localhost`만 내부로 본다(이름은 DNS로 조회하지 않음).
- **작업** (`jobs/base.py`, `jobs/llm.py`): 질문 순서는 반복 → 질문 → 모델. 요청은 한 번에 하나. 같은 모델이 연속 3번 실패하면 그 모델만 중단한다. 답변마다 `llm_answers` 한 행과 수치 `samples`를 남긴다. 종료 요청이 오면 받고 있던 답변을 `cancelled`로 남기고, 보내지 않은 질문은 남기지 않는다. 멈추지 못하면(15초) 그 뒤의 늦은 답변은 기록하지 않는다.
- **측정과 API**: 측정 시작 본문에 `job`을 붙인다. 장비 없이 작업만으로 측정할 수 있고, 둘 다 없으면 422다. 작업은 장비와 자체 사용량이 시작된 뒤에 시작한다. 작업이 끝나면 측정도 자동으로 끝난다. 장비가 모두 실패해도 작업이 진행 중이면 계속한다. 작업 대상이 하나라도 실패하면 측정도 실패다. 작업 설정은 `runs.job`에 객체로 저장하고 API 키는 넣지 않는다. 모델 API: 목록, 등록, 삭제(진행 중 측정이 쓰면 409), 연결 확인(`ok`, `model_found`, 접속 실패는 502). 답변 조회: `GET /api/runs/{id}/answers`.
- **통계와 엑셀**: LLM 대상은 측정 공백을 계산하지 않는다. 엑셀에 `LLM 응답` 시트를 추가한다(측정 공백 다음, 값 시트 앞). 셀 글자는 모두 문자로 넣고(`=1+1`, 링크가 수식이 되지 않음), 셀 한도를 넘으면 자르고 "(이하 생략)"을 붙인다.

## 변경한 파일

- 수정: `backend/perfmanager/db.py`, `export.py`, `main.py`, `routers/devices.py`, `routers/runs.py`, `run_active.py`, `run_store.py`, `runs.py`, `schemas.py`, `stats.py`, `backend/tests/test_run_real.py`(typeperf와 vmstat 검사를 "시작 전보다 늘지 않음"으로 바꿈, 지시서대로)
- 새 파일: `backend/perfmanager/llm_client.py`, `backend/perfmanager/jobs/__init__.py`, `jobs/base.py`, `jobs/llm.py`, `backend/perfmanager/routers/llm.py`, `backend/tests/fake_llm.py`(테스트 전용 가짜 LLM 서버), `backend/tests/schema_v0.py`(0판 스키마 사본), `backend/tests/test_migration.py`(10개), `test_llm_client.py`(34개), `test_llm_job.py`(13개), `test_llm_api.py`(24개)

라이브러리는 추가하지 않았다. 기존 테스트 기대값은 `test_run_real.py`의 두 검사와 `test_app.py`의 표 목록 한 줄(2차 승인)만 바꿨다. 2차에 새로 만든 파일은 `backend/tests/test_llm_fixes.py`(회귀 테스트 35개)다.

## 실제 서버 확인 (완료 조건 2)

임시 데이터 폴더와 8002 포트, 가짜 LLM 두 개(Ollama 형식, OpenAI 호환 형식, 키 확인 있음)로 확인했다. 8000과 8001, `pm-long`, `autotest-*`, `coco-*`는 건드리지 않았다. 흐름 확인 스크립트는 `scratchpad\llm9\drive_8002.py`다.

- 등록: 두 모델 모두 201. `external`은 `False`.
- 연결 확인: Ollama 모델 `ok`, `model_found` 참. OpenAI 형식은 키 없이 502(HTTP 401), 키를 넣으면 `ok`와 `model_found` 참.
- 측정: 작업만으로 시작(201), 두 모델 × 질문 두 개 모두 `completed`. 측정은 자동으로 `completed`로 끝났다.
- 답변과 수치: 답변 네 개 모두 완료. Ollama 생성 속도 6.0 토큰/초(9 ÷ 1.5초, 서버 값으로 계산). OpenAI 형식은 첫 조각 기준 식으로 6.2 토큰/초.
- 통계: LLM 대상의 `gaps`는 빈 목록. 목록 응답의 `job_type`은 `llm`.
- 엑셀: `GET /api/runs/2/export` 200, Content-Type은 xlsx, 한글 파일 이름 `filename*=UTF-8''...`. 시트: `측정 정보, 통계, 측정 공백, LLM 응답, 1_로컬 Ollama, 2_OpenAI 호환, 3_perfmanager`. LLM 응답 시트에 질문, 답변, 수치가 맞게 들어 있다. 측정 공백 시트는 "없음".
- 키가 디스크에 없음: 데이터 폴더 전체의 모든 파일과 엑셀 파일 바이트에 키가 없다.

## 전체 테스트 (`..\.venv\Scripts\python ..\tools\run_tests.py`, 1차 실행)

출력 전체:

```
테스트 340개, 첫 실행에서 통과 305개, 소켓 오류 실패 48번, 93초

[한 번도 통과하지 못함] 1개
  tests/test_app.py::test_tables_and_data_survive_restart

[건너뜀] 0개

[실행되지 않은 파일] 0개

[소켓 오류로 볼 수 없는 실패(직접 확인할 것)] 10개
  tests/test_launcher.py::test_error_after_start_is_reported_as_running_error | AssertionError: assert 'perfmanager가 실행 중 오류로 멈췄습니다.' in '포트 61339을 다른 프로그램이 사용 중입니다.\n그 프로그램을 끈 뒤 다시 실행하세요. 다른 주소로 바꾸어 열지 않습니다.\n'
  tests/test_app.py::test_tables_and_data_survive_restart | AssertionError: assert {'devices', '..., 'runs', ...} == {'devices', '...s', 'samples'}
  tests/test_app.py::test_tables_and_data_survive_restart | AssertionError: assert {'devices', '..., 'runs', ...} == {'devices', '...s', 'samples'}
  tests/test_app.py::test_tables_and_data_survive_restart | AssertionError: assert {'devices', '..., 'runs', ...} == {'devices', '...s', 'samples'}
  tests/test_app.py::test_tables_and_data_survive_restart | AssertionError: assert {'devices', '..., 'runs', ...} == {'devices', '...s', 'samples'}
  tests/test_app.py::test_tables_and_data_survive_restart | AssertionError: assert {'devices', '..., 'runs', ...} == {'devices', '...s', 'samples'}
  tests/test_app.py::test_tables_and_data_survive_restart | AssertionError: assert {'devices', '..., 'runs', ...} == {'devices', '...s', 'samples'}
  tests/test_ssh.py::test_wrong_password_is_502_style_error_without_echo | AssertionError: assert '인증에 실패했습니다' in '서버에 연결하지 못했습니다.'
  tests/test_shutdown_grace.py::test_ctrl_c_with_a_stuck_connection_still_finishes_and_exits_0 | AssertionError: 자식이 끝나지 않았거나 종료 코드가 1입니다. 로그 끝: b'   self.close()\r\n  File "C:\\Python313\\Lib\\asyncio\\proactor_events.py", line 694, in close\r\n    self._close_self_pipe()\r\n  File "C:\\Python31
  tests/test_shutdown_grace.py::test_clean_ctrl_c_is_not_slowed_and_exits_0_without_traceback | AssertionError: 종료 코드 1. 로그 끝: b'   self.close()\r\n  File "C:\\Python313\\Lib\\asyncio\\proactor_events.py", line 694, in close\r\n    self._close_self_pipe()\r\n  File "C:\\Python313\\Lib\\asyncio\\

[비정상 종료] 0개

결과 파일: C:\Users\admin\AppData\Local\Temp\perfmanager-tests-_0e1ze7r
RUN_TESTS_EXIT=1
```



### 판정

- 340개 중 305개가 첫 실행에서 통과. 나머지는 재시도로 확인.
- **소켓 오류가 아닌 실패 1개(결정 필요)**: `tests/test_app.py::test_tables_and_data_survive_restart`. 테스트가 표의 목록을 정확히 다섯 개로 기대한다(`projects, devices, runs, samples, run_targets`). 9단계가 `llm_models`와 `llm_answers`를 더하므로 이 기대값이 맞지 않는다. 지시서는 기존 테스트 기대값을 고칠 때 먼저 묻도록 했다. 그래서 고치지 않았다.
- **소켓 오류로 볼 수 없는 실패 10개의 원인**(각 항목을 직접 확인함):
  - `test_launcher::test_error_after_start_is_reported_as_running_error`: 병렬 실행에서 "포트가 사용 중"으로 실패. 단독 실행은 두 번 통과. 테스트 도우미가 빈 포트를 고른 뒤 놓아 주는 사이에 다른 테스트 프로세스가 그 포트를 잡은 것으로 보인다(확인하지 못함).
  - `test_app::test_tables_and_data_survive_restart` 6회: 위의 승인 대기 항목과 같은 원인.
  - `test_ssh::test_wrong_password_is_502_style_error_without_echo`: "서버에 연결하지 못했습니다"로 실패. 연결 단계의 소켓 오류가 원인이다. 단독 실행은 통과.
  - `test_shutdown_grace.py` 2개: 자식 서버가 이벤트 루프를 만드는 중 WinError 10014로 종료(8단계와 같은 원인). 로그 끝의 cp949 문구가 "잘못된 포인터 주소"다.

## 지시와 다르게 한 부분과 이유 (검수 확인 요청)

1. **HTTP를 `http.client`가 아니라 소켓으로 직접 씀**(지시서와 다름). 이 PC에서 다른 스레드가 막힌 소켓 읽기를 `shutdown`으로 깨울 수 없다는 것을 확인했다(`dbg_shutdown.py`). `http.client`는 응답을 읽는 중간에 시간 초과가 나면 읽은 데이터를 잃을 수 있다. 그래서 0.2초 간격으로 취소와 전체 제한 시간을 보는 자체 읽기 계층을 썼다. 리다이렉트 금지, 크기 제한, 연결 10초 등 지시서의 규칙은 그대로 지킨다. 이 방식을 받아들이는지 확인해 달라.
2. **API 키는 ASCII 인쇄 문자만 허용**(공백 없음). HTTP 헤더가 ASCII만 실을 수 있어서다. 한글 키는 422다.
3. **등록하지 않은 모델에 키를 보내면 422**. 지시서에 없는 판단이다. 키가 필요 없는 모델에 키를 보내는 것도 Windows 장비에 비밀번호를 보내는 것과 같이 막았다.
4. **이름 충돌은 409**(장비와 LLM 모델 이름이 같을 때). 지시서는 "막는다"만 적었다.
5. **엑셀 `LLM 응답` 시트 위치**: 측정 공백 다음, 값 시트 앞. 지시서에 위치가 없었다.
6. **답변을 한 번에 읽는다**: `LLM 응답` 시트는 질문 순서로 정렬해야 해서 모든 답변을 한 번의 조회로 읽은 뒤 쓴다. 답변이 많고 길면 메모리를 많이 쓴다. 다른 시트처럼 장비 하나씩 나눌 수 없었다.
7. **DB 백업은 sqlite3 백업 기능으로 복사하고, 행 수를 원본과 비교**한다(지시서의 "복사"를 검증까지 한 것).

## 검수 승인과 결과 (2차)

검수가 두 가지를 승인했다.
1. `test_app.py::test_tables_and_data_survive_restart`의 표 목록 기대값을 일곱 개로 바꿨다(한 줄). 바꾼 줄은 `{"projects", "devices", "runs", "samples", "run_targets", "llm_models", "llm_answers"}`다.
2. HTTP를 `http.client` 대신 소켓으로 직접 쓴다. 이유는 위 "지시와 다르게 한 부분" 1번에 그대로 남겼다. 이 PC에서는 다른 스레드가 막힌 소켓 읽기를 `shutdown`으로 깨울 수 없어서(`dbg_shutdown.py`로 확인), 취소와 전체 시간 제한을 지키면서 읽은 데이터를 잃지 않는 방법이 `http.client`에는 없었다.

## 검수 수정 12건 (2차)

각 수정에는 회귀 테스트가 있다(`backend/tests/test_llm_fixes.py`, 35개, 파라미터 포함). 고치기 전 코드에서 실패하는 것을 확인한 항목과 그렇지 않은 항목을 구분했다.

| # | 결함 | 고친 곳 | 회귀 테스트 | 고치기 전 코드에서 실패 확인 |
|---|---|---|---|---|
| 1 | 측정 시간이 접속 전부터 재어 `::1` 지연이 첫 글자와 전체 시간에 들어감 | `llm_client.py`: 요청 직전(`sent_at`)부터 잼. 전체 제한은 접속 전부터 | `test_connect_time_is_not_counted…`, `test_connect_time_still_counts_toward_the_total_limit` | 확인함(1.5초 지연이 측정에 들어감) |
| 2 | OpenAI 한 조각에 usage와 choices가 함께 오면 글자가 버려짐("안녕"→"안") | `_parse`가 한 줄의 usage, 글자, 끝 표시를 모두 처리 | `test_openai_chunk_with_usage_and_text_keeps_the_text` | 확인함(`'' == '안녕'`) |
| 3 | `"error": null`을 실패로 봄 | 값이 있을 때만 오류(두 형식 모두) | `test_ollama_error_null…`, `test_openai_error_null…`, `test_real_error_value_is_still_a_failure` | 확인함 |
| 4 | Ollama 끝 줄(`done: true`)의 글자를 버림 | 끝 줄의 글자를 더한 뒤 끝냄 | `test_글자_in_the_done_line_is_kept` | 확인함 |
| 5 | 요청을 만드는 사이에 종료가 오면 취소가 전달되지 않고 요청이 끝까지 감 | `_one`이 락 안에서 `_stop`을 다시 확인하고, 멈췄으면 보내지도 기록하지도 않음 | `test_stop_during_request_creation_sends_nothing` | 변이로 확인함(종료 확인을 빼면 실패) |
| 6 | 새 DB 생성 중 종료되면 표만 있고 판 번호가 0이어서 다음 실행이 `duplicate column name: job`으로 멈춤 | 새 DB의 표와 판 번호를 `BEGIN IMMEDIATE`…`COMMIT` 한 트랜잭션으로 만듦(`executescript` 제거). 이미 바뀐 것은 마이그레이션이 건너뜀 | `test_new_database_creation_is_all_or_nothing`, `test_half_migrated_database_with_job_column_is_repaired` | 두 번째는 재현 시나리오 그대로 만들어 통과 확인. 첫 번째는 고치기 전 코드를 되살리지 않아 확인하지 못함 |
| 7 | `base_url`의 공백, 줄바꿈, 제어 문자, ASCII가 아닌 글자가 요청 줄과 헤더를 깨뜨림 | 422 | `test_url_with_space…`(6개), `test_plain_url_is_accepted` | 고치기 전 코드를 되살리지 않아 확인하지 못함 |
| 8 | Host 헤더: 기본 포트도 붙고 IPv6가 대괄호 없이 나감 | 기본 포트는 뺌, IPv6는 `[...]` | `test_host_header_drops_default_port…`(7개), `test_host_header_is_what_goes_on_the_wire` | 확인함(7개 모두 실패) |
| 9 | `api_keys`의 `isdigit()`이 `²`를 통과시켜 `int()`에서 500 | `re.fullmatch(r"[0-9]+")` | `test_api_key_index_must_be_plain_digits`(5개), `test_api_key_index_with_plain_digits_is_accepted` | 변이로 확인함(`²`, `١` 두 개가 실패) |
| 10 | 엑셀 상태가 영어 `cancelled` | 답변 상태 표시: `완료`, `실패`, `중단` | `test_cancelled_answers_are_labelled_중단_in_the_workbook` | 고치기 전 코드를 되살리지 않아 확인하지 못함 |
| 11 | 엑셀 셀 한도를 글자 수로 셈(이모지 두 칸을 한 칸으로 셈) | UTF-16 단위로 세고, 글자 중간에서 자르지 않음 | `test_cell_limit_counts_utf16…`, `test_long_emoji_answer_is_cut_inside_the_workbook` | 고치기 전 코드를 되살리지 않아 확인하지 못함(고치기 전 방식은 40,000 단위를 넘김) |
| 12 | 답변 기록과 측정값 6개가 따로 저장되어 일부만 남을 수 있음 | `save_answer_with_samples`: 답변과 값을 한 트랜잭션으로. 작업은 `on_record(row, samples)` 하나만 부름 | `test_answer_and_values_are_written_together_or_not_at_all` | 함수가 새로 생겼으므로 고치기 전 코드와 비교하지 않음 |

추가로 바꾼 것:
- `_one`이 요청을 만드는 동안 종료 신호를 받으면 요청을 보내지 않는다(5번).
- 마이그레이션은 이미 바뀐 단계(`job` 열, `run_targets`의 새 CHECK)를 건너뛴다(6번).
- 사용하지 않게 된 `save_answer`와 `stored_samples`를 지웠다.
- `test_llm_job.py`의 콜백을 `on_record` 하나로 맞췄다.
- 고치기 전 `llm_client.py`를 되살려 1, 2, 3, 4, 8번의 회귀 테스트가 실패하는 것을 확인한 뒤, 고친 파일로 되돌려 같은 파일임을 확인했다.

## 확인 상태

- `test_llm_fixes.py` 35개: 고친 코드에서 전부 통과(1회).
- `test_llm_client.py`, `test_llm_job.py`, `test_migration.py`: 고친 코드에서 통과. 간헐적 실패는 모두 이 PC의 소켓 오류(WinError 10014)였다. 실패한 시도 하나의 로그에서 확인했다.
- `test_llm_api.py`: 소켓 오류가 많아 전부 통과한 실행은 아직 없다.

## 전체 테스트 2차 (`..\.venv\Scripts\python ..\tools\run_tests.py`, 수정 후)

출력 전체(파일 `scratchpad\run_tests_9_round2.txt`):

```
테스트 375개, 첫 실행에서 통과 275개, 소켓 오류 실패 312번, 242초

[한 번도 통과하지 못함] 32개
  tests/test_llm_api.py::test_device_failure_does_not_end_run_while_job_runs
  tests/test_llm_api.py::test_failed_model_makes_the_run_failed
  tests/test_llm_api.py::test_stop_during_a_hanging_answer_finishes_quickly
  tests/test_llm_api.py::test_export_has_llm_sheet_with_text_kept_as_text
  tests/test_run_stop.py::test_retry_clears_last_error_while_stopping
  tests/test_run_stop.py::test_force_gives_failed_with_pid_and_path
  tests/test_run_stop.py::test_failed_value_save_is_not_completed_and_retry_saves_once
  tests/test_run_stop.py::test_final_status_write_failure_is_retried
  tests/test_run_stop.py::test_info_answers_quickly_while_stop_is_slow
  tests/test_run_stop.py::test_one_device_failure_others_continue_and_run_is_failed
  tests/test_run_stop.py::test_db_storage_failure_marks_failed_never_completed
  tests/test_run_stop.py::test_delete_project_or_device_during_run_is_409
  tests/test_run_stop.py::test_stop_missing_and_finished_runs
  tests/test_run_stop.py::test_passwords_are_released_after_finish
  tests/test_run_numbers.py::test_run_after_project_delete_does_not_collide_with_old_folder
  tests/test_run_numbers.py::test_leftover_folder_is_not_reused_or_deleted_by_failed_start
  tests/test_run_numbers.py::test_project_delete_succeeds_even_if_folder_cannot_be_removed
  tests/test_run_numbers.py::test_active_endpoint_is_null_then_the_running_run
  tests/test_runs.py::test_remote_info_and_clock_offset_are_saved_after_linux_start
  tests/test_runs.py::test_second_start_while_running_is_409
  tests/test_runs.py::test_invalid_shape_is_422[body1]
  tests/test_runs.py::test_invalid_shape_is_422[body2]
  tests/test_runs.py::test_invalid_shape_is_422[body4]
  tests/test_runs.py::test_invalid_shape_is_422[body5]
  tests/test_runs.py::test_invalid_shape_is_422[body6]
  tests/test_runs.py::test_device_from_other_project_is_422
  tests/test_runs.py::test_password_rules_are_422
  tests/test_runs.py::test_linux_without_key_or_password_is_422
  tests/test_runs.py::test_password_is_not_in_response_db_or_files
  tests/test_runs.py::test_windows_values_are_saved_by_the_writer
  tests/test_runs.py::test_run_info_and_list
  tests/test_run_real.py::test_real_windows_linux_self_run_matches_raw_logs

[건너뜀] 0개

[실행되지 않은 파일] 0개

[소켓 오류로 볼 수 없는 실패(직접 확인할 것)] 8개
  tests/test_launcher.py::test_real_server_answers_on_the_given_port | assert None == b'{"status":"ok"}'
  tests/test_launcher.py::test_real_server_answers_on_the_given_port | assert None == b'{"status":"ok"}'
  tests/test_shutdown_grace.py::test_ctrl_c_with_a_stuck_connection_still_finishes_and_exits_0 | AssertionError: 자식이 끝나지 않았거나 종료 코드가 1입니다. 로그 끝: b'   self.close()\r\n  File "C:\\Python313\\Lib\\asyncio\\proactor_events.py", line 694, in close\r\n    self._close_self_pipe()\r\n  File "C:\\Python31
  tests/test_shutdown_grace.py::test_ctrl_c_with_a_stuck_connection_still_finishes_and_exits_0 | AssertionError: 자식이 끝나지 않았거나 종료 코드가 1입니다. 로그 끝: b'   self.close()\r\n  File "C:\\Python313\\Lib\\asyncio\\proactor_events.py", line 694, in close\r\n    self._close_self_pipe()\r\n  File "C:\\Python31
  tests/test_shutdown_grace.py::test_clean_ctrl_c_is_not_slowed_and_exits_0_without_traceback | AssertionError: 종료 코드 1. 로그 끝: b'   self.close()\r\n  File "C:\\Python313\\Lib\\asyncio\\proactor_events.py", line 694, in close\r\n    self._close_self_pipe()\r\n  File "C:\\Python313\\Lib\\asyncio\\
  tests/test_shutdown_grace.py::test_clean_ctrl_c_is_not_slowed_and_exits_0_without_traceback | AssertionError: 종료 코드 1. 로그 끝: b'   self.close()\r\n  File "C:\\Python313\\Lib\\asyncio\\proactor_events.py", line 694, in close\r\n    self._close_self_pipe()\r\n  File "C:\\Python313\\Lib\\asyncio\\
  tests/test_shutdown_grace.py::test_clean_ctrl_c_is_not_slowed_and_exits_0_without_traceback | AssertionError: 종료 코드 1. 로그 끝: b'   self.close()\r\n  File "C:\\Python313\\Lib\\asyncio\\proactor_events.py", line 694, in close\r\n    self._close_self_pipe()\r\n  File "C:\\Python313\\Lib\\asyncio\\
  tests/test_run_query.py::test_stats_endpoint_matches_stored_values_by_hand | AssertionError: assert {'count': 6, ..., 'p95': 55.0} == {'count': 5, ...6.0 ± 5.6e-05}

[비정상 종료] 0개

결과 파일: C:\Users\admin\AppData\Local\Temp\perfmanager-tests-mau3gwtn
RUN_TESTS_EXIT=1
```

### 판정

- 375개 중 275개가 첫 실행에서 통과. 소켓 오류 실패가 312번이었다. 실행 직전 이 PC에서 `socket.socketpair()`는 300번 중 256번 실패했다(85%). 1차 실행 때는 48번이었다. 이 상태로는 한 번 통과를 기대할 수 없다.
- **소켓 오류가 아닌 것으로 분류된 항목**
  - `tests/test_run_query.py::test_stats_endpoint_matches_stored_values_by_hand`: 값이 6개 나왔다(기대 5개). 같은 파일을 세 번 돌려 두 번 통과했고 한 번은 설정 단계의 소켓 오류로 실패했다. 기대값을 바꾸지 않았다. 원인은 확인하지 못했다. 이 테스트가 쓰는 가짜 Windows 수집기가 저장을 비동기로 하므로 정지 전에 값 하나가 더 저장되는 경쟁으로 보인다. 9단계가 바꾼 코드와는 관련이 없어 보인다(확인하지 못함).
  - `tests/test_launcher.py::test_real_server_answers_on_the_given_port`(2회)와 `tests/test_shutdown_grace.py` 3개: 자식 서버가 소켓 오류로 시작하지 못함(8단계와 같은 원인).
- **한 번도 통과하지 못한 32개의 대부분**은 TestClient의 이벤트 루프 생성 소켓 오류다(분류가 `socket`). 분류가 `socket`이라는 것은 실패 메시지에 WinError 10014 등이 있다는 뜻이다. 그중 `test_llm_api`의 4개 가운데 `test_export_has_llm_sheet…`와 `test_device_failure…`도 같은 방식으로 실패했다.

## 확인하지 못한 부분

- 전체 테스트가 한 번이라도 통과한 실행(이 PC의 소켓 상태가 회복되어야 한다).
- 고치기 전 코드에서의 실패 확인 중 6, 7, 10, 11, 12번(위 표).
- 실제 Ollama와 실제 OpenAI 호환 서버(외부 접속 금지라서 하지 않음. 가짜 서버로만 확인).
- 엑셀을 Excel 프로그램에서 여는 것(검수 몫).
- 긴 측정에서 메모리 사용량(LLM 답변 전체를 읽는 방식의 실제 크기).
- 실행 파일 빌드(이번 단계는 서버 기능만 다룸).
