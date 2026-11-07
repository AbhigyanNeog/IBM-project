<#
.SYNOPSIS
    Status Check for Hierarchical Edge Vision (HEV) / NEXORA Platform.
#>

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
Write-Host "=================================================================" -ForegroundColor Cyan
Write-Host "  NEXORA / HEV PLATFORM: ACTIVE CONTAINER STATUS                " -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor Cyan
& $dockerExe compose ps
Write-Host ""

