# perfmanager

PC와 서버의 성능을 측정하고 비교하는 개인용 프로그램입니다. 설계는 [docs/design.md](docs/design.md)에 있습니다.

## 내려받기

[최신 릴리스 내려받기](https://github.com/leesumin7766/perfmanager/releases/latest)에서 `perfmanager-setup-<버전>.exe`를 받으세요.

1. 받은 설치 파일을 실행하고 설치를 끝냅니다. 관리자 권한은 필요 없습니다.
2. "새 프로젝트"를 만들고 "새 측정"을 누른 뒤 "측정 시작"을 누르면 이 PC를 측정합니다. 이 PC는 처음부터 골라져 있습니다. 서버도 재려면 "장비 추가"에서 "Linux", "Windows", "Mac", "VM" 가운데 하나를 골라 주소와 계정을 넣고 "연결 확인"을 누릅니다.
3. 다음부터는 바탕 화면이나 시작 메뉴의 perfmanager 아이콘을 누릅니다.
4. 사용법과 데이터 위치는 설치 폴더의 `사용 방법.txt`에 있습니다.

- GitHub 페이지의 "Download ZIP"은 소스 코드입니다. 실행 파일이 아니므로 받지 마세요.
- 이 프로그램은 서명되지 않았습니다. Windows 보안 경고나 백신 알림이 나올 수 있습니다. 파일을 받은 곳을 믿을 수 있을 때만 실행하세요.

## 할 수 있는 일

- 프로젝트마다 장비를 맵에서 그림으로 추가하고 선으로 잇습니다. 목록에서는 같은 장비를 표로 봅니다. 연결 상태는 아이콘, 선, 글자로 보입니다.
- "장비" 탭에서 장비를 등록합니다. 이 PC는 1대이고, 접속하는 장비(Linux, Windows, Mac)는 여러 대까지 등록할 수 있습니다. VM의 OS는 장비 칸에서 고릅니다. 원격 Windows는 관리자 계정이나 Performance Monitor Users 그룹에 든 계정으로 접속합니다.
- 연결되지 않은 장비가 있어도 나머지 장비로 측정합니다. 못 잰 장비는 "연결 안 됨"으로 남습니다.
- 장비의 연결을 확인하고 "새 측정"에서 측정을 시작합니다. 측정 중에는 이 PC, 원격 Windows, Mac의 값을 실시간 그래프로 봅니다.
- 측정을 끝냅니다. Linux 장비의 값은 측정이 끝난 뒤 가져옵니다. 원격 Windows와 Mac은 연결이 도중에 끊기면 그때까지의 값만 남습니다.
- 끝난 측정을 측정 화면에서 봅니다. 탭은 요청, 답변, 그래프, 통계, 대상입니다. 통계(평균, 최대, 95백분위), 측정 공백, 그래프를 볼 수 있습니다.
- 끝난 측정 두 개를 골라 비교합니다. 비교 화면에는 통계, 요청, 그래프 탭이 있습니다.
- 측정 결과를 엑셀 파일(`.xlsx`)로 저장합니다. "한 파일로" 저장하거나, "장비마다 나누기 (zip)"으로 장비마다 파일을 나눈 zip을 받을 수 있습니다.
- 여러 LLM 모델에 같은 질문을 보내 답변, 첫 글자까지의 시간, 전체 응답 시간, 생성 속도를 비교합니다. Ollama와 OpenAI 호환 서버를 씁니다.
- "새 측정"에서 "부하 테스트"를 고르고 부하 도구 k6 또는 JMeter를 고릅니다. 시험 방식은 "주소"(주소와 동시 접속자 수만 넣으면 시나리오를 만듭니다)나 "시나리오 파일"입니다. 요청 수와 응답 시간을 장비 그래프와 함께 봅니다. 도구나 Java가 PC에 없으면 화면에서 내려받을 수 있습니다.
- 측정 대상은 이 PC(Windows, typeperf), 원격 Windows(SSH로 typeperf), Linux(SSH로 vmstat), Mac(SSH로 top, vm_stat 등), perfmanager 자체 사용량입니다.
- 원격 Windows와 Mac은 실제 장비에서 시험하지 못했습니다. 시험용 SSH 서버와 흉내 낸 명령으로만 확인했습니다.
- 접속자 수를 쉼표로 여러 수(예: 10, 50, 100) 넣으면 하나씩 차례로 잽니다. 결과는 "차례 결과"에서 한 표로 봅니다.
- "모델 등록"에서 LLM 모델을 등록합니다. 주소를 넣고 "모델 불러오기"를 누르면 서버가 가진 모델 이름을 골라 넣을 수 있습니다. API 키는 저장하지 않습니다.
- 프로젝트 주소 뒤에 `?new=1&kind=load&url=…&users=…&seconds=…`를 붙이면 새 측정 칸이 그 값으로 채워져 열립니다. 시작하지는 않습니다. 비밀번호와 키 파일 경로는 주소로 받지 않습니다.
- 측정하는 동안에만 Windows가 저절로 절전에 들어가지 않습니다. 화면은 꺼져도 됩니다. 측정이 끝나면 원래대로 돌아갑니다.
- 프로그램이 꺼지는 등으로 측정이 멈추면 그때까지의 값을 그대로 봅니다. 측정 화면에 "중간에 멈춤 · 3분 20초까지"처럼 어디까지 잰 것인지 나옵니다.
- 화면 위의 "도움말" 단추를 누르면 오른쪽에 도움말이 열립니다. 지금 화면의 설명, 용어 풀이, 찾기를 제공합니다.

## 실행 파일로 쓰기

Python이나 Node.js를 설치하지 않아도 됩니다.

1. `perfmanager-windows-x64.zip`을 풉니다.
2. 풀린 `perfmanager` 폴더의 `perfmanager.exe`를 실행합니다.
3. 브라우저에서 `http://localhost:8000`으로 접속합니다.

자세한 사용법은 압축 안의 `사용 방법.txt`를 보세요.

## 소스로 실행하기

Python 3.13과 Node.js 22가 필요합니다. 프로젝트 루트의 PowerShell에서 실행합니다.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements-dev.txt
cd frontend
npm ci
npm run build
cd ..\backend
..\.venv\Scripts\python -m perfmanager
```

브라우저에서 `http://localhost:8000`으로 접속합니다. 실행한 PC에서만 접속할 수 있습니다.

데이터는 `data\perfmanager.db`에 저장됩니다. 환경 변수 `PERFMANAGER_DATA_DIR`로 폴더를 바꿀 수 있습니다. 상대 경로는 프로젝트 루트 기준입니다.

화면을 개발할 때는 서버를 켠 상태에서 `frontend` 폴더의 `npm run dev`를 실행합니다.

## 테스트

```powershell
cd backend
..\.venv\Scripts\python -m pytest
```

화면 테스트와 검사는 `frontend` 폴더에서 실행합니다.

```powershell
npm test
npm run lint
npm run build
```

Linux 측정 테스트는 `tools\test-linux`의 시험용 컨테이너와 `data\test-linux`의 키 파일이 있을 때만 돌아갑니다. 없으면 그 테스트는 건너뜁니다.

## 실행 파일 만들기

빌드 도구를 한 번 설치합니다.

```powershell
.venv\Scripts\python -m pip install -r backend\requirements-build.txt
```

프로젝트 루트에서 빌드합니다.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File build\build.ps1
```

결과는 `dist\perfmanager\`(실행 폴더)와 `dist\perfmanager-windows-x64.zip`(압축 파일)입니다. `dist\perfmanager\data` 폴더가 있으면 사용자의 측정 결과일 수 있으므로 지우지 않고 멈춥니다. 다른 곳으로 옮긴 뒤 다시 빌드하세요.
