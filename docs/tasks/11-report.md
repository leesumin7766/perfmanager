# 11단계 보고서: k6·JMeter 연동 (서버) (상태: 검수 통과)

## 검수 (2026-12-27)

- 1차 검수에서 결함 8건을 돌려보냈고, 1~4번은 같은 재현으로, 나머지는 코드와 테스트로 고친 것을 확인했다.
- 실제 k6 0.50 확인: 로컬 이미지 `grafana/k6:0.50.0`을 부르는 `k6.exe`를 만들어 시험 서버에만 짧은 부하를 주었다.
  - 요청 542건의 평균, 중앙값, 95백분위, 최대, 실패율이 k6의 요약과 같다(k6는 표시할 때 버림).
  - 기준 미달(종료 코드 99)은 완료로 기록되고 사실이 남는다. 시나리오 오류는 k6가 알린 이유가 나온다.
  - 창 있는 콘솔에서 종료 1.1초, 요청 356건 모두 기록. 서버와 Windows 측정은 신호의 영향을 받지 않았다.
  - 서버를 강제로 끄면 `k6.exe`가 함께 끝났다(Docker 컨테이너는 이 확인 방법 때문에 남는 것이라 따로 지웠다).
  - 따옴표, `&`, `%`, 한글, 공백이 든 변수 값이 그대로 전달되고, 데이터 폴더 어디에도 남지 않았다.
  - 한글과 공백이 있는 시나리오 경로, 상대 경로 `import`가 된다. 다른 Origin은 403이다.
- 전체 테스트 503개: 두 번에 나누어 496개가 1번 이상 통과했다. 소켓 실패율이 50~60%인 시간대라 7개는 통과하지 못했고, 실패 이유는 모두 소켓 오류나 접속 실패다. 이 7개는 부하 기능의 테스트가 아니다. 소켓 상태가 나아진 18:41~18:43에 다시 돌려 7개 모두 통과했다(그중 3개는 한 번 더 소켓 오류로 실패한 뒤 통과). 이로써 503개 모두 1번 이상 통과했다. 한 번에 모두 통과한 실행은 없다.
- 소켓 오류로 분류되지 않은 실패는 접속 실패(제품이 문구로 바꿈), 자식 서버가 시작하지 못함, 다른 스레드의 요청 실패로 추정하며, 모두 다른 회차에서 통과했다.
- 알려진 한계: 도구가 쓴 원본 `result.csv`는 가리지 않는다. 시나리오가 주소에 비밀 값을 넣으면 남는다. 화면에서 안내한다. JMeter의 Transaction Controller 줄도 요청으로 센다.
- 확인하지 못한 것: 실제 JMeter, 실제 Windows용 k6.exe, 몇 시간짜리 부하.

---

# 개발 담당 기록

## 만든 것

- **작업 형식 `load`** (`backend/perfmanager/jobs/load.py`): `tool`(k6, jmeter), `tool_path`, `script_path`, `target_name`(생략하면 시나리오 파일 이름), `variables`(최대 50개). 경로는 이 PC의 절대 경로만 받고, 네트워크 경로(`\\서버\...`)는 막는다. k6는 `k6.exe`, JMeter는 `bin\ApacheJMeter.jar`가 있는 폴더, 시나리오는 k6 `.js/.ts/.mjs`, JMeter `.jmx`여야 한다. 목록과 셸을 거치지 않는 실행(`shell=False`).
- **도구 확인** `POST /api/load/check`: k6는 `k6 version`, JMeter는 폴더 파일과 `java -version`. 15초 제한. 실패는 422(입력) 또는 502(실행)와 한국어 이유.
- **결과 읽기** (`backend/perfmanager/load_results.py`): CSV를 1초마다 이어서 읽는다. 완성된 레코드만 쓰고, 따옴표 안의 줄바꿈과 쉼표를 지키고, 줄바꿈 없이 끝난 마지막 줄은 다음 읽기나 종료 때 읽는다. k6는 열 이름으로 찾고 `http_req_duration`과 같은 요청의 `http_req_failed`를 이름과 시각으로 짝지어 맞춘다. JMeter는 끝난 때(`timeStamp + elapsed`)를 쓴다.
- **초별 값**: `load_requests_per_sec`, `load_response_avg_ms`, `load_response_p95_ms`, `load_error_percent`, `load_users`. 3초가 지난 초만 저장하고, 늦게 온 줄은 `late_samples`로 센다. 요청 0건인 초는 앞뒤 60초 안에 결과가 있을 때만 `load_requests_per_sec`를 0으로 저장한다.
- **전체 결과**: `runs.job_result`(JSON). 전체와 요청 이름별로 요청 수, 실패 수, 실패율, 평균, 중앙값, 95백분위, 99백분위, 최대, 초당 요청 수(첫 요청 끝부터 마지막 요청 끝까지 1초 이상일 때만). 요청 이름은 200개까지 나누고 나머지는 "그 밖". 측정 조회 응답에 `job_result` 객체로 넣는다(진행 중이면 `null`).
- **실행과 종료** (`jobs/load.py`): 도구를 Job Object에 넣는다(`collectors/windows.py`의 함수를 그대로 쓴다). k6는 `CREATE_NEW_PROCESS_GROUP`으로 띄우고, perfmanager에 콘솔이 있을 때만 그 그룹에 `CTRL_BREAK`를 보낸 뒤 10초를 기다리고, 안 끝나면 Job Object를 끝낸다. JMeter와 콘솔이 없는 경우는 바로 Job Object로 끝낸다. 도구가 끝나면 남은 자식 프로세스도 Job Object로 없앤다.
- **종료 코드**: k6 0은 완료, 99는 완료에 `threshold_failed: true`(실패가 아님), 그 밖은 실패이고 콘솔 마지막 500자를 이유로 쓴다. JMeter 0은 완료. 사용자가 끝낸 경우는 값이 있으면 완료. 요청이 없으면 "측정값이 없습니다."(k6에 HTTP 지표 자체가 없으면 "HTTP 요청이 없는 시나리오는 지원하지 않습니다.").
- **값 가리기**: 변수 값은 `runs.job`에 넣지 않고 이름만 남긴다. 오류 문구, 요청 이름, 콘솔 기록(도구가 직접 출력한 값까지, 조각 사이에 걸친 값도)에서 `***`로 바꾼다. 8자 미만 값도 가린다. 콘솔 기록은 10MB까지만 쓰고 나머지는 버리되 계속 읽는다.
- **다른 사이트 요청 막기** (`backend/perfmanager/guard.py`, ASGI 미들웨어): `GET`, `HEAD`, `OPTIONS`가 아닌 `/api` 요청에 `Origin`이 있으면 `http://localhost:포트` 또는 `http://127.0.0.1:포트`이고 포트가 `Host`와 같아야 한다. 아니면 403(`Origin: null`도 403). 본문이 있는 `/api` 요청은 `Content-Type`이 `application/json`이어야 한다(뒤에 `; charset=...`이 붙어도 된다). 아니면 415. `Origin`이 없으면 그대로 받는다.
- **개발 화면 연결** (`frontend/vite.config.ts`): 프록시가 `Host`를 대상 주소로 바꾸고, 브라우저의 `Origin`을 `http://127.0.0.1:8000`으로 바꾼다. 서버의 검사는 그대로 둔다.
- **DB 판 2** (`db.py`): `runs.job_result TEXT` 열을 더했다. 새 DB는 2판. 0판은 백업 `perfmanager.v0.bak` 하나를 만들고 한 트랜잭션으로 2판까지 올린다. 1판은 `perfmanager.v1.bak`을 만들고 한 트랜잭션으로 2판을 만든다. 행은 그대로다.
- **실행 관리 정리** (`run_active.py`): `_start_job`은 작업 종류와 관계없이 쓴다. 작업이 대상 이름과 종류를 정하고, 대상을 적은 뒤 시작한다. 측정값은 `_job_samples`로 저장한다. `has_devices`는 그대로 쓴다.
- **엑셀** (`export.py`): 시트 `부하 결과`(전체와 요청 이름별, 늦게 온 줄 수, 짝이 맞지 않은 요청 수, k6 기준 미달 안내). `통계`와 값 시트에 부하 지표의 한국어 이름과 단위. `통계`의 부하 95백분위 옆에 "초마다 구한 값의 통계이며 전체 요청의 95백분위는 '부하 결과' 시트를 보세요."
- **통계 공백**: 부하 대상은 측정 간격과 관계없이 1초 기준으로 공백을 계산한다(`routers/runs.py`, `stats.py`). 백분위는 `stats.percentile`로 일반화했고 `percentile95`의 값은 그대로다.

## 테스트

### 새 테스트 파일

| 파일 | 내용 | 결과 |
|---|---|---|
| `test_load_results.py` (27개) | CSV 나누어 쓰인 줄, 따옴표와 줄바꿈, 읽기 도중 끊김, 열 순서, 빈 파일, 헤더만 있는 파일, 줄바꿈 없는 마지막 줄, 한글 바이트가 나뉜 경우, k6 짝 맞추기, JMeter 끝난 때, 초별 값, 3초 규칙, 늦게 온 줄, 0건인 초(앞뒤 60초 규칙), 이름 200개 제한, 초당 요청 수 1초 미만 규칙, 결과 없음 | 27 통과 |
| `test_load_job.py` (16개) | 실제 프로세스(가짜 도구): 종료 코드 0, 99, 3. 변수 값 가림(조각 사이에 걸친 값 포함). 요청 0건, HTTP 없음. JMeter 완료. 신호를 무시하는 도구(Job으로 끝남). JMeter는 바로 끝남. 자식 프로세스 0개. 10MB 제한과 끝까지 돌기. 공백과 한글이 있는 경로, `&` `"` `%` `^` 값이 그대로 전달됨. CTRL_BREAK가 도구 그룹에만 감(아래 참고) | 16 통과 |
| `test_load_direct.py` (36개) | 입력 검사(경로, 변수, 예약 이름, 장비 이름 겹침, 기본 대상 이름, 스키마 50개 제한), 실행 관리자로 시작부터 저장, 결과, 엑셀까지, 변수 값이 DB와 파일 어디에도 없음, 장비와 함께 같은 측정에 저장, 요청 0건 실패, 실행 중 두 번째 시작은 409, 다른 사이트 요청 규칙(ASGI 직접 호출), 0판과 1판 올리기(행 비교, 백업 이름), 새 DB는 2판 | 36 통과(같은 파일을 5번 연속 통과. 처음 한 번의 실패는 테스트 자체의 잘못된 확인(`"1" not in`이 임시 경로의 1에 걸림)이었고 고쳤다) |
| `test_load_api.py` (28개) | 같은 동작을 TestClient(HTTP)로 확인 | 아래 참고 |

### 기대값과 테스트 변경 (승인 내용과 함께)

검수 승인: 판 번호 2 때문에 바꿀 기대값은 `db.SCHEMA_VERSION`과 `SCHEMA_VERSION + 1`로 바꾼다. 새 DB가 2판인지는 숫자로 한 번 더 확인한다. 같은 이유의 기대값은 묻지 않고 바꾼 뒤 적는다.

- `test_migration.py`: `test_new_database_is_created_at_version_1` → `test_new_database_is_created_at_latest_version`(`SCHEMA_VERSION`과 숫자 2 둘 다 확인).
- `test_migration.py`: `test_newer_version_stops_without_changes`의 "더 새 판"을 2 → `SCHEMA_VERSION + 1`.
- `test_migration.py`: v0 마이그레이션 뒤 판 번호 확인 2곳(68행, 132행, 1 → `SCHEMA_VERSION`). 같은 이유.
- `test_migration.py`: 백업 대체 함수 `no_backup(_path)` → `no_backup(_path, _label="v0")`. 백업 함수에 판 이름을 넘기게 바뀌어서 맞춘 것이다. 기대값은 바뀌지 않았다.
- `test_llm_fixes.py`: 판 번호 확인 2곳(176, 190행, 1 → `SCHEMA_VERSION`)과 `SCHEMA_VERSION` import.
- 기대값은 아니지만 실패를 막으려고 고친 것: 없음. 기존 테스트 기대값은 위 외에는 바꾸지 않았다.

### 전체 실행 (`tools/run_tests.py`, 한 번)

출력 전체(이 실행은 아래 "버그 수정" 이전에 한 것이다):

```
테스트 487개, 첫 실행에서 통과 376개, 소켓 오류 실패 378번, 309초

[한 번도 통과하지 못함] 31개
  tests/test_export.py::test_stats_sheet_matches_api_and_hand_values
  tests/test_export.py::test_numbers_are_not_rounded_and_formats_are_set
  tests/test_export.py::test_response_headers_carry_korean_file_name
  tests/test_app.py::test_project_crud
  tests/test_app.py::test_device_crud
  tests/test_app.py::test_device_invalid[body4]
  tests/test_app.py::test_device_invalid[body5]
  tests/test_app.py::test_device_invalid[body10]
  tests/test_linux_collector.py::test_check_api_flow_accept_then_ok_then_changed
  tests/test_linux_collector.py::test_check_api_changed_key_is_409_before_any_login
  tests/test_llm_api.py::test_model_crud_and_external_flag
  tests/test_llm_api.py::test_job_only_run_completes_by_itself_with_answers_and_samples
  tests/test_llm_api.py::test_job_with_devices_ends_when_job_finishes_and_device_keeps_going
  tests/test_llm_api.py::test_run_needs_devices_or_a_job
  tests/test_llm_api.py::test_job_validation_limits_are_422
  tests/test_llm_api.py::test_deleting_a_model_used_by_a_running_run_is_409
  tests/test_llm_api.py::test_device_failure_does_not_end_run_while_job_runs
  tests/test_llm_api.py::test_failed_model_makes_the_run_failed
  tests/test_llm_api.py::test_stop_during_a_hanging_answer_finishes_quickly
  tests/test_llm_api.py::test_api_key_is_sent_but_never_written_to_disk_or_responses
  tests/test_llm_api.py::test_export_has_llm_sheet_with_text_kept_as_text
  tests/test_llm_api.py::test_long_answer_is_cut_with_a_note
  tests/test_run_fixes.py::test_values_outside_start_and_end_are_dropped
  tests/test_run_fixes.py::test_self_usage_failing_mid_run_is_visible_and_run_continues
  tests/test_run_query.py::test_samples_validation_and_404s
  tests/test_run_query.py::test_samples_are_ordered_by_time_and_after_filters
  tests/test_run_query.py::test_stats_endpoint_matches_stored_values_by_hand
  tests/test_run_query.py::test_stats_mark_no_gap_for_linux_while_running
  tests/test_runs_errors.py::test_host_key_409_keeps_fields_when_cleanup_leaves_something
  tests/test_runs_errors.py::test_mark_failed_db_error_is_retried_later
  tests/test_run_real.py::test_real_windows_linux_self_run_matches_raw_logs

[건너뜀] 3개
  tests/test_linux_collector.py::test_stop_leaves_unrelated_vmstat_alone
  tests/test_linux_collector.py::test_vmstat_ending_early_is_failed_but_keeps_values
  tests/test_linux_collector.py::test_vmstat_finishing_its_count_is_stopped

[실행되지 않은 파일] 0개

[소켓 오류로 볼 수 없는 실패(직접 확인할 것)] 6개
  tests/test_linux_collector.py::test_collect_three_seconds_matches_saved_log | perfmanager.collectors.base.CollectError: 서버에 연결하지 못했습니다.
  tests/test_llm_api.py::test_device_failure_does_not_end_run_while_job_runs | AssertionError: assert 'running' == 'failed'
  tests/test_llm_api.py::test_stop_during_a_hanging_answer_finishes_quickly | AttributeError: 'LlmJob' object has no attribute 'result_json'
  tests/test_llm_api.py::test_stop_during_a_hanging_answer_finishes_quickly | AttributeError: 'LlmJob' object has no attribute 'result_json'
  tests/test_run_stop.py::test_failed_value_save_is_not_completed_and_retry_saves_once | assert 2 == 0
  tests/test_run_stop.py::test_db_storage_failure_marks_failed_never_completed | AssertionError: assert 'running' == 'failed'

[비정상 종료] 0개

결과 파일: C:\Users\admin\AppData\Local\Temp\perfmanager-tests-2ory375d
```

### "소켓 오류로 볼 수 없는 실패" 하나씩

- `test_stop_during_a_hanging_answer_finishes_quickly`(2건)와 `test_device_failure_does_not_end_run_while_job_runs`: **내 변경 때문에 생긴 버그**였다. `_finalize`가 모든 작업에 `result_json()`을 불렀는데 `LlmJob`에는 없었다. 그래서 LLM 측정의 끝내기가 실패하고 자동 종료가 계속 재시도되어 상태가 `running`에 머물렀다. `jobs/base.py`에 기본 `result_json()`(None)을 더해 고쳤다. 이 두 테스트는 HTTP 시작 단계에서 소켓 오류가 나 다시 확인하지 못했다(아래 "확인하지 못한 부분").
- `test_run_stop.py` 2건: 전체 실행에서만 실패했고, 두 파일만 다시 돌린 실행에서는 이 두 테스트를 포함해 "한 번도 통과하지 못함" 목록에 없었다. 원인은 확인하지 못했다. 이 변경(판 번호, 작업 정리)과 관련이 있는지 직접 확인하지 못했다.
- `test_linux_collector.py::test_collect_three_seconds_matches_saved_log`: 서버 접속 실패(`서버에 연결하지 못했습니다`). Linux 수집 코드는 이번에 바꾸지 않았다. 소켓 환경 문제로 보지만 확인하지 못했다.
- 건너뜀 3개(`test_linux_collector.py`의 stop 관련 3개): 이 실행에서 러너가 건너뜀으로 분류했다. 원인은 확인하지 못했다.

### 나중에 다시 실행한 결과

- 버그 수정 뒤 `test_load_results.py`, `test_load_job.py`, `test_load_direct.py`: 79개 전부 통과(연속 5번).
- `test_load_api.py`: `run_tests`에서 28개 중 7개가 첫 실행에서 통과, 나머지는 소켓 오류(WinError 10014)로 한 번도 통과하지 못했다. 소켓 외의 실패는 없다. 같은 동작은 `test_load_direct.py`가 HTTP 없이 확인한다.
- `test_migration.py`, `test_llm_fixes.py`, `test_app.py`, `test_llm_api.py`, `test_run_stop.py` 묶음: `run_tests`에서 소켓 외의 실패는 없었다(`test_llm_api`/`test_run_stop` 묶음은 "한 번도 통과하지 못함" 3개 `test_llm_api`뿐이고 모두 소켓 오류).

## 실제 서버 확인 (8002, 임시 데이터 폴더, 가짜 k6.exe와 java.exe)

- 가짜 `k6.exe`와 `java.exe`는 `backend/tests/fake_load_tool.py`를 PyInstaller로 묶은 것이다. 어떤 서버에도 부하를 주지 않는다. 실제 k6와 JMeter는 쓰지 않았다.
- 서버: `PERFMANAGER_DATA_DIR`을 측정 전용 임시 폴더로 두고 `127.0.0.1:8002`에서 띄웠다. 실제 `data/`, 8000, 8001은 건드리지 않았다. 확인이 끝나고 8002 서버 프로세스만 번호(PID)로 끝냈다. 8000과 8001은 계속 듣고 있다.
- 결과: 26개 확인 전부 통과. 확인 항목: 도구 확인(k6 버전, JMeter와 java), 상대 경로 422, k6 실행 201 → 완료, 전체 결과 6건, 시나리오 이름이 대상 이름, 응답에 변수 값 없음, 초별 값 저장, 통계 대상, k6 엑셀 200과 `부하 결과` 시트, JMeter 실행 완료와 요청 이름, 목록에 `job_type`=load와 `has_devices`=false, 다른 사이트 Origin 403, text/plain 415, 거부된 요청은 측정을 만들지 않음, 데이터 폴더의 DB와 파일 어디에도 변수 값 없음.
- 첫 시도에서는 클라이언트의 소켓 오류(WinError 10014)로 중간에 멈췄다. 서버의 k6 측정은 완료되어 있었고, DB에서 직접 확인했다. 두 번째 시도에서 전체가 통과했다.

## 측정 (요청 100만 건, 집계만, 실제 도구 없이)

- 집계 입력(`add_request`)과 초별 저장: 약 2.5초(tracemalloc 없이).
- 마지막 계산(초 닫기와 전체 결과, 정렬 포함): 약 0.5초(tracemalloc 없이).
- 메모리(tracemalloc 추적 피크): 약 83MB(요청 100만 건, 초당 약 10건 가정). 초별 버킷은 닫히는 대로 버린다. 전체와 이름별 응답 시간은 `array('d')`로 모은다.
- 한 번에 GIL을 잡는 가장 긴 호출: 100만 개 `sorted()`가 약 0.2초. 1초를 넘지 않는다.

## 지시와 다르게 한 부분과 이유

1. **`has_devices`**: 검수 승인대로 그대로 쓴다. 부하 측정의 비교 가능 여부도 같은 값으로 정한다.
2. **CTRL_BREAK 조건**: perfmanager에 콘솔이 있을 때만 `CTRL_BREAK`를 보낸다. 콘솔이 없으면 `CTRL_BREAK`가 도구에 닿지 않으므로(같은 콘솔이 없다) 바로 Job Object로 끝낸다. 지시는 "콘솔이 없어도 종료되어야 한다"였으므로 이렇게 했다. 대신 콘솔이 없을 때 k6는 정상 종료 신호를 받지 못한다.
3. **도구 프로세스 콘솔**: 콘솔이 있을 때는 `CREATE_NO_WINDOW`를 쓰지 않는다. 쓰면 도구가 숨은 다른 콘솔에 떠서 `CTRL_BREAK`가 닿지 않기 때문이다. 콘솔이 있는 PC에서 도구는 같은 콘솔을 쓴다(그룹만 따로).
4. **콘솔 글자표**: UTF-8로 먼저 읽고, 안 되면 이 PC의 기본 글자표(한국어 Windows는 cp949)로 읽는다. JMeter가 기본 글자표로 쓰는 경우를 위해서다. 지시에는 없다.
5. **환경 변수**: `LoadSpec.env`의 기본값은 `None`(부모 환경을 그대로 물려받는다). 빈 사전이면 자식이 빈 환경으로 뜬다.
6. **테스트용 가짜 도구**: 신호를 받자마자 반응하도록 짧게 나눠 잔다. Python 신호 처리기는 `sleep`이 끝나야 실행되기 때문이다. 실제 k6는 Go로 바로 반응한다.
7. **테스트 중 콘솔 창**: `test_ctrl_break_goes_only_to_the_tool_group`은 드라이버를 `CREATE_NEW_CONSOLE`로 띄운다. 테스트를 돌릴 때 잠깐 콘솔 창이 뜰 수 있다. 신호가 perfmanager나 pytest에 가지 않는지 확인하려면 따로 떠야 했다.
8. **대상 이름 겹침**: 장비 이름과 겹치면 422, `perfmanager`는 예약 이름이라 422. LLM 모델은 한 측정에 작업이 하나뿐이므로 겹칠 수 없어서 따로 검사하지 않는다.
9. **변수 검사 위치**: 변수 이름, 값 길이, 줄바꿈은 스키마가 아니라 `load.prepare`에서 검사한다. 오류 문구에는 값을 넣지 않는다(이름만 쓴다).
10. **`job_result` 저장**: 실패한 측정에도 요청이 있으면 결과를 넣는다. 요청이 없으면 `null`이다.

## 확인하지 못한 부분

- **실제 k6와 JMeter**: 쓰지 않았다(지시). k6 CSV 형식은 실제 k6 0.50 출력(`backend/tests/data/k6-sample.csv`)으로만 확인했다. JMeter 형식은 지시서 열 목록대로 만든 가짜 출력으로만 확인했다. 실제 JMeter 출력의 열 순서와 따옴표는 검수 때 확인해야 한다.
- **k6 `http_req_failed`와 짝 맞추기**: 지시서는 "연속한 줄"이라고 했지만, 실제 샘플은 같은 요청의 줄 사이에 다른 지표 줄 7개가 있다(9줄 블록). 그래서 이름과 시각으로 짝을 맞추는 방식으로 했다. 짝이 없는 `http_req_duration`은 세지 않고 `unpaired_requests`로 남긴다. 샘플에서는 0건이었다.
- **HTTP 확인 테스트 중 소켓 오류**: `test_load_api.py`와 기존 `test_app.py`, `test_llm_api.py`, `test_run_stop.py`, `test_export.py`의 여러 테스트는 이 PC의 WinError 10014 때문에 전체 실행에서 통과하지 못했다. 위의 `test_load_direct.py`와 서버 확인(HTTP)이 같은 동작을 대신 확인했다.
- **버그 수정 뒤 전체 실행**: `result_json` 버그 수정 뒤에는 전체 실행을 다시 하지 않았다(지시: 소켓 오류가 심하면 여러 번 돌리지 말 것). 전체 실행은 검수가 다시 한다.
- **Vite 개발 서버의 `/api` 연결**: 설정은 바꾸고 `npm run build`는 통과했다. 실제 개발 서버를 띄워 프록시로 보내는 확인은 하지 않았다(설정의 대상이 8000으로 고정되어 있어 8000을 건드리지 않고는 할 수 없었다).
- **CTRL_BREAK 실제 종료 시간**: 가짜 도구는 신호를 받으면 바로 끝났다. k6가 실제로 10초 안에 끝나는지, 10초가 지나면 Job Object로 끝나는지는 실제 k6로 확인해야 한다(검수 몫).
- **긴 측정**: 여러 시간 동안의 메모리와 디스크 쓰기 확인은 하지 않았다. 100만 건 집계만 쟀다.
- **이 PC의 24시간 측정**: 건드리지 않았다. 남은 프로세스 확인에서 이 작업의 가짜 도구 프로세스는 0개였다. 확인은 명령줄에 가짜 도구 경로가 든 프로세스만 셌다.

## 검수 2차 수정 (8건)

1. **CSV 읽기 속도**: 레코드마다 버퍼를 다시 자르던 것을 고쳤다. 완성된 끝 위치를 줄 단위로 한 번만 찾고, 그 앞을 `csv.reader`가 한 번에 읽는다. 행은 조각 안에서 하나씩 만들어지고(`CsvTail.batches`), 파일 전체를 메모리에 올리지 않는다. 한 번에 읽는 양은 8MB로 제한했다. k6와 JMeter는 열 위치를 한 번만 구하고, 쓰지 않는 지표 줄은 dict를 만들기 전에 버린다. 작업은 조각을 끝낼 때마다 닫힌 초를 저장한다.
   - 측정(이 PC): 20MB 파일 0.45초(검수 목표 3초), 피크 메모리 약 91MB.
   - 측정(이 PC): 요청 100만 건 파일(k6 모양, 9줄 블록, 약 961MB, 900만 줄) 전체 읽기 + 집계 24.9초, 피크 메모리 약 114MB. 측정 스크립트는 `CsvTail.batches` → `K6Events` → `Aggregator`를 작업과 같은 방식으로 돌렸다. 측정 파일은 임시 폴더에 두었고 저장소에는 넣지 않았다.
   - 테스트: 한 번 읽는 양을 7바이트로 줄여도 행과 따옴표 안의 줄바꿈이 그대로 나온다. 입력이 약 8배일 때 걸린 시간이 12배를 넘지 않는다는 검사를 넣었다(제곱으로 느려지면 실패한다).
2. **변수 값의 꼴**: `secret_forms`가 원래 값, 역슬래시와 따옴표를 이스케이프한 꼴(k6 로그), JSON 꼴(`\uXXXX` 포함, 두 가지), URL 인코딩 꼴(`%XX`와 `+`, 대문자와 소문자 16진수)을 모두 가린다. 가짜 도구가 같은 꼴을 콘솔에 찍는 테스트로 확인했다.
3. **시나리오 오류**: 요청이 0건이고 종료 코드가 0이 아니면 콘솔 출력의 마지막 500자를 이유로 쓴다(없으면 "도구가 코드 N으로 끝났습니다."). 시작하지 못한 이유를 알 수 있다. 가짜 도구 `broken` 모드로 확인했다.
4. **콘솔 판단**: `GetConsoleWindow` 대신 `GetConsoleProcessList`로 판단한다. 콘솔에 붙어 있으면(창 없는 콘솔의 서버도 포함) 도구를 같은 콘솔에 띄우고 `CTRL_BREAK`를 보낸다. 신호가 실패하거나 콘솔이 없으면 기다리지 않고 Job Object로 바로 끝낸다.
   - 확인: 창 없는 콘솔(`CREATE_NO_WINDOW`)의 드라이버에서 `CTRL_BREAK`가 닿고 바로 끝났다(elapsed 1초 미만). 콘솔이 없는 `pythonw.exe` 드라이버에서는 신호를 보내지 않고 바로 끝났다.
   - 참고: `DETACHED_PROCESS`로 띄운 Python은 콘솔이 없어지지 않았다(`GetConsoleProcessList`가 1을 돌려줬다). 그래서 콘솔이 없는 경우의 테스트는 `pythonw.exe`로 했다.
5. **JMeter 로그**: 도구가 끝난 뒤 `jmeter.log`를 줄 단위로 읽어 가린 임시 파일로 쓰고 `os.replace`로 바꾼다. 실패하면 원래 파일과 임시 파일을 지운다. 가짜 java가 `Setting JMeter property: 이름=값` 줄을 쓰게 했고, 값이 가려졌는지와 바꾸지 못했을 때 로그가 지워지는지 테스트했다.
6. **보이는 변수**: 작업에 `visible_variables`(기본값은 빈 목록)를 더했다. `variables`에 없는 이름이 있으면 422다. 보이는 변수의 값은 콘솔, 오류, 요청 이름에서 가리지 않는다. `runs.job`에는 두 목록의 이름만 저장한다.
7. **Vite 프록시**: `http://localhost:5173`과 `http://127.0.0.1:5173`에서 온 요청의 Origin만 대상 주소로 바꾼다. 나머지는 그대로 두어 서버가 막게 한다. `npm run build`는 통과했다.
8. **변수 이름 문구**: "변수 이름은 영문이나 밑줄로 시작하고 영문, 숫자, 밑줄, 점만 쓸 수 있습니다."로 고쳤다. 테스트가 문구 전체를 확인한다.

### 테스트 결과 (2차)

- `test_load_results.py` 31개, `test_load_job.py` 23개, `test_load_direct.py` 41개: 95개 전부 통과. 같은 묶음을 세 번 더 돌려 모두 통과했다(시간과 콘솔 테스트가 흔들리지 않는다).
- `test_load_api.py`(HTTP)는 돌리지 않았다(검수 지시: 소켓 오류가 심하니 HTTP 테스트를 반복하지 않는다). 이번 변경으로 기대값이 바뀐 HTTP 테스트는 없다. 다만 HTTP 테스트는 아직 확인하지 않은 상태다.
- 프런트엔드: `npm run build`와 `npm run lint` 통과.

### 남은 위험(검수가 판단할 것)

- `runs/<측정 번호>/result.csv`(k6의 `name`과 `url` 열, JMeter의 결과 CSV)에는 변수 값이 들어갈 수 있다. 시나리오가 값을 URL에 넣으면 값이 파일에 그대로 남는다. 지시는 DB, 응답, 로그를 말했고 결과 CSV는 목록에 없어서 가리지 않았다. 가리려면 측정이 끝난 뒤 결과 파일도 같은 방식으로 바꿔야 한다.
- 요청 이름은 DB에 들어가기 전에 가리지만, 결과 CSV 안의 값은 가리지 않는다(위와 같은 이유).
