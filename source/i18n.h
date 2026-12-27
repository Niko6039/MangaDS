#pragma once
// Compile-time internationalization for MangaDS (IT / EN / FR).
// Selected via -DMANGADS_LANG_IT (default), -DMANGADS_LANG_EN, or -DMANGADS_LANG_FR.
#include <string>

#if !defined(MANGADS_LANG_IT) && !defined(MANGADS_LANG_EN) && !defined(MANGADS_LANG_FR)
#define MANGADS_LANG_IT 1
#endif

#if defined(MANGADS_LANG_EN)
#define I18N_TR(it, en, fr) (en)
#elif defined(MANGADS_LANG_FR)
#define I18N_TR(it, en, fr) (fr)
#else
#define I18N_TR(it, en, fr) (it)
#endif

namespace i18n {

// ---- Common / Shared
inline constexpr const char* const kOn = I18N_TR("On", "On", "Oui");
inline constexpr const char* const kOff = I18N_TR("Off", "Off", "Non");
inline constexpr const char* const kOnLower = I18N_TR("on", "on", "oui");
inline constexpr const char* const kOffLower = I18N_TR("off", "off", "non");
inline constexpr const char* const kAuto = I18N_TR("Auto", "Auto", "Auto");
inline constexpr const char* const kCancel = I18N_TR("Annulla", "Cancel", "Annuler");
inline constexpr const char* const kCancelled = I18N_TR("Annullato", "Cancelled", "Annulé");
inline constexpr const char* const kSettings = I18N_TR("Impostazioni", "Settings", "Paramètres");
inline constexpr const char* const kExit = I18N_TR("Esci", "Exit", "Quitter");
inline constexpr const char* const kBack = I18N_TR("Indietro", "Back", "Retour");
inline constexpr const char* const kOptions = I18N_TR("Opzioni", "Options", "Options");
inline constexpr const char* const kConsolePrefix = I18N_TR("Console: ", "Console: ", "Console : ");
inline constexpr const char* const kSeasonPrefix = I18N_TR("Stagione: ", "Season: ", "Saison : ");
inline constexpr const char* const kBackToLibrary = I18N_TR("Torna alla libreria", "Back to library", "Retour à la bibliothèque");

// Singular / plural units
inline constexpr const char* const kBookOne = I18N_TR("libro", "book", "livre");
inline constexpr const char* const kBookMany = I18N_TR("libri", "books", "livres");
inline constexpr const char* const kPageOne = I18N_TR("pagina", "page", "page");
inline constexpr const char* const kPageMany = I18N_TR("pagine", "pages", "pages");
inline constexpr const char* const kVolumeOne = I18N_TR("volume", "volume", "tome");
inline constexpr const char* const kVolumeMany = I18N_TR("volumi", "volumes", "tomes");
inline constexpr const char* const kItemOne = I18N_TR("elemento", "item", "élément");
inline constexpr const char* const kItemMany = I18N_TR("elementi", "items", "éléments");
inline constexpr const char* const kMarkedBookOne = I18N_TR("libro segnato", "marked book", "livre marqué");
inline constexpr const char* const kMarkedBookMany = I18N_TR("libri segnati", "marked books", "livres marqués");
inline constexpr const char* const kShrunkBookOne = I18N_TR("libro ridotto", "book shrunk", "livre réduit");
inline constexpr const char* const kShrunkBookMany = I18N_TR("libri ridotti", "books shrunk", "livres réduits");

inline std::string pageOf(int page, int total) {
    return std::string(I18N_TR("Pagina ", "Page ", "Page ")) + std::to_string(page) +
           I18N_TR(" di ", " of ", " sur ") + std::to_string(total);
}

inline std::string bookOf(int book, int total) {
    return std::string(I18N_TR("Libro ", "Book ", "Livre ")) + std::to_string(book) +
           I18N_TR(" di ", " of ", " sur ") + std::to_string(total);
}

// ---- Seasons (home_art.cpp)
inline constexpr const char* const kSeasonWinter = I18N_TR("Inverno", "Winter", "Hiver");
inline constexpr const char* const kSeasonSpring = I18N_TR("Primavera", "Spring", "Printemps");
inline constexpr const char* const kSeasonSummer = I18N_TR("Estate", "Summer", "Été");
inline constexpr const char* const kSeasonAutumn = I18N_TR("Autunno", "Autumn", "Automne");

// ---- Home & PIN Gate (home_screen.cpp)
inline constexpr const char* const kPinKeyDel = I18N_TR("Canc", "Del", "Effacer");
inline constexpr const char* const kPinKeyExit = I18N_TR("Esci", "Exit", "Quitter");
inline constexpr const char* const kPinRetry = I18N_TR("Riprova", "Try again", "Réessayer");
inline constexpr const char* const kPinLocked = I18N_TR("Bloccato", "Locked", "Verrouillé");
inline constexpr const char* const kPinTitle = I18N_TR("Area protetta", "Protected area", "Zone protégée");
inline constexpr const char* const kPinSubtitle = I18N_TR("Inserisci il codice a 6 cifre", "Enter the 6-digit code", "Saisissez le code à 6 chiffres");
inline constexpr const char* const kPinWrong = I18N_TR("Codice errato - riprova", "Wrong code - try again", "Code incorrect - réessayez");
inline constexpr const char* const kPinDigitsSuffix = I18N_TR(" / 6 cifre", " / 6 digits", " / 6 chiffres");
inline constexpr const char* const kPinHint = I18N_TR("Tocca o A inserisce  \xc2\xb7  B annulla", "Tap or A to enter  \xc2\xb7  B cancel", "Touchez ou A valide  \xc2\xb7  B annuler");
inline constexpr const char* const kPinHeader = I18N_TR("Codice", "Code", "Code");
inline constexpr const char* const kPinFootOk = I18N_TR("Ok", "OK", "OK");
inline constexpr const char* const kPinFootDel = I18N_TR("Canc", "Del", "Eff.");

inline constexpr const char* const kHomeHeadExtraStore = I18N_TR("Store Extra  \xc2\xb7  nHentai & MW Adult", "Extra Store  \xc2\xb7  nHentai & MW Adult", "Boutique Extra  \xc2\xb7  nHentai & MW Adult");
inline constexpr const char* const kHomeHeadExtraLib = I18N_TR("Libreria Extra  \xc2\xb7  Area +18", "Extra Library  \xc2\xb7  18+ Space", "Bibliothèque Extra  \xc2\xb7  Zone +18");
inline constexpr const char* const kHomeHeadStore = I18N_TR("Store Wi-Fi", "Wi-Fi Store", "Boutique Wi-Fi");
inline constexpr const char* const kHomeHeadLib = I18N_TR("Libreria locale", "Local Library", "Bibliothèque locale");

inline constexpr const char* const kHomeDescExtraStore = I18N_TR(
    "Sfoglia nHentai e MangaWorldAdult con schede, filtri e copertine: "
    "usa il server PC o passa in automatico a nHentai diretto 3DS.",
    "Browse nHentai and MangaWorldAdult with tabs, filters and covers: "
    "uses PC server or switches automatically to direct 3DS nHentai.",
    "Parcourez nHentai et MangaWorldAdult avec onglets, filtres et couvertures : "
    "serveur PC ou nHentai direct 3DS.");
inline constexpr const char* const kHomeDescExtraLib = I18N_TR(
    "Apri i contenuti Extra salvati in /manga/nHentai sulla SD "
    "(gallerie nHentai e volumi MangaWorldAdult), separati dal resto.",
    "Open Extra content saved in /manga/nHentai on SD "
    "(nHentai galleries and MangaWorldAdult volumes), kept separate.",
    "Ouvrez vos contenus Extra dans /manga/nHentai sur SD "
    "(galeries nHentai et tomes MangaWorldAdult), séparés du reste.");
inline constexpr const char* const kHomeDescStore = I18N_TR(
    "Sfoglia manga installati (Tutti), PC (Locali), MangaWorld e "
    "MangaDex in italiano con copertine, generi e trame.",
    "Browse installed manga (All), PC (Local), English Sites and "
    "MangaDex with covers, genres and synopses.",
    "Parcourez les mangas installés (Tous), PC (Locaux), Sites FR et "
    "MangaDex avec couvertures, genres et résumés.");
inline constexpr const char* const kHomeDescLib = I18N_TR(
    "Apri subito i tuoi file .cbz salvati in /manga sulla scheda SD. "
    "Funziona completamente offline.",
    "Open your .cbz files saved in /manga on the SD card right away. "
    "Works completely offline.",
    "Ouvrez directement vos fichiers .cbz enregistrés dans /manga sur la carte SD. "
    "Fonctionne entièrement hors ligne.");

inline constexpr const char* const kHomeSwitchSpace = I18N_TR("L / R  Cambia spazio", "L / R  Switch space", "L / R  Changer d'espace");
inline constexpr const char* const kHomePressA = I18N_TR("Premi A \xc2\xbb", "Press A \xc2\xbb", "Appuyez A \xc2\xbb");
inline constexpr const char* const kHomeTap = I18N_TR("Tocca", "Tap", "Toucher");

inline constexpr const char* const kHomeCardStoreTitle = I18N_TR("Store", "Store", "Boutique");
inline constexpr const char* const kHomeCardLibTitle = I18N_TR("Libreria", "Library", "Collection");
inline constexpr const char* const kHomeCardLibSub1 = I18N_TR("I tuoi manga", "Your manga", "Vos mangas");
inline constexpr const char* const kHomeCardLibSub2 = I18N_TR(".cbz su SD", ".cbz on SD", ".cbz sur SD");
inline constexpr const char* const kHomeCardExtraStoreTitle = I18N_TR("Store Extra", "Extra Store", "Boutique Extra");
inline constexpr const char* const kHomeCardExtraStoreSub1 = I18N_TR("nHentai \xc2\xb7 MW Adult", "nHentai \xc2\xb7 MW Adult", "nHentai \xc2\xb7 MW Adult");
inline constexpr const char* const kHomeCardExtraStoreSub2 = I18N_TR("PC \xc2\xb7 Diretto 3DS", "PC \xc2\xb7 Direct 3DS", "PC \xc2\xb7 Direct 3DS");
inline constexpr const char* const kHomeCardExtraLibTitle = I18N_TR("Libreria Extra", "Extra Library", "Collection Extra");
inline constexpr const char* const kHomeCardExtraLibSub1 = I18N_TR("Contenuti Extra", "Extra content", "Contenus Extra");

// ---- Library & Settings (library_screen.cpp)
inline constexpr const char* const kLibTitle = I18N_TR("Libreria", "Library", "Bibliothèque");
inline constexpr const char* const kLibExtraTitle = I18N_TR("Libreria Extra", "Extra Library", "Bibliothèque Extra");
inline constexpr const char* const kLibRoot = I18N_TR("Libreria (radice)", "Library (root)", "Bibliothèque (racine)");
inline constexpr const char* const kLibExtraRoot = I18N_TR("Libreria Extra (radice)", "Extra Library (root)", "Bibliothèque Extra (racine)");
inline constexpr const char* const kLibMovedPrefix = I18N_TR("Spostati: ", "Moved: ", "Déplacés : ");
inline constexpr const char* const kLibFolderNamePrompt = I18N_TR("Nome cartella", "Folder name", "Nom du dossier");
inline constexpr const char* const kLibFolderCreated = I18N_TR("Cartella creata", "Folder created", "Dossier créé");
inline constexpr const char* const kLibNewNamePrompt = I18N_TR("Nuovo nome", "New name", "Nouveau nom");
inline constexpr const char* const kLibRenamed = I18N_TR("Rinominato", "Renamed", "Renommé");
inline constexpr const char* const kLibDeleteFolderNote = I18N_TR("Elimina la cartella e tutto il suo contenuto dalla SD.", "Deletes the folder and all its contents from the SD card.", "Supprime le dossier et tout son contenu de la carte SD.");
inline constexpr const char* const kLibDeleteFileNote = I18N_TR("L'eliminazione dalla SD è definitiva.", "Deleting from the SD card is permanent.", "La suppression de la carte SD est définitive.");
inline constexpr const char* const kLibDeleteAction = I18N_TR("Elimina", "Delete", "Supprimer");
inline constexpr const char* const kLibDeletedOne = I18N_TR("Eliminato", "Deleted", "Supprimé");
inline constexpr const char* const kLibDeletedPrefix = I18N_TR("Eliminati: ", "Deleted: ", "Supprimés : ");
inline constexpr const char* const kLibNewFolderRow = I18N_TR("+ Nuova cartella", "+ New folder", "+ Nouveau dossier");
inline constexpr const char* const kLibMovePrefix = I18N_TR("Sposta ", "Move ", "Déplacer ");
inline constexpr const char* const kLibFolderEmptyToast = I18N_TR("Questa cartella è vuota", "This folder is empty", "Ce dossier est vide");
inline constexpr const char* const kLibCustom = I18N_TR("Personalizzato", "Custom", "Personnalisé");
inline constexpr const char* const kLibShrinkTitle = I18N_TR("Riduci dimensioni", "Make smaller", "Réduire la taille");
inline constexpr const char* const kLibShrinkNoteFallback = I18N_TR("Da leggero a massimo.", "From light to maximum.", "De léger à maximum.");
inline constexpr const char* const kLibPageWidth = I18N_TR("Larghezza pagina", "Page width", "Largeur page");
inline constexpr const char* const kLibOriginal = I18N_TR("Originale", "Original", "Originale");
inline constexpr const char* const kLibImageQuality = I18N_TR("Qualità immagine", "Image quality", "Qualité d'image");
inline constexpr const char* const kLibColorPages = I18N_TR("Pagine a colori", "Color pages", "Pages couleur");
inline constexpr const char* const kLibBlackWhite = I18N_TR("Bianco e nero", "Black & white", "Noir et blanc");
inline constexpr const char* const kLibKeepColor = I18N_TR("Mantieni colori", "Keep color", "Garder couleur");
inline constexpr const char* const kLibStart = I18N_TR("Avvia", "Start", "Démarrer");
inline constexpr const char* const kLibKeepOriginalsTitle = I18N_TR("Tenere gli originali?", "Keep originals?", "Garder les originaux ?");
inline constexpr const char* const kLibKeepOriginalsNote = I18N_TR(
    "Sostituire elimina ogni originale dalla SD dopo il controllo della copia ridotta.",
    "Replacing deletes each original from the SD card after verifying the smaller copy.",
    "Remplacer supprime chaque original de la SD après contrôle de la copie réduite.");
inline constexpr const char* const kLibKeepBoth = I18N_TR("Tieni entrambi", "Keep both", "Garder les deux");
inline constexpr const char* const kLibReplaceOriginals = I18N_TR("Sostituisci originali", "Replace originals", "Remplacer originaux");
inline constexpr const char* const kLibOpen = I18N_TR("Apri", "Open", "Ouvrir");
inline constexpr const char* const kLibRename = I18N_TR("Rinomina", "Rename", "Renommer");
inline constexpr const char* const kLibMoveToFolder = I18N_TR("Sposta in cartella", "Move to folder", "Déplacer vers dossier");
inline constexpr const char* const kLibClearSelection = I18N_TR("Deseleziona tutto", "Clear selection", "Tout désélectionner");
inline constexpr const char* const kLibEmptyExtraTitle = I18N_TR("Libreria Extra vuota", "Extra Library empty", "Bibliothèque Extra vide");
inline constexpr const char* const kLibEmptyTitle = I18N_TR("Nessun manga", "No manga yet", "Aucun manga");
inline constexpr const char* const kLibEmptyFolderTitle = I18N_TR("Cartella vuota", "Empty folder", "Dossier vide");
inline constexpr const char* const kLibEmptyExtraMsg = I18N_TR(
    "Scarica gallerie da Store Extra (pagina Manga Extra) oppure copia i .cbz in /manga/nHentai.",
    "Download galleries from Extra Store (Manga Extra page) or copy .cbz files into /manga/nHentai.",
    "Téléchargez des galeries depuis Boutique Extra (page Manga Extra) ou copiez des .cbz dans /manga/nHentai.");
inline constexpr const char* const kLibEmptyRootMsg = I18N_TR(
    "Copia i file .cbz nella cartella /manga della tua SD, poi riapri MangaDS.",
    "Copy .cbz files into the /manga folder on your SD card, then reopen MangaDS.",
    "Copiez vos fichiers .cbz dans le dossier /manga de la carte SD, puis rouvrez MangaDS.");
inline constexpr const char* const kLibEmptySubMsg = I18N_TR(
    "Torna indietro, seleziona i libri con Y e premi X per spostarli qui.",
    "Go back, mark books with Y and press X to move them here.",
    "Revenez en arrière, marquez des livres avec Y et appuyez sur X pour les déplacer ici.");
inline constexpr const char* const kLibNoBooks = I18N_TR("Nessun libro", "No books", "Aucun livre");
inline constexpr const char* const kLibAuthorPrefix = I18N_TR("Autore: ", "Author: ", "Auteur : ");
inline constexpr const char* const kLibCountingPages = I18N_TR("Conteggio pagine...", "Counting pages...", "Comptage pages...");
inline constexpr const char* const kLibShrunkCopy = I18N_TR("Versione ridotta", "Smaller copy", "Version réduite");
inline constexpr const char* const kLibUnreadable = I18N_TR("Impossibile leggere il file", "Unable to read file", "Impossible de lire le fichier");
inline constexpr const char* const kLibCompleted = I18N_TR("Completato", "Finished", "Terminé");
inline constexpr const char* const kLibNotStarted = I18N_TR("Non iniziato", "Not started", "Non commencé");
inline constexpr const char* const kLibMarkedOne = I18N_TR(" segnato", " marked", " marqué");
inline constexpr const char* const kLibMarkedMany = I18N_TR(" segnati", " marked", " marqués");
inline constexpr const char* const kLibFootNewFolder = I18N_TR("Cart.+", "New+", "Doss.+");
inline constexpr const char* const kLibFootSettings = I18N_TR("Impost.", "Settings", "Param.");

inline std::string deleteQuestion(const std::string& title) {
    return std::string(I18N_TR("Eliminare ", "Delete ", "Supprimer ")) + title + I18N_TR("?", "?", " ?");
}

inline std::string shrinkEstimateNote(const std::string& size) {
    return std::string(I18N_TR("Ora ", "Now ", "Actuellement ")) + size +
           I18N_TR(". Le misure qui sotto sono stime.", ". Sizes below are estimates.", ". Tailles estimées ci-dessous.");
}

// Settings rows
inline constexpr const char* const kSetModePerf = I18N_TR("Prestazioni", "Performance", "Performances");
inline constexpr const char* const kSetModeStd = I18N_TR("Standard", "Standard", "Standard");
inline constexpr const char* const kSetAutoPrefix = I18N_TR("Auto: ", "Auto: ", "Auto : ");
inline constexpr const char* const kSetNotOn2DS = I18N_TR("Non su 2DS", "Not on 2DS", "Pas sur 2DS");
inline constexpr const char* const kSetStdOnly = I18N_TR("Solo modo Standard", "Standard mode only", "Mode Standard seul.");
inline constexpr const char* const kSetTheme = I18N_TR("Tema", "Theme", "Thème");
inline constexpr const char* const kSetThemeLight = I18N_TR("Chiaro", "Light", "Clair");
inline constexpr const char* const kSetThemeDark = I18N_TR("Scuro", "Dark", "Sombre");
inline constexpr const char* const kSetAnimations = I18N_TR("Animazioni", "Animations", "Animations");
inline constexpr const char* const kSetNextPage = I18N_TR("Pagina successiva", "Next page", "Page suivante");
inline constexpr const char* const kSetRight = I18N_TR("Destra", "Right", "Droite");
inline constexpr const char* const kSetLeftManga = I18N_TR("Sinistra (manga)", "Left (manga)", "Gauche (manga)");
inline constexpr const char* const kSetMusic = I18N_TR("Musica", "Music", "Musique");
inline constexpr const char* const kSetSounds = I18N_TR("Suoni", "Sounds", "Sons");
inline constexpr const char* const kSetMode = I18N_TR("Modalità", "Mode", "Mode");
inline constexpr const char* const kSetTopScreen = I18N_TR("Schermo superiore", "Top screen", "Écran supérieur");
inline constexpr const char* const kSetStoreSeason = I18N_TR("Stagione Store", "Store season", "Saison Boutique");
inline constexpr const char* const kSetPanels = I18N_TR("Panels", "Panels", "Vignettes");
inline constexpr const char* const kSetExitApp = I18N_TR("Esci da MangaDS", "Exit MangaDS", "Quitter MangaDS");

// Panel settings rows
inline constexpr const char* const kPanelSetNote = I18N_TR(
    "Attiva Contorni vignette per vedere i tagli",
    "Enable Panel outlines to see cuts",
    "Activez Contours vignettes pour voir les coupes");
inline constexpr const char* const kPanelDrag = I18N_TR("Trascina pannelli", "Panel drag", "Glisser vignettes");
inline constexpr const char* const kPanelDragFrame = I18N_TR("Sposta riquadro", "Move frame", "Dépl. cadre");
inline constexpr const char* const kPanelDragPage = I18N_TR("Sposta pagina", "Move page", "Dépl. page");
inline constexpr const char* const kPanelSens = I18N_TR("Sensibilità tagli", "Cut sensitivity", "Sensibilité coupe");
inline constexpr const char* const kPanelSensStrict = I18N_TR("Rigida (1 px)", "Strict (1 px)", "Stricte (1 px)");
inline constexpr const char* const kPanelSensMed = I18N_TR("Media (0.8%)", "Medium (0.8%)", "Moyenne (0.8%)");
inline constexpr const char* const kPanelSensLoose = I18N_TR("Tollerante (2.2%)", "Loose (2.2%)", "Souple (2.2%)");
inline constexpr const char* const kPanelBleed = I18N_TR("Taglio nuvolette", "Bubble trim", "Coupe bulles");
inline constexpr const char* const kPanelBleedLight = I18N_TR("Leggero (65%)", "Light (65%)", "Léger (65%)");
inline constexpr const char* const kPanelBleedMed = I18N_TR("Medio (50%)", "Medium (50%)", "Moyen (50%)");
inline constexpr const char* const kPanelBleedStrong = I18N_TR("Forte (38%)", "Strong (38%)", "Fort (38%)");
inline constexpr const char* const kPanelPaper = I18N_TR("Sfondo margini", "Margin paper", "Fond marges");
inline constexpr const char* const kPanelPaperWhite = I18N_TR("Bianco", "White", "Blanc");
inline constexpr const char* const kPanelPaperBlack = I18N_TR("Nero", "Black", "Noir");
inline constexpr const char* const kPanelGap = I18N_TR("Spazio minimo", "Minimum gap", "Écart minimum");
inline constexpr const char* const kPanelGapNarrow = I18N_TR("Stretto (2 px)", "Narrow (2 px)", "Étroit (2 px)");
inline constexpr const char* const kPanelGapNormal = I18N_TR("Normale (3 px)", "Normal (3 px)", "Normal (3 px)");
inline constexpr const char* const kPanelGapWide = I18N_TR("Largo (5 px)", "Wide (5 px)", "Large (5 px)");
inline constexpr const char* const kPanelZoomStops = I18N_TR("Tappe in zoom", "Zoom stops", "Étapes de zoom");
inline constexpr const char* const kPanelZoomStopsAuto = I18N_TR("Auto (X/A)", "Auto (X/A)", "Auto (X/A)");
inline constexpr const char* const kPanelZoomStopsSingle = I18N_TR("Singola", "Single", "Unique");
inline constexpr const char* const kPanelMaxZoom = I18N_TR("Zoom massimo", "Max zoom", "Zoom maximum");
inline constexpr const char* const kPanelZoomLow = I18N_TR("Basso (1.8x)", "Low (1.8x)", "Bas (1.8x)");
inline constexpr const char* const kPanelZoomNorm = I18N_TR("Normale (2.2x)", "Normal (2.2x)", "Normal (2.2x)");
inline constexpr const char* const kPanelZoomHigh = I18N_TR("Alto (3.0x)", "High (3.0x)", "Haut (3.0x)");
inline constexpr const char* const kPanelZoomExtra = I18N_TR("Extra (4.0x)", "Extra (4.0x)", "Extra (4.0x)");
inline constexpr const char* const kPanelZoomMax = I18N_TR("Max (5.0x)", "Max (5.0x)", "Max (5.0x)");
inline constexpr const char* const kPanelRes = I18N_TR("Risoluzione", "Resolution", "Résolution");
inline constexpr const char* const kPanelResStd640 = I18N_TR("Standard (640 px)", "Standard (640 px)", "Standard (640 px)");
inline constexpr const char* const kPanelResStd800 = I18N_TR("Standard (800 px)", "Standard (800 px)", "Standard (800 px)");
inline constexpr const char* const kPanelResHigh960 = I18N_TR("Alta (960 px)", "High (960 px)", "Haute (960 px)");
inline constexpr const char* const kPanelResHigh1200 = I18N_TR("Alta (1200 px)", "High (1200 px)", "Haute (1200 px)");
inline constexpr const char* const kPanelResUltra1200 = I18N_TR("Ultra (1200 px)", "Ultra (1200 px)", "Ultra (1200 px)");
inline constexpr const char* const kPanelResUltra1600 = I18N_TR("Ultra (1600 px)", "Ultra (1600 px)", "Ultra (1600 px)");
inline constexpr const char* const kPanelOutlines = I18N_TR("Contorni vignette", "Panel outlines", "Contours vignettes");

// ---- Reader (reader_screen.cpp)
inline constexpr const char* const kViewBig = I18N_TR("Pagina intera", "Full page", "Pleine page");
inline constexpr const char* const kViewBook = I18N_TR("Libro", "Book", "Livre");
inline constexpr const char* const kViewPanels = I18N_TR("Pannelli", "Panels", "Vignettes");
inline constexpr const char* const kViewScroll = I18N_TR("Scorrimento", "Scroll", "Défilement");

inline constexpr const char* const kReaderTip0 = I18N_TR("Y  vista     X  zoom     START  menu", "Y  view     X  zoom     START  menu", "Y  vue     X  zoom     START  menu");
inline constexpr const char* const kReaderTip1 = I18N_TR("Tieni il pennino su un fumetto per ingrandirlo", "Hold the stylus on a speech bubble to zoom in", "Maintenez le stylet sur une bulle pour zoomer");
inline constexpr const char* const kReaderToastBook = I18N_TR("Libro: ruota il 3DS in senso orario", "Book: turn the 3DS clockwise", "Livre : tournez la 3DS dans le sens horaire");
inline constexpr const char* const kReaderToastScroll = I18N_TR("Scorrimento: scorri verso il basso", "Scroll: scroll downward", "Défilement : faites défiler vers le bas");
inline constexpr const char* const kReaderToastLongStrip = I18N_TR("Striscia lunga: aperta in Scorrimento", "Long strip: opened in Scroll view", "Bande longue : ouverte en Défilement");
inline constexpr const char* const kReaderMenuView = I18N_TR("Vista", "View", "Vue");
inline constexpr const char* const kReaderMenuGoToPage = I18N_TR("Vai a pagina", "Go to page", "Aller à la page");
inline constexpr const char* const kReaderMenuShiftPairs = I18N_TR("Sfasa coppie di una pagina", "Shift page pairs by one", "Décaler les paires d'une page");
inline constexpr const char* const kReaderMenuPageDetails = I18N_TR("Dettagli pagina", "Page details", "Détails de la page");
inline constexpr const char* const kReaderSkipPageHint = I18N_TR("Cambia pagina per saltarla", "Turn the page to skip it", "Tournez la page pour la passer");
inline constexpr const char* const kReaderLabelPage = I18N_TR("Pagina", "Page", "Page");
inline constexpr const char* const kReaderLabelPanel = I18N_TR("Pannello", "Panel", "Vignette");
inline constexpr const char* const kReaderCenter = I18N_TR("Centra", "Center", "Centrer");
inline constexpr const char* const kReaderTap = I18N_TR("TAP", "TAP", "TAP");
inline constexpr const char* const kReaderCannotOpen = I18N_TR("Impossibile aprire il libro", "Cannot open book", "Impossible d'ouvrir");
inline constexpr const char* const kReaderPressAnyBack = I18N_TR("Premi un tasto per tornare indietro", "Press any button to go back", "Appuyez sur un bouton pour revenir");
inline constexpr const char* const kReaderZooming = I18N_TR("Ingrandimento\xe2\x80\xa6", "Zooming\xe2\x80\xa6", "Zoom\xe2\x80\xa6");
inline constexpr const char* const kReaderLoading = I18N_TR("Caricamento\xe2\x80\xa6", "Loading\xe2\x80\xa6", "Chargement\xe2\x80\xa6");
inline constexpr const char* const kReaderPairing = I18N_TR("Abbinamento pagine\xe2\x80\xa6", "Pairing pages\xe2\x80\xa6", "Appairage des pages\xe2\x80\xa6");
inline constexpr const char* const kReaderHudLine1Fmt = I18N_TR("Pag. %d di %d    %s %dx%d    %d KB", "Page %d of %d    %s %dx%d    %d KB", "Page %d/%d    %s %dx%d    %d KB");
inline constexpr const char* const kReaderHudLine2Fmt = I18N_TR("Lett. %d ms    Dec. %d ms    800px %s", "Read %d ms    Dec. %d ms    800px %s", "Lect. %d ms    Déc. %d ms    800px %s");
inline constexpr const char* const kReaderResPrefix = I18N_TR("Risoluzione: ", "Resolution: ", "Résolution : ");

inline std::string cannotShowPage(int page, const std::string& detail) {
#if defined(MANGADS_LANG_FR)
    return "Page " + std::to_string(page) + " illisible\n" + detail;
#elif defined(MANGADS_LANG_EN)
    return "Cannot show page " + std::to_string(page) + "\n" + detail;
#else
    return "Impossibile mostrare pagina " + std::to_string(page) + "\n" + detail;
#endif
}

inline std::string pageRangePrompt(int total) {
    return std::string(I18N_TR("Pagina da 1 a ", "Page 1 to ", "Page de 1 à ")) + std::to_string(total);
}

inline std::string loadingPage(int page) {
    return std::string(I18N_TR("Carico pagina ", "Loading page ", "Chargement page ")) + std::to_string(page);
}

// ---- Shrink Screen & Core (shrink_screen.cpp, core/shrink.cpp)
inline constexpr const char* const kShrinkStopping = I18N_TR("Arresto in corso", "Stopping", "Arrêt en cours");
inline constexpr const char* const kShrinkRunning = I18N_TR("Riduzione in corso", "Shrinking", "Réduction en cours");
inline constexpr const char* const kShrinkOpening = I18N_TR("Apertura\xe2\x80\xa6", "Opening\xe2\x80\xa6", "Ouverture\xe2\x80\xa6");
inline constexpr const char* const kShrinkChecking = I18N_TR("Controllo del nuovo file\xe2\x80\xa6", "Checking new file\xe2\x80\xa6", "Vérification du fichier\xe2\x80\xa6");
inline constexpr const char* const kShrinkKeepOpenNote = I18N_TR(
    "Tieni il 3DS aperto e carico. Fermando, il libro corrente resta intatto.",
    "Keep the 3DS open and charged. Stopping leaves the current book untouched.",
    "Gardez la 3DS ouverte et chargée. En arrêtant, le livre en cours reste intact.");
inline constexpr const char* const kShrinkStopBtn = I18N_TR("Ferma", "Stop", "Arrêter");
inline constexpr const char* const kShrinkNoChanges = I18N_TR("Nessuna modifica", "No changes", "Aucune modification");
inline constexpr const char* const kShrinkOriginalsKept = I18N_TR("Gli originali sono ancora sulla SD", "Originals are still on the SD card", "Les originaux sont toujours sur la SD");

inline std::string shrinkBeforeAfter(const std::string& before, const std::string& after) {
    return before + I18N_TR(" ora è ", " is now ", " réduit à ") + after;
}

inline std::string shrinkFreedOnSd(const std::string& saved) {
#if defined(MANGADS_LANG_FR)
    return saved + " libérés sur la SD";
#elif defined(MANGADS_LANG_EN)
    return "Freed " + saved + " on SD";
#else
    return "Liberati " + saved + " sulla SD";
#endif
}

inline std::string shrinkAndMore(int left) {
#if defined(MANGADS_LANG_FR)
    return "et " + std::to_string(left) + " autres";
#elif defined(MANGADS_LANG_EN)
    return "and " + std::to_string(left) + " more";
#else
    return "e altri " + std::to_string(left);
#endif
}

inline constexpr const char* const kShrinkLvlLossless = I18N_TR("Senza perdita di qualità", "Lossless", "Sans perte de qualité");
inline constexpr const char* const kShrinkLvlSharp = I18N_TR("Nitido", "Sharp", "Net");
inline constexpr const char* const kShrinkLvlGood = I18N_TR("Buono", "Good", "Bon");
inline constexpr const char* const kShrinkLvlBalanced = I18N_TR("Bilanciato", "Balanced", "Équilibré");
inline constexpr const char* const kShrinkLvlSmall = I18N_TR("Piccolo", "Small", "Petit");
inline constexpr const char* const kShrinkLvlTiny = I18N_TR("Minimo", "Tiny", "Minimal");

inline constexpr const char* const kErrSdWrite = I18N_TR("Impossibile scrivere sulla SD", "Cannot write to SD", "Impossible d'écrire sur la SD");
inline constexpr const char* const kErrStopped = I18N_TR("Fermato", "Stopped", "Arrêté");
inline constexpr const char* const kErrAlreadyShrunk = I18N_TR("Già ridotto", "Already small", "Déjà réduit");
inline constexpr const char* const kErrNoFreeSpace = I18N_TR("Spazio libero insufficiente", "Not enough free space", "Espace libre insuffisant");
inline constexpr const char* const kErrCopyExists = I18N_TR("Questa copia esiste già", "This copy already exists", "Cette copie existe déjà");
inline constexpr const char* const kErrNoSpaceSaved = I18N_TR("Nessuno spazio risparmiato", "No space saved", "Aucun espace gagné");
inline constexpr const char* const kErrCheckNewFile = I18N_TR("Controllo del nuovo file non riuscito", "Verification of new file failed", "Échec de vérification du fichier");
inline constexpr const char* const kErrReplaceOrig = I18N_TR("Impossibile sostituire l'originale", "Cannot replace original", "Impossible de remplacer l'original");
inline constexpr const char* const kErrSaveCopy = I18N_TR("Impossibile salvare la copia ridotta", "Cannot save smaller copy", "Impossible d'enregistrer la copie");

inline std::string errPageDamagedAt(size_t page) {
#if defined(MANGADS_LANG_FR)
    return "La page " + std::to_string(page) + " est endommagée";
#elif defined(MANGADS_LANG_EN)
    return "Page " + std::to_string(page) + " is damaged";
#else
    return "La pagina " + std::to_string(page) + " è danneggiata";
#endif
}

// ---- Store (store_screen.cpp)
inline constexpr const char* const kStoreTabAll = I18N_TR("Tutti", "All", "Tous");
inline constexpr const char* const kStoreTabSd = "SD";
inline constexpr const char* const kStoreTabLocalized = I18N_TR("MangaWorld", "EN Sites", "Sites FR");
inline constexpr const char* const kStoreLangCode = I18N_TR("it", "en", "fr");
inline constexpr const char* const kStoreSwitchSource = I18N_TR("Server attivo: ", "Active source: ", "Source active : ");
inline constexpr const char* const kStoreChooseSourceTitle = I18N_TR("Server Store abilitati", "Enabled Store servers", "Serveurs actifs");
inline constexpr const char* const kStoreChooseSourceNote = I18N_TR("Sorgenti attive dal PC Builder.", "Sources enabled in PC Builder.", "Sources activées dans le PC Builder.");
inline constexpr const char* const kStorePasswordMenu = I18N_TR("Password Store: ", "Store password: ", "Mot de passe : ");
inline constexpr const char* const kStorePasswordPrompt = I18N_TR("Password Store PC", "PC Store password", "Mot de passe Store PC");
inline constexpr const char* const kStorePasswordEmpty = I18N_TR("nessuna", "none", "aucun");
inline constexpr const char* const kStorePasswordSet = I18N_TR("attiva", "active", "actif");
inline constexpr const char* const kStorePasswordSaved = I18N_TR("Password Store aggiornata", "Store password updated", "Mot de passe mis à jour");
inline constexpr const char* const kStorePasswordRequired = I18N_TR("Password Store richiesta (401)", "Store password required (401)", "Mot de passe requis (401)");
inline constexpr const char* const kStoreFindingPc = I18N_TR("Cerco PC...", "Finding PC...", "Recherche PC...");
inline constexpr const char* const kStoreConnectingPc = I18N_TR("Connessione PC...", "Connecting PC...", "Connexion PC...");
inline constexpr const char* const kStoreConnectingSrv = I18N_TR("Connessione server...", "Connecting server...", "Connexion serveur...");
inline constexpr const char* const kStorePcOnly3ds = I18N_TR("Store Wi-Fi disponibile solo su 3DS", "Wi-Fi Store available only on 3DS", "Boutique Wi-Fi disponible sur 3DS seul.");
inline constexpr const char* const kStorePcBuild = I18N_TR("Build PC", "PC build", "Build PC");
inline constexpr const char* const kStoreNoServer = I18N_TR("Nessun server configurato", "No server configured", "Aucun serveur configuré");
inline constexpr const char* const kStoreUnrecognizedResp = I18N_TR("Risposta server non riconosciuta", "Unrecognized server response", "Réponse du serveur non reconnue");
inline constexpr const char* const kStoreOffline = I18N_TR("Offline", "Offline", "Hors ligne");
inline constexpr const char* const kStorePcNotFound = I18N_TR("Server PC non trovato sulla rete Wi-Fi", "PC server not found on Wi-Fi network", "Serveur PC introuvable sur le Wi-Fi");
inline constexpr const char* const kStoreDetailsUnavail = I18N_TR("Dettagli non disponibili", "Details unavailable", "Détails indisponibles");
inline constexpr const char* const kStoreFinalizeFail = I18N_TR("Impossibile finalizzare il file", "Cannot finalize file", "Impossible de finaliser le fichier");
inline constexpr const char* const kStoreDownloadedPrefix = I18N_TR("Scaricato: ", "Downloaded: ", "Téléchargé : ");
inline constexpr const char* const kStorePrepTimeout = I18N_TR("Timeout preparazione sul PC", "PC preparation timeout", "Délai de préparation PC dépassé");
inline constexpr const char* const kStorePrepError = I18N_TR("Errore preparazione sul PC", "PC preparation error", "Erreur de préparation sur le PC");
inline constexpr const char* const kStoreDlCancelled = I18N_TR("Download annullato", "Download cancelled", "Téléchargement annulé");
inline constexpr const char* const kStoreNhPcOnly = I18N_TR("Solo PC", "PC only", "PC seul");
inline constexpr const char* const kStoreNhDirectOnly = I18N_TR("Solo Diretto 3DS", "Direct 3DS only", "Direct 3DS seul");
inline constexpr const char* const kStoreNhAuto = I18N_TR("Auto (PC->3DS)", "Auto (PC->3DS)", "Auto (PC->3DS)");
inline constexpr const char* const kStoreNhPcActive = I18N_TR("Modalità PC attiva", "PC mode active", "Mode PC actif");
inline constexpr const char* const kStoreNhSwitchDirect = I18N_TR("Passo a Diretto 3DS", "Switched to Direct 3DS", "Passage en Direct 3DS");
inline constexpr const char* const kStoreModePrefix = I18N_TR("Modalità: ", "Mode: ", "Mode : ");
inline constexpr const char* const kStoreFindingPcWifi = I18N_TR("Cerco PC su Wi-Fi...", "Finding PC on Wi-Fi...", "Recherche PC Wi-Fi...");
inline constexpr const char* const kStoreEmpty = I18N_TR("Vuota", "Empty", "Vide");
inline constexpr const char* const kStoreInstalledSuffix = I18N_TR(" installati", " installed", " installés");
inline constexpr const char* const kStoreLoadingCatalog = I18N_TR("Carico catalogo...", "Loading catalog...", "Chargement...");
inline constexpr const char* const kStoreSearchingPrefix = I18N_TR("Cerco: ", "Searching: ", "Recherche : ");
inline constexpr const char* const kStoreLoadingVols = I18N_TR("Carico volumi...", "Loading volumes...", "Chargement tomes...");
inline constexpr const char* const kStoreAlreadyQueued = I18N_TR("Già in download o in coda", "Already downloading or queued", "Déjà en cours ou en file");
inline constexpr const char* const kStoreDlStartedPrefix = I18N_TR("Download avviato: ", "Download started: ", "Téléchargement lancé : ");
inline constexpr const char* const kStoreDlOnly3ds = I18N_TR("Download disponibile solo su 3DS", "Download available only on 3DS", "Téléchargement sur 3DS uniquement");
inline constexpr const char* const kStoreSearchPrompt = I18N_TR("Cerca manga", "Search manga", "Rechercher un manga");
inline constexpr const char* const kStoreIpPrompt = I18N_TR("IP PC (es. 192.168.1.10:8787)", "PC IP (e.g. 192.168.1.10:8787)", "IP PC (ex. 192.168.1.10:8787)");
inline constexpr const char* const kStoreDirectNote = I18N_TR("Diretto HTTPS + DoH (senza PC)", "Direct HTTPS + DoH (no PC)", "Direct HTTPS + DoH (sans PC)");
inline constexpr const char* const kStoreConnectedToPrefix = I18N_TR("Connesso a ", "Connected to ", "Connecté à ");
inline constexpr const char* const kStoreStartServerHint = I18N_TR("Avvia store_server\\avvia_store.bat sul PC", "Run store_server\\avvia_store.bat on PC", "Lancez store_server\\avvia_store.bat sur PC");
inline constexpr const char* const kStoreCancelDl = I18N_TR("Annulla download", "Cancel download", "Annuler téléchargement");
inline constexpr const char* const kStoreDetectPcWifi = I18N_TR("Rileva PC su Wi-Fi", "Find PC on Wi-Fi", "Détecter PC sur Wi-Fi");
inline constexpr const char* const kStoreEnterIpPort = I18N_TR("Inserisci IP:porta", "Enter IP:port", "Saisir IP:port");
inline constexpr const char* const kStoreReloadCatalog = I18N_TR("Ricarica catalogo", "Reload catalog", "Recharger catalogue");
inline constexpr const char* const kStoreExtraSheetTitle = I18N_TR("Store Extra", "Extra Store", "Boutique Extra");
inline constexpr const char* const kStoreServerSheetTitle = I18N_TR("Server Store", "Store Server", "Serveur Boutique");
inline constexpr const char* const kStoreDlInProgressTitle = I18N_TR("Download in corso", "Download in progress", "Téléchargement en cours");
inline constexpr const char* const kStoreDlLeaveNote = I18N_TR("Uscire dallo Store annulla i download attivi.", "Leaving the Store cancels active downloads.", "Quitter la Boutique annule les téléchargements actifs.");
inline constexpr const char* const kStoreExitCancel = I18N_TR("Esci e annulla", "Exit and cancel", "Quitter et annuler");
inline constexpr const char* const kStoreStay = I18N_TR("Resta nello Store", "Stay in Store", "Rester");
inline constexpr const char* const kStoreExistsOnSdNote = I18N_TR("File già presente sulla SD.", "File already exists on SD.", "Fichier déjà présent sur la SD.");
inline constexpr const char* const kStoreRedownload = I18N_TR("Riscarica e sovrascrivi", "Redownload and overwrite", "Retélécharger et écraser");
inline constexpr const char* const kStoreReadLocal = I18N_TR("Leggi (su SD)", "Read (on SD)", "Lire (sur SD)");
inline constexpr const char* const kStoreSdChecking = I18N_TR("Controllo sorgente...", "Checking source...", "Vérif. source...");
inline constexpr const char* const kStoreSdCheckNotFound = I18N_TR("Sorgente o altri volumi non trovati sul server.", "Source or other volumes not found on server.", "Source ou autres tomes introuvables.");
inline constexpr const char* const kStoreSdCheckOfflineNoSrc = I18N_TR("PC Store offline. Connettiti al PC per controllare altri volumi.", "PC Store offline. Connect to PC to check other volumes.", "PC Store hors ligne. Connectez-vous au PC pour vérifier.");
inline constexpr const char* const kStoreConnectedPcPrefix = I18N_TR("Connesso al PC: ", "Connected to PC: ", "Connecté au PC : ");
inline constexpr const char* const kStorePcOfflineDirect = I18N_TR("PC offline \xc2\xb7 Uso Diretto 3DS", "PC offline \xc2\xb7 Using Direct 3DS", "PC hors ligne \xc2\xb7 Mode Direct 3DS");
inline constexpr const char* const kStorePcOffline = I18N_TR("PC offline", "PC offline", "PC hors ligne");
inline constexpr const char* const kStoreDirectTag = I18N_TR("Diretto", "Direct", "Direct");
inline constexpr const char* const kStorePcDroppedDirect = I18N_TR("PC caduto \xc2\xb7 Passo a Diretto 3DS", "PC lost \xc2\xb7 Switching to Direct 3DS", "PC perdu \xc2\xb7 Passage en Direct 3DS");
inline constexpr const char* const kStoreUpstreamBusy = I18N_TR("Sorgente occupata (429), riprova tra poco.", "Source busy (429), try again soon.", "Source occup\xc3\xa9e (429), r\xc3\xa9essayez bient\xc3\xb4t.");
inline constexpr const char* const kErrNhBusy429 = I18N_TR("nHentai occupato (HTTP 429), riprova tra poco.", "nHentai busy (HTTP 429), try again.", "nHentai occup\xc3\xa9 (HTTP 429), r\xc3\xa9essayez.");
inline constexpr const char* const kStoreError = I18N_TR("Errore", "Error", "Erreur");
inline constexpr const char* const kStoreLoadError = I18N_TR("Errore caricamento", "Load error", "Erreur chargement");
inline constexpr const char* const kStoreHeadMore = I18N_TR("Altri manga", "More manga", "Plus de mangas");
inline constexpr const char* const kStoreHeadExtra = I18N_TR("Store Extra", "Extra Store", "Boutique Extra");
inline constexpr const char* const kStoreHeadEmpty = I18N_TR("Store vuoto", "Empty store", "Boutique vide");
inline constexpr const char* const kStoreHeadWifi = I18N_TR("Store Wi-Fi", "Wi-Fi Store", "Boutique Wi-Fi");
inline constexpr const char* const kStoreRetryHintSuffix = I18N_TR(" \xe2\x80\x94 Premi Y per riprovare.", " \xe2\x80\x94 Press Y to retry.", " \xe2\x80\x94 Appuyez sur Y pour réessayer.");
inline constexpr const char* const kStoreServerHintSuffix = I18N_TR(" \xe2\x80\x94 Avvia avvia_store.bat sul PC e premi Y.", " \xe2\x80\x94 Run avvia_store.bat on PC and press Y.", " \xe2\x80\x94 Lancez avvia_store.bat sur PC puis Y.");
inline constexpr const char* const kStoreRemoteHintSuffix = I18N_TR(" \xe2\x80\x94 Premi Y per riprovare o controlla Wi-Fi / URL.", " \xe2\x80\x94 Press Y to retry or check Wi-Fi / URL.", " \xe2\x80\x94 Appuyez sur Y pour r\xc3\xa9essayer ou v\xc3\xa9rifiez Wi-Fi / URL.");
inline constexpr const char* const kStoreNhConnectingMsg = I18N_TR("Connessione diretta a nHentai tramite DoH in corso...", "Connecting directly to nHentai via DoH...", "Connexion directe à nHentai via DoH...");
inline constexpr const char* const kStoreSearchOrFilterMsg = I18N_TR("Premi X per cercare un manga o cambia filtro con L/R.", "Press X to search manga or switch filter with L/R.", "Appuyez sur X pour chercher ou changez de filtre avec L/R.");
inline constexpr const char* const kStoreSearchingPcMsg = I18N_TR("Ricerca del server PC sulla rete Wi-Fi in corso...", "Searching for PC server on Wi-Fi network...", "Recherche du serveur PC sur le Wi-Fi...");
inline constexpr const char* const kStoreConnectingSrvMsg = I18N_TR("Connessione al server Store online in corso...", "Connecting to online Store server...", "Connexion au serveur Store en ligne...");
inline constexpr const char* const kStoreNoDesc = I18N_TR("Nessuna descrizione disponibile.", "No description available.", "Aucune description disponible.");
inline constexpr const char* const kStoreDlBarPagePrefix = I18N_TR("Pag. ", "P. ", "P. ");
inline constexpr const char* const kStoreDlBarFallback = I18N_TR("Download", "Download", "Téléch.");
inline constexpr const char* const kStoreHeaderSd = I18N_TR("Store \xc2\xb7 SD", "Store \xc2\xb7 SD", "Boutique \xc2\xb7 SD");
inline constexpr const char* const kStoreHeaderExtraSd = I18N_TR("Store Extra \xc2\xb7 SD", "Extra Store \xc2\xb7 SD", "Boutique Extra \xc2\xb7 SD");
inline constexpr const char* const kStoreBackCatalog = I18N_TR("B  Catalogo", "B  Catalog", "B  Catalogue");
inline constexpr const char* const kStoreEmptyNhDoh = I18N_TR("Cerco PC / nHentai (DoH)...", "Finding PC / nHentai (DoH)...", "Recherche PC / nHentai (DoH)...");
inline constexpr const char* const kStoreEmptyNhNone = I18N_TR("Nessun risultato. Premi X per cercare.", "No results. Press X to search.", "Aucun résultat. Appuyez sur X pour chercher.");
inline constexpr const char* const kStoreEmptySd = I18N_TR("Nessun manga sulla SD. Apri MangaWorld o MangaDex per scaricare.", "No manga on SD. Open MangaWorld or MangaDex to download.", "Aucun manga sur la SD. Ouvrez MangaWorld ou MangaDex pour télécharger.");
inline constexpr const char* const kStoreEmptyExtraSd = I18N_TR("Nessun contenuto Extra su SD (/manga/nHentai).", "No Extra content on SD (/manga/nHentai).", "Aucun contenu Extra sur SD (/manga/nHentai).");
inline constexpr const char* const kStoreExtraPcRequired = I18N_TR("Serve il PC Server per questa scheda. Avvia MangaDS_Store.exe e premi Y.", "PC Server needed for this tab. Run MangaDS_Store.exe and press Y.", "Serveur PC requis pour cet onglet. Lancez MangaDS_Store.exe puis Y.");
inline constexpr const char* const kStoreEmptyLoading = I18N_TR("Caricamento in corso...", "Loading...", "Chargement...");
inline constexpr const char* const kStoreEmptyChapters = I18N_TR("Nessun capitolo trovato.", "No chapters found.", "Aucun chapitre trouvé.");
inline constexpr const char* const kStoreEmptySearch = I18N_TR("Nessun risultato. Premi X per cercare o Y per il server.", "No results. Press X to search or Y for server.", "Aucun résultat. Appuyez sur X (chercher) ou Y (serveur).");
inline constexpr const char* const kStoreEmptyOffline = I18N_TR("Offline. Avvia avvia_store.bat sul PC e premi Y.", "Offline. Run avvia_store.bat on PC and press Y.", "Hors ligne. Lancez avvia_store.bat sur PC puis appuyez sur Y.");
inline constexpr const char* const kStoreRemoteOffline = I18N_TR("Offline. Premi Y per riconnetterti al server.", "Offline. Press Y to reconnect to server.", "Hors ligne. Appuyez sur Y pour vous reconnexter.");
inline constexpr const char* const kStoreFootSearch = I18N_TR("Cerca", "Search", "Chercher");
inline constexpr const char* const kStoreFootServer = I18N_TR("Server", "Server", "Serveur");
inline constexpr const char* const kStoreFootFilters = I18N_TR("Filtri", "Filters", "Filtres");
inline constexpr const char* const kStoreFilterTitle = I18N_TR("Filtri catalogo", "Catalog filters", "Filtres catalogue");
inline constexpr const char* const kStoreFilterNote = I18N_TR("Filtra per valutazione, ordine e selezione.", "Filter by rating, order and selection.", "Filtrer par note, ordre et sélection.");
inline constexpr const char* const kStoreFilterStarsLabel = I18N_TR("Stelle min: ", "Min stars: ", "Étoiles min : ");
inline constexpr const char* const kStoreFilterMaxStarsLabel = I18N_TR("Stelle max: ", "Max stars: ", "Étoiles max : ");
inline constexpr const char* const kStoreFilterMinFavLabel = I18N_TR("Preferiti min: ", "Min favorites: ", "Favoris min : ");
inline constexpr const char* const kStoreFilterMaxFavLabel = I18N_TR("Preferiti max: ", "Max favorites: ", "Favoris max : ");
inline constexpr const char* const kStoreFilterOrderLabel = I18N_TR("Ordine: ", "Order: ", "Ordre : ");
inline constexpr const char* const kStoreOrderAuto = I18N_TR("Auto", "Auto", "Auto");
inline constexpr const char* const kStoreOrderMinMax = I18N_TR("Dal min -> max", "Min -> Max", "Min -> Max");
inline constexpr const char* const kStoreOrderMaxMin = I18N_TR("Dal max -> min", "Max -> Min", "Max -> Min");
inline constexpr const char* const kStoreOrderRecent = I18N_TR("Recenti", "Recent", "Récents");
inline constexpr const char* const kStoreOrderPopular = I18N_TR("Popolari", "Popular", "Populaires");
inline constexpr const char* const kStoreFilterCustomMin = I18N_TR("Soglia min (num)...", "Custom min (num)...", "Seuil min (num)...");
inline constexpr const char* const kStoreFilterCustomMax = I18N_TR("Soglia max (num)...", "Custom max (num)...", "Seuil max (num)...");
inline constexpr const char* const kStoreFavUnlimited = I18N_TR("Nessuno", "None", "Aucun");
inline constexpr const char* const kStoreMinFavPrompt = I18N_TR("Preferiti minimi (0 = tutti)", "Minimum favorites (0 = all)", "Favoris min (0 = tous)");
inline constexpr const char* const kStoreMaxFavPrompt = I18N_TR("Preferiti massimi (0 = illimitato)", "Maximum favorites (0 = unlimited)", "Favoris max (0 = illimité)");
inline constexpr const char* const kStoreMinScorePrompt = I18N_TR("Voto min (1-10 o 75=7.5, 0=tutti)", "Min rating (1-10 or 75=7.5, 0=any)", "Note min (1-10 ou 75=7.5, 0=toutes)");
inline constexpr const char* const kStoreMaxScorePrompt = I18N_TR("Voto max (1-10 o 95=9.5, 0=no limite)", "Max rating (1-10 or 95=9.5, 0=unlimited)", "Note max (1-10 ou 95=9.5, 0=illimité)");
inline constexpr const char* const kStoreFilterLangLabel = I18N_TR("Lingua: ", "Language: ", "Langue : ");
inline constexpr const char* const kStoreFilterGenresLabel = I18N_TR("Generi (36)", "Genres (36)", "Genres (36)");
inline constexpr const char* const kStoreFilterTagsLabel = I18N_TR("Tag", "Tags", "Tags");
inline constexpr const char* const kStoreFilterAddTag = I18N_TR("Aggiungi tag (tastiera)", "Add tag (keyboard)", "Ajouter un tag (clavier)");
inline constexpr const char* const kStoreFilterApply = I18N_TR("Applica filtri", "Apply filters", "Appliquer filtres");
inline constexpr const char* const kStoreFilterReset = I18N_TR("Azzera filtri", "Reset filters", "Réinitialiser");
inline constexpr const char* const kStoreLangAuto = I18N_TR("Auto", "Auto", "Auto");
inline constexpr const char* const kStoreLangAll = I18N_TR("Tutte", "All", "Toutes");
inline constexpr const char* const kStoreStarsAny = I18N_TR("Tutte", "Any", "Toutes");
inline constexpr const char* const kStoreSuggestBtn = I18N_TR("Consigli", "Suggest", "Conseils");
inline constexpr const char* const kStoreSuggestTitle = I18N_TR("Suggerimenti server", "Server suggestions", "Suggestions serveur");
inline constexpr const char* const kStoreEditQuery = I18N_TR("Modifica ricerca...", "Edit search...", "Modifier recherche...");
inline constexpr const char* const kStoreNoSuggest = I18N_TR("Nessun suggerimento trovato", "No suggestions found", "Aucune suggestion");
inline constexpr const char* const kStoreTagPrompt = I18N_TR("Nome tag nHentai", "nHentai tag name", "Nom du tag nHentai");
inline constexpr const char* const kStoreGridGenresHead = I18N_TR("36 GENERI", "36 GENRES", "36 GENRES");
inline constexpr const char* const kStoreGridTagsHead = I18N_TR("TAG NHENTAI", "NHENTAI TAGS", "TAGS NHENTAI");
inline constexpr const char* const kStoreGridApply = I18N_TR("Conferma", "Apply", "Valider");
inline constexpr const char* const kStoreGridClear = I18N_TR("Azzera", "Clear", "Effacer");

inline std::string storeInvalidServerHttp(int status) {
    return std::string(I18N_TR("Server non valido (HTTP ", "Invalid server (HTTP ", "Serveur invalide (HTTP ")) +
           std::to_string(status) + ")";
}

inline std::string storeServerHttpErr(int status) {
    return std::string(I18N_TR("Errore server HTTP ", "Server error HTTP ", "Erreur serveur HTTP ")) +
           std::to_string(status);
}

inline std::string storeGalleryLabel(const std::string& code, int pages) {
    return std::string(I18N_TR("Galleria #", "Gallery #", "Galerie #")) + code + " (" +
           std::to_string(pages) + I18N_TR(" pag.)", " p.)", " p.)");
}

inline std::string storeSdFolderDesc(const std::string& info) {
    return std::string(I18N_TR("Cartella installata sulla SD (", "Folder installed on SD (", "Dossier installé sur la SD (")) +
           info + I18N_TR("). Premi A per aprire i volumi e leggere.", "). Press A to open volumes and read.", "). Appuyez sur A pour ouvrir et lire.");
}

inline std::string storeSdFileDesc(const std::string& info) {
    return std::string(I18N_TR("File .cbz installato sulla SD (", ".cbz file installed on SD (", "Fichier .cbz installé sur la SD (")) +
           info + I18N_TR("). Premi A per leggere.", "). Press A to read.", "). Appuyez sur A pour lire.");
}

inline std::string storeLoadingPageStatus(int page) {
    return std::string(I18N_TR("Carico pag. ", "Loading p. ", "Charg. p. ")) + std::to_string(page) + "...";
}

inline std::string storeQueuedDirect(size_t qsize, const std::string& label) {
    return std::string(I18N_TR("In coda (", "Queued (", "En file (")) + std::to_string(qsize) +
           I18N_TR("): ", "): ", ") : ") + label;
}

inline std::string storeQueuedPc(size_t qsize) {
    return std::string(I18N_TR("In coda (", "Queued (", "En file (")) + std::to_string(qsize) +
           I18N_TR(") \xc2\xb7 PC prepara", ") \xc2\xb7 PC preparing", ") \xc2\xb7 PC prépare");
}

inline std::string storeLoadingPageTop(int page) {
#if defined(MANGADS_LANG_FR)
    return "Chargement de la page " + std::to_string(page) + "...";
#elif defined(MANGADS_LANG_EN)
    return "Loading page " + std::to_string(page) + "...";
#else
    return "Caricamento pagina " + std::to_string(page) + " in corso...";
#endif
}

inline std::string storeLoadedMorePrompt(size_t count, int nextPage) {
#if defined(MANGADS_LANG_FR)
    return std::to_string(count) + " éléments chargés. Appuyez sur A pour la page " + std::to_string(nextPage) + ".";
#elif defined(MANGADS_LANG_EN)
    return std::to_string(count) + " items loaded. Press A for page " + std::to_string(nextPage) + ".";
#else
    return std::to_string(count) + " elementi caricati. Premi A per la pagina " + std::to_string(nextPage) + ".";
#endif
}

inline std::string storeLoadingPageRow(int nextPage) {
    return std::string(I18N_TR("Carico pagina ", "Loading page ", "Chargement page ")) +
           std::to_string(nextPage) + "...";
}

inline std::string storeLoadMoreRow(int nextPage) {
    return std::string(I18N_TR("Carica altri manga (Pag. ", "Load more manga (Page ", "Charger plus (Page ")) +
           std::to_string(nextPage) + ") \xc2\xbb";
}

inline std::string storeSdCheckOfflineNote(const std::string& src) {
    if (src.empty()) return kStoreSdCheckOfflineNoSrc;
#if defined(MANGADS_LANG_FR)
    return "Source : " + src + " \xc2\xb7 Connectez-vous au PC pour vérifier les autres tomes.";
#elif defined(MANGADS_LANG_EN)
    return "Source: " + src + " \xc2\xb7 Connect to PC to check missing volumes.";
#else
    return "Fonte: " + src + " \xc2\xb7 Connettiti al PC per controllare altri volumi.";
#endif
}

inline std::string storeSdCheckResultAllHave(const std::string& src, const std::string& lang, int total) {
    std::string hdr = src + (lang.empty() ? "" : " (" + lang + ")");
#if defined(MANGADS_LANG_FR)
    return "Source : " + hdr + " \xc2\xb7 Vous avez déjà les " + std::to_string(total) + " tomes !";
#elif defined(MANGADS_LANG_EN)
    return "Source: " + hdr + " \xc2\xb7 You already have all " + std::to_string(total) + " volumes!";
#else
    return "Fonte: " + hdr + " \xc2\xb7 Hai già tutti i " + std::to_string(total) + " volumi!";
#endif
}

inline std::string storeSdCheckResultMissing(const std::string& src, const std::string& lang,
                                             int missing, int total, const std::string& preview) {
    std::string hdr = src + (lang.empty() ? "" : " (" + lang + ")");
    std::string tail = preview.empty() ? "." : (": " + preview);
#if defined(MANGADS_LANG_FR)
    return "Source : " + hdr + " \xc2\xb7 Il manque " + std::to_string(missing) + "/" + std::to_string(total) + tail;
#elif defined(MANGADS_LANG_EN)
    return "Source: " + hdr + " \xc2\xb7 Missing " + std::to_string(missing) + " of " + std::to_string(total) + tail;
#else
    return "Fonte: " + hdr + " \xc2\xb7 Ti mancano " + std::to_string(missing) + " su " + std::to_string(total) + tail;
#endif
}

inline std::string storeSdReadVol(const std::string& label) {
    return std::string(I18N_TR("Leggi: ", "Read: ", "Lire : ")) + label;
}

inline std::string storeSdShowMissing(int n) {
#if defined(MANGADS_LANG_FR)
    return "Voir tomes manquants (" + std::to_string(n) + ")";
#elif defined(MANGADS_LANG_EN)
    return "Show missing volumes (" + std::to_string(n) + ")";
#else
    return "Vedi volumi mancanti (" + std::to_string(n) + ")";
#endif
}

inline std::string storeSdShowAllVols(int n) {
#if defined(MANGADS_LANG_FR)
    return "Voir tous les tomes (" + std::to_string(n) + ")";
#elif defined(MANGADS_LANG_EN)
    return "Show all volumes (" + std::to_string(n) + ")";
#else
    return "Vedi tutti i volumi (" + std::to_string(n) + ")";
#endif
}

inline std::string storeSdDownloadAllMissing(int n) {
#if defined(MANGADS_LANG_FR)
    return "Tout télécharger (" + std::to_string(n) + ")";
#elif defined(MANGADS_LANG_EN)
    return "Download all missing (" + std::to_string(n) + ")";
#else
    return "Scarica tutti i mancanti (" + std::to_string(n) + ")";
#endif
}

inline constexpr const char* const kStoreMissingBadge = I18N_TR("MANCA", "MISS", "MANQ");

inline std::string storeSdAllPresentStatus(const std::string& src) {
#if defined(MANGADS_LANG_FR)
    return "Tous sur SD \xc2\xb7 " + src;
#elif defined(MANGADS_LANG_EN)
    return "All on SD \xc2\xb7 " + src;
#else
    return "Tutti su SD \xc2\xb7 " + src;
#endif
}

inline std::string storeSdMissingStatus(int n, const std::string& src) {
#if defined(MANGADS_LANG_FR)
    return std::to_string(n) + " manquants \xc2\xb7 " + src;
#elif defined(MANGADS_LANG_EN)
    return std::to_string(n) + " missing \xc2\xb7 " + src;
#else
    return std::to_string(n) + " mancanti \xc2\xb7 " + src;
#endif
}

// ---- Core: Pages & CBZ (pages.cpp, core/cbz.cpp)
inline constexpr const char* const kErrPageShow = I18N_TR("Impossibile mostrare la pagina", "Cannot show this page", "Impossible d'afficher la page");
inline constexpr const char* const kErrCbzOpen = I18N_TR("Impossibile aprire il file", "Cannot open file", "Impossible d'ouvrir le fichier");
inline constexpr const char* const kErrCbzSize = I18N_TR("Impossibile leggere la dimensione", "Cannot read file size", "Impossible de lire la taille");
inline constexpr const char* const kErrCbzTooBig2G = I18N_TR("Il file supera 2 GB", "File exceeds 2 GB", "Le fichier dépasse 2 Go");
inline constexpr const char* const kErrCbzTooSmall = I18N_TR("CBZ non valido (file troppo piccolo)", "Invalid CBZ (file too small)", "CBZ invalide (fichier trop petit)");
inline constexpr const char* const kErrCbzRead = I18N_TR("Impossibile leggere il file", "Cannot read file", "Impossible de lire le fichier");
inline constexpr const char* const kErrCbzDamagedOrCbr = I18N_TR("CBZ non valido (danneggiato o CBR)", "Invalid CBZ (damaged or CBR)", "CBZ invalide (endommagé ou CBR)");
inline constexpr const char* const kErrCbzZip64 = I18N_TR("File ZIP64 non supportati", "ZIP64 files not supported", "Fichiers ZIP64 non pris en charge");
inline constexpr const char* const kErrCbzBadIndex = I18N_TR("CBZ danneggiato (indice non valido)", "Damaged CBZ (invalid index)", "CBZ endommagé (index invalide)");
inline constexpr const char* const kErrCbzReadIndex = I18N_TR("Impossibile leggere l'indice", "Cannot read index", "Impossible de lire l'index");
inline constexpr const char* const kErrCbzNoPages = I18N_TR("Nessuna pagina trovata nel CBZ", "No pages found in CBZ", "Aucune page trouvée dans le CBZ");
inline constexpr const char* const kErrCbzNoSuchPage = I18N_TR("Pagina inesistente", "Page does not exist", "Page inexistante");
inline constexpr const char* const kErrCbzClosed = I18N_TR("File chiuso", "File is closed", "Fichier fermé");
inline constexpr const char* const kErrCbzPassword = I18N_TR("Pagina protetta da password", "Page is password-protected", "Page protégée par mot de passe");
inline constexpr const char* const kErrCbzCompression = I18N_TR("Compressione ZIP non supportata", "Unsupported ZIP compression", "Compression ZIP non prise en charge");
inline constexpr const char* const kErrCbzPage32M = I18N_TR("Pagina vuota o oltre 32 MB", "Page is empty or over 32 MB", "Page vide ou supérieure à 32 Mo");
inline constexpr const char* const kErrPageTooBigConsole = I18N_TR("Pagina troppo grande per questa console", "Page is too big for this console", "Page trop grande pour cette console");
inline constexpr const char* const kErrNotEnoughMem = I18N_TR("Memoria libera insufficiente", "Not enough free memory for this page", "Mémoire libre insuffisante");
inline constexpr const char* const kErrCbzBadHeader = I18N_TR("Intestazione pagina danneggiata", "Damaged page header", "En-tête de page endommagé");
inline constexpr const char* const kErrCbzTruncated = I18N_TR("Pagina troncata", "Truncated page", "Page tronquée");
inline constexpr const char* const kErrCbzDamagedPage = I18N_TR("Pagina danneggiata", "Damaged page", "Page endommagée");
inline constexpr const char* const kErrCbzReadPage = I18N_TR("Impossibile leggere la pagina", "Cannot read page", "Impossible de lire la page");
inline constexpr const char* const kErrOutOfMemory = I18N_TR("Memoria esaurita", "Out of memory", "Mémoire saturée");
inline constexpr const char* const kErrCbzCorrupted = I18N_TR("Pagina corrotta", "Corrupted page", "Page corrompue");

// ---- Core: Image (core/image.cpp)
inline constexpr const char* const kErrImgBadDims = I18N_TR("Dimensioni pagina non supportate", "Unsupported page dimensions", "Dimensions de page non prises en charge");
inline constexpr const char* const kErrImgTooBig = I18N_TR("Pagina troppo grande", "Page is too big", "Page trop grande");
inline constexpr const char* const kErrPngDamaged = I18N_TR("PNG danneggiato", "Damaged PNG", "PNG endommagé");
inline constexpr const char* const kErrPngTruncated = I18N_TR("pagina troncata", "truncated page", "page tronquée");
inline constexpr const char* const kErrPngUnsupported = I18N_TR("Tipo PNG non supportato", "Unsupported PNG type", "Type PNG non pris en charge");
inline constexpr const char* const kErrPngInterlacedBig = I18N_TR("PNG interlacciato troppo grande", "Interlaced PNG is too big", "PNG entrelacé trop grand");
inline constexpr const char* const kErrWebpDamaged = I18N_TR("WebP danneggiato", "Damaged WebP", "WebP endommagé");
inline constexpr const char* const kErrWebpAnimated = I18N_TR("WebP animato non supportato", "Animated WebP not supported", "WebP animé non pris en charge");
inline constexpr const char* const kErrImgFormat = I18N_TR("Immagine non JPEG, PNG o WebP", "Image is not JPEG, PNG or WebP", "Image non JPEG, PNG ou WebP");

// ---- Core: Library FS (core/library.cpp)
inline constexpr const char* const kErrNameInUse = I18N_TR("Nome già in uso", "Name already in use", "Nom déjà utilisé");
inline constexpr const char* const kErrCannotMovePrefix = I18N_TR("Impossibile spostare ", "Cannot move ", "Impossible de déplacer ");
inline constexpr const char* const kErrInvalidName = I18N_TR("Nome non valido", "Invalid name", "Nom invalide");
inline constexpr const char* const kErrCreateFolder = I18N_TR("Impossibile creare la cartella", "Cannot create folder", "Impossible de créer le dossier");
inline constexpr const char* const kErrCannotOpenPrefix = I18N_TR("Impossibile aprire ", "Cannot open ", "Impossible d'ouvrir ");
inline constexpr const char* const kErrCannotDeletePrefix = I18N_TR("Impossibile eliminare ", "Cannot delete ", "Impossible de supprimer ");

// ---- Core: Network (core/net.cpp)
inline constexpr const char* const kErrNetPcBuild = I18N_TR("Rete non disponibile nella build PC", "Network unavailable in PC build", "Réseau indisponible dans la build PC");
inline constexpr const char* const kErrNetUnavail = I18N_TR("Rete non disponibile", "Network unavailable", "Réseau indisponible");
inline constexpr const char* const kErrNetMem = I18N_TR("Memoria rete insufficiente", "Not enough network memory", "Mémoire réseau insuffisante");
inline constexpr const char* const kErrNetWifiSoc = I18N_TR("Wi-Fi non attivo o errore SOC", "Wi-Fi off or SOC error", "Wi-Fi désactivé ou erreur SOC");
inline constexpr const char* const kErrNetBadHost = I18N_TR("Indirizzo server non valido", "Invalid server address", "Adresse du serveur invalide");
inline constexpr const char* const kErrNetSocket = I18N_TR("Errore apertura socket", "Failed to open socket", "Erreur d'ouverture du socket");
inline constexpr const char* const kErrNetConnRefusedPrefix = I18N_TR("Connessione rifiutata (", "Connection refused (", "Connexion refusée (");
inline constexpr const char* const kErrNetConnTimeout = I18N_TR("Timeout connessione server", "Server connection timeout", "Délai de connexion dépassé");
inline constexpr const char* const kErrNetUnreachablePrefix = I18N_TR("Server irraggiungibile (", "Server unreachable (", "Serveur injoignable (");
inline constexpr const char* const kErrNetConnPrefix = I18N_TR("Errore connessione (", "Connection error (", "Erreur de connexion (");
inline constexpr const char* const kErrNetRespTimeout = I18N_TR("Timeout risposta server", "Server response timeout", "Délai de réponse dépassé");
inline constexpr const char* const kErrNetTlsTimeout = I18N_TR("Timeout handshake TLS", "TLS handshake timeout", "Délai handshake TLS dépassé");
inline constexpr const char* const kErrNetConnLost = I18N_TR("Connessione interrotta", "Connection lost", "Connexion interrompue");
inline constexpr const char* const kErrNetHeaderLong = I18N_TR("Header HTTP troppo lungo", "HTTP header too long", "En-tête HTTP trop long");
inline constexpr const char* const kErrNetSendReq = I18N_TR("Errore invio richiesta", "Failed to send request", "Erreur d'envoi de requête");
inline constexpr const char* const kErrNetBadHttp = I18N_TR("Risposta HTTP non valida", "Invalid HTTP response", "Réponse HTTP invalide");
inline constexpr const char* const kErrNetRespTooBig = I18N_TR("Risposta troppo grande", "Response too large", "Réponse trop grande");
inline constexpr const char* const kErrNetRecvTimeout = I18N_TR("Timeout scaricamento", "Download timeout", "Délai de réception dépassé");
inline constexpr const char* const kErrNetReadResp = I18N_TR("Errore lettura risposta", "Failed to read response", "Erreur de lecture de réponse");
inline constexpr const char* const kErrNetSdWriteErr = I18N_TR("Errore scrittura SD", "SD write error", "Erreur d'écriture SD");
inline constexpr const char* const kErrNetDlTimeout = I18N_TR("Timeout download", "Download timeout", "Délai de téléchargement dépassé");
inline constexpr const char* const kErrNetSdFull = I18N_TR("Spazio SD insufficiente", "Not enough SD space", "Espace SD insuffisant");
inline constexpr const char* const kErrNetSdClose = I18N_TR("Errore chiusura file SD", "Failed to close SD file", "Erreur de fermeture fichier SD");
inline constexpr const char* const kErrNetDlIncomplete = I18N_TR("Download incompleto", "Incomplete download", "Téléchargement incomplet");

// ---- Core: nHentai Direct (core/nh_direct.cpp)
inline constexpr const char* const kErrNhOnly3ds = I18N_TR("Modalità diretta disponibile solo su 3DS", "Direct mode available only on 3DS", "Mode direct disponible sur 3DS uniquement");
inline constexpr const char* const kErrCurlInit = I18N_TR("Errore inizializzazione CURL", "CURL initialization error", "Erreur d'initialisation CURL");
inline constexpr const char* const kErrCurlInitShort = I18N_TR("CURL init fallito", "CURL init failed", "Échec init CURL");
inline constexpr const char* const kErrDohBadJsonSuffix = I18N_TR(" JSON non valido", " invalid JSON", " JSON invalide");
inline constexpr const char* const kErrDohNoASuffix = I18N_TR(" nessuna risposta A", " no A record", " aucune réponse A");
inline constexpr const char* const kErrDohPrefix = I18N_TR("Errore DoH ", "DoH error ", "Erreur DoH ");
inline constexpr const char* const kErrBadUrl = I18N_TR("URL non valido", "Invalid URL", "URL invalide");
inline constexpr const char* const kErrNetShortPrefix = I18N_TR("Rete (", "Network (", "Réseau (");
inline constexpr const char* const kErrHttp404 = I18N_TR("Non trovato (404)", "Not found (404)", "Introuvable (404)");
inline constexpr const char* const kErrHttp429 = I18N_TR("Troppe richieste (429)", "Too many requests (429)", "Trop de requêtes (429)");
inline constexpr const char* const kErrBadJson = I18N_TR("Risposta JSON non valida", "Invalid JSON response", "Réponse JSON invalide");
inline constexpr const char* const kErrNoResultField = I18N_TR("Nessun campo result", "Missing result field", "Champ result manquant");
inline constexpr const char* const kErrNoCover = I18N_TR("Nessuna copertina", "No cover", "Aucune couverture");
inline constexpr const char* const kErrNoPagesFound = I18N_TR("Nessuna pagina trovata", "No pages found", "Aucune page trouvée");

inline std::string nhDetailDesc(const std::string& code, int favorites, const std::string& langsCsv) {
    return std::string(I18N_TR("Codice: #", "Code: #", "Code : #")) + code +
           I18N_TR(" \xc2\xb7 Preferiti: ", " \xc2\xb7 Favorites: ", " \xc2\xb7 Favoris : ") +
           std::to_string(favorites) +
           (langsCsv.empty() ? std::string("")
                             : std::string(I18N_TR(" \xc2\xb7 Lingue: ", " \xc2\xb7 Languages: ", " \xc2\xb7 Langues : ")) + langsCsv);
}

inline std::string nhSearchDesc(const std::string& code, int pages, int favorites) {
    return std::string(I18N_TR("Codice: #", "Code: #", "Code : #")) + code + " \xc2\xb7 " +
           std::to_string(pages) + I18N_TR(" pagine \xc2\xb7 Preferiti: ", " pages \xc2\xb7 Favorites: ", " pages \xc2\xb7 Favoris : ") +
           std::to_string(favorites) +
           I18N_TR(". Apri per tag, artista e download diretto.",
                   ". Open for tags, artist and direct download.",
                   ". Ouvrez pour tags, artiste et téléchargement direct.");
}

}  // namespace i18n
