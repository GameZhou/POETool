@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Python environment missing. Run the VS Code development setup task first.
    pause
    exit /b 1
)
if not defined POE2BRAIN_POB2_DIR if exist ".workshop-dev\ExileWorkshop\runtime\pob2" set "POE2BRAIN_POB2_DIR=%~dp0.workshop-dev\ExileWorkshop\runtime\pob2"
start "" ".venv\Scripts\pythonw.exe" -m poe2brain.desktop
