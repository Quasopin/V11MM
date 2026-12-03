@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.."
set "ROOT=%CD%"
title Сборка установщика Grid Substation CAD

echo === 1. Окружение Python ===
if not exist ".venv\Scripts\python.exe" call "%ROOT%\setup.bat"
if not exist ".venv\Scripts\python.exe" goto :fail
set "PY=%ROOT%\.venv\Scripts\python.exe"
"%PY%" -m pip install --upgrade pyinstaller
if errorlevel 1 goto :fail

echo === 2. Сборка exe через PyInstaller ===
"%PY%" -m PyInstaller --noconfirm --clean --windowed --name GridSubstationCAD ^
  --distpath "%ROOT%\installer\dist" --workpath "%ROOT%\installer\build" --specpath "%ROOT%\installer\build" ^
  --add-data "%ROOT%\grid_substation_cad\assets;grid_substation_cad\assets" ^
  --collect-submodules grid_substation_cad --collect-submodules schemes ^
  --paths "%ROOT%" "%ROOT%\grid_substation_cad-v11.py"
if errorlevel 1 goto :fail

echo === 3. Inno Setup ===
set "ISCC="
for %%P in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe") do if exist "%%~P" set "ISCC=%%~P"
if not defined ISCC (
    echo Inno Setup не найден, устанавливаю через winget...
    winget install -e --id JRSoftware.InnoSetup --accept-package-agreements --accept-source-agreements
    for %%P in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe") do if exist "%%~P" set "ISCC=%%~P"
)
if not defined ISCC (
    echo Установите Inno Setup 6 с https://jrsoftware.org/isdl.php и запустите сборку снова.
    echo Готовая программа без установщика лежит в installer\dist\GridSubstationCAD
    goto :fail
)
"%ISCC%" "%ROOT%\installer\GridSubstationCAD.iss"
if errorlevel 1 goto :fail

echo.
echo Готово: installer\output\GridSubstationCAD_Setup_v11.exe
explorer "%ROOT%\installer\output"
pause
exit /b 0

:fail
echo.
echo Сборка остановлена из-за ошибки, смотрите сообщения выше.
pause
exit /b 1
