<#
.SYNOPSIS
    Graceful Shutdown for Hierarchical Edge Vision (HEV) / NEXORA Platform.
#>

$ErrorActionPreference = "Stop"

Write-Host "=================================================================" -ForegroundColor Cyan
Write-Host "  NEXORA / HEV PLATFORM: GRACEFUL CONTAINERIZED SHUTDOWN        " -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor Cyan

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
    Write-Error "Docker executable not found."
    exit 1
}

$dockerDir = Split-Path -Parent (Get-Command $dockerExe).Source
if ($env:PATH -notlike "*$dockerDir*") {
    $env:PATH = "$dockerDir;$env:PATH"
}

Set-Location -Path $PSScriptRoot
Write-Host "Stopping and removing platform containers..." -ForegroundColor Yellow
& $dockerExe compose down

Write-Host "All services stopped successfully. Persistent volumes (NATS, SQLite) preserved." -ForegroundColor Green

