@echo off
setlocal

rem Add Docker Desktop to PATH if needed
where docker >nul 2>nul
if %ERRORLEVEL% neq 0 (
    if exist "%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin\docker.exe" (
        set "PATH=%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin;%PATH%"
    ) else if exist "%ProgramFiles%\Docker\Docker\resources\bin\docker.exe" (
        set "PATH=%ProgramFiles%\Docker\Docker\resources\bin;%PATH%"
    )
)

echo =================================================================
echo   NEXORA / HEV PLATFORM: CONTAINER STATUS
echo =================================================================
docker compose ps
echo.
endlocal

