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

## Opzioni Store Extra (`avvia_store.bat`)
In `avvia_store.bat` puoi impostare `SHOW_MANGAADULT=1` (mostra MangaWorldAdult su 3DS) oppure `0` (nasconde), oppure usare `--show-adult` / `--hide-adult`.

## Deploy Cloud gratuito su Render (senza carta di credito)
Il repository include `render.yaml` e `Dockerfile` nella root per avviare lo Store in HTTPS senza tenere acceso il PC:
1. Pusha il repository su GitHub (`store_config.json` resta locale e ignorato da Git).
2. Su Render crea un account gratuito (login con GitHub, nessuna carta richiesta) -> **New -> Blueprint** (o **Web Service**) collegando il tuo repo.
3. Imposta la variabile d'ambiente privata **`MANGADS_STORE_PASSWORD`** con una password sicura **diversa** da quelle usate in locale in passato.
4. Copia l'URL HTTPS generato (`https://tuo-servizio.onrender.com`) in `URL Store Server` nel configuratore (`avvia_build_gui.bat`) oppure inseriscilo manualmente dal 3DS (`Y Server -> Inserisci IP/porta`).
