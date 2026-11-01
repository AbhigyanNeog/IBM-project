# ==============================================================================
# Module 5: Native Production Shutdown Script (Windows PowerShell)
# ==============================================================================

Write-Host "Shutting down Module 5 Production Services..." -ForegroundColor Yellow

# Find and stop process on port 8005 (Backend)
$port8005Lines = netstat -ano | findstr ":8005" | findstr "LISTENING"
foreach ($line in $port8005Lines) {
    $parts = ($line.Trim() -split "\s+")
    $pidToKill = $parts[-1]
    if ($pidToKill -and $pidToKill -ne "0") {
        Write-Host "Terminating Backend process (PID: $pidToKill)..." -ForegroundColor Yellow
        Stop-Process -Id $pidToKill -Force -ErrorAction SilentlyContinue
    }
}

# Find and stop process on port 5173 (Frontend)
$port5173Lines = netstat -ano | findstr ":5173" | findstr "LISTENING"
foreach ($line in $port5173Lines) {
    $parts = ($line.Trim() -split "\s+")
    $pidToKill = $parts[-1]
    if ($pidToKill -and $pidToKill -ne "0") {
        Write-Host "Terminating Frontend process (PID: $pidToKill)..." -ForegroundColor Yellow
        Stop-Process -Id $pidToKill -Force -ErrorAction SilentlyContinue
    }
}

Write-Host "Module 5 production services stopped." -ForegroundColor Green

