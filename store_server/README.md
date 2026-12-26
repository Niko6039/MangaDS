# MangaDS Store Server

Server locale per **MangaDS** con launcher nativo in Rust (`MangaDS_Store.exe`).

## Avvio rapido (una riga)

**Con l'eseguibile già compilato:**
```powershell
.\MangaDS_Store.exe
```

**Compila da sorgente e avvia (richiede Rust + Python 3.12 con `requests` e `Pillow`):**
```powershell
cargo build --release --manifest-path launcher_rs/Cargo.toml && copy launcher_rs\target\release\mangads_store_launcher.exe .\MangaDS_Store.exe && .\MangaDS_Store.exe
```

**Solo Python (senza Rust):**
```powershell
python mangads_store_server.py
```

## Requisiti
- **Python 3.12+** (tutte le librerie `.whl` sono già incluse in `vendor/` per installazione offline)
  ```powershell
  pip install --no-index --find-links=vendor -r requirements.txt
  ```
- **Rust / Cargo** (solo se vuoi ricompilare `launcher_rs`)
