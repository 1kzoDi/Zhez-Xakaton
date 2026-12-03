<#
.SYNOPSIS
    Installer for Yellow Line Guard (.venv, YOLOX weights, secure SQLite/evidence ACLs, .env, and React SPA build).
#>
param(
    [switch]$RegisterAutostart
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

Write-Host "=== Yellow Line Guard - Environment Setup ===" -ForegroundColor Yellow

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python 3.11+ not found in PATH."
}
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw "Node.js 18+ not found in PATH."
}

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "[1/6] Creating virtual environment .venv..." -ForegroundColor Cyan
    python -m venv .venv
} else {
    Write-Host "[1/6] Virtual environment .venv already exists." -ForegroundColor DarkGray
}

Write-Host "[2/6] Installing Python dependencies from requirements.txt..." -ForegroundColor Cyan
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt

New-Item -ItemType Directory -Force -Path "models" | Out-Null
if (-not (Test-Path "models\yolox_s.onnx")) {
    Write-Host "[3/6] Downloading official YOLOX-s ONNX weights (Apache-2.0)..." -ForegroundColor Cyan
    Invoke-WebRequest `
        -Uri "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx" `
        -OutFile "models\yolox_s.onnx"
} else {
    Write-Host "[3/6] Model models\yolox_s.onnx already present." -ForegroundColor DarkGray
}

Write-Host "[4/6] Configuring restricted NTFS ACLs on data\..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path "data\evidence_store" | Out-Null
$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls "data" /inheritance:r /grant:r "${currentUser}:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" | Out-Null

if (-not (Test-Path ".env")) {
    Write-Host "[5/6] Creating .env from .env.example..." -ForegroundColor Cyan
    Copy-Item ".env.example" ".env"
    $bytes = New-Object byte[] 18
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $generatedPass = [Convert]::ToBase64String($bytes)
    Add-Content -Path ".env" -Value "`nYLG_BOOTSTRAP_ADMIN_PASSWORD=$generatedPass" -Encoding UTF8
    & icacls ".env" /inheritance:r /grant:r "${currentUser}:F" "SYSTEM:F" "Administrators:F" | Out-Null
    Write-Host "Generated bootstrap admin password in protected .env file." -ForegroundColor Green
} else {
    Write-Host "[5/6] File .env already exists (not overwritten)." -ForegroundColor DarkGray
}

Write-Host "[6/6] Building production React Frontend (frontend\dist)..." -ForegroundColor Cyan
Push-Location "frontend"
try {
    & npm.cmd install --no-audit --no-fund
    & npm.cmd run build
} finally {
    Pop-Location
}

if ($RegisterAutostart) {
    $taskName = "YellowLineGuard-Server"
    $startScript = Join-Path $PSScriptRoot "start.ps1"
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$startScript`"" -WorkingDirectory $PSScriptRoot
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Description "Yellow Line Guard Situational Center" -Force | Out-Null
    Write-Host "Registered Windows Scheduled Task: $taskName" -ForegroundColor Green
}

Write-Host "=== Setup complete. Run .\start.ps1 to start the server. ===" -ForegroundColor Yellow
