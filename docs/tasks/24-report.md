# 24단계 보고서: 시작하기 전에 확인

브랜치: `feature/24-start-check`. commit과 push는 하지 않았다. 버전 번호와 DB 판(4)은 그대로다. 라이브러리는 추가하지 않았다.

지시서가 틀렸거나 막힌 곳은 없다. 아래 "지시서와 다르게 한 것"에 적은 해석만 있다.

## 바꾼 것

### 서버

- `backend/perfmanager/schemas.py`
  - `RunCreate.allow_missing_devices`(참/거짓, 처음 값 거짓).
  - `LoadJobIn`: 가리는 변수(`visible_variables`에 없는 변수)의 값이 비어 있거나 공백뿐이면 422. 문장: "변수 'pswd'의 값이 비어 있습니다. 비워 두려면 '결과에서 가리기'를 끄세요." 가리지 않는 변수는 지금처럼 안내만 한다.
  - `LoadCheckScriptIn`(도구와 시나리오 경로).
- `backend/perfmanager/run_active.py`
  - `ActiveRun.start(..., allow_missing)`: 장비를 모두 시도한 뒤, 작업이 있고 `allow_missing`이 거짓이면 연결하지 못한 장비(Linux, Windows 가운데 `start_result`가 있는 것)를 확인한다. 있으면 작업을 시작하기 전에 `RunError(409, {"code": "devices_not_ready", "message", "devices": [{"id", "name", "reason", "fingerprint"}]})`를 올린다. 작업은 한 번도 시작하지 않는다.
  - 정리는 기존 시작 실패 경로(`runs.py`의 `_cleanup` → `abort`)가 한다. 측정 기록을 지우고, 측정 폴더를 지우고, 먼저 시작한 수집기(Windows, Linux, 자체 사용량)를 모두 멈춘다. 정리가 실패하면 지금처럼 메시지 끝에 "정리하지 못한 것: …"을 붙인다.
  - `fingerprint`: 처음 보는 서버(`unknown_host_key`)일 때만 지문을 넣는다. 저장된 키와 다른 서버(`changed_host_key`)는 null이다.
  - `reason`(장비마다의 이유)은 입력된 비밀번호 값을 `***`로 가린다(`_mask`).
- `backend/perfmanager/runs.py`
  - 요청의 `allow_missing_devices`를 시작에 넘긴다.
  - 측정 정보(`get_run_info`)에 `not_started_devices`를 더한다. `run_targets`에서 Linux, Windows 가운데 `start_result`가 있는 것만 센다. 자체 사용량과 작업은 세지 않는다.
- `backend/perfmanager/routers/runs.py`: 측정 목록(`list_runs`)에 같은 `not_started_devices`를 더한다.
- `backend/perfmanager/routers/load.py`: `POST /api/load/check-script`. 시작할 때와 같은 `validate_script_path`를 쓴다. 파일 내용은 읽지도 돌려주지도 않는다. 응답은 `{"ok": true}`다.

### 화면

- `frontend/src/startCheck.ts`(새 파일): 409 `devices_not_ready` 읽기(`notStartedOf`), 시나리오 확인 키(`scriptCheckKey`), 장비 수 안내(`notStartedNote`).
- `frontend/src/components/RunStartForm.tsx`
  - 시작을 `startRun(allowMissing)`으로 바꿨다. 실패하면 비밀번호와 API 키를 남긴다. 지우는 것은 시작에 성공했을 때뿐이다.
  - 409 `devices_not_ready`이면 안내(`NotStartedNotice`)를 보인다. 장비마다 이유를 보이고, 처음 보는 서버면 지문과 "지문이 같습니다" 단추를 보인다. 수락은 사용자가 누를 때만 하고, 저장된 키와 다른 서버는 수락 단추가 없다. 수락해도 측정은 시작하지 않는다.
  - 단추 두 개: "다시 시작"(같은 내용으로 다시), "서버 값 없이 진행"(`allow_missing_devices`를 참으로 보냄).
  - 안내는 장비, 시나리오 경로, 비밀번호 칸의 값이 바뀌면 사라진다(시작 때 저장한 값과 지금 값을 비교한다).
  - 빈 값 안내는 가리지 않는 변수에만 보인다(가리는 빈 값은 시작을 막는다).
- `frontend/src/components/LoadJobPart.tsx`
  - 시나리오 경로 칸을 벗어날 때, 도구나 방식(주소만 넣기 등)을 바꿀 때, 양식을 열 때 파일 확인을 한다. 비어 있으면 확인하지 않는다. 늦게 온 다른 경로의 답은 버린다. 결과는 칸 아래에 보인다(확인함 또는 한국어 문장).
  - "결과에서 가리기"를 켠 변수의 값 칸은 `type="password"`, `autoComplete="new-password"`이다. 끄면 보인다. 값은 바뀌지 않는다.
  - "변수 값 칸은 보이게 두었습니다" 안내를 새 설명으로 고쳤다.
- `frontend/src/components/useDeviceCheck.ts`: `run(accept, target?)`. 방금 저장한 접속 정보(`target`)로 확인할 수 있다. 비밀번호는 성공하면 지운다. 처음 보는 서버라 지문을 물을 때는 남긴다(지문을 수락할 때 다시 묻지 않는다). 그 밖의 실패는 지운다.
- `frontend/src/components/CheckPanel.tsx`: `showRun` 속성을 더했다. 맵에서는 "연결 확인 실행" 단추를 보이지 않는다. 지문 단계의 비밀번호 칸은 비밀번호가 비어 있을 때만 보인다.
- `frontend/src/components/MapDetail.tsx`: 접속 정보 양식에 비밀번호 칸을 넣었다(키 파일 경로가 비어 있을 때만). "저장하고 연결 확인"은 저장한 뒤 방금 저장한 값으로 확인한다. 비밀번호가 비면 저장만 하고 "저장했습니다. 비밀번호를 입력하면 연결을 확인합니다."를 보인다.
- `frontend/src/components/MapStart.tsx`: 시작에 실패하면 비밀번호를 남긴다. 성공했을 때만 지운다.
- `frontend/src/components/RunList.tsx`, `frontend/src/pages/RunPage.tsx`: 시작하지 못한 장비가 있으면 "장비 N대 측정 안 됨"을 글자로 보인다.
- `frontend/src/load.ts`: `variableProblem`에 가리는 빈 변수 검사를 더했다(문장은 서버와 같다).
- `frontend/src/api.ts`: `RunCreate.allow_missing_devices`, `RunSummary.not_started_devices`, `api.checkLoadScript`.
- `frontend/src/help/topics.ts`: 측정(시작하지 못한 장비, 작업 전 멈춤), 장비 연결(SSH: 비밀번호 칸, 지문 수락), 부하 테스트(가리기, 시나리오 경로 확인), 용어 "연결 안 됨"을 고쳤다.
- `build/files/사용 방법.txt`: 부하 테스트 항목에 같은 내용을 더했다.

## 지시서와 다르게 하거나 해석한 것

1. **기존 테스트 기대값 하나를 바꿨다**(`frontend/src/load.test.ts`, "빈 값과 시작 뒤의 값 비우기"). 이 테스트는 가리기를 켠 기본 변수(`TOKEN`)가 비어 있어도 검사를 통과한다고 기대했다. 지시서 5번은 이 동작을 막으라고 하므로 기대값과 충돌한다. 그래서 `TOKEN`을 가리지 않는 변수(`hide: false`)로 두고, 같은 의도(가리지 않는 빈 값은 통과)를 유지했다. 가리는 빈 값이 막히는 검사를 새로 넣었다. 기존 기대값을 바꾼 것이므로 검수에서 확인이 필요하다.
2. **연결 확인의 비밀번호 보관**: 지시서는 "성공하면 지운다"와 "지문을 물을 때 남긴다"만 적었다. 구현은 지문을 물을 때만 남기고, 그 밖의 실패(잘못된 비밀번호 등)는 지운다. 실패한 비밀번호를 화면에 두지 않으려는 판단이다.
3. **안내 단추 이름**: "다시 시작", "서버 값 없이 진행"을 지시서대로 쓰고, 지문 수락은 장비 탭과 같은 "지문이 같습니다"를 쓴다. 브라우저 대화 상자(`alert`, `confirm`)는 쓰지 않는다.
4. **시나리오 확인 시점**: 지시서의 세 시점(경로 칸을 벗어날 때, 기억된 경로로 열 때, 도구를 바꿀 때)을 모두 구현했다. 주소만 넣기 방식에서는 시나리오 파일을 확인하지 않는다.
5. **맵의 시작 양식**(`MapStart`)에는 작업이 없으므로 409 안내를 두지 않았다. 비밀번호 유지 규칙만 적용했다.
6. **`not_started_devices` 표시 위치**: 측정 목록과 측정 화면에만 두었다(지시서 2번). 맵의 장비 아이콘에는 두지 않았다.

## 테스트 결과

- 서버 신규 테스트 `backend/tests/test_start_check.py` 11개: `..\tools\run_tests.py start_check`에서 모두 첫 실행에 통과.
  - 연결 안 된 장비가 있으면 작업 전에 멈춤(작업 시작 0회, 측정 기록 없음, 측정 폴더 없음, 먼저 시작한 장비 정리됨, 409 응답에 비밀번호 없음, 이유의 비밀 값은 `***`).
  - 정리 실패가 시작 실패와 같은 방식으로 메시지에 붙음.
  - `allow_missing_devices`가 참이면 작업이 시작됨, 측정 정보에 `not_started_devices`가 1로 나옴.
  - 장비만 재는 측정은 그대로 201이고 `not_started_devices`를 셈. 작업이 없고 장비가 모두 실패하면 전과 같이 502.
  - 처음 보는 서버(`unknown_host_key`)는 지문이 있고, 저장된 키와 다른 서버(`changed_host_key`)는 지문이 없음.
  - `POST /api/load/check-script`: 있는 파일은 200, 없는 파일과 잘못된 확장자와 상대 경로는 422, 파일 내용은 응답에 없음.
  - 가리는 빈 변수는 422(API와 모델 둘 다), 가리지 않는 빈 변수는 통과.
  - 409 응답에 비밀번호가 없음.
- 프론트엔드 신규 테스트 `frontend/src/startCheck.test.ts` 8개(409 읽기, 지문 규칙, 장비 수 문장, 시나리오 확인 키) 통과. 기존 테스트 1개의 기대값을 위 1번처럼 바꿨다.
- `npx vitest run --config vitest.config.mjs`: 17개 파일 501개 통과.
- `npm run lint`: 종료 코드 0. `npx tsc -b --noEmit`: 종료 코드 0.
- `npx vite build --outDir <임시 폴더>`: 종료 코드 0. `frontend/dist`는 건드리지 않았다.
- 서버 전체 테스트(`..\tools\run_tests.py`, 백그라운드 한 번): 결과는 아래 "전체 서버 테스트" 줄에 적는다.

## 확인하지 못한 것

- **화면 동작 1~7은 브라우저에서 확인하지 않았다.** 안내의 표시, 단추 동작, 지우기 규칙, 시나리오 확인 시점, 375px에서 넘침 여부는 코드를 읽고 맞춘 것이다. 화면 컴포넌트에 대한 자동 테스트는 없다(프로젝트의 테스트는 순수 함수 중심이다). 검수에서 브라우저로 확인해야 한다.
- **실제 SSH 지문 수락**은 확인하지 못했다. 지문 분기는 가짜 수집기가 `HostKeyError`를 던지게 해서 테스트했다.
- **Linux 실제 장비**는 쓰지 않았다(시험용 컨테이너 미실행). 연결 실패는 가짜 수집기로 확인했다.
- **409 문장의 말투**는 처음 쓴 것이다. 검수가 고치라고 하면 고친다.
- 연결 확인 실패 시 비밀번호를 지우는 규칙(위 2번)은 지시서의 해석이다.
- 전체 서버 테스트의 결과 중 실패가 있으면 그 목록은 아래에 그대로 적는다.

## 전체 서버 테스트

실행: `..\tools\run_tests.py` 전체 한 번(백그라운드). 결과: 646개 중 643개 첫 실행 통과, 소켓 오류 실패 0번, 건너뜀 0개, 한 번도 통과하지 못한 것 2개. 종료 코드 1.

한 번도 통과하지 못한 2개:

1. **`tests/test_map_server.py::test_all_unconnected_with_a_job_continues` — 이 단계 때문에 생긴 실패.** 장비가 연결되지 않은 LLM 작업 측정이 201로 시작해야 한다는 기존 기대값을 검사한다. 지시서 1번은 이 경우를 작업 전에 멈추라고 하므로(409 `devices_not_ready`), 기대값과 충돌한다. 기대값을 바꾸면 되는지 **확인이 필요하다.** 지금은 바꾸지 않았다(지난 단계부터 있던 규칙: 기존 테스트 기대값은 사용자에게 묻고 바꾼다).
2. **`tests/test_lifecycle.py::test_second_instance_exits_with_code_1_and_does_not_touch_db` — 이 단계 이전부터 있던 실패.** 23단계 전체 실행에서도 같은 테스트가 실패했다(`NoneType` 오류). 이번 단계의 변경과 관계없는 것으로 보이지만, 원인은 확인하지 않았다.

그 밖의 실패 기록:

- `tests/test_linux_collector.py::test_stop_failure_keeps_running_and_second_stop_delivers_once`("서버에서 로그를 가져오지 못했습니다") 1건도 이번 실행에서 보였다. 23단계 전체 실행의 실패 목록에도 있었다(이 단계 이전부터 있던 것으로 보인다). 원인은 확인하지 않았다.
- 소켓 오류로 본 실패 13건은 모두 `test_lifecycle`의 같은 테스트 반복이다.

## 2차 검수 반영

검수 결과 7가지를 고쳤다. commit은 하지 않았다.

1. **지문 단계의 비밀번호 칸**: 장비 탭에서는 지문이 나온 뒤 칸을 계속 보인다(값으로 정하지 않으므로 한 글자를 쳐도 사라지지 않는다). 맵에서는 위 양식의 칸을 쓰고, 지문 단계에는 칸을 만들지 않는다. 비어 있으면 "위의 '로그인 비밀번호' 칸에 입력한 뒤 수락하세요"를 보인다. 규칙은 `frontend/src/checkRules.ts`의 `fingerprintPasswordField`.
2. **연결 확인 실패 때 비밀번호**: 지문, 연결 안 됨, 틀린 비밀번호, 시간 초과 같은 실패에서는 남긴다. 성공하거나 탭을 옮기거나 패널을 닫으면 지운다(패널 닫기는 `DeviceSection`에서 처리). 저장된 키와 다른 서버(`changed_host_key`)만 지운다. 규칙은 `keepPasswordAfterFailure`, 지우는 곳은 `useDeviceCheck`.
3. **시작 안내 지우기**: 장비, 시나리오 경로, 주소만 넣기의 값과 방식, 비밀번호 칸 값, 작업 종류가 바뀌는 순간 안내를 지운다. 되돌려도 다시 나오지 않는다. 규칙은 `sameNoticeContext`, 지우는 곳은 `RunStartForm`(화면을 그리면서 맞춘다).
4. **지문이 있는 장비의 이유 문장**: 화면에서만 "처음 접속하는 서버입니다. 아래에서 지문을 확인하세요."로 보인다. 서버 문장은 그대로 둔다(`deviceReasonText`).
5. **맵의 순서 안내**: "저장하고 연결 확인을 누르고, 서버 지문이 맞으면 수락하세요."로 고쳤다. 도움말과 사용 방법.txt에 맵의 "연결 확인 실행"을 누르라는 말은 찾지 못했다(`CheckPanel`의 주석 한 줄에만 남았다). 도움말의 비밀번호 설명은 새 규칙으로 고쳤다.
6. **`test_map_server::test_all_unconnected_with_a_job_continues`**: **아직 고치지 않았다.** 검수는 사용자가 이 동작 변경을 확인했다고 적었지만, 이 세션에서 사용자에게 받은 확인이 아니다. 사용자에게 확인을 요청했다. 확인되면 `allow_missing_devices` 없이 보내면 409 `devices_not_ready`이고 측정이 남지 않음을 확인하도록 바꾸고, 참으로 보내면 지금 기대값이 맞는지 확인하도록 이름과 내용을 고친다.
7. **`test_lifecycle`의 `NoneType` 실패**: `_run_cli`에 `PYTHONIOENCODING=utf-8`을 넣고 `encoding="utf-8", errors="replace"`로 읽게 했다. 이 PC의 `tools\run_tests.py test_lifecycle`에서 10개가 모두 통과했다. 같은 실행의 `pytest` 직접 실행에서는 `test_recovery_on_startup_marks_only_running_targets_failed`가 WinError 10014(소켓)로 실패했다. 이 테스트는 이번 변경과 관계없는 소켓 오류다.

테스트:

- 프론트엔드: 새 `frontend/src/checkRules.test.ts`(지문 칸 규칙, 실패 때 비밀번호, 안내 지우기, 장비 이유 문장). `npx vitest run --config vitest.config.mjs`: 18개 파일 511개 통과. `npm run lint` 종료 코드 0. `npx tsc -b --noEmit` 종료 코드 0.
- 서버: `..\tools\run_tests.py start_check map_server` 36개 중 35개 통과. 나머지 1개는 6번(확인 대기)이다. `test_lifecycle` 10개 통과.
- 이번 2차 검수 메시지의 "서버 전체는 검수가 돌린다"에 따라 전체 서버 실행은 하지 않았다.

확인하지 못한 것: 1~4번의 화면 동작은 브라우저에서 확인하지 않았다. 규칙은 순수 함수로 테스트했지만 컴포넌트 연결은 확인하지 못했다.

## 검수(검수 담당이 직접 확인)

- 6번(`test_map_server`)은 검수 담당이 고쳤다. 이 동작 변경은 개발을 시작하기 전에 사용자에게 설명한 내용이다. 테스트 이름은 `test_all_unconnected_with_a_job_stops_unless_allowed`다.
- 휴대폰 너비(375px)에서 부하 양식이 옆으로 넘치던 것을 고쳤다(`index.css`의 `.table-wrap`에 `position: relative`). v1.3.0부터 있던 문제다.
- 서버 전체 테스트: 시험용 Linux를 켜고 646개가 모두 첫 실행에서 통과했고 건너뛴 것이 없다(6번을 고치는 동안 돌고 있었다). 고친 뒤 `test_map_server.py`만 다시 돌려 25개가 통과했다. 화면 테스트 511개, lint, tsc, 임시 폴더 빌드도 통과했다.
- 실제 Linux(시험용 컨테이너)와 JMeter로 확인: 처음 보는 서버, 틀린 비밀번호, 꺼진 서버, 일부만 연결됨, 저장된 키와 다른 서버(지문을 주지 않음)에서 작업 전에 멈추고 측정 기록이 남지 않는다. "서버 값 없이 진행", 모두 연결됨, 장비만 재는 측정은 정상이다. 서버에 vmstat과 로그가 남지 않았다.
- 브라우저로 확인: 시작 실패 뒤 비밀번호와 변수 값 유지, 탭 이동과 패널 닫기에서 지움, 지문 수락, 안내가 되살아나지 않음, 시나리오 파일 확인, 가리는 변수의 입력칸, 맵의 "저장하고 연결 확인".
- 비밀번호는 측정 응답, 409 응답, 데이터 폴더에 없었다. 비밀번호와 가린 변수 값은 `localStorage`에 없었다.
- 확인하지 못한 것: LLM API 키를 넣은 채 시작에 실패한 경우의 화면(코드만 읽었다), 다른 PC의 실제 서버.
