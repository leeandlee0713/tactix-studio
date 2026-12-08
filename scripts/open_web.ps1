$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$FeDir = Join-Path $RepoRoot "frontend"

Push-Location $FeDir
try {
    if (-not (Test-Path (Join-Path $FeDir "dist\index.html"))) {
        Write-Output "Building standalone web bundle..."
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "Build failed" }
    }
    Write-Output "Starting TactiX Studio standalone web server at http://127.0.0.1:4173 ..."
    Start-Process "http://127.0.0.1:4173"
    & npm.cmd run preview -- --host 127.0.0.1 --port 4173
} finally {
    Pop-Location
}
