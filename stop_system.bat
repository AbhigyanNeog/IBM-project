@echo off
setlocal

echo =================================================================
echo   NEXORA / HEV PLATFORM: GRACEFUL SHUTDOWN (WINDOWS)
echo =================================================================

rem Add Docker Desktop to PATH if needed
where docker >nul 2>nul
if %ERRORLEVEL% neq 0 (
    if exist "%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin\docker.exe" (
        set "PATH=%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin;%PATH%"
    ) else if exist "%ProgramFiles%\Docker\Docker\resources\bin\docker.exe" (
        set "PATH=%ProgramFiles%\Docker\Docker\resources\bin;%PATH%"
    )
)

echo Stopping and removing platform containers...
docker compose down

echo.
echo All services stopped successfully. Persistent volumes (NATS, SQLite) preserved.
endlocal

