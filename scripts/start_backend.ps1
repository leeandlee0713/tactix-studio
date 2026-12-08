$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$BackendDir = Join-Path $RepoRoot "backend"
$VenvPy = Join-Path $BackendDir ".venv\Scripts\python.exe"

# First run: install automatically
if (-not (Test-Path $VenvPy)) {
    & (Join-Path $PSScriptRoot "setup_backend.ps1")
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

# Include portable ffmpeg if installed under ~/tools/ffmpeg
$ffTools = Join-Path $env:USERPROFILE "tools\ffmpeg"
if (Test-Path $ffTools) {
    $ffBin = Get-ChildItem -Path $ffTools -Recurse -Filter "ffmpeg.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($ffBin) {
        $env:PATH = "$($ffBin.DirectoryName);" + $env:PATH
    }
}

Write-Output "분석 서버 시작: http://127.0.0.1:8000  (이 창을 닫으면 서버가 멈춥니다)"
Write-Output "웹사이트 설정에서 분석 서버 주소를 http://127.0.0.1:8000 으로 두면 연결됩니다."
Push-Location $BackendDir
try {
    & $VenvPy -m uvicorn app.main:app --host 127.0.0.1 --port 8000
} finally {
    Pop-Location
}
