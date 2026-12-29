# 29단계 보고서

## 파트 A: 서버

지시서 A-1부터 A-5까지 했다. 파트 B(화면과 도움말)는 하지 않았다. commit과 push는 하지 않았다. `frontend/dist`, 8000번 서버, 사용자의 `data` 폴더는 건드리지 않았다(시험은 임시 폴더를 쓴다).

### 바꾼 파일

백엔드 본체:

- `perfmanager/db.py`: 장비와 측정 대상의 CHECK에 `windows_remote`, `mac`을 더했다. 판 번호 5. `migrate_v4_to_v5`를 더했다. `devices`와 `run_targets`를 새 CHECK로 다시 만든다(옛 열만 옮기고 rowid를 지킨다). 백업 뒤 한 트랜잭션, 외래 키 검사는 트랜잭션 전에 끈다. 0판 DB를 옮기는 경로도 같은 함수를 쓴다(옛 코드는 `devices`를 고치지 않아 CHECK가 옛 것으로 남았다).
- `perfmanager/rules.py`: 종류 정의(`CONNECTED_KINDS`, `DEVICE_KINDS`, `TARGET_KINDS`, `STREAMING_KINDS`)와 `placeholders`. 나열한 곳은 모두 이것을 쓴다. SQL 값은 `?` 매개변수로 넣는다.
- `perfmanager/schemas.py`: `DeviceCreate.kind`와 `DevicePatch.kind`에 새 종류를 더했다. `is_vm`은 접속하는 장비에만 쓴다.
- `perfmanager/routers/devices.py`: `PATCH`에서 `kind`를 바꿀 수 있다. 접속하는 장비끼리만(이 PC가 끼면 422). 측정 중이면 409. 바뀌면 `mem_total_bytes`를 지운다. 연결 확인은 종류별 함수(`CHECKERS`)로 나눴다.
- `perfmanager/routers/runs.py`: 측정 목록의 `has_devices`, `not_started_devices` SQL을 `DEVICE_KINDS`로 바꿨다(매개변수 사용).
- `perfmanager/runs.py`: 시작 순서(접속하는 장비 먼저), 비밀번호를 보낼 수 있는 종류(`CONNECTED_KINDS`), 시작하지 못한 장비 수.
- `perfmanager/run_active.py`: 접속하는 장비는 종류가 섞여도 동시에 시작한다. 원격 Windows와 Mac은 `_start_remote`로 시작하고, 값은 이 PC와 같이 `writer`로 바로 저장한다. `_tick`, `_stop_windows`, 장비 세기는 `STREAMING_KINDS`, `DEVICE_KINDS`를 쓴다. `Factories.remote`를 더했다.
- `perfmanager/ssh.py`: `Session.run_raw(command, deadline)`(sh로 감싸지 않음), `Session.follow(command, on_data, stop_event, raw, silence_sec)`(제한 시간 없이 끝까지 받음). `set_keepalive(15)`를 켰다. 공통 실행 경로는 `_exec`로 묶었고, 기존 `run`, `stream`의 동작은 그대로다.
- `perfmanager/export.py`: 종류 이름(`windows_remote`→Windows, `mac`→Mac), 측정 방식은 `STREAMING_KINDS`로 여섯 지표, 파일 나누기는 `DEVICE_KINDS`, 메모리 안내는 계산 기준별로(`MEMORY_BASIS`). 이 PC와 원격 Windows는 같은 기준이다.
- `perfmanager/collectors/remote_scripts.py`(새 파일): 지시서의 PowerShell 블록과 Mac 블록을 스크립트에서 글자 그대로 옮긴 것이다. 손으로 옮기지 않았다.
- `perfmanager/collectors/stream.py`(새 파일): 연결을 유지하며 값을 바로 받는 수집기의 바탕. 시작 예산 60초, 첫 값 확인, 로그 파일(`xb`), 끊김 문장, 끝나는 횟수, 헤더 오류 시 다시 실행(최대 3번).
- `perfmanager/collectors/windows_remote.py`(새 파일): 정보 명령(`powershell -EncodedCommand`, 2,580자), `typeperf` 측정, 상대 시각 → 이 PC 시각(시간대와 시계 차이 제거 뒤 반올림). 연결 확인(`check_windows_remote`).
- `perfmanager/collectors/mac.py`(새 파일): 스크립트 해석기(`MacParser`: H, C, M 줄, 디스크와 네트워크는 앞 줄과의 차이를 시간으로 나눔, 값이 줄거나 장치 수가 바뀌면 값을 만들지 않음), 수집기, 연결 확인(`check_mac`, 두 번 잰다).
- `perfmanager/collectors/linux.py`: 연결 확인 앞에 `uname -s`를 보고 Linux가 아니면 지시서의 문장으로 막는다.
- `perfmanager/collectors/windows.py`: `TypeperfParser.valid_rows` 속성을 더했다(원격 Windows가 값 줄 수를 보려고). 해석 동작은 그대로다.

시험:

- `tests/ssh_exec_server.py`(새 파일): paramiko 시험 서버. 127.0.0.1에서만 열고 받은 명령을 이 PC에서 실행한다. 채널이 닫히면 프로세스 트리를 끝낸다. 연결을 끊는 기능과 비밀번호 검사가 있다. `sh -c` 명령은 `sh`를 직접 부른다(cmd를 거치면 스크립트의 따옴표가 깨진다).
- `tests/test_windows_remote.py`(새 파일, 10개): 정보 해석, `typeperf` 명령 형식, 시각 변환(단위 시험), 실제 `typeperf`로 확인과 여섯 지표 수집, 종료 뒤 `typeperf`와 명령 프로세스가 남지 않음, 틀린 비밀번호(비밀번호가 오류 문장에 없음), 처음 보는 지문, 연결 끊김(받은 값은 남김).
- `tests/test_mac_collector.py`(새 파일, 14개): 해석기 단위 시험(손으로 계산한 값), 흉내 낸 명령(`tests/data/mac-bin`)으로 스크립트를 끝까지 돌린 연결 확인과 수집, Darwin이 아닐 때(종료 5), perl이 없을 때(종료 4).
- `tests/test_device_kinds.py`(새 파일, 11개): 4판 → 5판(행, 선, 측정 대상이 그대로, 외래 키 검사), 0판 → 5판, 옮기기가 실패하면 4판과 행이 그대로, 새 판 DB는 거부, 새 종류 만들기와 옛 값 422, `PATCH`의 종류 규칙과 측정 중 409.
- `tests/test_mixed_kinds.py`(새 파일, 1개): 이 PC, Linux, 원격 Windows, Mac을 함께 시작. 원격 Windows만 시작하지 못하게 함. 목록의 `not_started_devices`, 값이 없는 장비에 0을 넣지 않음, 종료 뒤 상태, 엑셀 한 파일(시트 이름, 메모리 안내), 장비마다 나누기(zip).
- `tests/run_fakes.py`: `FakeRemote`(CPU와 메모리를 함께 내는 가짜)과 `Factories.remote` 가짜를 더했다.

기대값을 바꾼 곳(지시서가 요구한 변경이므로 여기 적는다):

- `tests/test_migration.py`: 새 DB 판 번호 4 → 5.
- `tests/test_load_direct.py`: 새 DB 판 번호 4 → 5.
- `tests/test_map_server.py`: 새 DB 판 번호 4 → 5(두 곳). 1판에서 옮긴 뒤의 판 번호 4 → 5.
- `tests/test_plan_migration.py`: 판 번호 확인 4 → 5(다섯 곳). 파일 설명 한 줄을 고쳤다.
- `tests/test_app.py`: `{"kind": "mac"}`을 422로 보는 시험을 `{"kind": "solaris"}`로 바꿨다. `mac`은 이제 맞는 종류다.

### 지시서와 다르게 한 것과 이유

1. **연결 끊김 감시.** 지시서는 `set_keepalive(15)`를 켜고 "상대가 응답하지 않는 상태도 1분 안에 끊긴 것으로 본다"고 했다. paramiko의 keepalive는 응답을 확인하지 않아서 응답이 없어도 끊김을 알 수 없다. 그래서 keepalive와 함께 "데이터가 없는 시간"을 감시한다. 값은 측정 간격마다 나오므로 기준은 60초에 측정 간격을 더한 시간이다(간격 1초면 61초, 간격 60초면 120초). 1분 안이라는 지시서의 기준과 다르다. 실제로 응답이 없는 상대에서는 시험하지 않았다.
2. **오류 문장.** 지시서가 "지금의 windows는 이 PC"라고 했으므로, 이 PC에 관한 오류 문장의 "Windows 장비"를 "이 PC"로 바꿨다. 바꾼 곳: `schemas.py`(접속 정보, VM), `routers/devices.py`(프로젝트마다 1대, 접속 정보 PATCH), `runs.py`(비밀번호). 시험은 문장을 검사하지 않아 그대로 통과했다. 문장 자체는 지시서에 정해진 것이 없어 이렇게 했다.
3. **메모리 안내 문장.** 종류가 두 가지면 "Windows와 Linux의"처럼 쓰고(기존 문장과 같다), 세 가지 이상이면 "Windows · Linux · Mac의"로 쓴다. 지시서에 정해진 문장이 없다. 세 가지를 "와"로 이으면 어색하다.
4. **엑셀의 이름.** `windows_remote`와 `Windows`(이 PC)가 같은 "Windows" 이름을 쓴다. 지시서가 "이름은 Windows, Mac"이라고 했고, 시트 이름에서 둘을 구분할 수 없다. 구분이 필요하면 파트 B에서 정한다.
5. **원격 Windows의 명령 인코딩.** 카운터 이름에 한글이 있으면 명령을 상대의 OEM 코드 페이지 바이트로 보낸다. 지시서는 정하지 않았다. 실제 한글 이름의 Windows에서는 확인하지 못했다.
6. **헤더 오류 재실행.** 지시서는 "지금처럼 최대 3번 다시 실행"이라고 했다. 공통 바탕에 구현했지만 헤더가 실제로 잘못된 출력은 시험하지 않았다.

### 테스트 결과

`..\.venv\Scripts\python ..\tools\run_tests.py` (backend 폴더):

- 682개 중 662개가 첫 실행에서 통과했다. 소켓 오류(WinError 10014)로 실패한 것은 없다. 한 번도 통과하지 못한 테스트는 없다.
- 20개는 건너뛰었다. `test_linux_collector.py`, `test_linux_faults.py`, `test_ssh.py`의 일부, `test_run_real.py`의 한 개다. 시험용 Linux 서버(127.0.0.1:2222)가 없어서 건너뛰었다. 이번 변경과 관련 없는 환경 문제로 보지만, 이번 실행에서 원래 상태와 비교해 확인하지는 않았다.
- 러너는 건너뛴 것이 있으면 종료 코드 1을 돌려준다. 이번 실행의 종료 코드는 1이고, 이유는 건너뛴 20개다.
- 새 시험 합계: `test_windows_remote` 10개, `test_mac_collector` 14개, `test_device_kinds` 11개, `test_mixed_kinds` 1개. 모두 통과했다. 원격 Windows 시험은 이 PC에서 실제 `typeperf`를 돌렸다. 시험 뒤 `typeperf`와 명령 프로세스가 남지 않는 것을 확인했다(15초 안에 끝나야 통과).
- 시험 중 발견해 고친 것: 시험 서버가 `sh -c`를 `cmd`로 돌려 스크립트가 깨졌다(직접 `sh`를 부르도록 고침). 채널을 닫은 직후 프로세스를 확인하면 아직 살아 있으므로 15초까지 기다리게 했다. 두 번째 시험은 실패가 아니고 시험 자체의 타이밍 문제였다.

### 확인하지 못한 것

- **실제 원격 Windows와 실제 Mac은 확인하지 못했다.** 원격 Windows는 이 PC의 cmd와 PowerShell을 쓰는 시험 서버로만 확인했다. 실제 OpenSSH Server의 셸, 인코딩, 채널을 닫은 뒤의 프로세스 처리는 확인하지 못했다. Mac은 흉내 낸 명령(`tests/data/mac-bin`)으로만 확인했다. 실제 `top -l`, `vm_stat`, `ioreg`, `netstat` 출력과 다를 수 있다.
- 응답이 없는 상대를 끊김으로 보는 시간(위 1번)은 시험하지 않았다.
- 헤더 오류 재실행(위 6번)은 시험하지 않았다.
- 한글 카운터 이름의 명령 인코딩(위 5번)은 시험하지 않았다.
- 연결 확인 API의 원격 Windows, Mac 응답은 시험 서버에서만 확인했다. 실제 화면의 연결 확인 흐름은 파트 B 뒤에 확인한다.
- 장비 목록과 측정 목록의 모양, 도움말, 문서(`README.md`, `사용 방법.txt`, `docs/design.md`)는 파트 B에서 한다.
- 사용자의 8000번 서버와 `data` 폴더는 건드리지 않았다. 시험은 임시 폴더를 쓰고, 실제 `data` 폴더를 열면 시험이 실패하도록 막혀 있다(conftest).

### 파트 A 검수

고친 것:

1. **명령 인코딩.** 한글 카운터 이름이 든 명령을 상대의 OEM 코드 페이지로 보내고 있었다. Windows의 OpenSSH 서버는 명령을 UTF-8로 읽으므로(openssh-portable의 `w32-doexec.c`, `misc.c`에서 확인) 이름이 깨진다. UTF-8로 그대로 보낸다. 위의 "다르게 한 것" 5번은 없앴다.
2. **긴 측정 간격.** `typeperf`의 첫 값은 간격이 한 번 지나야 나온다. 간격이 60초에 가까우면 시작 제한 시간(60초)에 걸려 언제나 실패했다. 준비 단계에서 1초짜리로 값을 한 번 읽어 확인하고, 측정 명령의 첫 값은 기다리지 않는다.
3. **시험 서버.** 실제 OpenSSH 서버가 셸에 명령을 넘기는 방식(cmd: 따옴표로 감쌈, PowerShell: 이스케이프)을 따라 하게 고치고, 원격 Windows 통합 시험을 두 셸로 모두 돌린다. 지시서에 있던 PowerShell 기본 셸 시험이 빠져 있었다.
4. **시험 추가.** 간격 60초의 시작, UTF-8 명령, 응답이 없는 상대, 헤더 오류 재실행(2번째에 성공, 3번 모두 실패).
5. `ssh.py`에서 같은 일을 하는 함수를 하나로 합치고, 쓰지 않는 함수를 지웠다.

결과: 695개 모두 첫 실행에서 통과. 건너뛴 것 0개(시험용 Linux 컨테이너의 포트가 막혀 있어 다시 시작했다). 시험 뒤 `typeperf`가 남지 않았다. 실제로 쓰던 DB의 사본을 4판에서 5판으로 옮겨 모든 표의 행이 같고 외래 키와 무결성 검사를 통과했다.

여전히 확인하지 못한 것: 실제 원격 Windows의 OpenSSH 서버, 카운터 이름이 한글인 Windows, 실제 Mac.

## 파트 B: 화면과 도움말

지시서 "파트 B"를 했다. 파트 A는 건드리지 않았다. commit과 push는 하지 않았다. `frontend/dist`에는 빌드하지 않았다(확인용 빌드는 `scratchpad\dist-29b`에 했다). 8000번 서버와 `data` 폴더는 건드리지 않았다.

### 바꾼 파일

새 파일:

- `frontend/src/kinds.ts`: 두 판단을 한 번만 정의한다. `isConnected`(접속하는 장비: linux, windows_remote, mac), `isStreaming`(측정 중 값이 바로 나오는 장비: windows, windows_remote, mac), `isDevice`, 화면 이름 `KIND_NAME`(원격 Windows도 Windows), `memoryBasis`와 `mixedMemoryBasis`(메모리 계산 기준이 다른 장비가 둘 이상일 때만 안내).
- `frontend/src/components/kindIcons.ts`: 종류별 아이콘 이름(`iconNameOf`). 아이콘 그림을 그리는 `MapIcons.tsx`에서 옮겼다. 컴포넌트가 아닌 함수가 있으면 린트가 경고하기 때문이다.
- `frontend/src/kinds.test.ts`: 위 판단, 메모리 기준, VM 표시, OS별 SSH 안내를 확인한다.

바꾼 파일:

- `frontend/src/map.ts`: `mapKindOf`(VM은 OS와 관계없이 VM), `KIND_LABEL`(`Windows`, `Linux`, `Mac`, `VM`), 접속 정보 판단과 자동 확인을 `isConnected`로, `nextName`의 종류 이름.
- `frontend/src/deviceRules.ts`: 장비 추가 메뉴(`이 PC`는 없을 때만, `Windows`, `Linux`, `Mac`, `VM`), 선 카드 판단, OS별 SSH 안내(`sshHelpOf`: Linux와 Windows는 명령과 복사 단추, Mac은 한 줄).
- `frontend/src/deviceRules.test.ts`: 메뉴 항목 기대값.
- `frontend/src/api.ts`: 종류 타입에 `windows_remote`, `mac`을 더했다. `DevicePatch`에 `kind`를 더했다.
- `frontend/src/components/MapView.tsx`: 장비 추가 메뉴를 한 곳에 두고, 도구 줄과 빈 맵에서 같이 쓴다. 빈 맵의 단추 이름은 "장비 추가"다(옛 "Linux 서버 추가"는 없다). 메뉴 항목은 종류에 맞게 만든다(원격 Windows는 `windows_remote`, VM은 Linux로 만들고 OS는 장비 칸에서 고른다). 이름은 `Windows 1`, `Linux 1`, `Mac 1`, `VM 1`.
- `frontend/src/components/DeviceSheet.tsx`: "종류" 글자 대신 OS 고르기(`Segmented`, 이름 "OS": Windows, Linux, Mac). 접속하는 장비는 모두 바꿀 수 있고, 저장하면 `kind`를 PATCH로 보낸다. VM이면 제목 옆에 VM 이름표. 연결하지 못했을 때의 안내는 OS마다 다르다. 설명 문장은 늘리지 않았다.
- `frontend/src/components/ui.tsx`: `Sheet`에 `tag`(제목 옆 이름표)를 더했다. `laptop` 아이콘을 더했다.
- `frontend/src/components/MapList.tsx`: 아이콘을 `iconNameOf`로 고른다.
- `frontend/src/components/StartSheet.tsx`: 장비 아이콘을 `iconNameOf`로 고른다.
- `frontend/src/components/useDeviceCheck.ts`, `useLiveRun.ts`: 접속 판단과 측정 중 실시간 판단을 `kinds.ts`로.
- `frontend/src/components/ResultGraphs.tsx`, `CompareGraphs.tsx`: 장비 수는 `isDevice`. "Linux는 측정하지 않습니다"는 Linux 장비가 있을 때만(그래프에서는 Linux 줄에만) 보인다.
- `frontend/src/components/CompareTable.tsx`, `ResultStats.tsx`: 메모리 안내 문장을 종류에 맞게 바꿨다(`Windows와 Linux는…` → `메모리를 세는 기준이 장비마다 달라…`).
- `frontend/src/components/LoadOverlay.tsx`, `pages/RunPage.tsx`, `pages/ComparePage.tsx`: 장비 판단과 종류 이름을 `kinds.ts`로. 측정 중 실시간 그래프와 칸은 `isStreaming`(원격 Windows와 Mac 포함).
- `frontend/src/format.ts`: 대상 이름에 `(Mac)`, 원격 Windows는 `(Windows)`.
- `frontend/src/series.ts`: 지표 고르기는 `isStreaming`, 메모리 안내는 `mixedMemoryBasis`.
- `frontend/src/index.css`: Mac 색(회색 계열), `.title-tag`.
- `frontend/src/help/topics.ts`: 시작하기, 전체 사용 순서, 장비 맵(아이콘 색과 추가), SSH(OS별 설정), 측정, 결과, 비교, 용어 중 장비 설명(CPU, 메모리, 디스크, 네트워크, SSH, 연결 확인, VM)을 새 설명에 맞췄다. 도움말의 단추 이름은 모두 화면 글자와 같다(내용 시험이 확인한다).
- `README.md`: 시작 순서, 장비 등록, 측정 중 값, 측정 대상. 실제 원격 Windows와 Mac에서 시험하지 못했다는 한 줄.
- `build/files/사용 방법.txt`: 1-1(장비 추가 메뉴 이름과 OS 고르기, Windows와 Mac의 SSH 설정), 10(접속하는 장비, 측정 중 값, 끊김, 시험하지 못한 것).
- `docs/design.md`: 지원 구성(이 PC, 접속하는 장비, VM 표시), 측정 항목 표(Mac 열 추가), 메모리 기준 문장, 시작 순서와 측정 중 값 규칙, 다이어그램에 원격 Windows와 Mac.

### 확인한 것: 종류를 나눈 곳

`frontend/src`에서 `'linux'`, `'windows'`, `Linux`, `Windows`를 찾아 종류로 나눈 곳을 모두 봤다. 남긴 것은 두 종류다. (1) 이 PC만 뜻하는 곳(`kind === 'windows'`: 맵 가운데 단추, 이 PC 메뉴 없음, 이 PC 시트, 장비 목록에서 이 PC를 뺌). (2) Linux만의 일(Linux 값은 측정이 끝나야 나온다, `metricsFor`의 Linux 지표, Linux 줄의 네트워크 안내). 나머지는 모두 `kinds.ts`의 판단을 쓴다.

### 다르게 한 것과 이유

1. **VM 이름과 OS.** 지시서의 팝업과 목록 표기 `VM (Windows)`는 쓰지 않았다. 검수의 지시대로 VM은 이름 "VM"이고, OS는 장비 칸에서 고른다. 아이콘과 메뉴는 VM 표시만 보인다. 목록에서 OS를 따로 보려면 파트 C에서 정한다.
2. **빈 맵의 단추.** "장비 추가" 단추는 도구 줄의 메뉴와 같은 항목을 연다(지시서: 같은 메뉴를 연다).
3. **이름 `Windows`.** 원격 Windows의 대상 이름 뒤 괄호는 `(Windows)`, 이 PC는 `이 PC`다(장비 이름으로 구분한다).
4. **메모리 안내 문장.** 기존 문장의 `Windows와 Linux는…`은 종류가 늘어나 맞지 않아, 종류 이름을 뺀 `메모리를 세는 기준이 장비마다 달라…`로 바꿨다. 안내를 늘리지 않았다(같은 자리에 같은 안내).
5. **SSH 안내의 명령 복사.** Mac은 명령이 없으므로 복사 단추가 없다. 단추 이름은 `명령 복사`이고, 장비 이름을 붙인 `aria-label`(`<장비> SSH 명령 복사`)을 더했다.
6. **OS 고르기의 이름.** 시트의 OS 고르기는 `Segmented`(라디오 묶음, 이름 "OS")이다. 옛 "종류" 글자를 뺐다.

### 테스트 결과

- `npx tsc -b --noEmit`: 종료 코드 0.
- `npm run lint`: 경고 0(린트 종료 코드 0). 처음에 `MapIcons.tsx`의 경고가 있어 `kindIcons.ts`로 옮겨 해결했다.
- `npx vitest run --config vitest.config.mjs`: 23개 파일, 754개 통과. 새 판단은 `kinds.test.ts`에서 확인했다(통과). 장비 추가 메뉴의 기대값은 새 메뉴에 맞췄다(바뀐 기대값, 위 목록).
- 확인용 빌드: `npx vite build --outDir <임시 폴더>`: 종료 코드 0. 임시 폴더는 `C:\Users\admin\AppData\Local\Temp\claude\s\280006772918\scratchpad\dist-29b`.

### 확인하지 못한 것

- **브라우저에서 화면을 보지 않았다.** OS 고르기, 장비 추가 메뉴, 빈 맵의 메뉴, VM 이름표, Mac 아이콘과 색, 측정 중 실시간 그래프의 원격 Windows와 Mac 줄, 375px 넘침은 검수가 확인해야 한다.
- 실제 원격 Windows와 Mac에서 시험하지 못했다. 화면에 나오는 연결 확인 흐름은 파트 A의 시험 서버로만 확인했다.
- 도움말의 단추 순서(`장비 추가 → 새 측정 → 측정 시작`)는 내용 시험이 이름만 확인한다. 실제 순서는 화면에서 검수가 확인해야 한다.
- 시트의 OS 고르기에서 이 PC 줄과 VM의 OS 바꾸기 뒤 이전 연결 상태를 지우는 것은 소스로만 확인했다.

### 파트 B 검수

시험용 SSH 서버(Windows cmd, Windows PowerShell, 흉내 낸 Mac)와 시험용 Linux를 놓고, Chrome에서 추가, 연결 확인, 측정, 결과까지 눌러 보았다.

고친 것:

1. **빈 맵의 "장비 추가".** 누르면 메뉴가 화면 밖에 놓여 보이지 않았다(감싼 상자의 CSS `transform` 때문). 고쳤다.
2. **VM의 OS.** 팝업, 목록, 시작 칸에 `VM`만 나와 어떤 OS인지 알 수 없었다. 지시서대로 `VM (Windows)`처럼 쓴다. 위의 "다르게 한 것" 1번은 없앴다.
3. **SSH 켜기 안내.** 접속은 됐는데 OS, 권한, 명령이 맞지 않을 때도 SSH 켜는 명령이 나왔다. 서버에 닿지 못했을 때만 나오게 했다.
4. **375px.** OS 고르기의 `Mac`이 칸 밖으로 나갔다. 좁은 화면에서는 한 줄을 다 쓴다.
5. **측정 시작 전의 값.** 먼저 연결된 원격 Windows와 Mac이 다른 장비를 기다리는 동안 낸 값이 통계에 들어갔다. Linux와 같이 시작부터 종료까지의 값만 저장한다(시험 추가, 옛 코드에서 실패하는 것을 확인).
6. **도움말.** 빠져 있던 것을 넣었다: OS 고르는 단계, Windows 계정의 권한, "장비의 OS를 확인하세요"와 "성능 카운터를 읽지 못했습니다"가 나올 때 할 일, 측정 중 연결이 끊겼을 때 남는 값, Windows의 지문 명령. Mac의 메모리 설명을 실제 계산에 맞췄다. README와 `사용 방법.txt`에도 계정 권한과 안내가 나오는 때를 맞췄다.

파트 A의 추가 수정: `typeperf` 헤더가 잘못되면 지금 도는 명령을 멈춰야 다시 실행하는데 멈추지 않아 값이 끝까지 비었다. 같은 PC에서 `typeperf` 여러 개를 동시에 시작했을 때 실제로 나왔다.

결과: 백엔드 696개, 화면 756개, `tsc`, `lint` 통과. 콘솔 오류 없음.

확인하지 못한 것: 실제 원격 Windows의 OpenSSH 서버, 카운터 이름이 한글인 Windows, 실제 Mac(명령 출력의 모양, 상태 값). 시험에서 Mac은 흉내 낸 명령, 원격 Windows는 이 PC의 `typeperf`를 썼다.

### 회귀 시험에서 더 고친 것

이 PC의 `typeperf`는 혼자 돌 때도 16번 가운데 2번, 헤더에서 CPU 열을 빠뜨렸다(값 줄은 온전하다). 다시 실행하면 그동안의 값이 빠지고, 3번 이어지면 측정이 실패했다. 원격 Windows는 준비 단계에서 값과 열 수가 맞은 헤더를 기억했다가, 헤더가 잘못되면 그것으로 읽는다. 준비 단계는 최대 5번 읽어 본다. 실제 `typeperf`로 18번(3개씩 동시에) 측정해 모두 여섯 지표를 받았고 다시 실행한 것은 0번이었다.

이 PC(로컬) 수집은 바꾸지 않았다. 지금처럼 최대 3번 다시 실행한다.
