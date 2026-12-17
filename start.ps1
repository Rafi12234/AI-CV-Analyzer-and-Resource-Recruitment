$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (!(Test-Path "backend\.env") -or !(Test-Path "frontend\dist\index.html") -or !(Test-Path "backend\.venv\Scripts\python.exe")) {
    throw "Run setup.ps1 first."
}
Push-Location backend
try {
    Write-Host "Open http://127.0.0.1:8000"
    & ".\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
} finally { Pop-Location }
