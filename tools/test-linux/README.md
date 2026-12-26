# 시험용 Linux

Linux 수집을 시험하는 컨테이너입니다. 이 PC의 `127.0.0.1:2222`에서만 접속됩니다.

접속 키와 비밀번호는 `data/test-linux/`에 두며 Git에 올리지 않습니다. 없으면 프로젝트 루트의 PowerShell에서 먼저 만듭니다. 키 암호는 비워 둡니다.

```powershell
mkdir data\test-linux
ssh-keygen -t ed25519 -C perfmanager-test -f data\test-linux\id_ed25519
.venv\Scripts\python -c "import secrets; open(r'data\test-linux\password', 'w').write(secrets.token_urlsafe(18))"
```

| 작업 | 명령 |
|---|---|
| 켜기 | `docker compose -f tools/test-linux/compose.yaml up -d --build` |
| 끄고 지우기 | `docker compose -f tools/test-linux/compose.yaml down` |

- `tester`: SSH 키(`data/test-linux/id_ed25519`)로만 접속
- `pwtester`: 비밀번호(`data/test-linux/password`)로만 접속
- 컨테이너를 새로 만들면 서버 키도 바뀝니다.
