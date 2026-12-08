@echo off
setlocal
cd /d "%~dp0"

set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"

"%PYTHON%" -c "import aesthetic_studio, PySide6" >nul 2>&1
if errorlevel 1 (
    echo Installing Aesthetic Studio and GUI dependencies...
    "%PYTHON%" -m pip install -e ".[gui]"
    if errorlevel 1 (
        echo.
        echo Installation failed. Check your Python and pip setup.
        pause
        exit /b 1
    )
)

"%PYTHON%" -m aesthetic_studio.source_finder.app --local-folder
if errorlevel 1 (
    echo.
    echo Asset Source Finder exited with an error.
    pause
    exit /b 1
)

endlocal
