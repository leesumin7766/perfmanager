# 2단계 지시서: Windows 수집

먼저 `CLAUDE.md`, `docs/design.md`, `docs/tasks/01-report.md`를 읽고 `backend`의 기존 코드를 본다. 이 지시서는 Windows 수집만 다룬다.

## 목표

- `typeperf`로 이 PC의 CPU, 메모리, 디스크, 네트워크를 측정하는 수집기를 만든다.
- 원본 로그를 파일로 남기고, 같은 값을 정해진 형식으로 바꿔 넘겨준다.
- Windows 장비의 연결 확인 API를 만든다.

## 범위 밖

만들지 않는다: 측정 시작·종료 API, `runs`·`samples` 테이블에 저장, 공백 구간 판정, 통계, 화면, SSH와 `vmstat`, perfmanager 자체 사용량 기록.

## 작업 규칙

- 작업 시작 전에 `git branch --show-current`를 실행해 `feature/02-windows-collector`인지 확인한다. 아니면 작업하지 말고 사용자에게 알린다.
- 라이브러리를 추가하지 않는다. Windows 기능은 Python 기본 `ctypes`로 부른다.
- DB 테이블 구조와 1단계 API의 동작을 바꾸지 않는다. 기존 테스트를 지우거나 느슨하게 고치지 않는다.
- commit과 push는 하지 않는다.
- 이 지시서와 `docs/design.md`는 수정하지 않는다.

## 확인된 typeperf 동작

2026-12-26에 이 PC에서 직접 실행해 확인한 내용이다. 이 동작을 전제로 만든다.

- 출력은 빈 줄, 헤더 줄, 값 줄 순서다. 헤더의 첫 칸은 `(PDH-CSV 4.0)`이고 나머지 칸은 `\\PC이름\Memory\Available MBytes` 형식이다.
- 시각은 `12/26/2026 19:57:26.670`(월/일/연도)이고 PC 현지 시각이다. 한국 지역 설정에서도 이 형식이다.
- **없는 카운터가 섞여 있으면 오류 없이 그 열만 빠지고 종료 코드도 0이다.** 따라서 열 순서로 지표를 정하면 안 되고 헤더 이름으로 찾아야 한다.
- 모든 카운터가 없으면 값 없이 0이 아닌 코드로 끝난다.
- 끝날 때 한국어 안내 문장이 출력에 섞인다. 인코딩은 UTF-8이 아니라 시스템 코드 페이지(cp949)다.
- 간격을 1초로 해도 실제로는 약 1.01초씩 벌어진다.
- `\Network Interface(*)`는 어댑터마다 열이 하나씩 나온다.
- `-si 0`은 쉬지 않고 값을 쏟아 낸다.
- **`typeperf`를 동시에 여러 개 실행하면 가끔 헤더에서 카운터 이름 하나가 빠지고 값은 그대로 나온다.** 헤더는 6칸, 값 줄은 7칸이 되어 어느 값이 어느 지표인지 확신할 수 없다. (검수 중 발견해 추가)
- **부모 프로세스가 강제 종료되어도 `typeperf`는 계속 남는다**(8초 넘게 남는 것을 확인).

## 파일

```
backend/perfmanager/collectors/
├─ __init__.py
├─ base.py       # Sample
└─ windows.py    # 카운터 이름, 출력 해석, 수집기, 전체 메모리
backend/tests/
└─ test_windows_collector.py
```

`base.py`에는 `time`, `target`, `metric`, `value`를 가진 변경 불가 dataclass `Sample`을 둔다. `run_id`는 이후 저장 단계에서 붙인다. `time`은 초 단위로 자른 `YYYY-MM-DD HH:MM:SS`다.

## 지표

| metric | 카운터 | 계산 |
|---|---|---|
| `cpu_percent` | `\Processor(_Total)\% Processor Time` | 그대로 |
| `mem_percent` | `\Memory\Available MBytes` | (전체 - 사용 가능 × 1024 × 1024) ÷ 전체 × 100 |
| `disk_read_bytes_per_sec` | `\PhysicalDisk(_Total)\Disk Read Bytes/sec` | 그대로 |
| `disk_write_bytes_per_sec` | `\PhysicalDisk(_Total)\Disk Write Bytes/sec` | 그대로 |
| `net_recv_bytes_per_sec` | `\Network Interface(*)\Bytes Received/sec` | 모든 어댑터의 합 |
| `net_sent_bytes_per_sec` | `\Network Interface(*)\Bytes Sent/sec` | 모든 어댑터의 합 |

- 전체 메모리는 `GlobalMemoryStatusEx`의 `ullTotalPhys`(바이트)를 쓴다.
- 값이 비었거나 숫자가 아니거나 유한하지 않으면(`nan`, `inf`) 그 지표만 건너뛴다. 0으로 바꾸지 않는다.
- 어댑터 중 하나라도 값이 없으면 그 시각의 해당 네트워크 지표는 건너뛴다. 일부만 더한 값을 남기지 않는다.

## 카운터 이름

한글 카운터 이름을 쓰는 Windows도 처리한다. 이름을 한국어로 적어 두지 말고 `pdh.dll`의 `PdhLookupPerfNameByIndexW`로 번호에 해당하는 현재 이름을 얻는다.

| 번호 | 영어 이름 |
|---|---|
| 238 | Processor |
| 6 | % Processor Time |
| 4 | Memory |
| 1382 | Available MBytes |
| 234 | PhysicalDisk |
| 220 | Disk Read Bytes/sec |
| 222 | Disk Write Bytes/sec |
| 510 | Network Interface |
| 264 | Bytes Received/sec |
| 506 | Bytes Sent/sec |

- 조회에 실패하면 그 이름만 영어 이름을 쓴다.
- `_Total`은 번역하지 않는다.
- 헤더를 지표에 연결할 때도 이렇게 얻은 이름으로 비교한다. 대소문자는 구분하지 않는다.
- 어댑터 이름에는 괄호, 쉼표, `#`이 들어갈 수 있다. 줄은 `csv` 모듈로 나누고, 카운터 경로의 인스턴스는 마지막 `)`까지로 본다.

## 출력 해석

프로세스 실행과 분리해, 줄을 넣으면 `Sample` 목록이 나오는 형태로 만든다. 그래야 `typeperf` 없이 테스트할 수 있다.

- 헤더 전의 줄, 빈 줄, 안내 문장, 열 개수가 헤더와 다른 줄, 시각을 해석할 수 없는 줄은 건너뛴다. 예외로 수집이 멈추면 안 된다.
- 헤더에서 찾지 못한 지표의 목록을 알 수 있게 한다.

## 수집기

`WindowsCollector`는 대상 이름, 원본 로그 경로, 측정 간격(기본 1초), 값을 받을 콜백을 받는다. `start()`와 `stop()`이 있다.

- 간격은 1 이상의 정수만 받는다. 아니면 `ValueError`.
- `typeperf`는 인자 목록으로 실행한다. `shell=True`는 쓰지 않는다. `stdin`은 `DEVNULL`, `stderr`는 `stdout`에 합치고, `CREATE_NO_WINDOW`로 창이 뜨지 않게 한다.
- 별도 스레드에서 한 줄씩 읽는다. 받은 바이트를 바꾸지 않고 원본 로그에 먼저 쓰고 바로 flush한 뒤 해석한다.
- 원본 로그의 상위 폴더가 없으면 만든다. 같은 이름의 파일이 이미 있으면 덮어쓰지 않고 오류를 낸다. 이때 `typeperf`를 실행하지 않는다.
- `stop()`은 자신이 실행한 프로세스만 종료하고, 스레드와 파일이 닫힐 때까지 기다린다. 여러 번 불러도 오류가 없어야 한다. 이름으로 `typeperf`를 모두 종료하는 방식은 쓰지 않는다.
- `stop()`을 부르지 않았는데 `typeperf`가 끝나거나 콜백에서 예외가 나면, 프로세스를 정리하고 오류 상태로 남긴다. 호출한 쪽에서 상태(`running`, `stopped`, `failed`)와 한국어 오류 내용을 읽을 수 있어야 한다.
- perfmanager가 강제 종료되어도 `typeperf`가 남지 않게 한다. Windows Job Object에 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`를 설정하고 `typeperf` 프로세스를 넣는다. `ctypes` 함수마다 `argtypes`, `restype`을 지정한다. 지정하지 않으면 64비트에서 핸들이 잘릴 수 있다. Job 핸들은 수집이 끝날 때까지 열어 두고, 끝나면 닫는다. Job 설정에 실패하면 프로세스를 종료하고 오류를 낸다.

## 연결 확인 API

`POST /api/devices/{id}/check`

- Windows: `typeperf`로 값을 한 번 읽고(제한 시간 15초), 전체 메모리를 `devices.mem_total_bytes`에 저장한다. 원본 로그는 남기지 않는다.
- 성공하면 200과 다음 형식으로 응답한다. `missing_metrics`는 헤더에서 찾지 못했거나 값을 읽지 못한 지표다.

```json
{"ok": true, "mem_total_bytes": 16545701888, "missing_metrics": []}
```

- 일부 지표만 읽지 못하면 200이고 `ok`는 `true`다. 읽지 못한 지표는 `missing_metrics`로 알린다.
- 하나도 읽지 못하거나 제한 시간을 넘기면 502와 한국어 오류 메시지. 이때 `mem_total_bytes`는 바꾸지 않고, `typeperf`가 남지 않아야 한다.
- Linux 장비는 501과 "Linux 연결 확인은 아직 지원하지 않습니다."
- 없는 장비는 404.

## 헤더와 값의 열 개수가 다를 때

검수 중 발견해 추가한 규칙이다. 줄바꿈까지 온전하고 시각이 올바른 값 줄의 열 개수가 헤더와 다르면 그 헤더는 믿을 수 없다. 빠진 이름을 추측해서 맞추지 않는다.

- 정상 값 줄을 아직 하나도 받지 못한 상태에서 이런 줄이 나오면, 그 `typeperf`를 종료하고 다시 실행한다. 처음 실행을 포함해 최대 3번까지 한다.
- 3번 모두 같으면 상태를 `failed`로 하고 한국어 오류를 남긴다. 값 없이 `running`으로 남으면 안 된다.
- 다시 실행해도 원본 로그는 같은 파일에 이어 쓴다. 해석기는 새 헤더가 나오면 그 헤더를 기준으로 삼아서, 로그 전체를 다시 해석해도 콜백으로 받은 값과 같아야 한다.
- 정상 값 줄을 받은 뒤에 나온 열 개수가 다른 줄은 지금처럼 건너뛴다.
- 다시 실행하는 도중에 `stop()`을 불러도 새 `typeperf`가 남지 않아야 한다.
- 연결 확인도 같은 규칙으로 최대 3번 시도한다. 제한 시간 15초는 모든 시도를 합한 시간이다.

## 직접 확인용 명령

`backend`에서 다음을 실행하면 지정한 시간만큼 측정하고, 값을 한 줄씩 출력한 뒤 원본 로그의 경로를 보여 준다. 검수에 쓴다.

```
python -m perfmanager.collectors.windows --seconds 10 --out <원본 로그 경로>
```

## 테스트

`typeperf` 없이 하는 테스트:

1. 정상 출력이 지표 6개로 바뀌고 메모리 계산이 맞다.
2. 카운터 하나가 빠진 출력에서 나머지 지표의 값이 밀리지 않고, 빠진 지표가 목록에 나온다.
3. 한글 카운터 이름을 쓰는 헤더도 해석된다. 이름 조회 결과를 바꿔 끼워 확인한다.
4. 어댑터 여러 개의 합이 맞고, 이름에 쉼표와 괄호가 있어도 된다. 하나가 비면 그 지표만 빠진다.
5. 빈 값, 잘린 줄, cp949 안내 문장이 있어도 예외가 없고 0이 생기지 않는다.
6. 연결 확인 API의 200, 404, 501, 502와 `mem_total_bytes` 저장 여부.

실제 `typeperf`를 쓰는 테스트(전체 20초 안에 끝나게 한다):

7. 3초 정도 수집하면 값이 들어오고, 원본 로그를 다시 해석한 결과가 콜백으로 받은 값과 모두 같다.
8. `stop()` 뒤 실행했던 프로세스가 없다. 두 번 불러도 오류가 없다.
9. `typeperf`를 밖에서 종료하면 상태가 `failed`가 된다. 수집기가 실행한 PID만 종료한다.
10. 수집기를 실행한 Python 프로세스를 강제 종료하면 `typeperf`도 사라진다.
11. 원본 로그가 이미 있으면 오류가 나고 기존 내용이 그대로다.

## 완료 조건

아래를 직접 실행해 모두 성공해야 한다. 실패한 채로 완료라고 하지 않는다.

1. `backend`에서 `..\.venv\Scripts\python -m pytest`. 1단계 테스트도 모두 통과한다.
2. 직접 확인용 명령을 10초 실행해 6개 지표가 모두 나오고, 원본 로그의 값과 맞는지 본다. 로그는 임시 폴더에 만든다.
3. 끝난 뒤 자신이 실행한 `typeperf`가 남아 있지 않다. 다른 프로그램이 실행한 것은 종료하지 않는다.

## 보고서

끝나면 `docs/tasks/02-report.md`에 다음을 짧게 적는다.

- 완료 조건 3개의 실행 결과(실제 출력의 마지막 부분)
- 직접 확인용 명령의 출력 중 한 시각의 값 6개와, 같은 시각의 원본 로그 줄
- 지시서와 다르게 한 부분과 이유. 없으면 "없음"
- 못 했거나 확인하지 못한 부분. 없으면 "없음". 이 PC의 카운터 이름은 영어라서, 실제 한글 카운터 환경은 확인하지 못한 것으로 적는다.
