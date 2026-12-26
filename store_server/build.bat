@echo off
chcp 65001 >nul
setlocal
set "APP_DIR=%~dp0"
cd /d "%APP_DIR%"

where cargo >nul 2>&1
if errorlevel 1 (
    echo [ERRORE] Rust/Cargo non trovato nel PATH.
    pause
    exit /b 1
)

echo [BUILD] Compilazione MangaDS_Store.exe (Windows)...
cargo build --release --manifest-path "%APP_DIR%launcher_rs\Cargo.toml"
if errorlevel 1 (
    echo [ERRORE] Compilazione fallita.
    pause
    exit /b 1
)

copy /Y "%APP_DIR%launcher_rs\target\release\mangads_store_launcher.exe" "%APP_DIR%MangaDS_Store.exe" >nul
for %%I in ("%APP_DIR%..") do set "ROOT_DIR=%%~fI"
powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%ROOT_DIR%\MangaDS_Store.lnk'); $s.TargetPath = '%APP_DIR%MangaDS_Store.exe'; $s.WorkingDirectory = '%APP_DIR:~0,-1%'; $s.IconLocation = '%APP_DIR%MangaDS_Store.exe,0'; $s.Save()" >nul 2>&1
echo [OK] Creato: %APP_DIR%MangaDS_Store.exe e collegamento %ROOT_DIR%\MangaDS_Store.lnk
