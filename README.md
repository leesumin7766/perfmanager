# perfmanager

PC와 서버의 성능을 측정하고 비교하는 웹 프로그램입니다. 개발 중이며, 현재는 프로젝트와 장비를 등록하는 API까지 있습니다.

설계: [docs/design.md](docs/design.md)

## 설치

Python 3.13과 Node.js 22가 필요합니다. 프로젝트 루트의 PowerShell에서 실행합니다.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements-dev.txt
cd frontend
npm ci
npm run build
```

## 실행

```powershell
cd backend
..\.venv\Scripts\python -m perfmanager
```

브라우저에서 `http://localhost:8000`으로 접속합니다. 실행한 PC에서만 접속할 수 있습니다.

데이터는 `data/perfmanager.db`에 저장됩니다. 환경 변수 `PERFMANAGER_DATA_DIR`로 폴더를 바꿀 수 있습니다.

화면을 개발할 때는 서버를 켠 상태에서 `frontend` 폴더의 `npm run dev`를 실행합니다.

## 테스트

```powershell
cd backend
..\.venv\Scripts\python -m pytest
```
