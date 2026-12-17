param([switch]$BackendOnly)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
function Run-Step([scriptblock]$Step) {
    & $Step
    if ($LASTEXITCODE -ne 0) { throw "Setup step failed (exit $LASTEXITCODE)." }
}
Write-Host "CV Mapping - local installation"
if (!(Test-Path "backend\.venv\Scripts\python.exe")) {
    Run-Step { python -m venv backend\.venv }
}
Run-Step { & ".\backend\.venv\Scripts\python.exe" -m pip install -r backend\requirements.txt }
Push-Location backend
try {
    Run-Step { & ".\.venv\Scripts\python.exe" -m app.setup_local }
} finally { Pop-Location }
if (!$BackendOnly) {
    Push-Location frontend
    try {
        Run-Step { npm.cmd ci }
        Run-Step { npm.cmd run build }
    } finally { Pop-Location }
} elseif (!(Test-Path "frontend\dist\index.html")) {
    Write-Host "Download the cv-mapping-frontend artifact from the matching GitHub Actions run and extract it into frontend\dist."
}
Write-Host "Ready. Add Gemini keys in backend\.env, then run .\start.ps1"
