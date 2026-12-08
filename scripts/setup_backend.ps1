# One-time setup of the local analysis server (Windows).
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
# Creates backend\.venv and installs the server with its dependencies. Safe to run again.
$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$BackendDir = Join-Path $RepoRoot "backend"
$VenvDir = Join-Path $BackendDir ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"

function Find-Python {
    foreach ($v in @("3.12", "3.13", "3.11")) {
        try {
            $exe = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
        } catch {}
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) {
        $ok = & $cmd.Source -c "import sys; print(sys.version_info >= (3, 11))" 2>$null
        if ($ok -eq "True") { return $cmd.Source }
    }
    return $null
}

if (-not (Test-Path $VenvPy)) {
    $py = Find-Python
    if (-not $py) {
        Write-Output "Python 3.11 이상이 필요합니다. https://www.python.org/downloads/ 에서 설치한 뒤 다시 실행하세요."
        Write-Output "(설치할 때 'Add python.exe to PATH'를 체크하세요)"
        exit 1
    }
    Write-Output "가상 환경 만드는 중: $VenvDir"
    & $py -m venv $VenvDir
}

Write-Output "분석 서버 설치 중 (처음 한 번은 몇 분 걸립니다)..."
& $VenvPy -m pip install --upgrade pip --quiet
& $VenvPy -m pip install -e $BackendDir --quiet
if ($LASTEXITCODE -ne 0) { Write-Output "설치에 실패했습니다. 위 메시지를 확인하세요."; exit 1 }

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Output "참고: ffmpeg가 없어도 분석은 됩니다. YouTube 링크 분석에는 ffmpeg가 있으면 좋습니다 (winget install Gyan.FFmpeg)."
}
Write-Output "설치 완료. scripts\start_backend.bat 을 실행하세요."
