"""Свой тип файла проекта .psnet: двойной щелчок по файлу в Windows открывает эту программу.

Внутри файла тот же проект, что раньше писался в JSON: ПС со схемами и параметрами, координаты на карте,
ЛЭП, трассы, рамка листа и настройки вида. Старые файлы .json по-прежнему открываются.
Связь с программой записывается в реестр текущего пользователя, права администратора не нужны.
"""

import os
import sys

PROJECT_EXT = ".psnet"
PROG_ID = "GridSubstation.Project"
TYPE_TITLE = "Проект сети ПС"


def _launch_command(script):
    """Команда запуска: pythonw без чёрного окна консоли, путь к программе и открываемый файл."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" "%1"'
    python = sys.executable
    windowless = os.path.join(os.path.dirname(python), "pythonw.exe")
    if os.path.isfile(windowless):
        python = windowless
    return f'"{python}" "{os.path.abspath(script)}" "%1"'


def register_file_type(script):
    """Связывает .psnet с программой в Windows. Возвращает True, если связь записана или уже была верной."""
    if sys.platform != "win32":
        return False
    import winreg

    command = _launch_command(script)
    base = r"Software\Classes"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{base}\{PROG_ID}\shell\open\command") as key:
            if winreg.QueryValueEx(key, "")[0] == command:
                return True
    except OSError:
        pass
    icon = command.split('" ')[0].strip('"') + ",0"
    values = {
        rf"{base}\{PROJECT_EXT}": PROG_ID,
        rf"{base}\{PROG_ID}": TYPE_TITLE,
        rf"{base}\{PROG_ID}\DefaultIcon": icon,
        rf"{base}\{PROG_ID}\shell\open\command": command,
    }
    for path, value in values.items():
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, value)
    try:
        import ctypes

        # Проводник сразу узнаёт новый тип файла, без перезагрузки.
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except Exception:
        pass
    return True
