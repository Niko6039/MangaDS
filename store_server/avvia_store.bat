@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
title MangaDS Store Server

set "APP_DIR=%~dp0"
set "PY_CMD="

if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" -c "import requests, PIL" >nul 2>&1
    if not errorlevel 1 set PY_CMD="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)

if not defined PY_CMD (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3 -c "import requests, PIL" >nul 2>&1
        if not errorlevel 1 set PY_CMD=py -3
    )
)

if not defined PY_CMD (
    where python >nul 2>&1
    if not errorlevel 1 (
        python -c "import requests, PIL" >nul 2>&1
        if errorlevel 1 (
            echo [INFO] Installazione dipendenze offline da vendor...
            python -m pip install --no-index --find-links="%APP_DIR%vendor" -r "%APP_DIR%requirements.txt" >nul 2>&1
        )
        set PY_CMD=python
    )
)

cd /d "%APP_DIR%"
%PY_CMD% "%APP_DIR%mangads_store_server.py"
if errorlevel 1 (
    echo.
    echo [ERRORE] Il server si e chiuso con codice %ERRORLEVEL%.
    pause
)
exit /b %ERRORLEVEL%
