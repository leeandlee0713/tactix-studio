$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$BackendDir = Join-Path $RepoRoot "backend"
$VenvPy = Join-Path $BackendDir ".venv\Scripts\python.exe"

# Include portable ffmpeg if installed under ~/tools/ffmpeg
$ffTools = Join-Path $env:USERPROFILE "tools\ffmpeg"
if (Test-Path $ffTools) {
    $ffBin = Get-ChildItem -Path $ffTools -Recurse -Filter "ffmpeg.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($ffBin) {
        $env:PATH = "$($ffBin.DirectoryName);" + $env:PATH
    }
}

Write-Output "Starting TactiX Studio Local FastAPI Backend at http://127.0.0.1:8000 ..."
Push-Location $BackendDir
try {
    & $VenvPy -m uvicorn app.main:app --host 127.0.0.1 --port 8000
} finally {
    Pop-Location
}
