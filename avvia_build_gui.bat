@echo off
chcp 65001 >nul
setlocal
title MangaDS Build Configurator

set "APP_DIR=%~dp0"
set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"

cd /d "%APP_DIR%"
"%PY_EXE%" "%APP_DIR%tools\build_gui.py"
if errorlevel 1 pause
