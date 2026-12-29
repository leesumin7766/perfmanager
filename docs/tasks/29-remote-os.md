# 29단계: 원격 Windows와 Mac 측정, VM의 OS 고르기

## 배경

장비 추가에 Linux와 VM만 있었다. 사용자가 정했다: Windows와 Mac도 넣고, 추가하면 실제로 측정되어야 한다. VM은 Linux라는 보장이 없으므로 OS를 고르게 한다. 시험할 원격 Windows와 Mac이 없으므로, 확인한 것과 못 한 것을 보고서에 나눠 적는다. 확인하지 못한 것을 확인했다고 쓰지 않는다.

파트 A(서버)를 먼저 하고, 검수를 통과하면 파트 B(화면과 도움말)를 한다.

## 공통 규칙

- 브랜치 `feature/29-remote-os`. commit과 push는 하지 않는다. `frontend/dist`에 빌드하지 않는다(사용자가 8000번으로 쓰고 있다). 사용자의 `data` 폴더를 건드리지 않는다.
- 새 라이브러리를 넣지 않는다. 상대 장비에 프로그램을 설치하지 않는다. 상대 장비에 파일을 만들지 않는다.
- 비밀번호는 DB, 로그, 오류 문장에 남기지 않는다. 화면에 안내 문장을 늘리지 않는다.
- 측정하지 못한 구간은 0으로 채우지 않는다.

## 파트 A: 서버

### A-1. 종류

`devices.kind`와 `run_targets.kind`에 `windows_remote`와 `mac`을 더한다. 지금의 `windows`는 계속 "이 PC"만 뜻한다(프로젝트마다 1대, 접속 정보 없음). `is_vm`은 `linux`, `windows_remote`, `mac` 모두에 쓸 수 있다.

- DB 4판 → 5판. CHECK 제약이 바뀌므로 `devices`와 `run_targets`를 다시 만든다. `migrate_v0_to_latest`와 같은 절차를 따른다: 백업(v4) → 외래 키 끔 → 한 트랜잭션에서 새 표를 만들어 옮기고 바꿈 → 외래 키 검사. `idx_devices_one_windows`를 다시 만든다. 0~4판 어느 것에서 열어도 5판이 되고, 행과 `device_links`가 그대로 남는다. 실패하면 원래대로 남는다.
- "접속하는 장비인지"(linux, windows_remote, mac)와 "장비인지"(거기에 windows를 더한 것)를 `rules.py`에 한 번만 정의하고, `kind in ("linux", "windows")`처럼 나열한 곳은 모두 이것을 쓴다. `run_active.py`, `runs.py`, `routers/runs.py`(SQL 포함), `routers/devices.py`, `export.py`를 모두 살핀다. 빠뜨리면 비교, 엑셀, "측정 안 됨" 수가 틀린다.
- `PATCH /devices/{id}`에서 `kind`를 받는다. 접속하는 장비끼리만 바꿀 수 있다(`windows`로나 `windows`에서는 422). 접속 정보와 같이 측정 중이면 409, 바뀌면 `mem_total_bytes`를 지운다. `is_vm`은 지금처럼 바꿀 수 없다.

### A-2. SSH

`ssh.py`의 `Session`에 두 가지를 더한다. 지금 메서드의 동작은 바꾸지 않는다.

- `run_raw(command, deadline)`: `sh -c`로 감싸지 않고 그대로 실행한다(Windows용).
- `follow(command, on_data, stop_event, raw)`: 끝날 때까지 표준 출력을 받는 대로 넘긴다. `stop_event`가 서면 채널을 닫고 돌아온다. 전체 제한 시간은 없다. 연결이 끊기면 `ConnectionLost`다. 이때를 위해 `transport.set_keepalive(15)`를 켠다. 상대가 응답하지 않는 상태도 1분 안에 끊긴 것으로 본다.

### A-3. 수집 방식

원격 Windows와 Mac은 연결을 유지하고 값을 바로 받는다. 상대 장비에 로그 파일이나 남는 프로세스를 만들지 않으려는 것이다. 그래서 값이 측정 중에도 나온다(이 PC와 같은 방식). Linux의 방식은 바꾸지 않는다.

- 공통 바탕 `collectors/stream.py`: `start()`는 60초 안에 접속, 준비 확인, 첫 값까지 확인하고 돌아온다(못 하면 정리하고 예외). `stop()`, `status`, `error`, `missing_metrics()`, `clock_offset_sec`은 `WindowsCollector`와 같은 뜻이다. 읽는 스레드가 값을 콜백으로 넘기고 원본 줄을 로그 파일에 남긴다. 오류와 연결 끊김은 `failed`로 남기고, 그때까지 받은 값은 지우지 않는다. 끊김 문장: `서버와의 연결이 끊겨 이후 값을 받지 못했습니다.`
- 끝나는 횟수를 언제나 준다(지정한 시간, 없으면 24시간). 연결이 끊겨도 상대 장비에서 영원히 돌지 않게 하려는 것이다.
- 시각은 이 PC의 시각으로 바꿔 저장한다. 상대의 시각(초 아래는 버림)에서 시계 차이를 뺀 뒤 반올림한다(`VmstatParser`와 같은 식). 시계 차이는 출력이 도착한 순간과 비교해 구한다.
- 시작 실패의 구분(`ConnectStepError` → `not_connected`, 나머지 → `start_failed`)과 지문 처리는 Linux와 같다. 접속하는 장비는 종류가 섞여도 모두 동시에 시작한다.

#### Windows (`collectors/windows_remote.py`)

상대의 기본 셸이 cmd든 PowerShell이든 되어야 한다. 아래 두 명령은 검수 담당이 이 PC에서 실행해 확인했다.

1. 정보 읽기: `powershell -NoProfile -NonInteractive -EncodedCommand <UTF-16LE의 base64>`. 스크립트는 아래와 같다. 출력은 UTF-8 JSON 한 줄이다. cmd의 한도(8191자)보다 짧아야 한다(지금 약 2600자).

```powershell
$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=New-Object Text.UTF8Encoding $false
try{
Add-Type -Namespace P -Name H -MemberDefinition '[DllImport("pdh.dll",CharSet=CharSet.Unicode)]public static extern int PdhLookupPerfNameByIndexW(string m,uint i,System.Text.StringBuilder b,ref uint s);'
$n=@{};foreach($i in 238,6,4,1382,234,220,222,510,264,506){$b=New-Object Text.StringBuilder 512;$s=[uint32]512;if([P.H]::PdhLookupPerfNameByIndexW([NullString]::Value,$i,$b,[ref]$s) -eq 0){$n["$i"]=$b.ToString()}}
$c=[Globalization.CultureInfo]::InvariantCulture;$f='yyyy-MM-dd HH:mm:ss.fff'
$m=[int64](Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
$t=[DateTime]::Now
@{names=$n;mem=$m;oem=[Globalization.CultureInfo]::InstalledUICulture.TextInfo.OEMCodePage;local=$t.ToString($f,$c);utc=$t.ToUniversalTime().ToString($f,$c)}|ConvertTo-Json -Compress}catch{Write-Output ('ERR '+$_.Exception.GetType().Name);exit 3}
```

   - `names`의 이름으로 `typeperf` 경로를 만든다(카운터 이름은 Windows 언어마다 다르다). 없는 이름은 `ENGLISH_NAMES`를 쓴다.
   - `utc`는 시계 차이에, `local`은 `typeperf` 시각(상대의 지역 시각)을 바꾸는 데 쓴다.
2. 측정: `typeperf "경로" … -si <간격> -sc <횟수>`를 그대로 실행한다. 해석은 `TypeperfParser`를 다시 쓴다(전체 메모리는 위의 `mem`). 줄마다 UTF-8로 먼저 읽고, 안 되면 `oem` 코드 페이지로 읽는다. 헤더가 잘못된 때는 지금처럼 최대 3번 다시 실행한다.
3. 오류 문장:
   - `powershell`이 없거나 JSON이 아니면: `Windows로 접속되지 않았습니다. 장비의 OS를 확인하세요.`
   - 값을 하나도 읽지 못하면: `성능 카운터를 읽지 못했습니다. 계정이 관리자이거나 Performance Monitor Users 그룹에 있어야 합니다.`

#### Mac (`collectors/mac.py`)

`sh -c`로 아래 스크립트를 실행한다. `@I@`는 간격, `@C@`는 횟수, `@C1@`은 횟수+1이다. 검수 담당이 흉내 낸 Mac 명령으로 돌려 형식을 확인했다. 실제 Mac에서는 확인하지 못했다. Python의 `str.format`은 중괄호 때문에 쓰지 말고 `replace`로 넣는다.

```sh
export LC_ALL=C TZ=UTC0
[ "$(uname -s)" = Darwin ] || exit 5
command -v perl >/dev/null 2>&1 || exit 4
top -l @C1@ -s @I@ -n 0 2>/dev/null | perl -ne '$|=1;if(m{^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d)}){$t=$1}elsif(/^CPU usage:.*?([\d.]+)% idle/){print "C $t $1\n" if $k++}' &
perl -MTime::HiRes=time,sleep -e '$|=1;($i,$c)=@ARGV;$m=`sysctl -n hw.memsize`;$m=~s/\s//g;printf "H %.3f %s\n",time,$m||"-";$n=int(time)+1.5;for(1..$c){$d=$n-time;sleep($d) if $d>0;$t=time;$v=`vm_stat`;($p)=$v=~/page size of (\d+)/;@g=map{$v=~/^$_:\s+(\d+)/m?$1:undef}("Pages wired down","Anonymous pages","Pages purgeable","Pages occupied by compressor");$u=(grep{!defined}$p,@g)?"-":$p*($g[0]+$g[1]-$g[2]+$g[3]);$x=`ioreg -r -c IOBlockStorageDriver -w 0`;$r=$w=$q=0;$r+=$1,$q++ while $x=~/"Bytes \(Read\)"=(\d+)/g;$w+=$1 while $x=~/"Bytes \(Write\)"=(\d+)/g;$a=$b=$e=0;for(split/\n/,`netstat -ibn`){next unless /^en\d+\*?\s.*<Link#/;@f=split;$a+=$f[-5];$b+=$f[-2];$e++}printf "M %.3f %s %d %s %s %d %s %s\n",$t,$u,$q,$r,$w,$e,$a,$b;$n+=$i;$n+=$i while $n<time}' @I@ @C@
```

- `H <지금 시각> <전체 메모리>`: 첫 줄. 시계 차이는 이 줄이 도착한 순간으로 구한다. 전체 메모리가 `-`면 오류다.
- `C <UTC 날짜> <시각> <idle%>`: CPU는 `100 - idle`이다.
- `M <시각> <쓴 메모리> <디스크 수> <읽은 합> <쓴 합> <네트워크 수> <받은 합> <보낸 합>`: 메모리는 전체에 대한 비율이다(활성 상태 보기의 "사용된 메모리"와 같은 식: 고정 + 익명 − 비울 수 있음 + 압축). 디스크와 네트워크는 누적값이므로 앞 줄과의 차이를 실제 시간 차이로 나눈다. 첫 줄, 장치 수가 달라진 줄, 값이 줄어든 줄, 장치 수가 0인 항목은 값을 만들지 않는다.
- 종료 코드 5: `Mac으로 접속되지 않았습니다. 장비의 OS를 확인하세요.` 4: `Mac에 perl이 없어 측정할 수 없습니다.`
- 줄이 잘리거나 모르는 줄은 건너뛴다.

#### 연결 확인

`POST /devices/{id}/check`가 종류에 맞게 확인한다. 응답 모양은 지금과 같다. 15초 안에 값이 나오는 것까지 본다(Windows는 `-sc 1`, Mac은 2회). Linux는 먼저 `uname -s`를 보고 Linux가 아니면 `Linux로 접속되지 않았습니다. 장비의 OS를 확인하세요.`라고 한다.

### A-4. 측정 진행

- 원격 Windows와 Mac의 값은 이 PC처럼 `writer`로 바로 저장한다. `_tick`의 실패 감시, `_stop_windows`, `abort`에 함께 넣는다. 종료할 때 가져올 것이 없으므로 `FinishPending`이 나지 않는다.
- 비밀번호를 가진 수집기의 참조는 측정이 끝나면 없앤다(지금과 같다).
- 엑셀: 두 종류 모두 지표 여섯 개. 이름은 `Windows`, `Mac`. 메모리 주의 문장은 계산 기준이 다른 종류가 둘 이상일 때 나온다(windows와 windows_remote는 같은 기준).

### A-5. 테스트

- `backend/tests/ssh_exec_server.py`: paramiko로 만든 시험용 SSH 서버. 127.0.0.1에서만 열고, 받은 명령을 이 PC에서 실제로 실행한다(Windows용은 `cmd.exe /c`, PowerShell 기본 셸도 고를 수 있게). 채널이 닫히면 자식을 끝낸다. 도중에 연결을 끊는 기능을 둔다. 이것으로 원격 Windows 수집기를 실제 `typeperf`로 시험한다: 연결 확인, 3초 이상 측정, 여섯 지표, 멈춘 뒤 `typeperf`가 남지 않음, 도중 끊김, 틀린 비밀번호, 처음 보는 지문.
- Mac: 해석기를 표본 글로 시험한다(위의 예외를 하나씩). 스크립트 자체는 Git의 `sh`와 `perl`이 있을 때 흉내 낸 명령(`backend/tests/data/mac-bin/`: uname, sysctl, vm_stat, ioreg, netstat, top)으로 시험용 서버에서 끝까지 돌린다. 흉내 낸 명령은 검수 담당이 만들어 그 폴더에 두었다. 없으면 건너뛴다고 표시한다.
- 옮기기: 0~4판의 표본에서 5판으로. 행, 선, 외래 키, 백업.
- 섞인 측정: 이 PC + Linux + 원격 Windows + Mac(가짜 수집기)로 시작, 일부 실패, 종료, 비교 가능 여부, 엑셀 두 방식.
- `tools/run_tests.py`로 전체를 돌린다.

## 파트 B: 화면과 도움말

- **장비 추가 메뉴**: `이 PC`(없을 때만), `Windows`, `Linux`, `Mac`, `VM`. 새 이름은 `Windows 1`, `Linux 1`, `Mac 1`, `VM 1`이다. 빈 맵의 단추는 `Linux 서버 추가` 대신 `장비 추가`로 하고 같은 메뉴를 연다.
- **장비 시트**: "종류" 글자 대신 `OS` 고르기(`Segmented` 부품: `Windows`, `Linux`, `Mac`)를 둔다. 접속하는 장비는 모두 바꿀 수 있다. VM은 `VM` 이름표를 제목 옆에 보인다. OS를 바꿔 저장하면 이전 연결 상태를 지운다. 설명 문장은 넣지 않는다.
- **아이콘과 색**: 맵, 목록, 시작 시트에 같은 것을 쓴다. Windows 파랑, Linux 주황, VM 보라는 그대로이고, Mac은 회색 계열의 노트북 모양이다(상표 그림을 쓰지 않는다). 팝업과 목록에는 `Windows`, `Linux`, `Mac`, `VM (Windows)`처럼 쓴다.
- **SSH 안내**(연결하지 못했을 때만 나오는 것): OS마다 다르다.
  - Linux: 지금과 같다.
  - Windows: `Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0; Set-Service sshd -StartupType Automatic; Start-Service sshd` 와 "관리자 PowerShell에서 실행" 한 마디, `명령 복사`.
  - Mac: `시스템 설정 > 일반 > 공유 > 원격 로그인`을 켠다는 한 줄. 명령은 없다.
- `kind === 'linux'`, `kind === 'windows'`로 나눈 곳을 모두 살펴, "접속하는 장비인지"와 "측정 중 값이 바로 나오는지"(windows, windows_remote, mac)를 `map.ts` 등에 한 번만 정의해 쓴다. 측정 화면의 숫자 칸, 그래프, 비교, 통계, 겹쳐 보기, `useLiveRun`까지. "Linux는 측정하지 않습니다"(네트워크)는 Linux가 있을 때만 보인다. 메모리 기준 안내는 세 종류에 맞게 고친다.
- 도움말, `README.md`, `사용 방법.txt`: 원격 Windows와 Mac의 준비(SSH 서버 켜기, 계정 권한), 값이 측정 중에 나오는 것, 연결이 끊기면 그때까지만 남는 것, VM의 OS. "원격 Windows와 Mac은 못 잰다"는 문장을 지운다. `docs/design.md`의 해당 부분도 고친다.
- 테스트: 순수 함수, `content.test.ts`, `uiText.test.ts`. `tsc`, `lint`, `vitest`.

## 하지 않는 것

측정 목록과 장비 목록의 모양 변경, WinRM, 자동 OS 판별, 버전 번호 변경, 릴리즈.

## 보고

`docs/tasks/29-report.md`에 파트마다 적는다: 바꾼 파일, 지시서와 다르게 한 것과 이유, 테스트 결과, 확인하지 못한 것.
