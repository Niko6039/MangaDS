@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
title MangaDS Store Server

:: ==============================================================================
:: Opzioni Store Extra:
::   SHOW_MANGAADULT=    (vuoto = usa store_config.json / Build GUI)
::   SHOW_MANGAADULT=1   (forza MangaWorldAdult visibile nello Store Extra 3DS)
::   SHOW_MANGAADULT=0   (nasconde MangaWorldAdult dallo Store Extra 3DS)
:: Puoi anche passare --show-adult o --hide-adult da riga di comando.
:: ==============================================================================
set "SHOW_MANGAADULT="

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

set "ADULT_ARG="
if "%SHOW_MANGAADULT%"=="1" set "ADULT_ARG=--show-adult"
if "%SHOW_MANGAADULT%"=="0" set "ADULT_ARG=--hide-adult"

cd /d "%APP_DIR%"
%PY_CMD% "%APP_DIR%mangads_store_server.py" %ADULT_ARG% %*
if errorlevel 1 (
    echo.
    echo [ERRORE] Il server si e chiuso con codice %ERRORLEVEL%.
    pause
)
exit /b %ERRORLEVEL%
