$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$VenvPy = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
$PipLicenses = Join-Path $RepoRoot "backend\.venv\Scripts\pip-licenses.exe"

# Forbidden runtime packages (AGPL/GPL)
$forbiddenPkgs = @("ultralytics", "boxmot")
$installed = & $VenvPy -m pip list --format=json | ConvertFrom-Json
foreach ($pkg in $installed) {
    if ($forbiddenPkgs -contains $pkg.name.ToLower()) {
        throw "FORBIDDEN AGPL/GPL package installed in runtime venv: $($pkg.name)"
    }
}

# Dev-only packages excluded from runtime bundle audit (SPEC 3.2 / pyproject.toml [project.optional-dependencies].dev)
$devOnly = @("pytest","iniconfig","pluggy","packaging","colorama","httpx","httpcore","h11","datamodel-code-generator","argcomplete","black","genson","inflect","isort","jinja2","markupsafe","typeguard","pip-licenses","prettytable","wcwidth","kloppy","lxml","psutil","charset-normalizer","soupsieve","beautifulsoup4")

$licJson = & $PipLicenses --format=json | ConvertFrom-Json
$bad = @()
foreach ($entry in $licJson) {
    $nameLower = $entry.Name.ToLower()
    if ($devOnly -contains $nameLower) { continue }
    $lic = [string]$entry.License
    # Disallow GPL / AGPL / NC unless dual-licensed with permissive (e.g. MIT or Apache or BSD)
    $isPermissive = ($lic -match "MIT|Apache|BSD|PSF|ISC|MPL|Unlicense|Zlib|Python Software Foundation")
    $hasCopyleft = ($lic -match "AGPL|GPL|Non-Commercial|NC-SA|NC-ND|CC-BY-NC")
    if ($hasCopyleft -and -not $isPermissive) {
        $bad += "$($entry.Name) ($lic)"
    }
}

if ($bad.Count -gt 0) {
    throw "Forbidden runtime Python licenses found: $($bad -join ', ')"
}
Write-Output "Python runtime license check PASSED ($($licJson.Count) total packages inspected, 0 forbidden GPL/AGPL/NC in runtime)."

$FeDir = Join-Path $RepoRoot "frontend"
$PkgJson = Join-Path $FeDir "package.json"
if (Test-Path (Join-Path $FeDir "node_modules")) {
    Push-Location $FeDir
    try {
        & npx.cmd license-checker --summary --failOn "GPL;AGPL"
        if ($LASTEXITCODE -ne 0) { throw "Frontend license check failed" }
        Write-Output "Frontend runtime license check PASSED."
    } finally {
        Pop-Location
    }
} else {
    Write-Output "Frontend node_modules not present yet; skipping npm license check."
}
