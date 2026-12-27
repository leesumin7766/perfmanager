# 7단계 보고서: 실행 파일 (상태: 검수 통과. 단, 이 PC의 소켓 오류는 남아 있음)

## 최종 검수 (2026-12-27, PC 재부팅 뒤, 검수 담당이 실행)

아래 "완료 조건 1"부터의 내용은 개발 담당이 재부팅 전에 적은 기록이다. 최종 결과는 이 절을 따른다.

### 테스트

- **전체를 한 번에 실행해 모두 통과한 적은 없다.** 재부팅 뒤 1회차는 linux 1 failed, windows 4 errors, 나머지 27 failed + 12 errors, `test_run_real.py` 통과였다.
- 오류가 프로세스마다 다르게 나므로 테스트를 고치지 않고 파일별(또는 묶음별) 새 프로세스로 반복했다. **모든 테스트 파일이 실패 없이 전부 통과한 실행이 2회 이상 있다.** 그 사이의 실패한 실행도 많다(예: `test_run_numbers`, `test_runs_errors`는 10회 중 2회 통과).
- 일부 통과 실행에는 테스트 사이에 소켓 상태만 재는 진단용 플러그인을 붙였다. Linux·Windows 수집과 `test_run_real.py`를 뺀 163개가 한 번에 통과한 실행도 그중 하나다.
- 실패 이유는 대부분 WinError 10014다. 그 문구가 없는 실패: SSH 연결 실패(`ssh.py`가 원인 코드를 남기지 않음), 켜진 서버의 응답 없음(`test_real_server_answers_on_the_given_port`), 기다림 시간 초과(`test_stop_during_start_is_409_and_changes_nothing` 1회). 같은 원인으로 보이지만 코드로 확인하지는 못했다.
- 화면: lint 통과, vitest 91 passed.

### 새 압축 파일 확인 (새 폴더, PATH는 Windows 기본만)

- 시작, 화면 파일, Windows 확인, Linux 호스트 키 확인과 수락, 두 장비 동시 측정(`completed`), 통계, 엑셀 저장: 통과.
- 측정 중 Ctrl+C: 종료 코드 0, traceback 없음, 측정 `completed`, typeperf 남지 않음.
- 포트 사용 중: 한국어 안내, Enter 대기, 종료 코드 1, DB 변경 없음.

### 남은 문제: 이 PC의 소켓 오류

- 실행 파일을 반복해서 켜면 한 번은 12회 중 6회, 다른 한 번은 8회 중 0회 켜지지 않았다. 다시 실행하면 켜진다.
- Ctrl+C 뒤 닫히지 않은 적이 있다. 원인을 잡은 1회는 접속 정리 중 소켓 호출이 WinError 10022로 실패해 uvicorn이 접속 종료를 계속 기다린 것이다. 이때는 창을 닫는다.
- 실패 순간 커널이 돌려준 상태 코드는 `0xC0000005`이고 프로세스에 끼어든 DLL은 없었다. 드라이버 쪽 문제로 보이지만 어느 것인지는 확인하지 못했다.
- 재부팅으로 `SZDrvMon`의 핸들이 7천 개 정도로 줄어든 뒤에도 오류가 났다. 핸들 수가 원인이라는 앞의 의심은 맞지 않는 것으로 보인다.

---

# 개발 담당 기록 (재부팅 전)

2026-12-27, 브랜치 `feature/07-exe` (commit 하지 않음). 실행 파일과 빌드는 끝났다. 전체 pytest 2회 통과는 달성하지 못했다. 이 PC에서 WinError 10014가 반복해서 났다(아래).

## 검수 수정 (3건)

1. **포트를 잡은 뒤 켜지 못하면 traceback만 나오던 것**: `create_app()`부터 uvicorn 서버 실행까지의 모든 오류를 잡는다. traceback은 이유를 찾을 수 있게 먼저 출력하고, 그다음 한국어로 "perfmanager를 켜지 못했습니다. / 이유: …"를 보이며 `_fail`로 끝낸다(종료 코드 1, 사람과 연결된 실행이면 Enter를 기다린다). 서버가 실행 중에 오류로 멈추면 "perfmanager가 실행 중 오류로 멈췄습니다."로 알린다. 자동 재시도는 하지 않는다.
   - 실제 확인: 자식 프로세스를 직접 켜서 `sock.listen()`에서 WinError 10014가 나게 했다. 한국어 메시지 "…이유: [WinError 10014] …"가 나오고 종료 코드 1이다.
2. **Ctrl+C 정상 종료가 traceback과 종료 코드 1로 끝나던 것**: `KeyboardInterrupt`를 잡아 정리가 끝난 뒤 0으로 끝낸다. Enter를 기다리지 않는다. uvicorn이 시작에 실패해 예외 없이 돌아오면(`server.started`가 거짓) 0이 아니라 1로 끝낸다(uvicorn의 `run()`과 같은 기준).
3. **"사용 방법.txt" 6번**: "파일을 받은 곳을 믿을 수 있을 때만 실행하세요. 확실하지 않으면 실행하지 말고 파일을 전달한 사람에게 확인하세요."를 먼저 적었다. Linux SSH 문장은 7번 "Linux 장비 연결"로 옮겼다. UTF-8 BOM과 CRLF를 유지했다.

테스트 추가 (`tests/test_launcher.py`, 20개): 포트 확보 뒤 listen 실패(한국어 문장, 종료 코드 1, traceback, 사람 연결 시 Enter), `create_app` 실패, `started` 없이 돌아온 시작(종료 코드 1), 시작 뒤 실행 중 오류, Ctrl+C 정상 종료(종료 코드 0, traceback 없음, Enter 없음). 기존 성공 테스트는 uvicorn이 `started`를 올린다는 조건을 넣었다.

## 빌드와 압축 파일 (수정 뒤 다시 만듦)

```
빌드 완료: 28.8초
실행 폴더: dist\perfmanager (43.4 MB, 파일 154개)
압축 파일: dist\perfmanager-windows-x64.zip (21.2 MB, 항목 154개)
```

- 압축 파일의 목록 검사 통과(필요한 항목 있음, 금지 패턴 없음, `/` 구분자).
- 압축을 새 임시 폴더에 풀고 `PATH`를 `C:\Windows\System32;C:\Windows`만 두고 실행: 포트 8000이 사용 중이라 "포트 8000을 다른 프로그램이 사용 중입니다." 안내, 종료 코드 1, `data\perfmanager.lock`만 생기고 DB는 없음. 표준 입력은 비워서 Enter를 기다리지 않음.
- `dist\perfmanager` 안에서 직접 실행하지 않았다. `dist\perfmanager\data`가 있으면 빌드가 멈추는 것도 앞 단계에서 확인했다.

## 완료 조건 1: pytest 2회 + 화면 검사

### 화면

- `npm run lint` exit 0, `npm test` exit 0 (91 passed), `npm run build` exit 0.

### pytest (이 상태 그대로 2회, 수정·재시도 없음)

| 실행 | 묶음 | 결과 |
|---|---|---|
| 1차 | `test_run_real.py`를 뺀 전체 | 175 passed, 47 failed, 24 errors, 3 skipped |
| 1차 | `test_run_real.py` 혼자 | 1 passed |
| 2차 | `test_run_real.py`를 뺀 전체 | 160 passed, 57 failed, 32 errors, 0 skipped |
| 2차 | `test_run_real.py` 혼자 | 1 failed (WinError 10014) |

- 로그: scratchpad의 `pytest73_r1_A.txt`, `pytest73_r1_B.txt`, `pytest73_r2_A.txt`, `pytest73_r2_B.txt`.
- 건너뜀 3개(1차): `test_linux_collector.py`의 Linux 시험 테스트 3개. 시험용 Linux(127.0.0.1:2222) 접속 확인이 소켓 오류로 실패하면 건너뛰는 조건이다. 테스트를 고치지 않았다.

### 실패 분류와 다시 실행

- 1차·2차 실패 목록의 합집합 110개 중 `test_run_real.py` 1개를 뺀 109개를 다른 실행으로 다시 돌렸다(완전한 traceback, 로그 `pytest73_rerun_batch.txt`). 결과: 90 passed, 17 failed, 2 errors.
  - 실패한 19개(17 failed + 2 errors) 중 17개는 예외 줄에 `WinError 10014`가 있다. 나머지 2개 중 `test_real_server_answers_on_the_given_port`는 단독 재실행에서도 WinError 10014다(uvicorn이 `sock.listen()`에서 실패하는 것을 직접 재현했다).
  - 나머지 `test_vmstat_finishing_its_count_is_stopped`는 배치에서는 "서버에 연결하지 못했습니다"로 실패했고, 단독 재실행에서는 통과했다. 연결 실패 원인 코드는 `ssh.py`가 메시지에 남기지 않아 확인하지 못했다.
- 단독 재실행 (로그 `rerun73_*`):
  - `test_run_real.py`: 실패, 예외에 WinError 10014.
  - `test_vmstat_finishing_its_count_is_stopped`: 통과.
  - `test_real_server_answers_on_the_given_port`: 실패, WinError 10014 2회.
- 진단: 같은 PC에서 `socket.socketpair()`는 2,000번 중 1,600번 실패했다(순수 파이썬, 프로젝트 코드 없음). 같은 시각 `127.0.0.1:2222` 직접 연결은 40번 모두 성공했다. 진단 파일은 scratchpad의 `diag_connect.py`, `diag_server.py`.

**결론: 2회 모두 통과하지 못했다.** 실패는 WinError 10014가 대부분이다. 분류 밖의 실패는 `test_vmstat_finishing_its_count_is_stopped` 1개뿐이며, 원인 코드를 확인하지 못했고 단독 재실행에서는 통과했다.

## 지시서와 다르게 한 부분과 이유

1. **시작 파일을 따로 둠**: `build/entry.py`가 `perfmanager.launcher.run`을 부른다. PyInstaller는 패키지 안의 모듈을 바로 시작 파일로 쓰면 상대 import가 깨진다.
2. **`python -m perfmanager`도 같은 시작 코드**: `__main__.py`는 `launcher.run()`만 부른다.
3. **압축 파일을 직접 씀**: `ZipFile.CreateFromDirectory`는 처음에 목록 검사와 맞지 않았다. 원인을 끝까지 확인하지 못한 채 `ZipArchive`로 `/` 구분자를 직접 썼다. 검사 결과(항목 154개, `\` 0개)로만 확인했다.
4. **Enter 기다림은 사람과 연결된 콘솔의 오류로 켜지지 못한 경우에만**: 정상 실행과 Ctrl+C 종료는 기다리지 않는다.
5. **포트 확보 순서**: 데이터 폴더 확인 → 같은 폴더 잠금 → 포트 확보(소켓은 닫지 않고 uvicorn에 넘김) → DB 만들기와 복구. `SO_REUSEADDR`는 쓰지 않는다. 같은 포트를 SO_REUSEADDR로 잡은 소켓이 있으면 막히는 것을 테스트로 확인했다.
6. **"사용 중"은 이미 쓰는 포트(WinError 10048)에만**: 다른 바인드 오류는 그 이유를 보인다.
7. **종료 코드는 1 하나**: uvicorn의 시작 실패 코드(3)는 쓰지 않았다. 지시서의 "종료 코드 1"을 따랐다.
8. **Windows 소켓 오류 재시도 없음**: 포트 고르기 테스트 도우미는 빈 포트를 찾을 때만 다시 고른다. 기존 테스트의 실패를 재시도로 숨기지 않았다.

## 테스트 중 발생한 사고 (정리함)

- 테스트 하나(`test_unwritable_data_folder_exits_1`)가 상대 경로를 써서 저장소 루트에 `blocked/` 폴더를 만들었다. 그 안은 테스트가 만든 DB와 잠금 파일뿐이었다. 지우고 테스트를 절대 경로로 고쳤다. 실제 `data/`는 건드리지 않았다.
- 같은 테스트가 실제 서버를 테스트 안에서 켜서 한 번 멈췄다. 그때 내가 띄운 pytest 프로세스 두 개를 명령줄을 확인하고 종료했다.

## 확인하지 못한 부분

- **pytest 2회 통과**: 위와 같이 이 PC의 소켓 오류 때문에 통과하지 못했다.
- **SZDrvMon 원인 여부**: 이 프로세스(PID 2420, 삼성 드라이브 관리 프로세스로 보임)의 핸들 수가 34만 개를 넘었다. 소켓 오류와의 연관은 의심되지만 **확인하지 못했다**. 이 프로세스는 종료하지 않았다. 사용자에게 알리는 것은 검수가 맡는다.
- 실제 Linux SSH 연결을 실행 파일에서 확인하는 것은 검수가 했다고 전달받았다. 제가 확인한 것은 시작 시 import와 포트 사용 중 경로다.
- 정상 실행(포트가 빈 상태), 브라우저 접속, Ctrl+C 정리는 검수가 확인했다고 전달받았다. 제가 한 확인은 단위 테스트뿐이다.
- 빌드 결과(`dist\`)는 .gitignore 대상이며 commit하지 않았다.
