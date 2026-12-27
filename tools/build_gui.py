# -*- coding: utf-8 -*-
"""Interfaccia grafica PyQt6 per configurare metadati multilingue (IT/EN/FR), Store Server e compilare MangaDS (.cia / .3dsx)."""

from __future__ import annotations

import html as html_lib
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QRegularExpression, QThread, Qt
from PyQt6.QtGui import QFont, QGuiApplication, QIcon, QRegularExpressionValidator
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from sd_deploy import (
    BuildWorker,
    LinkValidation,
    META_PATH,
    PINNED_URLS_PATH,
    RELEASE_DIR,
    STORE_CONFIG_PATH,
    SdTargetInfo,
    classify_store_link,
    deploy_build_to_sd,
    detect_3ds_sd_cards,
    load_pinned_urls,
    save_pinned_urls,
    sha256_file as _sha256_file,
    update_makefile_metadata,
)
from store_common import (
    DEFAULT_ENABLED_SITES,
    PORTABLE_STORE_CONFIG_DEFAULTS,
    SERVER_CHECKBOX_SPECS,
    read_pw_txt,
    read_store_config_password,
    read_store_server_flags,
    source_to_server_key,
    sync_store_config_password,
)

DEFAULT_PRESETS: Dict[str, Dict[str, str]] = {
    "it": {
        "label": "Italiano",
        "title": "MangaDS",
        "description": "Lettore manga",
        "author": "MangaDS",
    },
    "en": {
        "label": "English",
        "title": "MangaDS",
        "description": "Manga reader",
        "author": "MangaDS",
    },
    "fr": {
        "label": "Français",
        "title": "MangaDS",
        "description": "Lecteur de manga",
        "author": "MangaDS",
    },
}

RECOMMENDED_SERVER_KEYS = ("enable_mangadex", "enable_mangaworld", "enable_mangaworldadult")
ITALIAN_SERVER_KEYS = ("enable_mangadex", "enable_mangaworld")

DARK_CSS = """
QMainWindow, QWidget {
    background: #0f1217;
    color: #e6eaf2;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QLabel, QCheckBox {
    background: transparent;
}
QScrollArea, QScrollArea > QWidget > QWidget {
    background: transparent;
    border: none;
}
QFrame#headerBar {
    background: #141922;
    border: 1px solid #232a36;
    border-radius: 10px;
}
QFrame#card, QFrame#footerCard {
    background: #161b24;
    border: 1px solid #252d3a;
    border-radius: 10px;
}
QFrame#subTray {
    background: #11151c;
    border: 1px solid #222936;
    border-radius: 8px;
}
QFrame#segTray {
    background: #0f131a;
    border: 1px solid #262f3e;
    border-radius: 8px;
}
QLabel#appTitle {
    color: #f8fafc;
    font-size: 16px;
    font-weight: 700;
}
QLabel#mutedCaption {
    color: #8b95a7;
    font-size: 11.5px;
}
QLabel#sectionTitle {
    color: #93c5fd;
    font-weight: 700;
    font-size: 13px;
}
QLabel#fieldLabel {
    color: #cbd5e1;
    font-weight: 600;
    font-size: 12.5px;
}
QLineEdit, QComboBox, QPlainTextEdit, QTextEdit {
    background: #0d1016;
    border: 1px solid #2b3342;
    border-radius: 6px;
    padding: 6px 10px;
    color: #eef2f7;
    selection-background-color: #2563eb;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border: 1px solid #3b82f6;
    background: #0b0e14;
}
QComboBox QAbstractItemView {
    background: #141922;
    border: 1px solid #2b3342;
    color: #eef2f7;
    selection-background-color: #2563eb;
}
QTabWidget::pane {
    border: none;
    margin-top: 6px;
}
QTabBar::tab {
    background: #141821;
    color: #94a3b8;
    border: 1px solid #232a36;
    border-bottom: 2px solid transparent;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    padding: 6px 12px;
    margin-right: 4px;
    font-weight: 600;
}
QTabBar::tab:hover {
    color: #e2e8f0;
    background: #1a202c;
}
QTabBar::tab:selected {
    background: #1b2332;
    color: #f8fafc;
    border-color: #2e394d;
    border-bottom: 2px solid #3b82f6;
}
QPushButton {
    background: #2563eb;
    border: 1px solid #3b82f6;
    border-radius: 7px;
    padding: 8px 16px;
    color: #ffffff;
    font-weight: 600;
}
QPushButton:hover {
    background: #1d4ed8;
}
QPushButton:pressed {
    background: #1e40af;
}
QPushButton:disabled {
    background: #1d2432;
    border-color: #2c3648;
    color: #7e8aa0;
}
QPushButton#secondaryBtn {
    background: #1f2633;
    border: 1px solid #333e50;
    padding: 6px 12px;
    color: #dbe3f0;
    font-weight: 600;
}
QPushButton#secondaryBtn:hover {
    background: #283142;
    border-color: #4b5870;
}
QPushButton#verifyBtn {
    background: #0f766e;
    border: 1px solid #14b8a6;
    padding: 8px 16px;
}
QPushButton#verifyBtn:hover {
    background: #0d9488;
}
QPushButton#miniBtn {
    background: #1d232f;
    border: 1px solid #303a4c;
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 12px;
    color: #cbd5e1;
    font-weight: 600;
}
QPushButton#miniBtn:hover {
    background: #262f3f;
    border-color: #4a5770;
}
QPushButton#segBtn {
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 5px 12px;
    font-size: 12px;
    color: #94a3b8;
    font-weight: 600;
}
QPushButton#segBtn:hover {
    color: #e2e8f0;
    background: #18202e;
}
QPushButton#segBtn:checked {
    background: #2563eb;
    color: #ffffff;
}
QPushButton#pillBtn {
    background: #1a212e;
    border: 1px solid #2d384b;
    border-radius: 12px;
    padding: 4px 10px;
    font-size: 11.5px;
    color: #cbd5e1;
    font-weight: 600;
}
QPushButton#pillBtn:hover {
    border-color: #60a5fa;
}
QCheckBox {
    spacing: 8px;
    color: #e2e8f0;
    padding: 3px 4px;
}
QCheckBox:disabled {
    color: #7e8aa0;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #3b4658;
    background: #0d1016;
}
QCheckBox::indicator:hover {
    border-color: #60a5fa;
}
QCheckBox::indicator:checked {
    background: #2563eb;
    border-color: #3b82f6;
}
QCheckBox::indicator:checked:disabled {
    background: #475569;
    border-color: #64748b;
}
QProgressBar {
    background: #0d1016;
    border: none;
    border-radius: 2px;
}
QProgressBar::chunk {
    background: #3b82f6;
    border-radius: 2px;
}
QScrollBar:vertical {
    background: #0f1217;
    width: 8px;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #2d3646;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #435066;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""

BADGE_COLORS: Dict[str, str] = {
    "MangaDex": "#2563eb",
    "MangaWorld": "#d97706",
    "MangaWorldAdult": "#be123c",
    "nHentai": "#9333ea",
    "DynastyScans": "#0284c7",
    "MangaPill": "#059669",
    "WeebCentral": "#4f46e5",
    "MangaKatana": "#e11d48",
    "NamiComi": "#0891b2",
    "FMTeam": "#7c3aed",
    "SushiScan": "#ea580c",
    "ScanVF": "#16a34a",
    "LelScans": "#2563eb",
    "Store Server": "#0d9488",
    "Sconosciuto": "#475569",
}


class BuildGuiWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MangaDS — Build & Store Configurator (.cia / .3dsx)")
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "icon.png"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._configure_initial_geometry()
        self._presets = self._load_presets()
        self._current_lang: str = "it"
        self._loading_ui: bool = True
        self._server_checks: Dict[str, QCheckBox] = {}
        self._thread: QThread | None = None
        self._worker: BuildWorker | None = None
        self._last_sd_target: Optional[SdTargetInfo] = None

        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(12, 10, 12, 12)
        main.setSpacing(8)

        main.addWidget(self._build_header())

        self.tabs = QTabWidget()
        self.tabs.tabBar().setUsesScrollButtons(False)
        self.tabs.addTab(self._build_connection_tab(), "Connessione && ROM")
        self.tabs.addTab(self._build_servers_tab(), "Fonti (0/0)")
        self.tabs.addTab(self._build_links_tab(), "Link Manga")
        self.tabs.addTab(self._build_log_tab(), "Log Build")
        main.addWidget(self.tabs, 1)

        main.addWidget(self._build_footer())

        self._load_store_fields()
        self._load_lang_fields("it")
        self._loading_ui = False
        self._refresh_sd_status()
        self._update_build_button_label()
        self._sync_ui_indicators()
        if getattr(self, "_pw_txt_note", ""):
            self._append_log(self._pw_txt_note)
        self.lang_combo.currentIndexChanged.connect(self._on_lang_changed)

    def _configure_initial_geometry(self) -> None:
        self.setMinimumSize(780, 560)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            w = min(900, max(780, geo.width() - 80))
            h = min(710, max(560, geo.height() - 60))
            self.resize(w, h)
            x = geo.x() + max(0, (geo.width() - w) // 2)
            y = geo.y() + max(0, (geo.height() - h) // 2)
            self.move(x, y)
        else:
            self.resize(880, 690)

    @staticmethod
    def _wrap_scroll(inner: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        area.setWidget(inner)
        return area

    def _build_header(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("headerBar")
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(14, 7, 14, 7)
        hl.setSpacing(10)

        left = QVBoxLayout()
        left.setSpacing(1)
        title = QLabel("MangaDS Configurator")
        title.setObjectName("appTitle")
        sub = QLabel("ROM multilingue (.cia / .3dsx), Store Cloud/Wi-Fi, fonti manga e microSD")
        sub.setObjectName("mutedCaption")
        left.addWidget(title)
        left.addWidget(sub)
        hl.addLayout(left, 1)

        self.hdr_mode_pill = QPushButton("Cloud (pw.txt)")
        self.hdr_mode_pill.setObjectName("pillBtn")
        self.hdr_mode_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hdr_mode_pill.clicked.connect(lambda: self.tabs.setCurrentIndex(0))

        self.hdr_srv_pill = QPushButton("Fonti: 0/0")
        self.hdr_srv_pill.setObjectName("pillBtn")
        self.hdr_srv_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hdr_srv_pill.clicked.connect(lambda: self.tabs.setCurrentIndex(1))

        self.hdr_sd_pill = QPushButton("SD: verifica...")
        self.hdr_sd_pill.setObjectName("pillBtn")
        self.hdr_sd_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hdr_sd_pill.clicked.connect(self._refresh_sd_status)

        hl.addWidget(self.hdr_mode_pill)
        hl.addWidget(self.hdr_srv_pill)
        hl.addWidget(self.hdr_sd_pill)
        return bar

    def _build_connection_tab(self) -> QScrollArea:
        page = QWidget()
        vl = QVBoxLayout(page)
        vl.setContentsMargins(2, 2, 2, 2)
        vl.setSpacing(7)

        # Card 1: Store & Credenziali
        store_card = QFrame()
        store_card.setObjectName("card")
        sl = QVBoxLayout(store_card)
        sl.setContentsMargins(14, 9, 14, 9)
        sl.setSpacing(6)

        top_row = QHBoxLayout()
        sec_store = QLabel("Modalità Store & Credenziali")
        sec_store.setObjectName("sectionTitle")
        top_row.addWidget(sec_store, 1)

        seg_tray = QFrame()
        seg_tray.setObjectName("segTray")
        seg_l = QHBoxLayout(seg_tray)
        seg_l.setContentsMargins(3, 3, 3, 3)
        seg_l.setSpacing(3)
        self.mode_cloud_btn = QPushButton("Cloud (pw.txt)")
        self.mode_cloud_btn.setObjectName("segBtn")
        self.mode_cloud_btn.setCheckable(True)
        self.mode_local_btn = QPushButton("Server Locale (Wi-Fi)")
        self.mode_local_btn.setObjectName("segBtn")
        self.mode_local_btn.setCheckable(True)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(self.mode_cloud_btn)
        self._mode_group.addButton(self.mode_local_btn)
        self.mode_cloud_btn.clicked.connect(lambda: self.use_pw_txt_check.setChecked(True))
        self.mode_local_btn.clicked.connect(lambda: self.use_pw_txt_check.setChecked(False))
        seg_l.addWidget(self.mode_cloud_btn)
        seg_l.addWidget(self.mode_local_btn)
        top_row.addWidget(seg_tray)
        sl.addLayout(top_row)

        pw_tray = QFrame()
        pw_tray.setObjectName("subTray")
        pw_l = QHBoxLayout(pw_tray)
        pw_l.setContentsMargins(10, 4, 10, 4)
        pw_l.setSpacing(8)
        self.use_pw_txt_check = QCheckBox("Usa file pw.txt (Cloud)")
        self.use_pw_txt_check.setToolTip(
            "Se spuntata carica URL, Password e PIN da pw.txt; se tolta compila per il server locale su Wi-Fi (store_config.json)."
        )
        self.use_pw_txt_check.toggled.connect(self._on_use_pw_txt_toggled)
        self.pw_txt_status_label = QLabel("")
        self.reload_pw_txt_btn = QPushButton("Ricarica pw.txt")
        self.reload_pw_txt_btn.setObjectName("miniBtn")
        self.reload_pw_txt_btn.setToolTip("Rilegge il file pw.txt senza riavviare la finestra")
        self.reload_pw_txt_btn.clicked.connect(self._on_reload_pw_txt)
        pw_l.addWidget(self.use_pw_txt_check, 1)
        pw_l.addWidget(self.pw_txt_status_label)
        pw_l.addWidget(self.reload_pw_txt_btn)
        sl.addWidget(pw_tray)

        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(5)
        form.setColumnMinimumWidth(0, 130)
        form.setColumnStretch(1, 1)

        lbl_url = QLabel("URL Store:")
        lbl_url.setObjectName("fieldLabel")
        self.store_url_edit = QLineEdit()
        self.store_url_edit.setPlaceholderText("Es. https://tuo-store.onrender.com  oppure  http://192.168.0.x:8787")
        self.clear_url_btn = QPushButton("Svuota")
        self.clear_url_btn.setObjectName("secondaryBtn")
        self.clear_url_btn.setFixedWidth(84)
        self.clear_url_btn.setToolTip("Svuota URL per usare la scoperta automatica Wi-Fi su 3DS")
        self.clear_url_btn.clicked.connect(self._on_clear_store_url)
        form.addWidget(lbl_url, 0, 0)
        form.addWidget(self.store_url_edit, 0, 1)
        form.addWidget(self.clear_url_btn, 0, 2)

        self.mode_hint_label = QLabel("")
        self.mode_hint_label.setObjectName("mutedCaption")
        self.mode_hint_label.setWordWrap(True)
        form.addWidget(self.mode_hint_label, 1, 1, 1, 2)

        lbl_pw = QLabel("Password Store:")
        lbl_pw.setObjectName("fieldLabel")
        self.store_pass_edit = QLineEdit()
        self.store_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.store_pass_edit.setPlaceholderText("Password HTTP Store / Extra (vuota = accesso libero)")
        self.pass_toggle_btn = QPushButton("Mostra")
        self.pass_toggle_btn.setObjectName("secondaryBtn")
        self.pass_toggle_btn.setCheckable(True)
        self.pass_toggle_btn.setFixedWidth(84)
        self.pass_toggle_btn.toggled.connect(
            lambda checked: self._toggle_secret(self.store_pass_edit, self.pass_toggle_btn, checked)
        )
        form.addWidget(lbl_pw, 2, 0)
        form.addWidget(self.store_pass_edit, 2, 1)
        form.addWidget(self.pass_toggle_btn, 2, 2)

        lbl_pin = QLabel("PIN Extra (+18):")
        lbl_pin.setObjectName("fieldLabel")
        self.extra_pin_edit = QLineEdit()
        self.extra_pin_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.extra_pin_edit.setMaxLength(6)
        self.extra_pin_edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"^\d{0,6}$")))
        self.extra_pin_edit.setPlaceholderText("PIN 6 cifre sul 3DS per sbloccare Extra (default: 277353)")
        self.extra_pin_toggle_btn = QPushButton("Mostra")
        self.extra_pin_toggle_btn.setObjectName("secondaryBtn")
        self.extra_pin_toggle_btn.setCheckable(True)
        self.extra_pin_toggle_btn.setFixedWidth(84)
        self.extra_pin_toggle_btn.toggled.connect(
            lambda checked: self._toggle_secret(self.extra_pin_edit, self.extra_pin_toggle_btn, checked)
        )
        form.addWidget(lbl_pin, 3, 0)
        form.addWidget(self.extra_pin_edit, 3, 1)
        form.addWidget(self.extra_pin_toggle_btn, 3, 2)

        pin_hint = QLabel("Codice 6 cifre richiesto sul 3DS premendo L/R nella Home per entrare in Extra (+18).")
        pin_hint.setObjectName("mutedCaption")
        form.addWidget(pin_hint, 4, 1, 1, 2)
        sl.addLayout(form)
        vl.addWidget(store_card)

        # Card 2: Lingua e Metadati in griglia compatta 2x2
        meta_card = QFrame()
        meta_card.setObjectName("card")
        ml = QVBoxLayout(meta_card)
        ml.setContentsMargins(14, 9, 14, 9)
        ml.setSpacing(6)

        sec_meta = QLabel("Lingua ROM & Metadati Applicazione (.cia / .3dsx)")
        sec_meta.setObjectName("sectionTitle")
        ml.addWidget(sec_meta)

        mgrid = QGridLayout()
        mgrid.setHorizontalSpacing(10)
        mgrid.setVerticalSpacing(6)
        mgrid.setColumnStretch(1, 1)
        mgrid.setColumnStretch(3, 1)

        self.lang_combo = QComboBox()
        for code in ("it", "en", "fr"):
            info = self._presets[code]
            self.lang_combo.addItem(f"{info['label']} ({code.upper()})", code)
        self.title_edit = QLineEdit()
        self.desc_edit = QLineEdit()
        self.author_edit = QLineEdit()

        for row, (l_left, w_left, l_right, w_right) in enumerate((
            ("Lingua ROM:", self.lang_combo, "Titolo:", self.title_edit),
            ("Descrizione:", self.desc_edit, "Autore:", self.author_edit),
        )):
            lbl_l = QLabel(l_left)
            lbl_l.setObjectName("fieldLabel")
            lbl_r = QLabel(l_right)
            lbl_r.setObjectName("fieldLabel")
            mgrid.addWidget(lbl_l, row, 0)
            mgrid.addWidget(w_left, row, 1)
            mgrid.addWidget(lbl_r, row, 2)
            mgrid.addWidget(w_right, row, 3)

        ml.addLayout(mgrid)
        vl.addWidget(meta_card)

        # Strip rapido riepilogo fonti / link
        quick_card = QFrame()
        quick_card.setObjectName("subTray")
        ql = QHBoxLayout(quick_card)
        ql.setContentsMargins(12, 6, 12, 6)
        ql.setSpacing(8)
        self.tab1_srv_summary = QLabel("Fonti Store attive: ...")
        self.tab1_srv_summary.setObjectName("mutedCaption")
        self.tab1_srv_summary.setWordWrap(True)
        btn_go_srv = QPushButton("Fonti Store ->")
        btn_go_srv.setObjectName("miniBtn")
        btn_go_srv.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        btn_go_links = QPushButton("Link Manga ->")
        btn_go_links.setObjectName("miniBtn")
        btn_go_links.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        ql.addWidget(self.tab1_srv_summary, 1)
        ql.addWidget(btn_go_srv)
        ql.addWidget(btn_go_links)
        vl.addWidget(quick_card)

        vl.addStretch(1)
        return self._wrap_scroll(page)

    def _build_servers_tab(self) -> QScrollArea:
        page = QWidget()
        vl = QVBoxLayout(page)
        vl.setContentsMargins(2, 2, 2, 2)
        vl.setSpacing(10)

        hdr_card = QFrame()
        hdr_card.setObjectName("card")
        hl = QVBoxLayout(hdr_card)
        hl.setContentsMargins(14, 10, 14, 10)
        hl.setSpacing(8)

        t = QLabel("Cataloghi abilitati nello Store 3DS")
        t.setObjectName("sectionTitle")
        cap = QLabel("Disattiva i siti lenti o inutilizzati per velocizzare il catalogo. nHentai resta sempre disponibile su Extra (+18).")
        cap.setObjectName("mutedCaption")
        cap.setWordWrap(True)
        hl.addWidget(t)
        hl.addWidget(cap)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.btn_srv_all = QPushButton("Tutti")
        self.btn_srv_all.setObjectName("miniBtn")
        self.btn_srv_all.clicked.connect(lambda: self._set_all_servers(True))
        self.btn_srv_none = QPushButton("Nessuno")
        self.btn_srv_none.setObjectName("miniBtn")
        self.btn_srv_none.clicked.connect(lambda: self._set_all_servers(False))
        self.btn_srv_rec = QPushButton("Base (IT+Extra)")
        self.btn_srv_rec.setObjectName("miniBtn")
        self.btn_srv_rec.clicked.connect(lambda: self._apply_server_preset(RECOMMENDED_SERVER_KEYS, "Base (IT+Extra)"))
        self.btn_srv_it = QPushButton("Solo IT")
        self.btn_srv_it.setObjectName("miniBtn")
        self.btn_srv_it.clicked.connect(lambda: self._apply_server_preset(ITALIAN_SERVER_KEYS, "Solo IT"))
        for b in (self.btn_srv_rec, self.btn_srv_it, self.btn_srv_all, self.btn_srv_none):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        hl.addLayout(btn_row)
        vl.addWidget(hdr_card)

        groups: Dict[str, List[Tuple[str, str]]] = {
            "Principali & Extra (+18)": [],
            "Cataloghi Inglesi / Multi (EN)": [],
            "Cataloghi Francesi (FR)": [],
            "Altri": [],
        }
        for key, label in SERVER_CHECKBOX_SPECS:
            if key in RECOMMENDED_SERVER_KEYS:
                groups["Principali & Extra (+18)"].append((key, label))
            elif "(EN" in label:
                groups["Cataloghi Inglesi / Multi (EN)"].append((key, label))
            elif "(FR)" in label:
                groups["Cataloghi Francesi (FR)"].append((key, label))
            else:
                groups["Altri"].append((key, label))

        for group_title, items in groups.items():
            if not items:
                continue
            card = QFrame()
            card.setObjectName("card")
            gl = QVBoxLayout(card)
            gl.setContentsMargins(14, 10, 14, 12)
            gl.setSpacing(8)
            g_lbl = QLabel(group_title)
            g_lbl.setObjectName("sectionTitle")
            gl.addWidget(g_lbl)

            grid = QGridLayout()
            grid.setHorizontalSpacing(10)
            grid.setVerticalSpacing(6)
            for col in range(3):
                grid.setColumnStretch(col, 1)
            for idx, (key, label) in enumerate(items):
                cb = QCheckBox(label)
                cb.setChecked(True)
                cb.toggled.connect(self._on_server_checkbox_toggled)
                self._server_checks[key] = cb
                grid.addWidget(cb, idx // 3, idx % 3)
            gl.addLayout(grid)
            vl.addWidget(card)

        vl.addStretch(1)
        return self._wrap_scroll(page)

    def _build_links_tab(self) -> QWidget:
        page = QWidget()
        vl = QVBoxLayout(page)
        vl.setContentsMargins(2, 2, 2, 2)
        vl.setSpacing(8)

        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)

        hdr = QHBoxLayout()
        hdr_lbl = QLabel("Link manga da verificare o fissare nello Store (uno per riga)")
        hdr_lbl.setObjectName("sectionTitle")
        clear_links_btn = QPushButton("Pulisci casella")
        clear_links_btn.setObjectName("miniBtn")
        clear_links_btn.clicked.connect(lambda: self.links_edit.clear())
        hdr.addWidget(hdr_lbl, 1)
        hdr.addWidget(clear_links_btn)
        cl.addLayout(hdr)

        cap = QLabel(
            "Supporta link di MangaDex, MangaWorld, MangaWorldAdult, nHentai (URL o codice) e i siti EN/FR abilitati, salvandoli in pinned_urls.json."
        )
        cap.setObjectName("mutedCaption")
        cap.setWordWrap(True)
        cl.addWidget(cap)

        self.links_edit = QPlainTextEdit()
        self.links_edit.setPlaceholderText(
            "Incolla uno o più link (uno per riga):\n"
            "https://mangadex.org/title/a1c7c817-4e59-43b7-9365-09675a149a6f/one-piece\n"
            "https://www.mangaworld.me/manga/1684/tokyo-revengers\n"
            "https://www.mangaworldadult.org/manga/1234/esempio\n"
            "https://nhentai.net/g/177013/  oppure  177013"
        )
        self.links_edit.setMinimumHeight(110)
        cl.addWidget(self.links_edit, 1)

        self.verify_links_btn = QPushButton("Verifica e Salva link nello Store")
        self.verify_links_btn.setObjectName("verifyBtn")
        self.verify_links_btn.clicked.connect(self._on_verify_and_save_links)
        cl.addWidget(self.verify_links_btn)

        self.links_status_box = QTextEdit()
        self.links_status_box.setReadOnly(True)
        self.links_status_box.setPlaceholderText("Esito verifica per riga (Supportato / Non supportato + badge sorgente)...")
        self.links_status_box.setMinimumHeight(120)
        cl.addWidget(self.links_status_box, 1)

        vl.addWidget(card, 1)
        return page

    def _build_log_tab(self) -> QWidget:
        page = QWidget()
        vl = QVBoxLayout(page)
        vl.setContentsMargins(2, 2, 2, 2)
        vl.setSpacing(8)

        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 10, 14, 12)
        cl.setSpacing(8)

        hdr = QHBoxLayout()
        t = QLabel("Console compilazione (devkitARM MSYS2 / Docker) & Store")
        t.setObjectName("sectionTitle")
        copy_btn = QPushButton("Copia log")
        copy_btn.setObjectName("miniBtn")
        copy_btn.clicked.connect(self._on_copy_log)
        clr_btn = QPushButton("Pulisci")
        clr_btn.setObjectName("miniBtn")
        clr_btn.clicked.connect(lambda: self.log_box.clear())
        hdr.addWidget(t, 1)
        hdr.addWidget(copy_btn)
        hdr.addWidget(clr_btn)
        cl.addLayout(hdr)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setFont(QFont("Consolas", 10))
        self.log_box.setPlaceholderText("L'output della compilazione e dei deploy su SD comparirà qui...")
        cl.addWidget(self.log_box, 1)

        vl.addWidget(card, 1)
        return page

    def _build_footer(self) -> QFrame:
        footer = QFrame()
        footer.setObjectName("footerCard")
        fl = QVBoxLayout(footer)
        fl.setContentsMargins(14, 10, 14, 10)
        fl.setSpacing(8)

        sd_row = QHBoxLayout()
        sd_row.setSpacing(8)
        self.sd_deploy_check = QCheckBox("Invia su SD automaticamente (.3dsx + .cia, sostituisce i vecchi)")
        self.sd_deploy_check.setChecked(True)
        self.sd_deploy_check.toggled.connect(self._on_sd_deploy_toggled)
        self.sd_status_label = QLabel("")
        self.sd_detect_btn = QPushButton("Rileva")
        self.sd_detect_btn.setObjectName("miniBtn")
        self.sd_detect_btn.clicked.connect(self._refresh_sd_status)
        self.sd_refresh_btn = QPushButton("Aggiorna SD")
        self.sd_refresh_btn.setObjectName("secondaryBtn")
        self.sd_refresh_btn.setToolTip("Copia subito release/MangaDS.3dsx e .cia sulla SD senza ricompilare")
        self.sd_refresh_btn.clicked.connect(self._on_update_sd_clicked)
        sd_row.addWidget(self.sd_deploy_check, 1)
        sd_row.addWidget(self.sd_status_label)
        sd_row.addWidget(self.sd_detect_btn)
        sd_row.addWidget(self.sd_refresh_btn)
        fl.addLayout(sd_row)

        action_row = QHBoxLayout()
        action_row.setSpacing(10)

        status_col = QVBoxLayout()
        status_col.setSpacing(4)
        self.footer_status_label = QLabel("Pronto.")
        self.footer_status_label.setObjectName("mutedCaption")
        self.footer_status_label.setMinimumWidth(140)
        self.footer_status_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.build_progress = QProgressBar()
        self.build_progress.setFixedHeight(4)
        self.build_progress.setTextVisible(False)
        self.build_progress.setVisible(False)
        status_col.addWidget(self.footer_status_label)
        status_col.addWidget(self.build_progress)
        action_row.addLayout(status_col, 1)

        self.open_log_btn = QPushButton("Vedi Log")
        self.open_log_btn.setObjectName("secondaryBtn")
        self.open_log_btn.clicked.connect(lambda: self.tabs.setCurrentIndex(3))

        self.build_btn = QPushButton("Compila e Invia su SD (.cia + .3dsx)")
        self.build_btn.setMinimumHeight(36)
        self.build_btn.clicked.connect(self._on_build)

        action_row.addWidget(self.open_log_btn)
        action_row.addWidget(self.build_btn)
        fl.addLayout(action_row)
        return footer

    def _append_log(self, text: str) -> None:
        self.log_box.appendPlainText(text)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if lines and hasattr(self, "footer_status_label"):
            last = lines[-1]
            if len(last) > 95:
                last = last[:92] + "..."
            self.footer_status_label.setText(last)

    def _on_copy_log(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.log_box.toPlainText())
            self.footer_status_label.setText("Log copiato negli appunti.")

    @staticmethod
    def _style_pill(btn: QPushButton, fg: str, bg: str, border: str) -> None:
        btn.setStyleSheet(
            f"QPushButton#pillBtn {{ color: {fg}; background: {bg}; border: 1px solid {border}; "
            f"border-radius: 12px; padding: 4px 10px; font-size: 11.5px; font-weight: 600; }}"
            f"QPushButton#pillBtn:hover {{ border-color: #93c5fd; }}"
        )

    def _sync_ui_indicators(self) -> None:
        use_pw_txt = self.use_pw_txt_check.isChecked()
        prev_load = self._loading_ui
        self._loading_ui = True
        try:
            self.mode_cloud_btn.setChecked(use_pw_txt)
            self.mode_local_btn.setChecked(not use_pw_txt)
        finally:
            self._loading_ui = prev_load

        if use_pw_txt:
            self.mode_hint_label.setText(
                "Modalità Cloud/pw.txt: URL HTTPS, password e PIN Extra vengono compilati da pw.txt (fallback automatico sul 3DS)."
            )
            self.hdr_mode_pill.setText("Cloud (pw.txt)")
            self._style_pill(self.hdr_mode_pill, "#93c5fd", "#152238", "#2563eb")
        else:
            self.mode_hint_label.setText(
                "Modalità Locale Wi-Fi: lascia l'URL vuoto per la scoperta automatica del PC sulla rete locale, oppure inserisci l'IP LAN."
            )
            self.hdr_mode_pill.setText("Locale (Wi-Fi)")
            self._style_pill(self.hdr_mode_pill, "#5eead4", "#112928", "#0d9488")

        enabled = [label.split(" (", 1)[0] for key, label in SERVER_CHECKBOX_SPECS if key in self._server_checks and self._server_checks[key].isChecked()]
        total = len(self._server_checks)
        cnt = len(enabled)
        self.hdr_srv_pill.setText(f"Fonti: {cnt}/{total}")
        self.tabs.setTabText(1, f"Fonti ({cnt}/{total})")
        if cnt == 0:
            self._style_pill(self.hdr_srv_pill, "#fbbf24", "#2a2112", "#d97706")
            self.tab1_srv_summary.setText("Fonti Store attive: nessuna (apri Fonti Store per abilitarne almeno una).")
        else:
            self._style_pill(self.hdr_srv_pill, "#cbd5e1", "#1a212e", "#2d384b")
            preview = ", ".join(enabled[:4])
            extra = f" (+{cnt - 4})" if cnt > 4 else ""
            self.tab1_srv_summary.setText(f"Fonti attive ({cnt}/{total}): {preview}{extra}")

    def _update_build_button_label(self) -> None:
        if self.sd_deploy_check.isChecked():
            self.build_btn.setText("Compila e Invia su SD (.cia + .3dsx)")
        else:
            self.build_btn.setText("Salva metadati e Compila (.cia + .3dsx)")

    def _on_sd_deploy_toggled(self, _checked: bool) -> None:
        self._update_build_button_label()
        if not self._loading_ui:
            self._save_current_preset(sync_store_cfg=False)

    def _refresh_sd_status(self) -> Optional[SdTargetInfo]:
        targets = detect_3ds_sd_cards()
        if targets:
            t = targets[0]
            self._last_sd_target = t
            self.sd_status_label.setText(f"SD rilevata: {t.root} [{t.label}]")
            self.sd_status_label.setStyleSheet("color: #4ade80; font-weight: 600;")
            self.hdr_sd_pill.setText(f"SD: {t.root}")
            self._style_pill(self.hdr_sd_pill, "#4ade80", "#11281d", "#16a34a")
            return t
        self._last_sd_target = None
        self.sd_status_label.setText("Nessuna SD 3DS rilevata")
        self.sd_status_label.setStyleSheet("color: #fbbf24; font-weight: 600;")
        self.hdr_sd_pill.setText("SD: Assente")
        self._style_pill(self.hdr_sd_pill, "#fbbf24", "#2a2112", "#d97706")
        return None

    def _collect_server_flags(self) -> Dict[str, bool]:
        return {k: cb.isChecked() for k, cb in self._server_checks.items()}

    def _set_all_servers(self, checked: bool) -> None:
        self._loading_ui = True
        try:
            for cb in self._server_checks.values():
                cb.setChecked(checked)
        finally:
            self._loading_ui = False
        self._save_current_preset(sync_store_cfg=True)
        self._sync_ui_indicators()
        enabled_cnt = sum(1 for cb in self._server_checks.values() if cb.isChecked())
        self._append_log(f"[STORE] Server abilitati aggiornati: {enabled_cnt}/{len(self._server_checks)} attivi.")

    def _apply_server_preset(self, active_keys: Tuple[str, ...], preset_name: str) -> None:
        active_set = set(active_keys)
        self._loading_ui = True
        try:
            for key, cb in self._server_checks.items():
                cb.setChecked(key in active_set)
        finally:
            self._loading_ui = False
        self._save_current_preset(sync_store_cfg=True)
        self._sync_ui_indicators()
        enabled_cnt = sum(1 for cb in self._server_checks.values() if cb.isChecked())
        self._append_log(f"[STORE] Preset '{preset_name}' applicato ({enabled_cnt}/{len(self._server_checks)} attivi).")

    def _on_server_checkbox_toggled(self, _checked: bool) -> None:
        if self._loading_ui:
            return
        self._save_current_preset(sync_store_cfg=True)
        self._sync_ui_indicators()
        enabled_cnt = sum(1 for cb in self._server_checks.values() if cb.isChecked())
        self._append_log(
            f"[STORE] Server abilitati salvati in store_config.json ({enabled_cnt}/{len(self._server_checks)} attivi)."
        )

    def _load_presets(self) -> Dict[str, Dict[str, str]]:
        merged = {k: dict(v) for k, v in DEFAULT_PRESETS.items()}
        if META_PATH.exists():
            try:
                data = json.loads(META_PATH.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    for k in ("it", "en", "fr"):
                        if isinstance(data.get(k), dict):
                            merged[k].update(data[k])
                    if isinstance(data.get("_store"), dict):
                        merged["_store"] = dict(data["_store"])
            except Exception:
                pass
        return merged

    def _refresh_pw_txt_badge(self) -> Dict[str, str]:
        pw_info = read_pw_txt()
        if pw_info:
            keys = [k for k in ("url", "password", "extra_pin") if k in pw_info]
            self.pw_txt_status_label.setText(f"pw.txt: OK ({', '.join(keys)})")
            self.pw_txt_status_label.setStyleSheet("color: #4ade80; font-weight: 600;")
        else:
            self.pw_txt_status_label.setText("pw.txt: vuoto / assente")
            self.pw_txt_status_label.setStyleSheet("color: #fbbf24; font-weight: 600;")
        return pw_info

    def _apply_mode_fields(self, use_pw_txt: bool) -> Dict[str, str]:
        store = self._presets.get("_store", {})
        pw_info = self._refresh_pw_txt_badge()
        if use_pw_txt:
            self.store_url_edit.setText(str(pw_info.get("url") or ""))
            if "password" in pw_info:
                self.store_pass_edit.setText(pw_info["password"])
            if "extra_pin" in pw_info:
                self.extra_pin_edit.setText(pw_info["extra_pin"])
            else:
                raw_pin = str(store.get("extra_pin") or "277353").strip()
                self.extra_pin_edit.setText(raw_pin if len(raw_pin) == 6 and raw_pin.isdigit() else "277353")
        else:
            local_url = str(store.get("local_url") if "local_url" in store else ("" if pw_info else store.get("url") or ""))
            self.store_url_edit.setText(local_url)
            cfg_pw = read_store_config_password(STORE_CONFIG_PATH)
            local_pw = str(store.get("local_password") or "")
            self.store_pass_edit.setText(cfg_pw if cfg_pw else local_pw)
            raw_pin = str(store.get("extra_pin") or "277353").strip()
            self.extra_pin_edit.setText(raw_pin if len(raw_pin) == 6 and raw_pin.isdigit() else "277353")
        return pw_info

    def _on_reload_pw_txt(self) -> None:
        self._loading_ui = True
        try:
            pw_info = self._apply_mode_fields(self.use_pw_txt_check.isChecked())
        finally:
            self._loading_ui = False
        self._sync_ui_indicators()
        if pw_info:
            keys = [k for k in ("url", "password", "extra_pin") if k in pw_info]
            self._append_log(f"[PW.TXT] Ricaricato ({', '.join(keys)}) da {pw_info['source']}")
        else:
            self._append_log("[PW.TXT] Nessun dato trovato in pw.txt.")

    def _on_clear_store_url(self) -> None:
        self.store_url_edit.clear()
        self.footer_status_label.setText("URL Store svuotato (scoperta automatica Wi-Fi attiva se in modalità locale).")

    def _on_use_pw_txt_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        store = self._presets.setdefault("_store", {})
        if checked:
            store["local_url"] = self.store_url_edit.text().strip()
            store["local_password"] = self.store_pass_edit.text()
        self._loading_ui = True
        try:
            pw_info = self._apply_mode_fields(checked)
        finally:
            self._loading_ui = False
        self._save_current_preset(sync_store_cfg=True)
        self._sync_ui_indicators()
        if checked:
            if pw_info:
                loaded_keys = [k for k in ("password", "extra_pin", "url") if k in pw_info]
                self._append_log(f"[MODALITÀ CLOUD/PW.TXT] Caricati ({', '.join(loaded_keys)}) da {pw_info['source']}")
            else:
                self._append_log("[MODALITÀ PW.TXT] pw.txt vuoto o assente.")
        else:
            self._append_log("[MODALITÀ LOCALE] Impostata compilazione per server PC su Wi-Fi.")

    def _load_store_fields(self) -> None:
        store = self._presets.get("_store", {})
        pw_info = self._refresh_pw_txt_badge()
        self._pw_txt_note = ""
        use_pw_txt = bool(store["use_pw_txt"]) if "use_pw_txt" in store else bool(pw_info)
        cfg_flags = read_store_server_flags(STORE_CONFIG_PATH)
        meta_servers = store.get("servers") if isinstance(store.get("servers"), dict) else {}
        self._loading_ui = True
        try:
            self.use_pw_txt_check.setChecked(use_pw_txt)
            self._apply_mode_fields(use_pw_txt)
            if use_pw_txt and pw_info:
                loaded_keys = [k for k in ("password", "extra_pin", "url") if k in pw_info]
                self._pw_txt_note = f"[PW.TXT] Caricati ({', '.join(loaded_keys)}) da {pw_info['source']}"
            elif not use_pw_txt:
                self._pw_txt_note = "[MODALITÀ LOCALE] Server locale attivo (pw.txt ignorato su tua scelta)."
            self.sd_deploy_check.setChecked(bool(store.get("auto_deploy_sd", True)))
            for key, cb in self._server_checks.items():
                cb.setChecked(bool(cfg_flags.get(key, bool(meta_servers.get(key, True)))))
        finally:
            self._loading_ui = False
        pinned = load_pinned_urls(PINNED_URLS_PATH)
        if pinned:
            self.links_edit.setPlainText("\n".join(pinned))

    def _load_lang_fields(self, code: str) -> None:
        self._current_lang = code
        info = self._presets.get(code, DEFAULT_PRESETS["it"])
        self.title_edit.setText(info["title"])
        self.desc_edit.setText(info["description"])
        self.author_edit.setText(info["author"])

    def _stash_current_lang_edits(self) -> None:
        code = self._current_lang
        if code in self._presets:
            self._presets[code]["title"] = self.title_edit.text().strip() or "MangaDS"
            self._presets[code]["description"] = self.desc_edit.text().strip() or "MangaDS"
            self._presets[code]["author"] = self.author_edit.text().strip() or "MangaDS"

    def _save_current_preset(self, sync_store_cfg: bool = True) -> None:
        self._stash_current_lang_edits()
        use_pw_txt = self.use_pw_txt_check.isChecked()
        url_val = self.store_url_edit.text().strip()
        pw = self.store_pass_edit.text()
        extra_pin = self.extra_pin_edit.text().strip() or "277353"
        server_flags = self._collect_server_flags()
        prev_store = self._presets.get("_store", {}) if isinstance(self._presets.get("_store"), dict) else {}
        if use_pw_txt:
            local_url = str(prev_store.get("local_url") or "")
            local_pw = str(prev_store.get("local_password") or read_store_config_password(STORE_CONFIG_PATH))
        else:
            local_url = url_val
            local_pw = pw
        self._presets["_store"] = {
            "use_pw_txt": use_pw_txt,
            "url": url_val,
            "password": pw,
            "local_url": local_url,
            "local_password": local_pw,
            "extra_pin": extra_pin,
            "servers": server_flags,
            "auto_deploy_sd": self.sd_deploy_check.isChecked(),
        }
        META_PATH.parent.mkdir(parents=True, exist_ok=True)
        META_PATH.write_text(json.dumps(self._presets, indent=2, ensure_ascii=False), encoding="utf-8")
        if sync_store_cfg:
            sync_pw = local_pw if use_pw_txt else pw
            sync_store_config_password(sync_pw, STORE_CONFIG_PATH, lang=self._current_lang, server_flags=server_flags)

    def _on_lang_changed(self) -> None:
        self._stash_current_lang_edits()
        self._load_lang_fields(str(self.lang_combo.currentData() or "it"))

    @staticmethod
    def _toggle_secret(edit: QLineEdit, btn: QPushButton, checked: bool) -> None:
        edit.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)
        btn.setText("Nascondi" if checked else "Mostra")

    def _on_verify_and_save_links(self) -> None:
        raw_lines = [ln.strip() for ln in self.links_edit.toPlainText().splitlines() if ln.strip()]
        results: List[LinkValidation] = [classify_store_link(ln) for ln in raw_lines]

        valid_manga: List[str] = []
        detected_store_url = ""
        supported_cnt = 0
        unsupported_cnt = 0
        html_rows: List[str] = []

        for res in results:
            if res.supported:
                supported_cnt += 1
                st_color, st_label = "#22c55e", "SUPPORTATO"
                if res.is_manga and res.normalized:
                    valid_manga.append(res.normalized)
                elif res.is_store_url and res.normalized and not detected_store_url:
                    detected_store_url = res.normalized
            else:
                unsupported_cnt += 1
                st_color, st_label = "#f87171", "NON SUPPORTATO"

            bg = BADGE_COLORS.get(res.source, "#475569")
            srv_key = source_to_server_key(res.source) if res.supported and res.is_manga else None
            srv_off = bool(srv_key and srv_key in self._server_checks and not self._server_checks[srv_key].isChecked())
            disabled_note = " <span style='color:#fbbf24;'>(spunta server disattivata)</span>" if srv_off else ""
            html_rows.append(
                f"<div style='margin:2px 0;'>"
                f"<span style='color:{st_color};font-weight:700;'>[{st_label}]</span> "
                f"<span style='background:{bg};color:#fff;padding:1px 6px;border-radius:4px;font-weight:600;'>{html_lib.escape(res.source)}</span> "
                f"<span style='color:#e2e8f0;'>{html_lib.escape(res.raw)}</span> "
                f"<span style='color:#94a3b8;'>— {html_lib.escape(res.message)}</span>{disabled_note}"
                f"</div>"
            )

        if detected_store_url and not self.store_url_edit.text().strip():
            self.store_url_edit.setText(detected_store_url)

        self._save_current_preset(sync_store_cfg=True)

        if not raw_lines:
            self.links_status_box.setHtml(
                "<div style='color:#94a3b8;'>Nessun link inserito. Configurazione Store (URL e password) sincronizzata.</div>"
            )
            self._append_log("[STORE] Configurazione Store sincronizzata (store_config.json / build_meta.json).")
            return

        if valid_manga:
            merged, added, dups = save_pinned_urls(valid_manga, PINNED_URLS_PATH, merge_existing=True)
            html_rows.append(
                f"<div style='margin-top:6px;padding-top:4px;border-top:1px solid #2c3340;color:#93c5fd;'>"
                f"<b>Salvati in store_server/pinned_urls.json:</b> {len(merged)} totali "
                f"({added} nuovi, {dups} duplicati ignorati) · Supportati: {supported_cnt} · Non supportati: {unsupported_cnt}"
                f"</div>"
            )
            self._append_log(
                f"[STORE] Verificati {len(results)} link: {supported_cnt} supportati, {unsupported_cnt} non supportati. "
                f"Salvati {len(merged)} link manga in pinned_urls.json ({added} nuovi, {dups} duplicati)."
            )
        else:
            html_rows.append(
                f"<div style='margin-top:6px;padding-top:4px;border-top:1px solid #2c3340;color:#fbbf24;'>"
                f"Nessun link manga valido da salvare in pinned_urls.json "
                f"(Supportati: {supported_cnt}, Non supportati: {unsupported_cnt}). Configurazione Store salvata."
                f"</div>"
            )
            self._append_log("[STORE] Verificati link: nessun link manga da aggiungere a pinned_urls.json.")

        self.links_status_box.setHtml("".join(html_rows))

    def _on_build(self) -> None:
        extra_pin = self.extra_pin_edit.text().strip()
        if extra_pin and (len(extra_pin) != 6 or not extra_pin.isdigit()):
            QMessageBox.warning(
                self,
                "PIN Extra non valido",
                "Il PIN Extra (+18) deve avere esattamente 6 cifre numeriche (oppure lascialo vuoto per usare 277353).",
            )
            return
        if not extra_pin:
            extra_pin = "277353"
            self.extra_pin_edit.setText(extra_pin)
        self._save_current_preset(sync_store_cfg=True)
        code = str(self.lang_combo.currentData() or "it")
        info = self._presets[code]
        update_makefile_metadata(info["title"], info["description"], info["author"])
        self._append_log(
            f"[INFO] Makefile aggiornato ({info['label']} / MANGADS_LANG={code}): "
            f"{info['title']} — {info['description']} ({info['author']})"
        )
        self._append_log(
            f"[INFO] Store config sincronizzata (password {'attiva' if self.store_pass_edit.text() else 'vuota'}, PIN Extra configurato)."
        )
        self.build_btn.setEnabled(False)
        self.build_btn.setText("Compilazione in corso...")
        self.build_progress.setRange(0, 0)
        self.build_progress.setVisible(True)
        self.tabs.setCurrentIndex(3)

        use_pw_txt = self.use_pw_txt_check.isChecked()
        self._thread = QThread(self)
        self._worker = BuildWorker(
            lang=code,
            store_password=self.store_pass_edit.text(),
            store_url=self.store_url_edit.text().strip(),
            extra_pin=extra_pin,
            use_pw_txt=use_pw_txt,
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.log.connect(self._append_log)
        self._worker.finished.connect(self._on_build_done)
        self._worker.finished.connect(self._thread.quit)
        self._thread.start()

    def _deploy_release_to_sd(self) -> Tuple[Optional[str], Optional[str]]:
        target = self._refresh_sd_status()
        if target is None:
            self._append_log("[SD] Nessuna SD 3DS rilevata: file comunque pronti in release/.")
            return None, None
        try:
            deployed = deploy_build_to_sd(target.root, RELEASE_DIR)
            lines = [f"Copiati su SD {target.root} ({target.label}):"]
            for item in deployed:
                status_tag = "sostituito" if item["replaced"] else "nuovo"
                self._append_log(
                    f"[SD] {item['dst']} ({status_tag}, {item['size']} byte, SHA256 OK)"
                )
                lines.append(f"- {item['dst']} ({status_tag})")
            return "\n".join(lines), None
        except Exception as exc:
            err = f"Errore copia su SD ({target.root}): {exc}"
            self._append_log(f"[SD ERRORE] {err}")
            return None, err

    def _on_update_sd_clicked(self) -> None:
        summary, err = self._deploy_release_to_sd()
        if err:
            QMessageBox.warning(self, "Errore invio su SD", err)
        elif summary is None:
            QMessageBox.warning(
                self,
                "SD non rilevata",
                "Nessuna SD 3DS rilevata.\nInserisci la microSD nel PC e riprova.",
            )
        else:
            QMessageBox.information(self, "SD aggiornata", summary)

    def _on_build_done(self, ok: bool, msg: str) -> None:
        self.build_progress.setVisible(False)
        self.build_btn.setEnabled(True)
        self._update_build_button_label()
        self._append_log(f"[{'OK' if ok else 'ERRORE'}] {msg}")
        if not ok:
            QMessageBox.critical(self, "Errore build", msg)
            return

        final_msg = msg
        if self.sd_deploy_check.isChecked():
            summary, err = self._deploy_release_to_sd()
            if err:
                QMessageBox.warning(self, "Build OK, errore copia SD", f"{msg}\n\n{err}")
                return
            if summary:
                final_msg += "\n\n" + summary
            else:
                final_msg += "\n\nNessuna SD 3DS rilevata: file salvati solo in release/."

        QMessageBox.information(self, "Build completata", final_msg)


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_CSS)
    win = BuildGuiWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
