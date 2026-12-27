# 9단계 지시서: LLM 응답 비교 (서버)

먼저 `CLAUDE.md`, `docs/design.md`의 2·4·6·8장을 읽고 `backend/perfmanager`의 `db.py`, `schemas.py`, `runs.py`, `run_active.py`, `run_store.py`, `stats.py`, `export.py`, `routers/`를 본다.

## 목표

같은 질문을 여러 LLM에 보내 응답 시간, 생성 속도, 답변 내용을 비교한다. 장비 측정과 같은 측정(run) 안에서 실행해, LLM이 도는 동안의 CPU·메모리와 같은 시간축에서 볼 수 있게 한다. 화면은 10단계에서 만든다.

## 범위 밖

만들지 않는다: 화면, 답변의 자동 채점, 대화 이어 가기, 이미지·파일 입력, 도구 호출, 동시 요청(부하), 요금 계산, 모델 내려받기, 프록시 설정.

## 작업 규칙

- 작업 전에 `git branch --show-current`가 `feature/09-llm`인지 확인한다. 아니면 작업하지 말고 알린다.
- 라이브러리를 추가하지 않는다. HTTP는 표준 라이브러리 `http.client`로 한다.
- commit과 push는 하지 않는다. 이 지시서와 `docs/design.md`는 수정하지 않는다.
- 실제 `data/` 폴더, 포트 8000과 8001의 서버, 컨테이너 `pm-long`과 `autotest-*`, `coco-*`는 건드리지 않는다.
- 외부 LLM이나 실제 Ollama에 접속하지 않는다. 테스트는 테스트 안에서 켠 가짜 서버로 한다.
- 이 PC는 소켓 호출이 WinError 10014로 가끔 실패한다. 이 때문에 테스트를 고치거나 제품 코드에 재시도를 넣지 않는다.

## 작업(job)

측정 하나에 작업을 최대 하나 붙인다. 이번 단계의 작업은 `llm` 하나이고, 다음 단계에서 `load`(부하 도구)가 추가된다. 그래서 `run_active.py`가 LLM의 세부를 모르게 만든다.

- 새 파일 `backend/perfmanager/jobs/base.py`: 작업이 지켜야 할 형식(`start()`, `stop()`, `finished`, 대상 이름 목록, 대상별 상태와 오류).
- 새 파일 `backend/perfmanager/jobs/llm.py`: LLM 비교 작업. LLM 서버와 통신하는 부분은 `backend/perfmanager/llm_client.py`로 나눈다.
- `Factories`에 작업 생성 함수를 추가해 테스트에서 바꿔 끼울 수 있게 한다.
- 순서: 장비와 자체 사용량이 모두 시작된 뒤 작업을 시작한다. 작업이 끝나면 감시(`_tick`)가 측정을 자동으로 끝낸다.
- 종료: 작업을 먼저 멈추고, 그다음은 지금 순서 그대로다. 작업을 멈추는 데 최대 15초를 기다린다.
- 작업이 있으면 장비 없이도 측정할 수 있다. 작업도 장비도 없으면 422다.
- 작업의 대상이 하나라도 `failed`이면 측정도 `failed`다(장비와 같은 기준).
- 장비가 모두 실패해도 작업이 진행 중이면 측정을 계속한다.

## DB

- `runs`에 `job TEXT` 열을 추가한다. 작업 설정 JSON이고, 작업이 없으면 NULL이다. API 키는 넣지 않는다.
- `run_targets.kind`의 허용 값에 `llm`과 `load`를 추가한다.
- 새 테이블
  - `llm_models`: `id`, `project_id`(프로젝트 삭제 때 함께 삭제), `name`, `api`(`ollama` 또는 `openai`), `base_url`, `model`, `needs_key`(0/1), `created_at`. 프로젝트 안에서 `name`은 하나뿐이다.
  - `llm_answers`: `run_id`(측정 삭제 때 함께 삭제), `target`, `prompt_index`, `repeat_index`, `status`(`completed`, `failed`, `cancelled`), `error`, `text`, `started_at`, `metrics`(JSON). 기본 키는 앞의 네 열이다.
- 통계와 그래프는 지금처럼 `samples`만 쓴다. `llm_answers.metrics`는 답변 옆에 그 답변의 수치를 보여 주기 위한 사본이다.

### 기존 DB 바꾸기

사용자의 `data/perfmanager.db`에는 이미 기록이 있다. 열거나 지우지 말고, 코드가 다음 실행 때 안전하게 바꾸게 한다.

- `PRAGMA user_version`으로 판을 구분한다. 지금 DB는 0이고, 바꾼 뒤는 1이다. 새로 만든 DB도 1이다. 1보다 크면 한국어 오류로 멈추고 아무것도 바꾸지 않는다.
- `run_targets`는 CHECK를 고칠 수 없으므로 새 테이블을 만들어 옮긴다. 행의 순서(`rowid`)와 모든 값이 그대로여야 한다. 다른 테이블의 외래 키가 깨지지 않게 SQLite 문서의 순서를 따른다.
- 바꾸기 전에 `perfmanager.db`를 같은 폴더의 `perfmanager.v0.bak`으로 복사한다(sqlite3의 backup 사용). 이미 있으면 덮어쓰지 말고 번호를 붙인다. 복사에 실패하면 바꾸지 않고 멈춘다.
- 전부 한 트랜잭션이다. 중간에 실패하면 원래 상태로 남고 다음 실행 때 다시 시도한다.
- 이 작업은 포트를 확보한 뒤에 한다(지금의 순서 그대로 `create_app()` 안).

## LLM 모델 API

| 요청 | 동작 |
|---|---|
| `GET /api/projects/{id}/llm-models` | 목록 |
| `POST /api/projects/{id}/llm-models` | 등록 (201) |
| `DELETE /api/llm-models/{id}` | 삭제 (204). 진행 중인 측정이 쓰고 있으면 409 |
| `POST /api/llm-models/{id}/check` | 연결 확인. 본문 `{ "api_key": "..." }`(선택) |

- 이름은 장비 이름 규칙과 같고(`perfmanager` 금지), 같은 프로젝트의 장비 이름과도 겹칠 수 없다. 장비를 등록할 때도 모델 이름과 겹치면 막는다. 측정 대상 이름이 겹치면 값이 섞이기 때문이다.
- `base_url`은 `http://` 또는 `https://`로 시작하고 호스트가 있어야 한다. 사용자 정보(`user:pass@`), `?`, `#`이 있으면 422다. 끝의 `/`는 뗀다.
  - `ollama` 예: `http://localhost:11434`
  - `openai` 예: `http://localhost:8080/v1` (OpenAI 호환 서버)
- 응답에 `external`을 넣는다. 호스트가 `localhost`, 루프백 주소, 사설 IP 주소면 거짓이고 나머지는 참이다. 이름을 DNS로 조회하지 않는다.
- 연결 확인: `ollama`는 `GET /api/tags`, `openai`는 `GET /models`를 부른다. 결과 `{ "ok": true, "model_found": true|false|null }`. 목록에 모델이 없으면 `false`, 목록 형식을 읽지 못하면 `null`이다. Ollama는 `:latest`가 생략된 이름도 같은 모델로 본다. 접속하지 못하면 502와 한국어 이유다. 제한 시간은 15초다.

## 측정 시작

`POST /api/projects/{id}/runs`의 본문에 `job`을 추가한다.

```json
{
  "name": "모델 비교",
  "device_ids": [1],
  "job": {
    "type": "llm",
    "model_ids": [1, 2],
    "prompts": ["첫 질문", "둘째 질문"],
    "repeat": 3,
    "max_tokens": 512,
    "temperature": 0.2,
    "timeout_sec": 300,
    "allow_external": false,
    "api_keys": { "2": "..." }
  }
}
```

- `device_ids`는 생략하거나 비울 수 있다(작업이 있을 때만).
- `model_ids` 1~10개, 중복 없음. `prompts` 1~20개, 앞뒤 공백을 빼고 비어 있지 않으며 하나가 20,000자 이하. `repeat` 1~20(기본 1). `max_tokens` 1~32768(선택). `temperature` 0~2(선택). `timeout_sec` 10~1800(기본 300).
- `max_tokens`와 `temperature`를 생략하면 요청에 넣지 않는다. 모델의 기본값을 쓴다.
- `api_keys`의 규칙은 `passwords`와 같다: 고른 모델의 번호만 받고, `needs_key`인 모델에 없으면 422다.
- 고른 모델 중 `external`이 하나라도 있는데 `allow_external`이 참이 아니면 422와 "외부 서버로 질문을 보냅니다. 보내도 되는 내용인지 확인하세요."다. 질문을 하나도 보내기 전에 거른다.
- `runs.job`에는 모델의 이름, `api`, `base_url`, `model`과 질문, 반복 수, 옵션을 저장한다. 나중에 모델을 지워도 결과를 볼 수 있어야 한다.
- 측정 조회 응답의 `job`에는 이 JSON을 객체로 넣는다. 목록 응답에는 `job_type`만 넣는다.

## 실행

- 요청은 한 번에 하나씩만 보낸다. 서로 자원을 뺏으면 비교가 되지 않는다.
- 순서: 반복 → 질문 → 모델. 같은 질문을 모델마다 이어서 보내 조건을 비슷하게 한다.
- 이전 답변을 다음 요청에 넣지 않는다. 매번 사용자 메시지 하나만 보낸다.
- 스트리밍으로 받는다.
  - `ollama`: `POST {base_url}/api/chat`, 본문 `model`, `messages`, `stream: true`, `options`(`num_predict`, `temperature`). 응답은 한 줄에 JSON 하나다. 마지막 줄은 `done: true`이고 `prompt_eval_count`, `eval_count`, `eval_duration`, `load_duration`(나노초)이 있다. 줄에 `error`가 있으면 실패다.
  - `openai`: `POST {base_url}/chat/completions`, 본문 `model`, `messages`, `stream: true`, `stream_options: {"include_usage": true}`, `max_tokens`, `temperature`. 응답은 SSE(`data: {...}`)이고 `data: [DONE]`으로 끝난다. `usage`는 마지막 조각에 있을 수 있고 그 조각의 `choices`는 비어 있다. 조각에 `error`가 있으면 실패다.
- 여러 바이트 글자가 두 조각에 걸쳐도 깨지지 않아야 한다.
- 끝 표시(`done: true`, `[DONE]`) 없이 연결이 끊기면 완료가 아니라 실패다. 단, `openai`에서 `finish_reason`을 받은 뒤에 끊긴 것은 완료다.
- 리다이렉트를 따라가지 않는다. API 키가 다른 서버로 갈 수 있다. 3xx는 실패다.
- 시간: 접속 제한 10초, 답변 하나의 전체 제한은 `timeout_sec`이다. 조각이 계속 와도 전체 제한을 넘으면 실패다.
- 답변은 2,000,000자까지만 받고 넘으면 실패로 끊는다. 한 줄이 끝없이 와도 메모리가 계속 늘지 않게 한다.
- 답변 하나가 실패해도 계속한다. 한 모델이 연속 3번 실패하면 그 모델의 남은 요청은 보내지 않고 이유를 남긴다. 다른 모델은 계속한다.
- 모델 대상의 상태: 완료된 답변이 하나라도 있으면 `completed`, 없으면 `failed`다. 연속 실패로 중단한 모델은 `failed`다.
- 종료 요청이 오면 받고 있던 연결을 닫고 그 답변을 `cancelled`로 남긴다. 받은 데까지의 글은 저장한다. 아직 보내지 않은 요청은 기록하지 않는다. 종료 때문에 실패 횟수를 세지 않는다.

### 측정값

답변이 완료될 때마다 `samples`에 넣는다. `target`은 모델 이름, `time`은 답변이 끝난 시각이다. 완료되지 않은 답변의 값은 넣지 않는다.

| 지표 | 뜻 | 계산 |
|---|---|---|
| `llm_first_token_sec` | 첫 글자까지 | 요청을 보내기 시작한 때부터 비어 있지 않은 첫 답변 글자까지. 생각 과정(`thinking`, `reasoning_content`)은 답변 글자로 세지 않는다 |
| `llm_total_sec` | 전체 응답 시간 | 요청을 보내기 시작한 때부터 끝까지 |
| `llm_output_tokens` | 출력 토큰 | 서버가 알려 준 값 |
| `llm_input_tokens` | 입력 토큰 | 서버가 알려 준 값 |
| `llm_tokens_per_sec` | 생성 속도 | `ollama`: `eval_count ÷ eval_duration`. `openai`: `(출력 토큰 − 1) ÷ (끝 − 첫 조각)`. 이때 첫 조각은 생각 과정도 포함한다. 출력 토큰이 2개 미만이거나 시간이 0이면 넣지 않는다 |
| `llm_load_sec` | 모델 불러오기 | `ollama`의 `load_duration` |

- 서버가 알려 주지 않은 값은 추정하거나 0으로 채우지 않는다.
- 시간은 `time.perf_counter()`로 잰다.

### 통계

- LLM 대상은 값이 띄엄띄엄 있는 것이 정상이므로 측정 공백을 계산하지 않는다(`gaps`는 빈 목록). 장비와 자체 사용량은 지금과 같다.

## 답변 조회

`GET /api/runs/{id}/answers`: `prompt_index`, `repeat_index`, 모델 순서로 정렬한 목록. 진행 중에도 끝난 답변은 보인다. LLM 측정이 아니면 빈 목록이다.

## 엑셀

LLM 측정이면 시트 `LLM 응답`을 추가한다: 질문 번호, 반복, 모델, 상태, 수치 6개, 질문, 답변, 오류. 셀 하나의 한도(32,767자)를 넘는 답변은 자르고 끝에 "(이하 생략)"을 붙인다. 지금처럼 `=`로 시작하는 글이 수식이 되면 안 된다. `통계`와 값 시트에는 LLM 지표의 한국어 이름과 단위가 나온다. LLM이 아닌 측정의 엑셀은 지금과 같다.

## 비밀

- API 키는 메모리에만 두고 DB, 원본 로그, 콘솔, 오류 응답, `repr`에 남기지 않는다. 측정이 끝나면 참조를 없앤다.
- LLM 서버가 준 오류 문구는 300자까지만 보여 주고, 그 안에 API 키가 있으면 `***`로 바꾼다. 자르기 전에 바꾼다.
- 422 응답에 질문이나 키를 되돌려 주지 않는다(지금의 `validation_error` 방식).

## 복구

비정상 종료로 남은 측정은 지금처럼 `failed`가 된다. LLM 대상도 같은 문구로 `failed`가 되고, 끝난 답변과 값은 남는다.

## 테스트

가짜 LLM 서버를 테스트 도우미로 만들어 확인한다.

- DB: 0판 DB(지금의 `SCHEMA`를 테스트에 그대로 옮겨 만든다)에 프로젝트, 장비, 측정, 값을 넣고 바꾼 뒤 모든 값과 순서가 같은지, 백업이 생기는지, 두 번 실행해도 그대로인지, 중간에 실패하면 원래대로인지, 2판 이상이면 멈추는지, 외래 키 검사(`PRAGMA foreign_key_check`)가 비는지.
- 두 형식의 정상 스트리밍, 한글이 조각 사이에서 나뉨, `usage` 없음, 오류 조각, 4xx와 5xx, 리다이렉트, 끝 표시 없는 끊김, 전체 제한 시간, 접속 거부.
- 측정값의 계산(알고 있는 값으로), 없는 값이 저장되지 않음.
- 한 번에 요청 하나만 보냄, 보내는 순서, 연속 3번 실패 뒤 중단, 다른 모델은 계속.
- 응답을 붙들고 있는 서버에서 종료하면 15초 안에 끝나고 `cancelled`로 남음.
- 작업이 끝나면 측정이 자동으로 끝남. 장비 없이, 가짜 장비와 함께 각각.
- API 키가 DB 파일, 응답, 로그 폴더 어디에도 없음(파일 바이트 검색).
- 외부 주소를 `allow_external` 없이 시작하면 요청이 하나도 나가지 않음.
- `test_run_real.py`의 마지막 typeperf 검사는 "0개"가 아니라 "테스트 시작 전보다 늘지 않음"으로 바꾼다. 다른 측정이 진행 중이면 통과할 수 없기 때문이다. vmstat 검사도 같은 방식으로 바꾼다. 다른 검사는 바꾸지 않는다.
- 그 밖의 기존 테스트는 모두 그대로 통과한다. 기존 테스트의 기대값을 고쳐야 하면 고치지 말고 먼저 묻는다.

## 완료 조건

1. `backend`에서 `..\.venv\Scripts\python ..\tools\run_tests.py`를 실행해 모든 테스트가 1번 이상 통과한다(약 2분). 건너뛴 테스트가 없고, "소켓 오류로 볼 수 없는 실패"는 하나씩 원인을 적는다. 출력 전체를 보고서에 붙인다. 개발 중에는 바꾼 파일 이름만 넘겨 돌린다.
2. 실제 서버를 임시 데이터 폴더와 8002 포트로 켜고, 가짜 LLM 서버 두 개(두 형식)로 등록부터 엑셀 저장까지 해 본 결과를 적는다.

## 보고서

`docs/tasks/09-report.md`에 만든 것, 테스트 결과, 지시와 다르게 한 부분과 이유, 확인하지 못한 부분을 적는다. 시간이 오래 걸리면 DB → 통신 → 작업과 API → 엑셀 순서로 나누어 진행하고, 나눈 곳마다 알려도 된다.
