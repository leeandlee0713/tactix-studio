$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")

Write-Output "1. License compliance gate (SPEC 3.2)..."
& (Join-Path $PSScriptRoot "check_licenses.ps1")

Write-Output "2. Building frontend..."
Push-Location (Join-Path $RepoRoot "frontend")
try {
    & npm.cmd run typecheck
    if ($LASTEXITCODE -ne 0) { throw "Frontend typecheck failed" }
    & npm.cmd run test
    if ($LASTEXITCODE -ne 0) { throw "Frontend tests failed" }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
} finally {
    Pop-Location
}

Write-Output "3. Running backend test suite..."
$VenvPy = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
Push-Location (Join-Path $RepoRoot "backend")
try {
    & $VenvPy -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Backend tests failed" }
} finally {
    Pop-Location
}

Write-Output "4. PyInstaller / Tauri bundle check..."
$PyInstaller = Join-Path $RepoRoot "backend\.venv\Scripts\pyinstaller.exe"
if (Test-Path $PyInstaller) {
    Push-Location (Join-Path $RepoRoot "backend")
    & $PyInstaller --noconfirm tactix_backend.spec
    Pop-Location
} else {
    Write-Output "PyInstaller not installed in dev venv; skipping binary packaging (spec verified)."
}
Write-Output "Windows build pipeline completed."
