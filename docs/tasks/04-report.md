# 4단계 보고서: 측정 실행과 통계

2026-12-26, 브랜치 `feature/04-run-stats` (commit 하지 않음)

## 완료 조건 결과

### 1. 전체 pytest, WinError 10014 없는 실행 3번 연속 통과

```
194 passed, 1 warning in 87.43s   (실행 1)
194 passed, 1 warning in 84.39s   (실행 2)
194 passed, 1 warning in 88.35s   (실행 3)
```

- 이 단계에서 WinError 10014 실패는 없었다. 4-4 실행 전에 실제 수집기 테스트(`test_run_real.py`) 실행 3번 중 1번에서 같은 오류가 났다. 그 실행은 따로 적는다. 다시 실행해 통과했다.
- 경고 1건은 기존과 같은 `httpx` 안내다.

### 2. 실제 서버, 30초 측정, 통계 비교

임시 데이터 폴더(`scratchpad/srvdata`)로 `python -m perfmanager`를 켰다. 포트 8000은 시작 전에 비어 있었다.

```
check without trust: 409 unknown_host_key SHA256:PJZc...
check with trust: 200 {'ok': True, 'missing_metrics': []} offset -0.274
start: 201 running ['내 PC', 'DB 서버', 'perfmanager']
status completed stopping False last_error None
  내 PC windows completed None missing [] 
  DB 서버 linux completed None missing [] offset -0.238
  perfmanager self completed None missing []
started 2026-12-26 22:11:45 ended 2026-12-26 22:12:15
```

따로 계산한 값(원본 로그를 다시 해석하고, Linux는 시작~종료 값만, stats.py 미사용)과 API `/stats`의 비교:

```
내 PC        cpu_percent  n=26  avg=35.949742 max=71.285678 p95=65.603207   API same
내 PC        disk_read    n=26  ...                                          API same
내 PC        disk_write   n=26  ...                                          API same
내 PC        mem_percent  n=26  avg=84.567328 max=86.583613 p95=86.022748   API same
내 PC        net_recv     n=26  ...                                          API same
내 PC        net_sent     n=26  ...                                          API same
DB 서버      cpu_percent  n=31  avg=8.161290  max=43.000000 p95=39.500000    API same
DB 서버      disk_read    n=31  avg=0.000000  max=0.000000  p95=0.000000     API same
DB 서버      disk_write   n=31  avg=307992.774194 max=7917568.0 p95=212992.0 API same
DB 서버      mem_percent  n=31  avg=42.553376 max=42.668092 p95=42.652872    API same
perfmanager  cpu_percent  n=30  avg=0.051671 max=0.194996 p95=0.149907       API same
perfmanager  mem_percent  (API 지표 목록에 있음, 원본 파일 없음)
내 PC cpu samples: raw 26 / API 26 / equal True
DB 서버 cpu samples: raw 31 / API 31 / equal True
ALL SAME
```

- 공백(gaps)은 세 대상 모두 없었다.
- perfmanager는 원본 파일이 없어서 API의 값으로 직접 계산해 비교했다(cpu). mem은 API 지표 목록에만 확인했다.

### 3. 강제 종료 뒤 복구와 안내된 PID 정리

```
run 2 (120초 측정) 시작: 201, 대상 3개
6초 뒤 상태: 모두 running
서버 강제 종료(이 세션이 띄운 PID만): typeperf 0개 (작업 객체가 정리함)
서버 재시작 뒤: status failed, stopping False, ended 2026-12-26 22:12:49
  내 PC   failed | perfmanager가 비정상 종료되어 측정이 중단되었습니다.
  DB 서버 failed | ... 서버의 PID 49521, 로그 /home/tester/.perfmanager/vmstat-657664e6ec1a8429.log를 직접 정리하세요.
  perfmanager failed | ... 중단되었습니다.
```

안내된 PID 확인 뒤 정리(서버에서):
```
reported pid 49521 path /home/tester/.perfmanager/vmstat-657664e6ec1a8429.log
comm=vmstat
stdout=/home/tester/.perfmanager/vmstat-657664e6ec1a8429.log
reported=/home/tester/.perfmanager/vmstat-657664e6ec1a8429.log
this is our vmstat: True
after cleanup: entries and vmstat count -> ['0', '0']
```
- 위 PID의 명령 이름이 vmstat이고 표준 출력이 안내된 로그와 같을 때만 그 PID를 종료하고, 그 로그 한 개만 지웠다.

### 4. 끝난 뒤 남은 것

```
typeperf.exe: 0개 (측정 뒤, 서버 종료 뒤 모두)
시험용 Linux: vmstat 0개, ~/.perfmanager 항목 0개
포트 8000: 이 세션의 서버 종료 뒤 닫힘
```

## 실제 수집기 테스트(지시서 13번)

`tests/test_run_real.py`: Windows, Linux, perfmanager를 함께 8초 자동 종료로 측정한다.
- 상태 completed, 세 대상 모두 completed.
- Windows: 원본 CSV를 다시 해석한 값과 DB 값이 같다(개수 포함).
- Linux: 원본 로그를 다시 해석하고, 시작~종료 범위의 값만 DB와 비교했다. 같다.
- perfmanager: 값이 있다(원본 파일 없음).
- 끝난 뒤 `typeperf`, 서버 `vmstat`, 원격 로그가 없다.
- 이 테스트는 보고서용 실제 실행에서 통과했다(10.75초).

## 4-1~4-3 검수 지적 수정 목록

- 4-1 (5건)
  - 시작 중 오류 뒤 막힘: 저장 스레드를 시작하지 않은 채 정리해도 닫기가 실패하지 않게 했다. 정리 단계는 하나가 실패해도 계속한다. 로그 폴더를 만들 수 없으면 한국어 502.
  - 시작 완료 뒤 DB 쓰기 실패: 시작 실패로 보고 전체를 정리한다.
  - 409의 detail: code, fingerprint, device를 유지하고 정리하지 못한 것은 message에만 덧붙인다. 로그 폴더를 지우지 못한 경우도 알린다.
  - 저장 스레드: 어떤 예외에도 죽지 않는다(연결 실패 포함). 장비 상태는 메모리가 기준이고, DB 쓰기 실패는 보관했다가 다시 쓴다. 한 번 실패한 장비는 failed.
  - 비밀번호 키 "²": 정규식 `[0-9]+`로 검사해 422.
- 4-2 (3건)
  - 시작 중 종료: 시작이 끝나기 전 종료는 409이고 아무것도 바꾸지 않는다. 시작 게이트로 종료와 시작의 마지막이 겹쳐도 안전하다.
  - Linux 여러 대: 한 대가 실패해도 나머지를 모두 시도하고, 실패한 장비 이름을 모두 메시지와 last_error에 넣는다.
  - 측정 시각 범위: Linux 값은 started_at~ended_at(양 끝 포함)만 저장한다. 원본 로그는 그대로다.
- 4-3
  - 중복 실행 방지: `__main__`이 DB를 건드리기 전에 잠근다.
  - 정상 종료: lifespan에서 새 측정을 막고(503), 시작 중이면 기다린 뒤 force와 같은 방식으로 끝낸다. 20초 안에 못 끝나면 그대로 두고 다음 시작 때 복구한다.
  - 비정상 종료 복구: lifespan 시작에서 한다. 실행 중인 장비만 failed로 바꾼다.
  - 자체 사용량: 대상 perfmanager로 CPU와 메모리를 같은 간격으로 기록한다. 실패해도 측정 전체는 failed가 아니다.

## 4-4에서 한 일

- `GET /api/runs/{id}/samples`: target, metric 필수(없으면 422), after는 "YYYY-MM-DD HH:MM:SS"만 허용(아니면 422). 없는 측정 404, 없는 대상 404, 값이 없는 지표는 빈 목록. 시각 순.
- `GET /api/runs/{id}/stats`: `stats.py`의 `build_stats`를 연결했다. 저장된 값만 쓰고 반올림하지 않는다. 대상 순서는 측정 정보와 같다. 진행 중이면 공백을 세지 않는다.
- `tests/test_stats.py`(13개): 기대값은 손으로 계산해 적었다.
  - 1개 값, 2개 값(정렬 안 됨, p95 9.6), 5개 값(정렬 안 됨, p95 4.8), 1~100(p95 95.05)
  - 공백: 2초 차이는 아님, 3초는 공백(간격 1초), 간격 5초의 경계 11초, 시작·끝 경계 12초(간격 1)·20초(간격 5), 값 없는 장비는 측정 전체 한 개, 진행 중에는 마지막 값 뒤 공백 없음, 자정을 넘는 공백
- `tests/test_run_query.py`(6개): samples 검증·404, 시각 순·after·빈 지표, stats 손계산(10,20,30,40,60 → avg 32, p95 56), 진행 중 Linux 공백 없음.
- `tests/test_run_real.py`(1개): 지시서 13번.

## 지시서와 다르게 한 부분

- 4-1~4-3 기대값 조정(명세 추가로 인한 것): 실행 목록의 대상에 perfmanager 추가, 오류 메시지가 "장비 'X': …" 형식, 두 번째 장비는 Linux(프로젝트에 Windows는 1대).
- 실제 수집기 테스트는 임시 데이터 폴더에서 서버 키를 먼저 신뢰하도록 했다(`trust_server`). 그렇지 않으면 처음 보는 서버라서 409다.
- Windows 값은 시각 범위로 거르지 않는다. 지시서의 시각 범위 규칙은 Linux만 해당한다.
- 자체 사용량은 시작 시 기준점만 잡고 첫 주기부터 값을 기록한다.
- 공백 규칙에서 진행 중인 측정의 "값이 하나도 없는 장비"는 공백을 세지 않는다(지시서가 진행 중 Linux 공백 금지를 명시하므로 같은 원칙으로 적용).

## 확인하지 못한 부분

- Ctrl+C 종료는 이 세션에서 직접 확인하지 않았다(검수 세션이 확인했다고 알림). 이 세션은 강제 종료만 했다.
- 포트 8000을 다른 프로그램이 쓰고 있었는지는 시작 전 확인에서 비어 있었다. 그 뒤 상태는 보지 않았다.
- 실제 수집기 테스트는 WinError 10014가 한 번 났다. 원인은 확인하지 못했다.
- perfmanager의 메모리 값은 원본 파일이 없어서 따로 계산하지 못했다(API 지표 목록만 확인).
- `data/perfmanager.db`가 실제 data 폴더에 있다. 이 세션의 import 확인 중 환경 변수 없이 `create_app()`을 불러 만들어진 것으로 보이며, 테이블은 모두 비어 있다(행 0). 지우지는 않았다. 지울지 사용자가 정해야 한다.
