# 17단계 보고서: 도움말

브랜치: `feature/17-help` · 서버 코드 변경 없음 · `frontend/dist` 빌드 안 함

## 한 일

- 화면 위 막대에 **도움말** 단추를 넣었습니다. 누르면 오른쪽 칸(너비 420px, 좁은 화면에서는 전체 폭)이 열립니다. 칸은 고정 위치라 뒤의 화면 배치와 입력값, 연결 확인 상태를 바꾸지 않습니다.
- 칸은 지금 화면의 주제를 먼저 보입니다. 다른 주제를 고른 뒤 화면을 옮기면 그 주제가 그대로 있고, "지금 화면의 도움말" 단추가 나옵니다.
- 찾기 상자: 제목, 본문, 용어를 찾습니다. 띄어쓰기와 대소문자를 무시합니다. 없으면 "찾는 내용이 없습니다."
- 키보드: 열면 초점이 제목으로 갑니다. Esc 또는 "닫기"로 닫고 초점은 도움말 단추로 돌아갑니다. Esc는 칸 안에 초점이 있을 때만 처리하므로 맵 메뉴나 선 잇기 모드의 Esc를 가로채지 않습니다. `role="complementary"`와 제목으로 이름을 붙였습니다.
- 내용은 `frontend/src/help/`에 있고 화면 코드와 분리했습니다. 주제 11개, 용어 목록이 있습니다.

## 바뀐 파일

| 파일 | 내용 |
|---|---|
| `frontend/src/components/Shell.tsx` | 도움말 단추, 열림 상태, 닫을 때 초점 복귀, 화면 이름 계산 |
| `frontend/src/components/HelpDrawer.tsx` | 칸 본문, 찾기, 주제 목록, 주제 링크 |
| `frontend/src/help/model.ts` | 글 블록과 주제, 용어 형식 |
| `frontend/src/help/topics.ts` | 주제와 용어 내용 |
| `frontend/src/help/screens.ts` | 화면(경로와 탭) → 처음 주제, 화면 이름 |
| `frontend/src/help/text.ts` | `[[이름]]`, `{{주제\|글}}` 풀이, 찾기 |
| `frontend/src/help/content.test.ts` | 규칙 검사와 찾기 검사 (아래) |
| `frontend/src/index.css` | 도움말 칸과 단추 스타일 (끝에 추가) |
| `frontend/src/format.ts` | `METRIC_LABELS`를 내보내기로 바꿈 (테스트가 목록을 가져다 씀) |
| `docs/design.md` | 4장 개발 순서에 도움말 줄 추가 |
| `README.md` | 할 수 있는 일에 도움말 한 줄 |
| `build/files/사용 방법.txt` | 엑셀 절 아래에 도움말 한 줄 |

## 테스트 (실행 결과)

- `npm test` (frontend, 검수 반영 후): 11개 파일, **425개 통과**, 실패 0. 도움말 검사는 `content.test.ts`에 있습니다.
  - 규칙 1: 본문과 용어의 모든 `[[이름]]`이 `src`(도움말 폴더와 테스트 제외)에 있다. 이름마다 한 개씩 검사합니다.
  - 규칙 2: `route.ts`의 경로 이름과 `PROJECT_TABS`의 탭마다 주제가 있다. 두 목록은 소스에서 읽습니다.
  - 화면마다 처음 주제 (7개 화면).
  - 규칙 3: `METRIC_LABELS`, `WINDOWS_METRICS`, `LINUX_METRICS`, `SELF_METRICS`, `LOAD_COMPARE_GRAPH_METRICS`, `LIVE_LOAD_METRICS`, `LOAD_GRAPH_METRICS`, `DEVICE_METRIC_ORDER`의 지표가 모두 어떤 용어의 `metrics`에 있다. 목록은 원본에서 가져오고 테스트에 다시 적지 않았습니다.
  - 규칙 4: `{{주제|글}}` 링크 대상이 모두 있는 주제다.
  - 필수 용어 25개가 있다.
  - 찾기: 빈 찾기어, 띄어쓰기, 대소문자, 결과 없음, 용어 안의 글.
- `npx tsc -b`: 종료 코드 0.
- `npx oxlint`: 종료 코드 0.
- `npx vite build --outDir <임시 폴더> --emptyOutDir`: 종료 코드 0. 출력은 `C:/Users/admin/AppData/Local/Temp/claude/s/735667901013/scratchpad/dist17`입니다.
- 검수 반영 뒤 서버 테스트: `backend`에서 `..\.venv\Scripts\python ..\tools\run_tests.py` 전체 **574개 통과**(첫 실행, 소켓 오류 0). `ssh` 이름 필터 15개 통과. 새 테스트 `backend/tests/test_ssh_key.py` 2개(암호 걸린 키 문장, 암호 없는 키 읽기)를 추가했습니다.

## 확인하지 못한 부분

- **브라우저에서 직접 확인하지 않았습니다.** 칸 열기와 닫기, Esc 동작, 좁은 화면의 전체 폭, 초점 이동은 코드와 빌드로만 확인했고 화면을 띄워 보지 않았습니다. 특히 맵 메뉴가 열린 상태에서 Esc를 눌렀을 때 칸이 반응하지 않는지는 눈으로 확인이 필요합니다.
- **CLAUDE.md의 "코드 규칙" 줄은 추가하지 않았습니다.** 지시서는 이 줄을 요구하지만, CLAUDE.md는 임의로 고치지 않는다는 규칙이 있어 건드리지 않았습니다. 넣을지와 문구는 사용자나 검수가 정해 주세요.
- 용어 내용은 이전 작업에서 코드를 보고 쓴 것입니다. 이번 확인에서는 SSH 주제 문구(메시지, 단추 이름, 원격 기록 파일 만들기와 지우기)를 코드와 대조했습니다. 나머지 주제의 수치 설명은 다시 대조하지 않았습니다.

## 확인한 코드 위치와 불확실한 설명

- SSH 주제 문구 확인 위치: `backend/perfmanager/ssh.py:209-213, 241`, `backend/perfmanager/run_active.py:90`, `backend/perfmanager/collectors/linux.py:102, 176-179, 400-452`, `frontend/src/components/CheckPanel.tsx:46-79`, `frontend/src/components/MapDetail.tsx:11, 271, 293`.
- **암호 걸린 키 (검수 반영):** 화면에는 키 암호 칸이 없습니다(만들지 않기로 함). `ssh.py`의 메시지를 "키에 암호가 걸려 있습니다. 암호가 없는 키를 쓰세요."로 바꿨습니다. 이때 paramiko 5.1은 암호가 없으면 `PasswordRequiredException`이 아니라 cryptography의 `TypeError`를 내서, 그대로는 안내 문장이 나오지 않고 오류가 밖으로 새어 나갔습니다. `_load_key`가 이 경우도 같은 문장으로 바꾸도록 고쳤고, `backend/tests/test_ssh_key.py`가 확인합니다.
- `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`는 흔한 기본 경로입니다. 이 프로그램의 코드에서 나온 값이 아닙니다. 파일 이름이 다를 수 있다고 본문에 적었습니다.
- 디스크 값: Linux는 `vmstat`의 bi/bo에 ×1024를 곱합니다(1KB 블록 가정). 코드(`collectors/linux.py`)의 가정이며 실제 장비에서 검증하지 않았습니다.
- 초당 토큰: Ollama는 출력 토큰을 생성 시간으로 나누고, OpenAI 호환 서버는 (출력 − 1)을 첫 글자 뒤 시간으로 나눕니다(`backend/perfmanager/llm_client.py`). 용어 설명에 두 방식의 차이를 적었습니다.
- 모델 불러오기: `llm_load_sec`는 Ollama의 `load_duration`에서만 옵니다. 다른 서버에서는 비어 있다고 적었습니다.
- 95백분위: 지시서 예시는 대략적인 값입니다. 실제 계산은 `backend/perfmanager/stats.py`의 PERCENTILE.INC(선형 보간)이고, 용어 설명도 이 방식을 따릅니다.
- 온도(temperature): `backend/perfmanager/schemas.py:173`에서 0~2로 제한합니다. 한 측정의 모든 모델에 같은 값을 줍니다(`runs.py`, `run_active.py`).

- 검수 반영 중 바꾼 찾기 결과 이동(용어가 보이는 자리로 스크롤, 주제를 바꾸면 맨 위)은 코드와 단위 테스트로만 확인했습니다. 브라우저에서 한 번 더 확인해 주세요.

## 남은 일

- 브라우저에서 칸을 열어 Esc, 초점, 좁은 화면을 확인하기.
- CLAUDE.md "코드 규칙" 줄 추가 여부 결정.

## 검수 결과

- 브라우저(좁은 화면 337px, 넓은 화면 1165px)에서 확인: 칸 열기와 닫기, Esc와 초점 복귀, 화면을 옮겨도 고른 주제 유지, "지금 화면의 도움말", 찾기와 결과 없음, 찾은 용어로 스크롤, 주제를 바꾸면 맨 위로 이동. 뒤 화면의 배치는 바뀌지 않는다.
- 화면 테스트 425개, tsc, lint 통과. 서버 테스트는 `ssh` 15개를 다시 돌려 통과했다. 전체 574개 통과는 개발 세션의 결과이고, 전체 회귀는 18단계 뒤에 다시 한다.
- CLAUDE.md의 도움말 규칙 줄은 넣지 않았다. 사용자가 정한다.
