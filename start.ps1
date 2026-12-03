<#
.SYNOPSIS
    Launch Yellow Line Guard (FastAPI REST API + compiled React SPA on port 8000).
#>
param(
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$VerifyOnly
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    throw "Virtual environment .venv not found. Run .\install.ps1 first."
}

$envFile = Join-Path $PSScriptRoot ".env"
if (Test-Path $envFile) {
    Get-Content $envFile -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $parts = $line.Split("=", 2)
            $key = $parts[0].Trim()
            $val = $parts[1].Trim()
            if (-not [Environment]::GetEnvironmentVariable($key, "Process")) {
                [Environment]::SetEnvironmentVariable($key, $val, "Process")
            }
        }
    }
}

$env:PYTHONPATH = Join-Path $PSScriptRoot "src"

New-Item -ItemType Directory -Force -Path "data\evidence_store" | Out-Null

$spaIndex = Join-Path $PSScriptRoot "frontend\dist\index.html"
if (-not (Test-Path $spaIndex)) {
    Write-Host "Building production frontend bundle (frontend\dist)..." -ForegroundColor Yellow
    Push-Location "frontend"
    try {
        & npm.cmd run build
    } finally {
        Pop-Location
    }
}

if ($VerifyOnly) {
    & $venvPython -c "from backend.app import create_backend_app; app = create_backend_app(); app.state.coordinator.shutdown(); print('Cold-start self-check OK')"
    exit $LASTEXITCODE
}

Write-Host "Yellow Line Guard running at http://${HostAddress}:${Port} (SPA + API + /docs)" -ForegroundColor Yellow
& $venvPython -m uvicorn backend.app:app `
    --host $HostAddress `
    --port $Port `
    --proxy-headers `
    --forwarded-allow-ips="127.0.0.1"
