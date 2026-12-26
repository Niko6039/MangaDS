@echo off
setlocal
set "APP_DIR=%~dp0"
set "PYW_EXE=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if not exist "%PYW_EXE%" set "PYW_EXE=pythonw"

cd /d "%APP_DIR%"
start "" "%PYW_EXE%" "%APP_DIR%tools\build_gui.py"
