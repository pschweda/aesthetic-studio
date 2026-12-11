@echo off
setlocal
title Aesthetic Studio

rem Run setup and the application directly so all output stays visible in this console.
cd /d "%~dp0"
if errorlevel 1 (
    echo [ERROR] Could not open the application folder.
    pause
    exit /b 1
)
call :main
set "LAUNCH_EXIT=%ERRORLEVEL%"
if not "%LAUNCH_EXIT%"=="0" (
    echo.
    echo [ERROR] Aesthetic Studio exited with code %LAUNCH_EXIT%.
    pause
)
exit /b %LAUNCH_EXIT%

:main
set "PYTHON="
set "BOOTSTRAP="
set "REBUILD_VENV=0"

if exist ".venv\Scripts\python.exe" (
    "%CD%\.venv\Scripts\python.exe" -c "import sys; raise SystemExit(sys.version_info < (3, 11))" >nul 2>&1
    if not errorlevel 1 set "PYTHON=%CD%\.venv\Scripts\python.exe"
    if not defined PYTHON set "REBUILD_VENV=1"
)

if not defined PYTHON (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3.11 --version >nul 2>&1
        if not errorlevel 1 set "BOOTSTRAP=py -3.11"
    )
)
if not defined PYTHON if not defined BOOTSTRAP (
    where python >nul 2>&1
    if not errorlevel 1 (
        python -c "import sys; raise SystemExit(sys.version_info < (3, 11))" >nul 2>&1
        if not errorlevel 1 set "BOOTSTRAP=python"
    )
)
if not defined PYTHON if not defined BOOTSTRAP (
    echo [ERROR] Python 3.11 or newer was not found.
    echo Install Python 3.11+ and enable the Python launcher or add python.exe to PATH.
    exit /b 1
)

if "%REBUILD_VENV%"=="1" (
    echo [SETUP] The existing virtual environment is unusable. Recreating it...
    rmdir /s /q ".venv"
    if exist ".venv" (
        echo [ERROR] Could not remove the unusable .venv folder.
        exit /b 1
    )
)
if not exist ".venv\Scripts\python.exe" (
    echo [SETUP] Creating the project virtual environment...
    %BOOTSTRAP% -m venv .venv
    if errorlevel 1 exit /b 1
)
if not defined PYTHON set "PYTHON=%CD%\.venv\Scripts\python.exe"

echo [SETUP] Checking application dependencies...
"%PYTHON%" scripts\ensure_launcher_dependencies.py gui audio-analysis
if errorlevel 1 exit /b 1
where ffmpeg >nul 2>&1
if errorlevel 1 echo [WARNING] FFmpeg is not on PATH; rendering will be unavailable.
where ffprobe >nul 2>&1
if errorlevel 1 echo [WARNING] FFprobe is not on PATH; media probing may be unavailable.
echo [START] Launching Aesthetic Studio...
"%PYTHON%" -m aesthetic_studio.gui.app
exit /b %ERRORLEVEL%
