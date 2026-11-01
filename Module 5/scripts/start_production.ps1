# ==============================================================================
# Module 5: Native Production Startup Script (Windows PowerShell)
# Air-Gapped High-Assurance Deployment (Zero Docker Dependency)
# ==============================================================================

$ErrorActionPreference = "Stop"
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$m5Root = Split-Path -Parent $scriptDir
$backendDir = Join-Path $m5Root "backend"
$frontendDir = Join-Path $m5Root "operator-frontend"

Write-Host "=================================================================" -ForegroundColor Cyan
Write-Host "  IBM Hierarchical Autonomous System - Module 5 Production Startup" -ForegroundColor Cyan
Write-Host "  Profile: Air-Gapped Native Execution (Port 8005 & 5173)" -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor Cyan

# 1. Pre-flight Checks
Write-Host "`n[1/5] Verifying System Environment..." -ForegroundColor Yellow
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    Write-Error "Python runtime not found in PATH. Please install Python 3.11+."
}
Write-Host "  Python: $(python --version)" -ForegroundColor Green

$npm = Get-Command npm -ErrorAction SilentlyContinue
if (-not $npm) {
    Write-Error "npm runtime not found in PATH. Please install Node.js v18+."
}
Write-Host "  Node/npm: $(npm --version)" -ForegroundColor Green

# 2. Check and Build Frontend if dist does not exist
$distDir = Join-Path $frontendDir "dist"
if (-not (Test-Path $distDir)) {
    Write-Host "`n[2/5] Building Operator Frontend for Production..." -ForegroundColor Yellow
    Push-Location $frontendDir
    npm run build
    Pop-Location
} else {
    Write-Host "`n[2/5] Production Frontend Bundle Verified: $distDir" -ForegroundColor Green
}

# 3. Check Backend Process
Write-Host "`n[3/5] Starting Module 5 Backend Service (Port 8005)..." -ForegroundColor Yellow
$backendPortCheck = netstat -ano | findstr ":8005" | findstr "LISTENING"
if (-not $backendPortCheck) {
    $backendProcess = Start-Process -FilePath "python" `
        -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port 8005" `
        -WorkingDirectory $backendDir `
        -PassThru -WindowStyle Hidden
    Write-Host "  Backend started (PID: $($backendProcess.Id))" -ForegroundColor Green
    Start-Sleep -Seconds 3
} else {
    Write-Host "  Backend already listening on port 8005." -ForegroundColor Cyan
}

# 4. Trigger Upstream Ingress Poll
Write-Host "`n[4/5] Initializing Upstream Multi-Module Ingress..." -ForegroundColor Yellow
try {
    $pollResp = Invoke-RestMethod -Uri "http://127.0.0.1:8005/api/v1/integrations/poll" -Method Post -TimeoutSec 10
    Write-Host "  Ingress Poll Status: $($pollResp.status)" -ForegroundColor Green
    Write-Host "  Ingested Entities: $($pollResp.summary.total_entities)" -ForegroundColor Green
    Write-Host "  Active Domain Alerts: $($pollResp.summary.total_alerts)" -ForegroundColor Green
    Write-Host "  Pending Recommendations: $($pollResp.summary.total_recommendations)" -ForegroundColor Green
} catch {
    Write-Warning "  Initial poll attempt returned: $_"
}

# 5. Start Frontend Production Server
Write-Host "`n[5/5] Launching Operator Frontend Production Server (Port 5173)..." -ForegroundColor Yellow
$fePortCheck = netstat -ano | findstr ":5173" | findstr "LISTENING"
if (-not $fePortCheck) {
    $feProcess = Start-Process -FilePath "npm" `
        -ArgumentList "run preview -- --port 5173 --host 127.0.0.1" `
        -WorkingDirectory $frontendDir `
        -PassThru -WindowStyle Hidden
    Write-Host "  Frontend production server started (PID: $($feProcess.Id))" -ForegroundColor Green
    Start-Sleep -Seconds 2
} else {
    Write-Host "  Frontend server already listening on port 5173." -ForegroundColor Cyan
}

Write-Host "`n=================================================================" -ForegroundColor Green
Write-Host "  MODULE 5 PRODUCTION SERVICES OPERATIONAL" -ForegroundColor Green
Write-Host "  Operator Dashboard:  http://127.0.0.1:5173" -ForegroundColor Cyan
Write-Host "  Backend API:         http://127.0.0.1:8005/api/v1/health" -ForegroundColor Cyan
Write-Host "  State Snapshot:      http://127.0.0.1:8005/api/v1/state/snapshot" -ForegroundColor Cyan
Write-Host "  WebSocket Stream:    ws://127.0.0.1:8005/ws/updates" -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor Green

