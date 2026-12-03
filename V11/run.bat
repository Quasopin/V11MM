@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Окружение не найдено, запускаю установку...
    call "%~dp0setup.bat"
    if not exist ".venv\Scripts\python.exe" exit /b 1
)

if /i "%~1"=="debug" (
    ".venv\Scripts\python.exe" "grid_substation_cad-v11.py"
    pause
) else (
    start "" ".venv\Scripts\pythonw.exe" "grid_substation_cad-v11.py"
)
endlocal
