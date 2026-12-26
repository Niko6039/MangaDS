# MangaDS

Un lettore di manga in formato CBZ per la **famiglia Nintendo 3DS** con custom firmware. Pensato per New 3DS XL, con supporto sperimentale per i modelli precedenti.

MangaDS legge i file `.cbz` direttamente dalla scheda SD, usa entrambi gli schermi come un'unica pagina verticale e si trasforma in un piccolo libro quando tieni la console in verticale.

> **Versione iniziale.** Questo è un piccolo progetto personale e il mio primo software per 3DS. È stato testato solo sul mio **Old 3DS**, quindi ogni feedback è benvenuto: [apri una issue](https://github.com/NotEther/MangaDS/issues) indicando quale console stai usando. Tieni sempre un backup dei tuoi file.

## Installazione

Serve una console con custom firmware e [FBI](https://www.gamebrew.org/wiki/FBI_3DS).

| Console | Supporto |
|---|---|
| 3DS, 3DS XL, 2DS | Supportato; testato su Old 3DS |
| New 3DS, New 3DS XL, New 2DS XL | Supportato (non testato direttamente) |

**Con codice QR:** apri FBI, scegli **Remote Install > Scan QR Code** e inquadra questo:

<img src="assets/qr.png" width="260" alt="Codice QR per MangaDS.cia">

**Manualmente:** scarica [MangaDS.cia](https://github.com/NotEther/MangaDS/releases/latest/download/MangaDS.cia), copialo sulla scheda SD e installalo con FBI.

Per aggiornare, installa la nuova versione sopra quella precedente. I tuoi manga e i progressi di lettura resteranno invariati.

## Aggiungere manga

Metti i tuoi file nella cartella `manga` sulla scheda SD. MangaDS la crea al primo avvio.

```
/manga/
    Una Serie/
        Volume 01.cbz
        Volume 02.cbz
    Un One-Shot.cbz
```

Le pagine possono essere JPEG, PNG o WebP. CBR, PDF, EPUB e file protetti da DRM non sono supportati. Nessun manga è incluso.

## Viste

| Vista | Cosa fa |
|---|---|
| **Pagina grande** | Una pagina estesa su entrambi gli schermi |
| **Libro** | Console tenuta in verticale, una pagina per schermo |
| **Vignette** | Una vignetta alla volta sullo schermo superiore, con l'intera pagina sotto |
| **Scorrimento** | Tutte le pagine unite in una lunga striscia, ideale per webtoon |

I file con pagine a striscia lunga si aprono automaticamente in vista Scorrimento.

## Lente sui balloon

Testo troppo piccolo? **Tieni premuto lo stilo su un balloon** per vederlo ingrandito sullo schermo superiore. Spostati su un altro balloon per cambiare e solleva lo stilo per tornare alla pagina.

- Funziona in ogni vista. In vista Vignette l'intera pagina è sul touch screen, quindi ogni balloon è raggiungibile.
- Se non viene rilevato il bordo del balloon, funziona come una normale lente d'ingrandimento.
- Se un balloon è troppo alto per lo schermo, la vista segue lo stilo.

## Modalità

MangaDS rileva automaticamente la console e sceglie la modalità adatta. Per cambiarla, apri **Impostazioni > Modalità** e scegli Auto, Standard o Prestazioni.

| | Standard | Prestazioni |
|---|---|---|
| **Selezionata automaticamente su** | New 3DS, New 3DS XL, New 2DS XL | 3DS, 3DS XL, 2DS |
| **Animazioni pagine e vignette** | Sì | No, i cambi sono istantanei |
| **Dettaglio vista Vignette** | Larghezza 800 px | Larghezza 640 px |
| **Schermo superiore 800 px** | Opzionale | Disattivato |

Il 2DS originale non può mostrare 800 px in nessuna modalità.

## Controlli

| Tasto | Durante la lettura |
|---|---|
| Croce direzionale Sinistra / Destra | Gira pagina o passa da una vignetta all'altra |
| Croce direzionale Su / Giù | Sposta la pagina; in vista Scorrimento scorre velocemente |
| Pad scorrevole, trascinamento stilo | Sposta la pagina in qualsiasi direzione; un tocco rapido continua lo scorrimento |
| Pressione prolungata stilo | Ingrandisce il balloon sottostante |
| A | Pagina o vignetta successiva |
| L / R | Pagina precedente / successiva; in vista Scorrimento porta all'inizio di una pagina |
| X | Cambia zoom |
| Y | Cambia vista |
| SELECT | Pagina grande: centra la pagina orizzontalmente. Vignette: alterna tra centro pagina e vignetta. Libro: sposta l'abbinamento delle pagine |
| START | Menu, con dettagli della pagina e impostazioni |
| B | Torna alla libreria |

Nella libreria, **A** apre, **X** mostra le opzioni, **Y** segna i libri, **SELECT** crea una cartella e **START** apre le impostazioni. Tutto funziona anche tramite touch.

## Funzionalità

- Vista Scorrimento per webtoon e strisce verticali
- Lente sui balloon: ingrandisce il balloon sotto lo stilo
- Libreria con copertine, cartelle e progressi di lettura
- Lettura da destra a sinistra o da sinistra a destra
- Tema scuro e tema chiaro
- Musica del menu ed effetti sonori con volumi separati
- **Riduci dimensioni:** comprime i file direttamente su console per risparmiare spazio, con sei livelli e impostazioni personalizzate

Esempio di dimensioni per un volume da 62 MB e 280 pagine:

| Livello | Dimensione |
|---|---|
| Nessuna perdita di qualità | nessun guadagno su questo volume |
| Nitido | 53 MB |
| Buono | 38 MB |
| Bilanciato | 28 MB |
| Piccolo | 20 MB |
| Minuscolo | 12 MB |

I file originali vengono mantenuti a meno che tu non scelga di sostituirli.

## Risoluzione problemi

- **"Page is too big for this console":** i modelli più vecchi hanno meno memoria. Usa una versione del file con pagine più piccole.
- **"Not enough free memory for this page":** altro software sta occupando memoria della console (es. un plugin loader). Riavvia la console o disattivalo.
- **Pagine lente su un modello vecchio:** usa **Riduci dimensioni** sul file, oppure riducilo prima su un New 3DS.
- **Nessun audio:** la console richiede `/3ds/dspfirm.cdc`. Puoi estrarlo con [DSP1](https://github.com/zoogie/DSP1).
- **Un file non si apre:** controlla che sia un vero `.cbz` (ZIP) e non un `.cbr` rinominato.

## Compilazione da sorgente

Serve Docker. L'immagine include la toolchain 3DS e le librerie, quindi non serve installare altro. La prima compilazione richiede più tempo perché scarica e prepara l'ambiente.

Su Windows:

```powershell
powershell -ExecutionPolicy Bypass -File tools/build.ps1
```

Su Linux o macOS:

```sh
docker build -t mangads-build tools
docker run --rm -v "$PWD:/work" -w /work mangads-build bash -c "make -j4 && bash tools/make_cia.sh"
```

Entrambi generano `release/MangaDS.cia` per il menu HOME e `release/MangaDS.3dsx` per l'Homebrew Launcher.

Per eseguire i test su PC (serve Python con Pillow per i file di esempio):

```sh
python tests/make_samples.py samples
docker run --rm -v "$PWD:/work" -w /work mangads-build bash tests/run.sh samples shots
```

| Cartella | Contenuto |
|---|---|
| `source/core` | Libri, immagini, ridimensionamento e rilevamento vignette; nessun codice 3DS |
| `source/ui` | Schermate e disegno UI; nessun codice 3DS |
| `source` | Caricamento in background, salvataggi, audio ed entry point 3DS |
| `tests` | Test su PC |
| `tools` | Immagine di build, packaging, script per font e grafica |

## Uso dell'IA

L'IA è stata usata come supporto nello sviluppo di questo programma. Ogni modifica prodotta dall'IA è stata controllata e moderata manualmente.

## Licenza

Il codice è rilasciato sotto [licenza MIT](LICENSE). Font e librerie mantengono le rispettive licenze.

## Crediti

Compilato con devkitARM, libctru, libjpeg-turbo, libpng, zlib e libwebp. Font: Reggae One, PT Serif e PT Sans Narrow. Le relative licenze sono in [THIRD-PARTY.txt](THIRD-PARTY.txt).

MangaDS è un progetto homebrew non ufficiale e non è affiliato con Nintendo.
