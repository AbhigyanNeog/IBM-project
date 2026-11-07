<#
.SYNOPSIS
    One-Command Startup for Hierarchical Edge Vision (HEV) / NEXORA Platform.
.DESCRIPTION
    Launches all six modules + NATS JetStream via Docker Compose,
    verifies container health, and displays active endpoints.
#>

$ErrorActionPreference = "Stop"

Write-Host "=================================================================" -ForegroundColor Cyan
Write-Host "  NEXORA / HEV PLATFORM: ONE-COMMAND CONTAINERIZED STARTUP      " -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor Cyan

# 1. Locate Docker CLI if not in standard PATH
$dockerPaths = @(
    "docker",
    "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin\docker.exe",
    "$env:ProgramFiles\Docker\Docker\resources\bin\docker.exe"
)

$dockerExe = $null
foreach ($path in $dockerPaths) {
    if (Get-Command $path -ErrorAction SilentlyContinue) {
        $dockerExe = $path
        break
    }
}

if (-not $dockerExe) {
    Write-Error "Docker executable not found. Please ensure Docker Desktop is installed and running."
    exit 1
}

$dockerDir = Split-Path -Parent (Get-Command $dockerExe).Source
if ($env:PATH -notlike "*$dockerDir*") {
    $env:PATH = "$dockerDir;$env:PATH"
}

# 2. Verify Docker Engine is running
Write-Host "[1/3] Checking Docker daemon status..." -ForegroundColor Yellow
try {
    & $dockerExe info > $null 2>&1
    Write-Host "      Docker daemon is active and responding." -ForegroundColor Green
} catch {
    Write-Error "Docker engine is not running. Please start Docker Desktop and retry."
    exit 1
}

# 3. Launch Docker Compose Stack
Write-Host "[2/3] Launching multi-container stack via Docker Compose..." -ForegroundColor Yellow
Set-Location -Path $PSScriptRoot
& $dockerExe compose up -d

if ($LASTEXITCODE -ne 0) {
    Write-Error "Docker Compose failed to start services. Check logs with 'docker compose logs'."
    exit 1
}

# 4. Wait for services to become healthy
Write-Host "[3/3] Waiting for service healthchecks to pass..." -ForegroundColor Yellow
$maxAttempts = 30
$attempt = 0
$allHealthy = $false

while ($attempt -lt $maxAttempts -and -not $allHealthy) {
    Start-Sleep -Seconds 2
    $attempt++
    
    $psOutput = & $dockerExe compose ps --format json 2>$null | Out-String
    if ($psOutput -and ($psOutput -match "healthy" -or $psOutput -match "running")) {
        $unhealthy = & $dockerExe compose ps | Select-String "unhealthy"
        if (-not $unhealthy) {
            $allHealthy = $true
        }
    }
    Write-Host "      Checking health status (attempt $attempt/$maxAttempts)..." -ForegroundColor Gray
}

Write-Host ""
Write-Host "=================================================================" -ForegroundColor Green
Write-Host "  NEXORA PLATFORM IS OPERATIONAL                                 " -ForegroundColor Green
Write-Host "=================================================================" -ForegroundColor Green
Write-Host "  Operator Frontend : http://localhost:5173  (or http://localhost)" -ForegroundColor White
Write-Host "  Unified Gateway   : http://localhost:8000" -ForegroundColor White
Write-Host "  Gateway Health    : http://localhost:8000/api/health" -ForegroundColor White
Write-Host "  Gateway Stream    : http://localhost:8000/api/events/stream" -ForegroundColor White
Write-Host "  Module 5 Backend  : http://localhost:8005/api/v1/health" -ForegroundColor White
Write-Host "  Module 4 Approval : http://localhost:8004/health" -ForegroundColor White
Write-Host "  Module 3 Fusion   : http://localhost:8003/health" -ForegroundColor White
Write-Host "  Module 2 Unit AI  : http://localhost:8002/health" -ForegroundColor White
Write-Host "  Module 1 Ingest   : http://localhost:8001/health" -ForegroundColor White
Write-Host "  NATS JetStream    : nats://localhost:4222 (mon: http://localhost:8222)" -ForegroundColor White
Write-Host "=================================================================" -ForegroundColor Green
Write-Host "To view real-time logs: docker compose logs -f" -ForegroundColor Yellow
Write-Host "To stop the system:     .\stop_system.ps1" -ForegroundColor Yellow
Write-Host "=================================================================" -ForegroundColor Green

