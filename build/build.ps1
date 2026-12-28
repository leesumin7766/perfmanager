# perfmanager 실행 파일 빌드: 화면 빌드 → PyInstaller → 라이선스 → 압축 → 목록 검사 → 설치 파일(Inno Setup).
# 한 단계라도 실패하면 멈추고 0이 아닌 종료 코드로 끝난다.
# 실행(프로젝트 루트에서): powershell -NoProfile -ExecutionPolicy Bypass -File build\build.ps1
$ErrorActionPreference = 'Stop'
$started = Get-Date
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

function Stop-Build([string]$message) {
    Write-Host ''
    Write-Host ('빌드 실패: ' + $message) -ForegroundColor Red
    exit 1
}

function Invoke-Step([string]$name, [scriptblock]$command) {
    Write-Host ''
    Write-Host ('== ' + $name) -ForegroundColor Cyan
    & $command
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        Stop-Build ($name + ' 이(가) 종료 코드 ' + $code + ' 로 끝났습니다.')
    }
}

# 목록 검사에 걸리면 안 되는 이름 (압축 안의 경로에 대해 검사한다)
$forbidden = @(
    '(^|/)data/',
    '\.db$', '\.db-', '\.lock$', '\.log$', 'known_hosts',
    '(^|/)tests?/', '(^|/)test_', 'pytest', 'httpx', 'openpyxl',
    '\.pem$', '\.key$', 'id_rsa', 'password', 'secret', '\.env$', 'write-test'
)
$requiredFiles = @(
    'perfmanager/perfmanager.exe',
    'perfmanager/_internal/frontend/dist/index.html',
    'perfmanager/사용 방법.txt'
)

$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) {
    Stop-Build '.venv가 없습니다. README의 설치 순서대로 .venv를 먼저 만드세요.'
}

$distDir = Join-Path $root 'dist\perfmanager'
$zipPath = Join-Path $root 'dist\perfmanager-windows-x64.zip'

# 버전은 backend\perfmanager\version.py 한 곳에서만 읽는다(실행 파일 속성과 설치 파일 이름에 같은 값을 쓴다)
$versionText = Get-Content -LiteralPath (Join-Path $root 'backend\perfmanager\version.py') -Encoding UTF8 -Raw
if ($versionText -notmatch 'VERSION\s*=\s*"([^"]+)"') { Stop-Build 'backend\perfmanager\version.py에서 VERSION을 읽지 못했습니다.' }
$version = $Matches[1]
$setupPath = Join-Path $root ('dist\perfmanager-setup-' + $version + '.exe')

# 사용자 데이터 보호: PyInstaller는 dist\perfmanager를 통째로 지우므로 지우기 전에 확인한다.
$userData = Join-Path $distDir 'data'
if (Test-Path -LiteralPath $userData) {
    Stop-Build ($userData + ' 폴더가 있습니다. 사용자가 이 자리에서 실행해 쌓은 측정 결과일 수 있어 지우지 않았습니다. 다른 곳으로 옮긴 뒤 다시 실행하세요.')
}

Write-Host ('이전 결과 지우기: ' + $distDir + ' 와 ' + $zipPath)
if (Test-Path -LiteralPath $distDir) { Remove-Item -LiteralPath $distDir -Recurse -Force }
if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
if (Test-Path -LiteralPath $setupPath) { Remove-Item -LiteralPath $setupPath -Force }

Invoke-Step '화면 빌드 (npm run build)' {
    Push-Location -LiteralPath (Join-Path $root 'frontend')
    try { & npm run build } finally { Pop-Location }
}
if (-not (Test-Path -LiteralPath (Join-Path $root 'frontend\dist\index.html'))) {
    Stop-Build '화면 빌드 결과(frontend\dist\index.html)가 없습니다.'
}

Invoke-Step 'PyInstaller (폴더 방식)' {
    & $py -m PyInstaller --noconfirm --distpath (Join-Path $root 'dist') --workpath (Join-Path $root 'build\_pyinstaller') (Join-Path $root 'build\perfmanager.spec')
}
if (-not (Test-Path -LiteralPath (Join-Path $distDir 'perfmanager.exe'))) {
    Stop-Build 'perfmanager.exe가 만들어지지 않았습니다.'
}

Invoke-Step '함께 넣는 파일 복사' {
    Copy-Item -LiteralPath (Join-Path $root 'build\files\사용 방법.txt') -Destination $distDir
}

Invoke-Step '라이선스 원문 복사' {
    & $py (Join-Path $root 'build\collect_licenses.py') (Join-Path $distDir 'licenses') (Join-Path $root 'build\_pyinstaller\perfmanager\PYZ-00.pyz') (Join-Path $root 'frontend')
}

# 폴더 목록 검사 (압축 전)
$treeNames = @(Get-ChildItem -LiteralPath $distDir -Recurse -File | ForEach-Object {
    'perfmanager/' + ($_.FullName.Substring($distDir.Length + 1) -replace '\\', '/')
})

Write-Host ''
Write-Host '== 압축 파일 만들기 (항목 이름은 / 로 쓴다)'
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zipStream = [System.IO.File]::Open($zipPath, [System.IO.FileMode]::Create)
try {
    $archive = New-Object System.IO.Compression.ZipArchive($zipStream, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($file in (Get-ChildItem -LiteralPath $distDir -Recurse -File)) {
            $name = 'perfmanager/' + $file.FullName.Substring($distDir.Length + 1).Replace('\', '/')
            $entry = $archive.CreateEntry($name, [System.IO.Compression.CompressionLevel]::Optimal)
            $source = [System.IO.File]::OpenRead($file.FullName)
            try {
                $target = $entry.Open()
                try { $source.CopyTo($target) } finally { $target.Dispose() }
            } finally { $source.Dispose() }
        }
    } finally { $archive.Dispose() }
} finally { $zipStream.Dispose() }
if (-not (Test-Path -LiteralPath $zipPath)) { Stop-Build '압축 파일이 만들어지지 않았습니다.' }

Write-Host '== 압축 파일 목록 검사'
$zip = [System.IO.Compression.ZipFile]::OpenRead($zipPath)
try {
    $entries = @($zip.Entries | ForEach-Object { $_.FullName })
} finally {
    $zip.Dispose()
}
$bad = @()
foreach ($entry in $entries) {
    foreach ($pattern in $forbidden) {
        if ($entry -match $pattern) { $bad += ($entry + '  (' + $pattern + ')') }
    }
}
$missing = @($requiredFiles | Where-Object { $entries -notcontains $_ })
if (-not ($entries | Where-Object { $_ -like 'perfmanager/licenses/*' })) { $missing += 'perfmanager/licenses/' }
if ($bad.Count -gt 0) {
    Remove-Item -LiteralPath $zipPath -Force
    Stop-Build ('압축 파일에 들어가면 안 되는 항목이 있습니다. 압축 파일을 지웠습니다.' + [Environment]::NewLine + ($bad -join [Environment]::NewLine))
}
if ($missing.Count -gt 0) {
    Remove-Item -LiteralPath $zipPath -Force
    Stop-Build ('압축 파일에 필요한 항목이 없습니다: ' + ($missing -join ', '))
}

Write-Host ''
Write-Host '== 설치 파일 만들기 (Inno Setup 6, ISCC.exe)'
$isccCandidates = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe')
)
$iscc = $isccCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $iscc) {
    # 실행 파일과 압축 파일은 이미 만들어졌다. 설치 파일만 빠졌다고 분명히 알리고 실패로 끝낸다. 자동으로 내려받지 않는다.
    Stop-Build ('설치 파일을 만들지 못했습니다. Inno Setup 6.7.3(ISCC.exe)이 없습니다. 찾은 위치: ' + ($isccCandidates -join ', ') + '. 실행 폴더(' + $distDir + ')와 압축 파일(' + $zipPath + ')은 만들어졌습니다.')
}
Invoke-Step ('Inno Setup (' + $iscc + ')') {
    & $iscc ('/DMyAppVersion=' + $version) (Join-Path $root 'build\perfmanager.iss')
}
if (-not (Test-Path -LiteralPath $setupPath)) {
    Stop-Build ('설치 파일이 만들어지지 않았습니다: ' + $setupPath)
}

$treeSize = (Get-ChildItem -LiteralPath $distDir -Recurse -File | Measure-Object -Property Length -Sum).Sum
$zipSize = (Get-Item -LiteralPath $zipPath).Length
$elapsed = (Get-Date) - $started
Write-Host ''
Write-Host ('빌드 완료: ' + [math]::Round($elapsed.TotalSeconds, 1) + '초')
Write-Host ('실행 폴더: ' + $distDir + ' (' + [math]::Round($treeSize / 1MB, 1) + ' MB, 파일 ' + $treeNames.Count + '개)')
Write-Host ('압축 파일: ' + $zipPath + ' (' + [math]::Round($zipSize / 1MB, 1) + ' MB, 항목 ' + $entries.Count + '개)')
Write-Host ('설치 파일: ' + $setupPath + ' (' + [math]::Round((Get-Item -LiteralPath $setupPath).Length / 1MB, 1) + ' MB, 버전 ' + $version + ')')
exit 0
