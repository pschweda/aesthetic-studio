@echo off
setlocal
title Aesthetic Studio

rem Always run from the repository folder, regardless of where this launcher is called.
cd /d "%~dp0"
if errorlevel 1 (
    echo [ERROR] Could not open the Aesthetic Studio folder.
    pause
    exit /b 1
)

rem Aesthetic Studio currently targets Python 3.11 or newer. Use the project's
rem dedicated environment so global Python installations cannot interfere.
where py >nul 2>&1
if errorlevel 1 (
    echo [ERROR] The Windows Python Launcher ^(py^) was not found.
    echo Install Python 3.11 or newer from https://www.python.org/downloads/windows/
    pause
    exit /b 1
)

py -3.11 --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.11 was not found.
    echo Install Python 3.11, then run this launcher again.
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

echo [SETUP] Checking and updating application dependencies...
"%PYTHON%" -m pip install --disable-pip-version-check -e ".[gui,audio-analysis]"
if errorlevel 1 (
    echo [ERROR] Dependency installation failed.
    echo Check your internet connection and Python installation, then try again.
    pause
    exit /b 1
)

where ffmpeg >nul 2>&1
if errorlevel 1 (
    echo [WARNING] FFmpeg was not found on PATH. Rendering and media probing will be unavailable.
    echo Install FFmpeg and add its bin folder to PATH for full functionality.
)

where ffprobe >nul 2>&1
if errorlevel 1 (
    echo [WARNING] FFprobe was not found on PATH. Media probing and render verification may fail.
)

echo [START] Launching Aesthetic Studio...
"%PYTHON%" -m aesthetic_studio.gui.app
if errorlevel 1 (
    echo.
    echo [ERROR] Aesthetic Studio closed with an error.
    pause
)

endlocal
