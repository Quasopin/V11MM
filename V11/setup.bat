@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Установка Grid Substation CAD

echo === Установка Grid Substation CAD V11 ===
echo Папка: "%CD%"
echo.

set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY where python >nul 2>&1 && set "PY=python"
if defined PY %PY% -c "import sys" >nul 2>&1 || set "PY="

if not defined PY (
    echo Python не найден. Пробую установить через winget...
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    if errorlevel 1 (
        echo.
        echo Не удалось установить автоматически.
        echo Скачайте Python 3.10+ с https://www.python.org/downloads/
        echo и при установке отметьте "Add python.exe to PATH" и "tcl/tk".
        pause
        exit /b 1
    )
    echo Python установлен. Закройте это окно и запустите setup.bat ещё раз.
    pause
    exit /b 0
)

%PY% -c "import sys; exit(0 if sys.version_info>=(3,10) else 1)"
if errorlevel 1 (
    echo Нужен Python 3.10 или новее. Сейчас:
    %PY% --version
    pause
    exit /b 1
)

%PY% -c "import tkinter" >nul 2>&1
if errorlevel 1 (
    echo В установленном Python нет tkinter.
    echo Переустановите Python и отметьте компонент "tcl/tk and IDLE".
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Создаю виртуальное окружение .venv ...
    %PY% -m venv ".venv"
    if errorlevel 1 (
        echo Ошибка создания .venv
        pause
        exit /b 1
    )
)

echo Устанавливаю зависимости...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r "requirements.txt"
if errorlevel 1 (
    echo Ошибка установки зависимостей. Проверьте интернет.
    pause
    exit /b 1
)

echo.
echo Готово. Для запуска используйте run.bat
pause
endlocal
