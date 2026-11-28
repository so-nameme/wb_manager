@echo off
setlocal
cd /d "%~dp0" || goto fail
set "RUN=.venv\Scripts\python.exe"
if exist "%RUN%" goto deps
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 goto try_python
py -3 -m venv .venv || goto fail
goto deps

:try_python
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 (
    echo Install Python 3.10 or newer and enable Add python.exe to PATH.
    goto fail
)
python -m venv .venv || goto fail

:deps
"%RUN%" -c "import requests; from PySide6 import QtWidgets" >nul 2>&1
if errorlevel 1 (
    "%RUN%" -m pip install -r requirements.txt || goto fail
)
"%RUN%" -m app.gui %*
if errorlevel 1 goto fail
exit /b 0

:fail
pause
exit /b 1
