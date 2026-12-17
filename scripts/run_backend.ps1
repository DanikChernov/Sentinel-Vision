param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000
)
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Create the local .venv first; see README." }
Push-Location $projectRoot
try {
    & $python -m uvicorn backend.app.main:app --host $BindHost --port $Port
} finally { Pop-Location }
