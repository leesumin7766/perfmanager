; perfmanager 설치 파일 (Inno Setup 6.7.3)
; 빌드: build\build.ps1이 dist\perfmanager 폴더를 만든 뒤 ISCC로 부른다. 버전은 /DMyAppVersion=... 으로 받는다.
; 결과: dist\perfmanager-setup-<버전>.exe

#ifndef MyAppVersion
  #error "MyAppVersion이 없습니다. build\build.ps1로 빌드하세요(버전은 backend\perfmanager\version.py)."
#endif

#define MyAppName "perfmanager"
#define MyAppExe "perfmanager.exe"

[Setup]
; AppId는 한 번 정한 값을 바꾸지 않는다. 새 버전은 같은 자리에 덮어 설치된다.
AppId={{d3f52fac-37e3-453f-889c-040a5a7b4f8a}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
; 관리자 권한 없이 이 계정에만 설치한다
PrivilegesRequired=lowest
; 질문을 줄인다: 설치 위치와 프로그램 그룹은 묻지 않는다
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
; 켜져 있으면 설치와 삭제 전에 끄라고 알린다(강제로 끄지 않는다). exe가 같은 이름의 뮤텍스를 만든다.
AppMutex=perfmanager.running.4c0e7b1a
OutputDir=..\dist
OutputBaseFilename={#MyAppName}-setup-{#MyAppVersion}
SetupIconFile=files\perfmanager.ico
UninstallDisplayIcon={app}\{#MyAppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Messages]
; 실행 중일 때 설치와 삭제가 보여 주는 안내. 끄는 방법을 함께 적는다. 아이콘은 ^ 안에 숨어 있을 수 있다.
korean.SetupAppRunningError=perfmanager가 실행 중입니다.%n%n작업 표시줄 오른쪽의 perfmanager 아이콘을 오른쪽 단추로 눌러 '종료'를 고른 뒤 확인을 누르세요.%n아이콘은 ^(숨겨진 아이콘) 안에 있을 수 있습니다.
korean.UninstallAppRunningError=perfmanager가 실행 중입니다.%n%n작업 표시줄 오른쪽의 perfmanager 아이콘을 오른쪽 단추로 눌러 '종료'를 고른 뒤 확인을 누르세요.%n아이콘은 ^(숨겨진 아이콘) 안에 있을 수 있습니다.

[Tasks]
Name: "desktopicon"; Description: "바탕 화면에 바로 가기 만들기"; GroupDescription: "추가 작업:"; Flags: checkedonce

[Files]
; 이전 버전의 _internal에 남은 파일은 지우고 새로 넣는다(아래 InstallDelete)
Source: "..\dist\perfmanager\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
; 조용한 설치(/VERYSILENT)에서는 실행하지 않는다
Filename: "{app}\{#MyAppExe}"; Description: "{#MyAppName} 실행"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 데이터(측정 결과)는 지우지 않는다. 설치 표식만 지운다.
Type: files; Name: "{app}\installed.flag"

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
begin
  // 설치한 실행 파일은 데이터를 %LOCALAPPDATA%\perfmanager\data에 둔다. 이 표식은 설치 파일만 만든다.
  if CurStep = ssPostInstall then
    SaveStringToFile(ExpandConstant('{app}\installed.flag'), 'installed', False);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  // 삭제가 끝나면 데이터가 남아 있는 곳을 알린다. 조용한 삭제에서는 알리지 않는다.
  if (CurUninstallStep = usDone) and (not UninstallSilent) then
    MsgBox('측정 데이터는 지우지 않았습니다.' + #13#10 +
           '위치: ' + ExpandConstant('{localappdata}\perfmanager\data'), mbInformation, MB_OK);
end;
