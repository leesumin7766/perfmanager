# perfmanager 작업 규칙

PC와 서버의 성능을 측정하고 비교하는 개인용 웹 프로그램이다. 설계는 `docs/design.md`, 단계별 지시서는 `docs/tasks/`에 있다.

## 작업 방식

- 지시서 → 개발 → 검수 순서로 진행한다. 검수를 통과해야 다음 단계로 넘어간다.
- 작업 전에 `docs/design.md`와 해당 단계의 지시서를 읽는다.
- 지시서에 없는 기능은 만들지 않는다. 다르게 해야 할 이유가 있으면 임의로 바꾸지 말고 보고서에 적는다.
- 단계마다 로컬 브랜치(`feature/01-skeleton-db` 형식)에서 작업한다. `main`에서 직접 개발하지 않는다.
- commit은 검수 후에, push는 사용자가 요청할 때만 한다.
- 완료 조건은 직접 실행해 확인하고, 결과를 `docs/tasks/NN-report.md`에 적는다. 실패나 확인하지 못한 부분도 그대로 적는다.

## 코드 규칙

- 서버는 `127.0.0.1`에서만 연다. 로그인이 없으므로 `0.0.0.0`으로 바꾸거나 CORS를 열지 않는다.
- 비밀번호와 SSH 키 내용은 DB, 로그, 오류 응답 어디에도 남기지 않는다.
- 측정값은 `run_id`, `time`, `target`, `metric`, `value` 형식으로만 저장한다.
- 측정하지 못한 구간은 0으로 채우지 않는다.
- SQL 값은 `?` 매개변수로 넣는다.
- 화면에 필요한 파일은 모두 포함한다. CDN, 웹 글꼴, 외부 이미지를 쓰지 않는다.
- 화면 문구와 오류 메시지는 한국어로 쓴다.
- 화면, 문구, 용어를 바꾸면 도움말(`frontend/src/help/`)도 같은 작업에서 고친다.
- 라이브러리는 지시서에 적힌 것만 추가하고 버전을 고정한다.

## 명령

| 작업 | 폴더 | 명령 |
|---|---|---|
| 테스트 | `backend` | `..\.venv\Scripts\python -m pytest` |
| 테스트(소켓 오류가 나는 PC) | `backend` | `..\.venv\Scripts\python ..\tools\run_tests.py` |
| 서버 실행 | `backend` | `..\.venv\Scripts\python -m perfmanager` |
| 화면 빌드 | `frontend` | `npm run build` |
