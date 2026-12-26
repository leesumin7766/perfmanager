# 1단계 지시서: 뼈대와 DB

먼저 `docs/design.md`를 읽는다. 이 지시서는 그중 뼈대와 DB만 다룬다.

## 목표

- FastAPI 서버가 `http://localhost:8000`에서 실행되고, 빌드된 React 화면을 함께 보여 준다.
- SQLite에 프로젝트, 장비, 측정, 측정값 테이블이 만들어진다.
- 프로젝트와 장비를 API로 등록, 조회, 삭제할 수 있다.

## 공통 규칙

- 이 지시서에 없는 기능은 만들지 않는다. 특히 `typeperf`, SSH, `vmstat`, 측정 실행, 통계, 그래프, 엑셀, 로그인은 만들지 않는다.
- 지시서와 다르게 해야 할 이유가 있으면 임의로 바꾸지 말고 보고서에 적는다.
- `docs/design.md`와 이 지시서는 수정하지 않는다.
- git commit과 push는 하지 않는다. 검수 후에 한다.
- 화면 문구와 오류 메시지는 한국어로 쓴다.
- 아래에 적힌 것 외의 라이브러리는 추가하지 않는다.

## 폴더 구조

```
perfmanager/
├─ backend/
│  ├─ perfmanager/
│  │  ├─ __init__.py
│  │  ├─ __main__.py      # 서버 실행
│  │  ├─ main.py          # create_app()
│  │  ├─ config.py        # 데이터 폴더, 화면 파일 경로
│  │  ├─ db.py            # 연결, 테이블 생성
│  │  ├─ schemas.py       # 요청·응답 형식과 입력 검증
│  │  └─ routers/         # projects.py, devices.py
│  ├─ tests/
│  ├─ requirements.txt      # fastapi, uvicorn
│  └─ requirements-dev.txt  # 위 파일 + pytest, httpx
├─ frontend/                # Vite + React + TypeScript
├─ docs/
├─ .gitignore
└─ README.md
```

- Python 3.13을 쓰고, 가상환경은 프로젝트 루트의 `.venv`에 만든다.
- requirements 파일에는 실제로 설치한 버전을 `==`로 고정한다.
- `.gitignore`에 `.venv/`, `node_modules/`, `frontend/dist/`, `data/`, `__pycache__/`, `.pytest_cache/`를 넣는다. `package-lock.json`은 제외하지 않는다.

## 서버

- `backend` 폴더에서 `python -m perfmanager`로 실행한다.
- 주소는 `127.0.0.1`, 포트는 `8000`으로 고정한다. `0.0.0.0`은 쓰지 않는다.
- `TrustedHostMiddleware`로 `localhost`, `127.0.0.1`만 허용한다. 테스트도 `base_url="http://localhost"`로 맞추고, 테스트용 호스트를 허용 목록에 넣지 않는다.
- CORS는 열지 않는다. 개발 중에는 Vite의 proxy로 `/api`를 `http://127.0.0.1:8000`에 연결한다.
- `frontend/dist`가 있으면 `/`에서 보여 준다. 없어도 서버와 API는 정상 실행되어야 한다.
- 없는 `/api/...` 주소는 화면이 아니라 JSON 404로 응답한다.

## DB

- Python 기본 `sqlite3`를 쓴다. ORM은 쓰지 않는다.
- 파일은 프로젝트 루트의 `data/perfmanager.db`다. 환경 변수 `PERFMANAGER_DATA_DIR`이 있으면 그 폴더를 쓴다. 현재 작업 폴더에 따라 위치가 달라지면 안 된다.
- 연결은 요청마다 열고 닫는다. 연결할 때마다 `PRAGMA foreign_keys = ON`을 실행한다.
- 테이블은 서버 시작 때 없으면 만든다. 다시 시작해도 데이터가 남아야 한다.
- SQL 값은 반드시 `?` 매개변수로 넣는다.
- 시각은 PC 현지 시각의 `YYYY-MM-DD HH:MM:SS`, 날짜는 `YYYY-MM-DD` 문자열로 저장한다.

### projects

| 열 | 형식 | 조건 |
|---|---|---|
| id | INTEGER | PK |
| name | TEXT | NOT NULL |
| start_date, end_date | TEXT | NULL 허용 |
| created_at | TEXT | NOT NULL |

### devices

| 열 | 형식 | 조건 |
|---|---|---|
| id | INTEGER | PK |
| project_id | INTEGER | NOT NULL, projects 참조, 프로젝트 삭제 시 함께 삭제 |
| name | TEXT | NOT NULL, 같은 프로젝트 안에서 중복 불가 |
| kind | TEXT | NOT NULL, `windows` 또는 `linux`만 (CHECK) |
| host, username, key_path | TEXT | NULL 허용 |
| port | INTEGER | NULL 허용 |
| mem_total_bytes | INTEGER | NULL 허용. 이후 연결 확인 단계에서 채운다 |
| created_at | TEXT | NOT NULL |

비밀번호 열은 만들지 않는다. `key_path`에는 SSH 키 파일의 경로만 저장하고 키 내용은 저장하지 않는다.

### runs

| 열 | 형식 | 조건 |
|---|---|---|
| id | INTEGER | PK |
| project_id | INTEGER | NOT NULL, projects 참조, 함께 삭제 |
| name | TEXT | NOT NULL |
| interval_sec | INTEGER | NOT NULL, 기본값 1 |
| duration_sec | INTEGER | NULL 허용. NULL이면 직접 종료 |
| status | TEXT | NOT NULL, `running`, `completed`, `failed`만 (CHECK) |
| started_at | TEXT | NOT NULL |
| ended_at | TEXT | NULL 허용 |

### samples

| 열 | 형식 | 조건 |
|---|---|---|
| run_id | INTEGER | NOT NULL, runs 참조, 함께 삭제 |
| time, target, metric | TEXT | NOT NULL |
| value | REAL | NOT NULL |

`(run_id, target, metric, time)` 인덱스를 만든다. `runs`와 `samples`는 테이블만 만들고 API는 만들지 않는다.

## API

| 메서드 | 주소 | 성공 |
|---|---|---|
| GET | `/api/health` | 200, `{"status": "ok"}` |
| GET | `/api/projects` | 200, 최근 등록 순 |
| POST | `/api/projects` | 201 |
| GET | `/api/projects/{id}` | 200 |
| DELETE | `/api/projects/{id}` | 204 |
| GET | `/api/projects/{id}/devices` | 200 |
| POST | `/api/projects/{id}/devices` | 201 |
| DELETE | `/api/devices/{id}` | 204 |

입력 검증:

- 이름은 앞뒤 공백을 지운 뒤 비어 있으면 422.
- 날짜 형식이 틀리거나 종료일이 시작일보다 빠르면 422. 하나만 입력하는 것은 허용한다.
- `linux`는 `host`, `username`이 필수(없거나 공백이면 422). `port`는 1~65535, 생략하면 22.
- `windows`는 이 프로그램을 실행한 PC를 뜻한다. `host`, `port`, `username`, `key_path`를 보내면 422.
- `password`처럼 정의하지 않은 필드를 보내면 무시하지 말고 422. 이때 응답과 로그에 입력값이 나오면 안 된다. FastAPI 기본 422 응답은 입력값(`input`)을 포함하므로 빼고 응답한다.
- `windows` 장비는 프로젝트마다 1대만 등록할 수 있다. 두 번째는 409.
- 같은 프로젝트의 장비 이름이 중복되면 409.
- 없는 프로젝트나 장비는 404.

## 화면

- `frontend`는 Vite의 React + TypeScript 기본 구성으로 만들고, 예제 화면과 쓰지 않는 파일은 지운다.
- 제목 `perfmanager`와 `/api/health` 결과("서버 연결됨" / "서버에 연결할 수 없음")만 보여 준다. 등록 화면은 이후 단계에서 만든다.
- 외부 CDN, 웹 글꼴, 외부 이미지는 쓰지 않는다.

## 테스트

`backend/tests`에 pytest로 작성한다. 임시 폴더의 DB를 쓰고 실제 `data/`는 건드리지 않는다. 최소한 다음을 확인한다.

1. 테이블 4개가 만들어지고, 앱을 다시 만들어도 데이터가 남는다.
2. 프로젝트 등록, 목록, 조회, 삭제가 된다.
3. 위 입력 검증 항목이 각각 지정한 상태 코드로 응답한다.
4. `password`를 보내면 422이고, 응답 본문에 보낸 값이 없다.
5. 프로젝트를 삭제하면 장비, 측정, 측정값도 삭제된다.
6. 허용하지 않은 Host 헤더는 거부된다.
7. 없는 `/api/...` 주소는 JSON 404다.

## 완료 조건

아래를 직접 실행해 모두 성공해야 한다. 실패한 채로 완료라고 하지 않는다.

1. `backend`에서 `python -m pytest`
2. `frontend`에서 `npm run build`
3. 서버를 실행해 `http://localhost:8000`에서 "서버 연결됨"이 나오는지 확인하고, 끝나면 서버를 종료한다.

`README.md`에는 설치, 실행, 테스트 방법만 짧게 적는다.

## 보고서

끝나면 `docs/tasks/01-report.md`에 다음을 짧게 적는다.

- 위 완료 조건 3개의 실행 결과(실제 출력의 마지막 부분)
- 지시서와 다르게 한 부분과 이유. 없으면 "없음"
- 못 했거나 확인하지 못한 부분. 없으면 "없음"
