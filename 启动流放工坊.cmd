@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Python environment missing. Run the VS Code development setup task first.
    pause
    exit /b 1
)
if not defined POE2BRAIN_POB2_DIR if exist ".workshop-dev\ExileWorkshop\runtime\pob2" set "POE2BRAIN_POB2_DIR=%~dp0.workshop-dev\ExileWorkshop\runtime\pob2"
if not "%POE2BRAIN_DESKTOP_RULES%"=="legacy" if exist ".workshop-dev\ExileWorkshop\runtime\pob2" (
    ".venv\Scripts\python.exe" scripts\prepare_desktop_preview.py >nul
    if errorlevel 1 (
        echo Could not prepare the local 1.0 preview.
        pause
        exit /b 1
    )
)
start "" ".venv\Scripts\pythonw.exe" -m poe2brain.desktop %*
