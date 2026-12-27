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
echo [OK] Creato: %APP_DIR%MangaDS_Store.exe (il collegamento MangaDS_Store.lnk viene creato automaticamente al primo avvio)
