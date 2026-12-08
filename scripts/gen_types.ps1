$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$SchemaDir = Join-Path $RepoRoot "shared\schemas"
$PyOutDir = Join-Path $RepoRoot "backend\app\models"
$TsOutDir = Join-Path $RepoRoot "frontend\src\types"
$Codegen = Join-Path $RepoRoot "backend\.venv\Scripts\datamodel-codegen.exe"

if (-not (Test-Path $Codegen)) {
    throw "datamodel-codegen not found at $Codegen"
}

New-Item -ItemType Directory -Force -Path $PyOutDir | Out-Null
$schemas = @(
    @{ file = "tracking_frame.schema.json"; py = "tracking_frame.py"; ts = "tracking_frame.ts" },
    @{ file = "tactical_metrics.schema.json"; py = "tactical_metrics.py"; ts = "tactical_metrics.ts" },
    @{ file = "project_state.schema.json"; py = "project_state.py"; ts = "project_state.ts" }
)

foreach ($s in $schemas) {
    $inFile = Join-Path $SchemaDir $s.file
    $pyOut = Join-Path $PyOutDir $s.py
    & $Codegen `
        --input $inFile `
        --input-file-type jsonschema `
        --output $pyOut `
        --output-model-type pydantic_v2.BaseModel `
        --target-python-version 3.12 `
        --use-standard-collections `
        --use-union-operator `
        --collapse-root-models
    if ($LASTEXITCODE -ne 0) { throw "Python codegen failed for $($s.file)" }
    Write-Output "Generated $pyOut"
}

$FeDir = Join-Path $RepoRoot "frontend"
$Json2Ts = Join-Path $FeDir "node_modules\.bin\json2ts.cmd"
if (Test-Path $Json2Ts) {
    New-Item -ItemType Directory -Force -Path $TsOutDir | Out-Null
    foreach ($s in $schemas) {
        $inFile = Join-Path $SchemaDir $s.file
        $tsOut = Join-Path $TsOutDir $s.ts
        & $Json2Ts -i $inFile -o $tsOut --bannerComment "/* AUTO-GENERATED FROM shared/schemas/$($s.file) — DO NOT EDIT */"
        if ($LASTEXITCODE -ne 0) { throw "TS codegen failed for $($s.file)" }
        Write-Output "Generated $tsOut"
    }
} else {
    Write-Output "Skipping TS codegen (frontend/node_modules not installed yet)"
}
