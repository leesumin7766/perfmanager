# 14단계 보고서: 설치 파일과 첫 실행 (상태: 검수 통과)

## 검수 (2026-12-28)

설치 파일과 압축 파일로 실제 설치, 실행, 측정, 종료, 삭제를 해 보았다. 1차 검수에서 7건을 고치게 했고, 수정본에서 다시 확인했다(6장).

| 확인 | 결과 |
|---|---|
| 설치 | 관리자 권한 없이 "다음"과 "마침"으로 끝남. 바탕 화면 바로 가기와 "perfmanager 실행"이 기본으로 켜져 있음 |
| 반복 실행 | 설치본을 12번 켜고 꺼서 12번 모두 켜짐. 5번은 WinError 10014로 스스로 다시 켜서 성공(1.6~6.9초). 끈 뒤 남은 프로세스 없음 |
| 이미 실행 중 | 다시 실행하면 종료 코드 0으로 끝나고 프로세스는 1개만 남음 |
| 측정(설치본, 압축본) | 이 PC, LLM(시험용 서버), k6, k6 중지, 엑셀 저장 정상. 검은 창이 뜨지 않음. 데이터 폴더와 로그에 비밀값 없음. 다른 Origin은 403 |
| 트레이 | 메뉴 2개. 측정 중 종료 질문은 다른 창 위에 뜸. "아니요"는 측정 계속, "예"는 측정을 정리하고 끝남. 질문 중에 다시 "종료"를 골라도 멈추지 않음 |
| 실행 중 설치, 삭제 | 끄는 방법을 알려 줌(설치 쪽은 수정 전 문구로 동작을, 삭제 쪽은 새 문구까지 확인) |
| 덮어 설치, 삭제 | 데이터가 남음. 삭제 뒤 데이터 위치를 알려 줌 |
| 배포 파일 | 압축 파일과 실행 폴더가 같음. 묶음 안의 서버 코드가 소스와 같음 |

- 서버 테스트: 537개 가운데 개발 담당 실행에서 통과하지 못한 9개는 검수에서 모두 통과했다. Linux 시험은 시험용 컨테이너를 켜고 돌렸다.
- **통과를 확인하지 못한 시험 1개:** `test_run_real.py`(Windows와 Linux 동시 측정). 40번 넘게 돌렸지만 WinError 10014로 끝까지 가지 못했다. 이 PC에서는 Docker도 같은 오류로 포트를 열지 못한 적이 있다. 이번 단계에서 Linux 수집 코드는 바꾸지 않았다.

확인하지 못한 것: 다른 PC에서의 설치, 보안 경고(SmartScreen)와 백신, 마우스로 직접 누르는 트레이 조작(창 메시지로 눌러 확인함), 10번 모두 실패했을 때의 실제 오류 창, 이전 압축 버전의 데이터를 옮기는 순서, 실제 LLM 서버와 JMeter.

---

# 개발 담당 기록

브랜치: `feature/14-installer`. commit과 push는 하지 않았다(검수 후 진행).
개발: Haiku 5.5 (VS Code). 지시서: `docs/tasks/14-installer.md`.

## 1. 한 일

| 영역 | 내용 | 파일 |
|---|---|---|
| 라이브러리 | `pystray==0.19.5`, `pillow==13.0.0`을 `requirements.txt`에 추가하고 `.venv`에 설치 | `backend/requirements.txt` |
| 버전 | 한 곳에서 관리. 처음 값 `1.0.0` | `backend/perfmanager/version.py` |
| 데이터 위치 | 설치 표식(`installed.flag`)이 있으면 `%LOCALAPPDATA%\perfmanager\data`, 없으면 기존처럼 exe 옆 `data`. `PERFMANAGER_DATA_DIR`가 가장 먼저 | `backend/perfmanager/config.py` |
| 시작 코드 공용화 | 데이터 폴더·잠금·포트 확인을 `claim()`, uvicorn 생성을 `make_server()`로 빼서 소스 실행과 실행 파일이 함께 씀. 소스 실행 동작은 그대로 | `backend/perfmanager/launcher.py` |
| 실행 파일 시작 | 트레이, 브라우저 자동 열기(`server.started` 뒤 한 번), `--no-browser`, 이미 실행 중이면 `/api/health`가 ok일 때만 화면을 열고 0으로 끝남(최대 10초 대기), 포트 사용 중·오류는 `MessageBoxW`, 이름 있는 뮤텍스 `perfmanager.running.4c0e7b1a`, 측정 중 종료 질문(예/아니요), 종료 중 중복 입력 무시, 서버 오류 시 트레이도 끝남, 로그 파일 `perfmanager.log`(1MB, 이전 2개), 접속 기록 끔 | `backend/perfmanager/desktop.py` (새 파일) |
| 시작 파일 | exe는 `desktop.main()`을 부른다 | `build/entry.py` |
| k6 정상 종료 | 콘솔이 없을 때 k6의 콘솔에 잠깐 붙어(`AttachConsole`) 그 그룹에만 CTRL_BREAK를 보내고 바로 떼어 냄. 한 번에 하나만(잠금). 실패하면 기존처럼 Job Object로 끝냄. 소스 실행(콘솔 있음)은 기존 방식 유지 | `backend/perfmanager/jobs/load.py` |
| 화면 | 바꾸지 않음 | - |
| 아이콘 | pillow로 그린 단순한 막대그래프 그림. exe, 설치 파일, 트레이가 같은 파일 사용 | `build/make_icon.py`, `build/files/perfmanager.ico` |
| PyInstaller | `console=False`, 아이콘, 버전 속성(파일 버전·제품 버전 1.0.0), 트레이 모듈 명시(`pystray._win32`), 아이콘을 데이터 파일로 포함 | `build/perfmanager.spec` |
| 설치 파일 | Inno Setup 6.7.3 스크립트. 내 계정(`PrivilegesRequired=lowest`), 위치 `{localappdata}\Programs\perfmanager`, 한국어, 설치 위치·그룹 질문 없음, 시작 메뉴 항상, 바탕 화면 확인란(기본 켜짐), 마지막 화면 "perfmanager 실행"(기본 켜짐, 조용한 설치에서는 안 함), AppId 고정, 이전 `_internal` 삭제 후 설치, `AppMutex`, 설치 때 `installed.flag` 생성, 삭제 때 데이터는 지우지 않고 끝나면 위치 알림(조용한 삭제 제외) | `build/perfmanager.iss` |
| 빌드 스크립트 | 버전을 `version.py`에서 읽고 `dist/perfmanager-setup-<버전>.exe`를 만듦. ISCC는 `%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`, 다음 `Program Files (x86)` 순서로 찾음. 없으면 exe와 zip은 남기고 분명한 실패(종료 코드 1). 자동 다운로드 없음. 금지 목록 검사는 그대로 | `build/build.ps1` |
| 안내 | README 맨 위 "내려받기"(링크, 네 줄 이내 순서, Download ZIP은 소스, 서명 없음·보안 경고). `사용 방법.txt`는 트레이, 종료 질문, 데이터 위치(설치/압축), 옮기기, 로그 위치, 삭제 안내로 갱신. 기존 "Ctrl+C"와 "검은 창" 설명 제거 | `README.md`, `build/files/사용 방법.txt` |
| 시험 공용 장치 | (검수 요청) 모든 테스트에서 실제 메시지 상자와 브라우저를 기록만 하는 가짜로 바꿈. 직접 설정·복원. 가짜 상자 문장은 실패 출력에 남음. 자식 프로세스 시험도 같은 보호 | `backend/tests/conftest.py`, `backend/tests/desktop_child.py` |

### 스레드 구성 (지시서의 "메인 스레드 선택")
- **트레이(pystray)를 메인 스레드에 둔다.** Windows 메시지 루프는 창을 만든 스레드에서 돌아야 하고, 종료 확인 메시지 상자도 이 스레드에서 뜬다.
- **uvicorn은 작업 스레드.** uvicorn은 메인 스레드가 아니면 신호 처리를 건너뛴다. 실행 파일은 콘솔이 없어 Ctrl+C가 오지 않으므로 잃는 것이 없다. 종료는 `server.should_exit`로 요청하고 uvicorn의 종료 순서(접속 정리 → 측정 마무리)를 그대로 거친다.
- 서버 시작은 pystray 설정 함수(트레이 준비 뒤 실행)에서 한다. 그래서 서버가 트레이보다 먼저 끝나 `icon.stop()`이 빗나가는 일이 없다.

## 2. 지시서에서 벗어난 점과 이유

1. **이미 실행 중 처리는 실행 파일에만 적용.** 소스 실행(`python -m perfmanager`)은 지금처럼 같은 폴더 잠금 오류를 콘솔에 출력한다("소스 실행의 동작은 바꾸지 않는다").
2. **`installed.flag` 검사는 실행 파일일 때만.** 소스 실행에서 프로젝트 폴더에 같은 이름 파일이 있어도 데이터 위치가 바뀌지 않게 했다.
3. **기존 시험 하나의 기대값을 바꿈.** `test_no_console_at_all_ends_the_tool_at_once`는 "콘솔이 없으면 CTRL_BREAK를 보내지 않고 바로 끝낸다"를 확인하고 있었다. 지시서의 k6 정상 종료 요구에 따라 "콘솔이 없어도 CTRL_BREAK로 정상 종료한다"로 바꿨다(`test_no_console_at_all_still_stops_the_tool_with_ctrl_break`).
4. **시험 드라이버의 도구 실행 파일을 바꿈.** `load_ctrl_driver.py`가 가짜 도구를 venv의 `python.exe`(런처)로 띄우고 있었다. 런처에는 콘솔을 붙일 수 없어(`AttachConsole` 오류 6) 시험이 실패했다. 실제 도구 k6.exe는 네이티브 실행 파일이라 이 문제가 없다. 시험 드라이버는 `base_prefix\python.exe`(콘솔 있는 본체)를 쓰도록 바꿨다. 프로그램 코드는 바꾸지 않았다.
5. **`six`는 추가하지 않음.** pystray 0.19.5가 `six`를 간접 의존성으로 끌고 온다. 지시서의 "다른 라이브러리는 더하지 않는다"에 따라 requirements에는 넣지 않았다. 빌드 라이선스 폴더에는 `six-1.17.0`이 자동으로 들어갔다.
6. **시험용 진입점 추가.** `desktop.main()`에 `port`, `tray`, `server_hook` 인자를 두었다(시험이 다른 포트로 켜고 서버를 끝내기 위해). 사용자에게 보이는 옵션은 `--no-browser` 하나다.
7. **아이콘 생성 스크립트 추가**(`build/make_icon.py`). 아이콘을 직접 그려서 저장소에 넣으려고 만들었다. 외부 그림은 쓰지 않았다.
8. **미묘한 점: 로그와 표준 출력.** 실행 파일에서 `sys.stdout`/`sys.stderr`가 None이면 로그 파일로 보낸다. uvicorn의 기본 로그 설정은 실행 파일에서만 끄고(`log_config=None`, `access_log=False`), 로그는 root 로거로 받는다.

## 3. 테스트와 확인 결과

### 3-1. 서버 테스트 (`..\tools\run_tests.py`, 전체)
- 결과: 테스트 517개. 첫 실행에서 통과 433개. **소켓 오류(WinError 10014 등)로 실패한 횟수 90번.** 재시도 뒤 "한 번도 통과하지 못함" 0개.
- **건너뜀 20개.** 모두 Linux SSH 시험(`test_linux_*`, `test_ssh`, `test_run_real`의 Linux 부분)으로, 시험용 Linux 서버(`tools/test-linux`)가 이 PC에 없어 건너뛴다. 시험용 키·비밀번호 파일(`data/test-linux`)도 건드리지 않았다. 건너뜀이 있으면 runner는 종료 코드 1을 돌려주므로 최종 종료 코드는 1이다.
- 소켓 오류로 분류되지 않은 첫 실행 실패 3건이 있었고, 재시도에서는 통과했다. 원인을 확인하지 못했다.
  - `test_shutdown_grace.py::test_clean_ctrl_c_is_not_slowed_and_exits_0_without_traceback`: 종료 코드 1, 로그에 proactor 소켓 닫기 오류.
  - `test_llm_job.py::test_stop_cancels_a_hanging_answer_and_records_it_as_cancelled`: `failed`로 기록됨.
  - `test_runs_errors.py::test_writer_survives_db_failure_and_marks_device_failed`: `assert False`.
  - 이 셋은 이번 변경으로 건드린 코드 경로가 아니다. 이전 커밋에서 같은 결과가 나는지는 확인하지 않았다.
- 이번 단계의 신규 시험 14개(`test_desktop.py`)는 재시도 뒤 모두 통과. 첫 실행에서 생긴 소켓 오류 실패는 "첫 실행이 켜지지 않았습니다" 메시지에 로그 끝부분을 붙여 원인이 보이게 고쳤다.
- k6 콘솔 없음 시험(`test_no_console_at_all_still_stops_the_tool_with_ctrl_break`): 첫 실행부터 통과(`stopped=True; mark=True`, 0.1초 내외). 시험 도구는 `tests/fake_load_tool.py`의 break 모드(시험용 k6 역할).

### 3-2. 새 시험 목록 (`backend/tests/test_desktop.py`)
| 지시서 요구 | 시험 | 결과 |
|---|---|---|
| 데이터 위치 세 경우 | `installed_flag_puts_data_under_localappdata`, `without_flag_data_stays_next_to_the_exe`, `env_var_wins_over_the_flag` (+ 소스 실행에서 플래그 무시) | 통과 |
| 이미 실행 중일 때 브라우저만 열기 | `second_start_opens_the_running_screen_and_returns_0`, `..._with_no_browser_opens_nothing`, 응답 없음 메시지 | 통과 |
| 포트 사용 중 메시지 | `port_in_use_by_another_program_is_a_message_box_not_a_new_port` | 통과 |
| 서버 오류 후 종료 | `server_that_fails_after_start_is_reported_and_exits_1` | 통과 |
| 측정 중 종료 질문 예/아니요 | `quit_while_measuring_yes_ends_the_server`, `..._no_does_nothing`, 측정 없을 때, 한 번만 처리 | 통과 |
| `stdout`이 None일 때 켜기 | `windowless_start_runs_with_no_stdout_and_keeps_secrets_out_of_the_log` (pythonw.exe 자식 프로세스) | 통과 |
| 로그에 비밀값 없음 | 같은 시험에서 SSH 비밀번호를 보내고 응답·로그 확인, "password" 글자도 없음 | 통과 |
| 콘솔 없는 프로세스에서 k6 정상 종료 | `test_load_job.py` (위 3-1 참고) | 통과 |

### 3-3. 화면 검사
- `npm run lint`: 오류 없음.
- `npm test`: 8개 파일, 208개 통과.
- `npm run build`: `build.ps1` 안에서 통과.

### 3-4. 빌드 (`build\build.ps1`, 종료 코드 0)
- 화면 빌드, PyInstaller, 라이선스, 압축, 목록 검사, 설치 파일 모두 통과. 빌드 시간 51초.
- `dist\perfmanager-setup-1.0.0.exe` (22MB), `dist\perfmanager-windows-x64.zip` (27MB, 164개 항목).
- exe 확인: 하위 시스템 2(GUI, 창 없음). 파일 버전 `1.0.0`, 설명 `perfmanager`. 묶음 안에 `pystray._win32`, `PIL.Image`, `perfmanager.desktop`이 있음.
- 라이선스 원문: `licenses\pystray-0.19.5\COPYING.LGPL`(+COPYING), `licenses\pillow-13.0.0\LICENSE`, `licenses\six-1.17.0`. pystray는 LGPL이므로 원문이 들어간 것을 확인했다.

### 3-5. 설치 시험 (`/VERYSILENT`, PowerShell에서 실행)
- 설치: 종료 코드 0. `%LOCALAPPDATA%\Programs\perfmanager`에 exe, `_internal`, `installed.flag`(내용 `installed`), `사용 방법.txt`, `licenses`, 삭제 프로그램이 생김. 바탕 화면과 시작 메뉴 바로 가기 생성 확인. 조용한 설치에서 프로그램은 실행되지 않음(실행 프로세스 없음 확인).
- 덮어 설치: 종료 코드 0. `_internal`에 넣어 둔 이전 버전 표식 파일이 지워짐. 플래그와 exe는 그대로 있음.
- 삭제: 종료 코드 0. 프로그램 폴더, 바탕 화면 바로 가기, 시작 메뉴 항목이 지워짐(폴더는 Inno가 잠깐 재시도한 뒤 지움). **데이터 폴더의 표식 파일은 삭제 뒤에도 남음.**
- 시험 중 만든 것: 데이터 폴더 `%LOCALAPPDATA%\perfmanager\data`(시험 전에는 없었음)와 표식 파일. 시험 뒤 이 폴더를 지워 원래 상태로 되돌렸다. `%LOCALAPPDATA%\perfmanager`는 지시서의 "이미 있으면 보고"에 해당하지 않았다(시험 전에 없었음).

## 4. 확인하지 못한 것 (검수에서 확인)

지시서 주의에 따라 사용자의 8000 서버를 건드리지 않으려고 **실행 파일을 한 번도 켜지 않았다.** 아래는 모두 검수에서 확인해야 한다.

1. **완성된 `perfmanager.exe` 실행**: 검은 창이 없는지, 트레이 아이콘이 보이는지, 브라우저가 `http://localhost:8000`으로 열리는지, 두 번째 실행이 화면만 열고 끝나는지, 측정이 되는지, 트레이 "종료" 뒤 남은 프로세스가 없는지.
2. **실제 메시지 상자 모양**(포트 사용 중, 측정 중 종료 질문). 시험에서는 가짜로 바꿔 두었다.
3. **설치 후 실행**: 설치한 프로그램을 처음 켜면 데이터가 `%LOCALAPPDATA%\perfmanager\data`에 생기는지, 로그 파일이 생기는지.
4. **AppMutex 안내**: 실행 중일 때 설치·삭제가 끄라고 알리는지. 이번에는 시험하지 않았다.
5. **삭제 때 데이터 위치 알림 창**(일반 삭제에서만 뜸). 조용한 삭제에서는 뜨지 않는 것은 확인했다.
6. **트레이 종료와 uvicorn 종료 순서**: 측정 중 "예"를 눌렀을 때 측정 마무리가 끝까지 되는지. 시험은 서버 객체의 `should_exit`로 확인했고, 실제 트레이 메뉴 클릭은 하지 않았다.
7. **pystray 실제 트레이 동작**: 트레이 아이콘 생성과 메뉴 항목은 시험하지 않았다(이 PC에서 트레이를 띄우는 시험은 하지 않음).
8. **압축 파일을 푼 실행**과 옛 data 옮기기 순서: 문서만 작성했고 실제로 옮겨 보지 않았다.
9. 실행 파일 안의 로그 내용(실제 exe 기준): 시험은 같은 코드 경로를 pythonw 자식 프로세스로 돌려 확인했다.

## 5. 기타
- 소스 실행의 `run()`은 `claim()`과 `make_server()`로 나눴지만 동작은 그대로다. 기존 `test_launcher.py`가 모두 통과했다.
- 이번 단계에서 수정한 기존 시험 파일: `test_load_job.py`(기대값 1개), `load_ctrl_driver.py`(도구 실행 파일), `conftest.py`(가짜 메시지 상자와 브라우저 추가).
- commit과 push는 하지 않았다.

## 6. 검수 수정 1차

검수 세션의 지적 7건을 반영하고 다시 빌드했다. 설치 시험(설치·덮어 설치·삭제)과 실행 파일 실행은 이번에 하지 않았다(검수 세션이 확인). 8000 서버와 `%LOCALAPPDATA%\perfmanager`는 건드리지 않았다.

| 번호 | 지적 | 조치 | 확인 |
|---|---|---|---|
| 1 | WinError 10014에서 오류 창에서 멈춤 | 실행 파일에서만 처리. 원인이 OSError(winerror 또는 errno 10014)이고 `server.started`가 False일 때만 다시 켠다. 원래 오류는 `StartError.__cause__`로 남기고(`bind_port`, `check_data_dir`의 `from None` → `from error`), URL 오류의 `reason`과 `__cause__`를 따라가서 판정한다(글자로 찾지 않음). 트레이 종료 → 소켓 닫기 → 잠금 해제(`instance.release_instance_lock`) → 로그 정리 → 0.5초 → `--start-try N+1`로 새 프로세스 실행(`PYINSTALLER_RESET_ENVIRONMENT=1`). 최대 10번. `--start-try` 값이 숫자가 아니거나 범위를 벗어나면 마지막 시도로 본다. 10번 모두 실패하면 지시서의 문장과 로그 위치를 메시지 상자로 보인다. 다시 켤 때마다 로그에 한 줄을 쓴다. 두 번째 실행에서 10014가 나면 10초를 기다리지 않고 바로 다시 켠다. 잠금을 쥔 채 실패하면 잠금을 먼저 푼다. 소스 실행은 그대로다. | `tests/test_desktop_retry.py` |
| 2 | 종료 질문 중 다시 누르면 멈춤 | `Shutdown.request`는 잠금을 기다리지 않고 `acquire(blocking=False)`로 시도한다. 묻는 중이면 바로 False. | `test_quit_pressed_again_while_asking_returns_at_once_and_does_not_hang`(ask 안에서 `request()`를 다시 부름, 5초 안에 끝나야 통과) |
| 3 | 메시지 상자가 뒤에 뜸 | `launcher.message_box`가 `MB_SETFOREGROUND`(0x10000)와 `MB_TOPMOST`(0x40000)를 항상 더한다. 실제 호출은 `_native_box`로 나눔. | `test_message_box_always_comes_to_the_front` |
| 4 | 트레이 열기가 두 번 열림, 안내문은 "두 번" | 트레이의 열기는 `_TrayOpen`이 1초 안의 다시 누름을 무시한다. 안내문은 "아이콘을 누르거나"로 고침. | `test_tray_open_ignores_a_repeat_within_one_second`(가짜 시계) |
| 5 | 실행 중 설치·삭제 안내가 불친절 | `build/perfmanager.iss`의 `[Messages]`에 `korean.SetupAppRunningError`, `korean.UninstallAppRunningError`를 검수가 준 문장으로 바꿈(^ 안 아이콘 안내 포함). 사용 방법.txt 3번·5번에도 같은 내용. | 빌드(ISCC 컴파일) 통과. 설치 화면 모양은 확인하지 않음 |
| 6 | 사용 방법.txt의 BOM이 두 번 | 하나만 남김. | 첫 3바이트 `ef bb bf`, 그 다음 글자가 `p`인지 확인 |
| 7 | 사용 방법.txt 8번에 새 메시지 설명 | 10014 메시지, 자동 다시 켜기 최대 10번, 로그 한 줄 설명 추가. | 문서 확인 |

추가로 고친 것:
- **시험이 실제 프로세스를 띄울 수 있었다.** 이 PC의 10014로 시험 중 다시 켜기 경로에 들어가자 기본 `_spawn_self`가 실제 `python -m perfmanager`를 띄웠다. conftest가 `desktop._spawn_self`를 기록용 가짜로 바꾸고, 자식 harness도 같은 가짜를 쓰게 했다. 그 자식 프로세스는 인자 없이 떠 있던 8000 서버 프로세스와 다르다(인자 `--start-try`가 없음). 8000 서버는 건드리지 않았다.
- `desktop_child.py`: 다시 켜기 요청이 오면 `relaunch.txt`를 쓰고 끝난다. 시험은 이것을 확인하고 최대 네 번 다시 띄운다.
- 로그 검사: 재시작한 시도의 오류 기록은 같은 로그에 남으므로, 시험은 마지막 "perfmanager를 시작합니다." 뒤만 본다.

### 실제 잠금 시험
`test_real_child_process_can_take_the_lock_only_after_release`: 부모가 잠금을 쥔 동안 자식 Python은 `BUSY`, 부모가 `release_instance_lock()`한 뒤에는 `TAKEN`을 받는다. 실제 자식 프로세스로 확인했다.

### 시험 결과 (검수 수정 1차)
- 데스크톱 시험(`run_tests.py desktop --rounds 12`): 34개 중 한 번도 통과하지 못한 것 0개. 건너뜀 0개. 소켓 오류 3번(재시도로 통과).
- 전체 서버 시험(`run_tests.py`, 시도 12번, 시험용 Linux 켬): 537개. 첫 실행 통과 413개, **소켓 오류 실패 403번**. 건너뜀 1개(`test_run_real`의 Linux 부분, 시험용 서버에 연결하지 못한 때). **한 번도 통과하지 못함 9개**(`test_run_stop` 8개, `test_llm_api::test_device_failure_does_not_end_run_while_job_runs` 1개). 같은 파일을 다시 돌리면 통과한 것도 있었다(`test_llm_api`는 시도 30번에서 24개 모두 통과).
- 9개와 소켓으로 분류되지 않은 실패의 대부분은 WinError 10014가 `asyncio` 소켓 쌍을 만들 때(`_make_self_pipe`) 난 것이다. 이번 수정과 무관한 파일이다. 다만 이 PC에서 소켓 오류가 시점마다 크게 달라졌다(최초 90번, 이후 327번, 403번). TIME_WAIT(루프백 연결)이 700개 넘게 쌓였을 때 실패가 많았고, 4분 뒤에는 줄었다.
- 전체 실행의 종료 코드는 1이다. 한 번도 통과하지 못한 9개 때문이다. 이 9개는 이 PC의 10014 상태가 풀리면 통과할 것으로 보지만, 이번에 그 상태에서 통과를 확인하지는 못했다.
- 화면: lint 통과, `npm test` 208개 통과.
- 빌드(`build\build.ps1`): 종료 코드 0. `dist\perfmanager-setup-1.0.0.exe` 22MB, zip 27MB, 버전 1.0.0. ISCC가 `[Messages]`를 컴파일했다.

### 확인하지 못한 것
- 완성된 exe 실행, 트레이, 10014 재시작의 실제 동작(검수 세션이 확인하기로 함).
- 설치 화면의 실행 중 안내 문구 모양.
- 9개 시험의 통과(10014 상태가 풀린 뒤 다시 돌려야 함).
- 8000 서버와 `%LOCALAPPDATA%\perfmanager`는 손대지 않았다. 8000 포트를 쓰는 `python -m perfmanager` 프로세스 하나가 떠 있다. 인자 없이 실행된 것이라 사용자의 서버로 보이며, 확인하지 못했으므로 끄지 않았다. 이번 시험이 만든 자식 프로세스는 기록 함수로 바뀌어 더는 생기지 않는다.
