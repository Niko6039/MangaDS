# MangaDS

Un lettore di manga in formato `.cbz` per la **famiglia Nintendo 3DS** con custom firmware, esteso con **Store Wi-Fi / HTTPS**, **Store Extra (+18)** protetto da PIN, cataloghi multi-sorgente multilingua (IT/EN/FR) e un configuratore GUI su PC.

MangaDS legge i file `.cbz` direttamente dalla scheda SD, usa entrambi gli schermi come un'unica pagina verticale e si trasforma in un piccolo libro quando tieni la console in verticale.

---

## Installazione

Serve una console con custom firmware e [FBI](https://www.gamebrew.org/wiki/FBI_3DS).

| Console | Supporto |
|---|---|
| 3DS, 3DS XL, 2DS | Supportato (modalità Prestazioni automatica) |
| New 3DS, New 3DS XL, New 2DS XL | Supportato (modalità Standard automatica) |

- **Con codice QR:** apri FBI, scegli **Remote Install > Scan QR Code** e inquadra [assets/qr.png](assets/qr.png).
- **Da file locali compilati:** usa il configuratore `avvia_build_gui.bat` (o lo script `tools/build.ps1`) per generare `release/MangaDS.3dsx` e `release/MangaDS.cia`, oppure copia manualmente i due file rispettivamente in `3ds/MangaDS.3dsx` e `cia/MangaDS.cia` sulla scheda SD e installa il `.cia` con FBI.

Per aggiornare, installa la nuova versione sopra quella precedente. I tuoi manga e i progressi di lettura restano invariati.

---

## Aggiungere manga su SD

Copia i tuoi `.cbz` nella cartella `/manga/` sulla scheda SD (creata al primo avvio):

```
/manga/
    Una Serie/
        Volume 01.cbz
        Volume 02.cbz
    Un One-Shot.cbz
    nHentai/          (contenuti mostrati nella sezione Extra)
```

Le pagine possono essere JPEG, PNG o WebP. CBR, PDF, EPUB e file protetti da DRM non sono supportati. Nessun manga è incluso.

---

## Funzionalità principali

### Home e Sezione Extra (+18)
Dalla schermata iniziale puoi spostarti con **L / R** tra due spazi distinti:
- **MangaDS:** **Store** (cataloghi normali + SD) e **Libreria** (`/manga/`, con esclusione automatica della sottocartella `/manga/nHentai`).
- **Manga Extra:** protetto al primo ingresso da **PIN numerico a 6 cifre** (personalizzabile dal configuratore PC). Contiene **Store Extra** (`nHentai` e `MangaWorldAdult`) e **Libreria Extra** (`/manga/nHentai`).

### Libreria con metadati estesi
La schermata superiore della Libreria legge `ComicInfo.xml` e scansiona le cartelle in background mostrando:
- Conteggio volumi, **totale pagine** e **peso complessivo** (per serie e singoli libri).
- **Autore** e **badge colorati per i generi**.
- **Riduci dimensioni:** comprime i `.cbz` direttamente su console in 6 preset (`Nessuna perdita` → `Minuscolo`) o con larghezza/qualità personalizzate, mantenendo opzionalmente gli originali.

### Store Wi-Fi, Cloud HTTPS e Multi-Sorgente
Lo Store permette di sfogliare e scaricare volumi direttamente su SD senza copiare file a mano:
- **Sorgenti supportate dal server:**
  - **IT:** `MangaWorld`, `MangaDex`
  - **EN:** `DynastyScans`, `MangaPill`, `WeebCentral`, `MangaKatana`, `NamiComi`
  - **FR:** `FMTeam`, `SushiScan`, `Scan-VF`, `LelScans`, `NamiComi`
  - **Extra (+18):** `nHentai` (via Store Server o connessione diretta **HTTPS + DoH** da 3DS), `MangaWorldAdult`
  - **PC / Fissati:** cartelle `.cbz` locali condivise dal PC o URL manga fissati.
- **Scheda SD & verifica volumi mancanti:** aprendo un titolo presente nella scheda **SD** dello Store, la console interroga il server (`resolve_sd`) confrontando il volume locale con l'opera online per mostrare e scaricare rapidamente eventuali volumi o capitoli mancanti.
- **Filtri e ricerca dinamica:** premendo **SELECT** nello Store puoi filtrare per valutazione minima (o popolarità/preferiti su Extra), lingua e generi/tag multipli; premendo **X** apri la tastiera nativa 3DS con suggerimenti dinamici dal server selezionato.
- **Ottimizzazione trasferimenti 3DS:** connessioni keep-alive in LAN e flusso HTTPS ottimizzato con suite ChaCha20 su ARM11, riutilizzo sessioni TLS, buffering SD dedicato e ridimensionamento JPEG lato server.

---

## Viste e Lente sui balloon

| Vista | Cosa fa |
|---|---|
| **Pagina grande** | Una pagina estesa su entrambi gli schermi |
| **Libro** | Console tenuta in verticale, una pagina per schermo |
| **Vignette** | Una vignetta alla volta sullo schermo superiore, con l'intera pagina sotto |
| **Scorrimento** | Tutte le pagine unite in una lunga striscia, ideale per webtoon |

- I file con strisce verticali lunghe si aprono automaticamente in vista **Scorrimento**.
- **Lente sui balloon:** tieni premuto lo stilo su un balloon in qualsiasi vista per vederlo ingrandito sullo schermo superiore; spostati lungo i balloon o solleva lo stilo per tornare alla lettura.

### Modalità console

| | Standard | Prestazioni |
|---|---|---|
| **Selezionata automaticamente su** | New 3DS, New 3DS XL, New 2DS XL | 3DS, 3DS XL, 2DS |
| **Animazioni pagine e vignette** | Sì | No (cambi istantanei) |
| **Dettaglio vista Vignette** | Larghezza 800 px | Larghezza 640 px |
| **Schermo superiore 800 px** | Opzionale | Disattivato |

*(Il 2DS originale non supporta gli 800 px sullo schermo superiore.)*

---

## Controlli su 3DS

### Home
| Tasto | Azione |
|---|---|
| **L / R** | Passa tra `MangaDS` e `Manga Extra` (richiede PIN al primo accesso) |
| **Sinistra / Destra / Touch** | Seleziona scheda (Store o Libreria) |
| **A** | Apri la scheda selezionata |
| **START** | Impostazioni |

### Libreria
| Tasto | Azione |
|---|---|
| **A** | Apri cartella o volume |
| **X** | Menu opzioni (sposta, rinomina, elimina, riduci dimensioni) |
| **Y** | Seleziona più volumi |
| **SELECT** | Nuova cartella |
| **START** | Impostazioni |
| **B** | Torna indietro |

### Store / Store Extra
| Tasto | Azione |
|---|---|
| **L / R** | Cambia sorgente / catalogo |
| **A** | Apri dettaglio opera o scarica / leggi volume |
| **X** | Ricerca con suggerimenti dinamici dal server |
| **Y** | Menu Server (rileva PC su Wi-Fi, inserisci IP/URL, password, ricarica, modalità nHentai) |
| **SELECT** | Filtri catalogo (stelle/voti, lingua, generi o tag) |
| **START** | Impostazioni |
| **B** | Torna al catalogo o esci dallo Store |

### Lettura
| Tasto | Azione |
|---|---|
| **Croce SX / DX** o **L / R** | Pagina o vignetta precedente / successiva (in Scorrimento L/R salta all'inizio pagina) |
| **Croce Su / Giù** / **Slide Pad / Touch** | Sposta o scorre la pagina |
| **Pressione prolungata stilo** | Lente di ingrandimento sul balloon |
| **A** | Pagina o vignetta successiva |
| **X** | Cambia zoom |
| **Y** | Cambia vista |
| **SELECT** | Centra pagina / alterna vignetta / sposta abbinamento |
| **START** | Menu pagina e impostazioni lettura |
| **B** | Torna alla libreria |

---

## Configuratore PC (`avvia_build_gui.bat`)

Su Windows puoi aprire l'interfaccia grafica PyQt6 con doppio click su `avvia_build_gui.bat` (`tools/build_gui.py`):
1. **Metadati e Lingua ROM:** scegli tra **Italiano (IT)**, **English (EN)** e **Français (FR)** (aggiorna sia tutti i testi interni C++ che i metadati `APP_TITLE` / `APP_DESCRIPTION` / `APP_AUTHOR` nel `Makefile`).
2. **Connessione Store & Sicurezza:** imposta opzionalmente l'URL del server Store (IP LAN o URL HTTPS remoto), la password Store e il **PIN Extra a 6 cifre**.
3. **Server abilitati:** attiva o disattiva singolarmente i provider mostrati nei tab dello Store (`MangaDex`, `MangaWorld`, `MangaWorldAdult` ed i cataloghi EN/FR) sincronizzando `store_server/store_config.json`.
4. **Link Manga fissati:** incolla uno o più URL/codici supportati (uno per riga), verificali con badge di compatibilità e salvali in `store_server/pinned_urls.json`.
5. **Compilazione & Deploy su SD:** compila automaticamente tramite **MSYS2 devkitARM** (se presente in `C:\msys64\opt\devkitpro\devkitARM`) oppure **Docker**, rileva la microSD 3DS collegata e copia `MangaDS.3dsx` + `MangaDS.cia` con verifica **SHA256**.

---

## Store Server su PC o Cloud (`store_server/`)

### Avvio in rete locale (LAN Wi-Fi)
- **Windows:** esegui `store_server\MangaDS_Store.exe` (oppure usa il collegamento `MangaDS_Store.lnk`, o avvia `store_server\avvia_store.bat`). I parametri per `MangaWorldAdult` possono essere forzati con `--show-adult` / `--hide-adult` o `SHOW_MANGAADULT=1` / `0`.
- **Linux / macOS / Python diretto:**
  ```sh
  cd store_server
  pip install --no-index --find-links=vendor -r requirements.txt
  python mangads_store_server.py
  ```
- Dal browser sul PC puoi aprire `http://<IP-LAN>:<porta>/` per aggiungere link rapidi o rieseguire la scansione; dal 3DS premi **Y** nello Store per rilevare automaticamente il server sulla rete Wi-Fi (discovery UDP porta `8788`, HTTP porta `8787`).
- Se il tuo ISP blocca i DNS di MangaDex o nHentai, `doh_resolver.py` instrada automaticamente la risoluzione verso DoH (`1.1.1.1` / `8.8.8.8`) quando `use_doh` è attivo.

### Deploy su Cloud HTTPS (Render)
Il repository include `Dockerfile` e `render.yaml` per ospitare lo Store in HTTPS senza tenere acceso il PC (vedi anche [store_server/README.md](store_server/README.md)):
1. Collega il repository su Render (**New > Blueprint** o **Web Service**).
2. Imposta nelle variabili d'ambiente del servizio **`MANGADS_STORE_PASSWORD`** con una password privata sicura (e opzionalmente `MANGADS_STORE_LANG`).
3. Inserisci l'URL HTTPS generato nelle impostazioni Store del configuratore PC o direttamente sul 3DS (`Y` nello Store). *(Sui piani gratuiti che vanno in sospensione dopo inattività, la prima richiesta può richiedere fino a ~50 secondi di risveglio.)*

---

## Compilazione da riga di comando e Test

Su Windows (rileva automaticamente MSYS2 `devkitARM` o Docker):
```powershell
powershell -ExecutionPolicy Bypass -File tools/build.ps1 -Lang it
```

Su Linux o macOS (via Docker):
```sh
docker build -t mangads-build tools
docker run --rm -v "$PWD:/work" -w /work mangads-build bash -c "make -j4 MANGADS_LANG=it && bash tools/make_cia.sh"
```

Entrambi generano `release/MangaDS.cia` e `release/MangaDS.3dsx`.

Test automatici C++ su PC:
```sh
python tests/make_samples.py samples
docker run --rm -v "$PWD:/work" -w /work mangads-build bash tests/run.sh samples shots
```

---

## Struttura del repository

| Percorso | Contenuto |
|---|---|
| `source/core` | CBZ/ZIP, immagini, scaler, vignette, client HTTP/HTTPS/DoH, client diretto nHentai |
| `source/ui` | Schermate 3DS (Home, Libreria, Lettore, Shrink, Store / Store Extra), i18n IT/EN/FR |
| `source` | Worker background, salvataggi, audio ed entry point 3DS (`main.cpp`) |
| `store_server` | Server Python HTTP, scraper multi-sorgente, DoH resolver e launcher Rust (`launcher_rs`) |
| `tools` | Configuratore GUI PyQt6 (`build_gui.py`), deploy SD (`sd_deploy.py`), `build.ps1`, Docker build |
| `tests` | Test su PC (`test_core.cpp`, `test_ui.cpp`, `check_cbz.cpp`) |
| `avvia_build_gui.bat` | Avvio rapido su Windows del configuratore GUI |

---

## Risoluzione problemi

- **"Page is too big for this console":** memoria insufficiente per un singolo file immagine molto grande; usa **Riduci dimensioni**.
- **"Not enough free memory for this page":** chiudi eventuali plugin loader in background o riavvia la console.
- **Nessun audio:** serve `/3ds/dspfirm.cdc` sulla scheda SD (estraibile con [DSP1](https://github.com/zoogie/DSP1)).
- **Timeout sul server cloud alla prima apertura:** attendi qualche secondo il risveglio del container gratuito e premi **Y** nello Store per riprovare.
- **Impossibile connettersi al PC in Wi-Fi:** verifica che PC e 3DS siano sulla stessa rete e che il firewall consenta le porte `8787/TCP` e `8788/UDP`.

---

## Licenza e Crediti

Rilasciato sotto [licenza MIT](LICENSE). Basato sul progetto originale MangaDS (NotEther).  
Compilato con devkitARM, libctru, libcurl, mbedTLS, libjpeg-turbo, libpng, zlib e libwebp. Font: Reggae One, PT Serif e PT Sans Narrow (dettagli in [THIRD-PARTY.txt](THIRD-PARTY.txt)).

MangaDS è un progetto homebrew non ufficiale e non è affiliato con Nintendo.
