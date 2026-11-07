@echo off
setlocal

echo =================================================================
echo   NEXORA / HEV PLATFORM: ONE-COMMAND STARTUP (WINDOWS)
echo =================================================================

rem Add Docker Desktop to PATH if needed
where docker >nul 2>nul
if %ERRORLEVEL% neq 0 (
    if exist "%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin\docker.exe" (
        set "PATH=%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin;%PATH%"
    ) else if exist "%ProgramFiles%\Docker\Docker\resources\bin\docker.exe" (
        set "PATH=%ProgramFiles%\Docker\Docker\resources\bin;%PATH%"
    ) else (
        echo [ERROR] Docker executable not found. Please install Docker Desktop.
        exit /b 1
    )
)

echo [1/3] Verifying Docker daemon...
docker info >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Docker engine is not running. Please start Docker Desktop.
    exit /b 1
)

echo [2/3] Launching containers via Docker Compose...
docker compose up -d
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Docker compose failed to start services.
    exit /b 1
)

echo [3/3] Checking container status...
docker compose ps

echo.
echo =================================================================
echo   NEXORA PLATFORM IS OPERATIONAL
echo =================================================================
echo   Operator Frontend : http://localhost:5173  (or http://localhost)
echo   Unified Gateway   : http://localhost:8000
echo   Module 5 Backend  : http://localhost:8005/api/v1/health
echo   Module 4 Approval : http://localhost:8004/health
echo   Module 3 Fusion   : http://localhost:8003/health
echo   Module 2 Unit AI  : http://localhost:8002/health
echo   Module 1 Ingest   : http://localhost:8001/health
echo   NATS JetStream    : nats://localhost:4222
echo =================================================================
echo   View logs: docker compose logs -f
echo   Stop:      stop_system.bat
echo =================================================================
endlocal

