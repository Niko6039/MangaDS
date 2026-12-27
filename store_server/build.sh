#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

if ! command -v cargo >/dev/null 2>&1; then
  echo "[ERRORE] Rust/Cargo non trovato nel PATH."
  exit 1
fi

OS_LABEL="$(uname -s)"
echo "[BUILD] Compilazione MangaDS_Store ($OS_LABEL)..."
cargo build --release --manifest-path "$APP_DIR/launcher_rs/Cargo.toml"
cp -f "$APP_DIR/launcher_rs/target/release/mangads_store_launcher" "$APP_DIR/MangaDS_Store"
chmod +x "$APP_DIR/MangaDS_Store"
echo "[OK] Creato: $APP_DIR/MangaDS_Store"
