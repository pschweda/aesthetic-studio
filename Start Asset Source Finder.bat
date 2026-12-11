@echo off
setlocal
title Asset Source Finder
cd /d "%~dp0"
if errorlevel 1 (
    echo [ERROR] Could not open the Aesthetic Studio folder.
    pause
    exit /b 1
)
where py >nul 2>&1
if errorlevel 1 (
    echo [ERROR] The Windows Python Launcher (py) was not found.
    pause
    exit /b 1
)
py -3.11 --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.11 was not found.
    pause
    exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
    echo [SETUP] Creating the Aesthetic Studio virtual environment...
    py -3.11 -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Could not create the virtual environment.
        pause
        exit /b 1
    )
)
set "PYTHON=%CD%\.venv\Scripts\python.exe"
echo [SETUP] Verifying the local application environment...
"%PYTHON%" scripts\ensure_launcher_dependencies.py gui
if errorlevel 1 (
    echo [ERROR] Dependency setup failed.
    pause
    exit /b 1
)
echo [START] Launching Asset Source Finder...
"%PYTHON%" -m aesthetic_studio.source_finder.app
if errorlevel 1 (
    echo.
    echo [ERROR] Asset Source Finder closed with an error.
    pause
)
endlocal
