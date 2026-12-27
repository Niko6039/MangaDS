# -*- coding: utf-8 -*-
"""Interfaccia grafica PyQt6 per configurare metadati multilingue (IT/EN/FR), Store Server e compilare MangaDS (.cia / .3dsx)."""

from __future__ import annotations

import html as html_lib
import json
import sys
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QRegularExpression, QThread
from PyQt6.QtGui import QRegularExpressionValidator
from PyQt6.QtWidgets import (
    QApplication,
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
    QPushButton,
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

DARK_CSS = """
QMainWindow, QWidget { background: #111318; color: #e6e8ee; font-family: "Segoe UI", sans-serif; font-size: 13px; }
QFrame#card { background: #181b22; border: 1px solid #262b36; border-radius: 10px; }
QLabel#sectionTitle { color: #93c5fd; font-weight: 700; font-size: 13px; }
QLineEdit, QComboBox, QPlainTextEdit, QTextEdit {
    background: #101217; border: 1px solid #2c3340; border-radius: 6px; padding: 6px 10px; color: #eef0f6;
}
QPushButton { background: #2563eb; border: 1px solid #3b82f6; border-radius: 6px; padding: 8px 16px; color: #fff; font-weight: 600; }
QPushButton:hover { background: #1d4ed8; }
QPushButton:disabled { background: #171a21; border-color: #222630; color: #5b6270; }
QPushButton#secondaryBtn { background: #1f2530; border: 1px solid #343d4d; padding: 6px 12px; color: #dbe2f0; font-weight: 600; }
QPushButton#secondaryBtn:hover { background: #2a3240; border-color: #4b5568; }
QPushButton#verifyBtn { background: #0f766e; border: 1px solid #14b8a6; }
QPushButton#verifyBtn:hover { background: #115e59; }
QPushButton#miniBtn { background: #1f2530; border: 1px solid #343d4d; padding: 3px 10px; font-size: 12px; color: #cbd5e1; }
QPushButton#miniBtn:hover { background: #2a3240; border-color: #4b5568; }
QCheckBox { spacing: 7px; color: #e2e8f0; padding: 2px 4px; }
QCheckBox:disabled { color: #94a3b8; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid #3b4454; background: #101217; }
QCheckBox::indicator:hover { border-color: #60a5fa; }
QCheckBox::indicator:checked { background: #2563eb; border-color: #3b82f6; }
QCheckBox::indicator:checked:disabled { background: #475569; border-color: #64748b; }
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
        self.resize(840, 880)
        self._presets = self._load_presets()
        self._current_lang: str = "it"
        self._loading_ui: bool = True
        self._server_checks: Dict[str, QCheckBox] = {}
        self._thread: QThread | None = None
        self._worker: BuildWorker | None = None

        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(14, 14, 14, 14)
        main.setSpacing(10)

        main.addWidget(self._build_metadata_card())
        main.addWidget(self._build_store_card())

        sd_row = QHBoxLayout()
        self.sd_deploy_check = QCheckBox(
            "Invia automaticamente su SD 3DS rilevata (3ds/MangaDS.3dsx + cia/MangaDS.cia, sostituisce i vecchi)"
        )
        self.sd_deploy_check.setChecked(True)
        self.sd_deploy_check.toggled.connect(self._on_sd_deploy_toggled)
        self.sd_status_label = QLabel("")
        self.sd_detect_btn = QPushButton("Rileva SD")
        self.sd_detect_btn.setObjectName("miniBtn")
        self.sd_detect_btn.clicked.connect(self._refresh_sd_status)
        self.sd_refresh_btn = QPushButton("Aggiorna SD")
        self.sd_refresh_btn.setObjectName("secondaryBtn")
        self.sd_refresh_btn.clicked.connect(self._on_update_sd_clicked)
        sd_row.addWidget(self.sd_deploy_check, 1)
        sd_row.addWidget(self.sd_status_label)
        sd_row.addWidget(self.sd_detect_btn)
        sd_row.addWidget(self.sd_refresh_btn)
        main.addLayout(sd_row)

        self.build_btn = QPushButton("Salva metadati, Compila e Invia su SD (.cia + .3dsx)")
        self.build_btn.clicked.connect(self._on_build)
        main.addWidget(self.build_btn)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setPlaceholderText("Output compilazione (devkitARM MSYS2 / Docker)...")
        main.addWidget(self.log_box, 1)

        self._load_store_fields()
        self._load_lang_fields("it")
        self._loading_ui = False
        self._refresh_sd_status()
        self._update_build_button_label()
        if getattr(self, "_pw_txt_note", ""):
            self.log_box.appendPlainText(self._pw_txt_note)
        self.lang_combo.currentIndexChanged.connect(self._on_lang_changed)

    def _build_metadata_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        ml = QVBoxLayout(card)
        ml.setContentsMargins(12, 12, 12, 12)
        ml.setSpacing(8)

        sec1 = QLabel("1. Metadati e Lingua Build (.cia / .3dsx)")
        sec1.setObjectName("sectionTitle")
        ml.addWidget(sec1)

        row_lang = QHBoxLayout()
        lbl_lang = QLabel("Lingua ROM e metadati:")
        lbl_lang.setFixedWidth(210)
        row_lang.addWidget(lbl_lang)
        self.lang_combo = QComboBox()
        for code in ("it", "en", "fr"):
            info = self._presets[code]
            self.lang_combo.addItem(f"{info['label']} ({code.upper()})", code)
        row_lang.addWidget(self.lang_combo, 1)
        ml.addLayout(row_lang)

        self.title_edit = QLineEdit()
        self.desc_edit = QLineEdit()
        self.author_edit = QLineEdit()
        for lbl, widget in (
            ("Titolo (APP_TITLE):", self.title_edit),
            ("Descrizione (APP_DESCRIPTION):", self.desc_edit),
            ("Autore (APP_AUTHOR):", self.author_edit),
        ):
            r = QHBoxLayout()
            l = QLabel(lbl)
            l.setFixedWidth(210)
            r.addWidget(l)
            r.addWidget(widget, 1)
            ml.addLayout(r)
        return card

    def _build_store_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        sl = QVBoxLayout(card)
        sl.setContentsMargins(12, 12, 12, 12)
        sl.setSpacing(8)

        sec2 = QLabel("2. Store Server & Link Manga da Fissare")
        sec2.setObjectName("sectionTitle")
        sl.addWidget(sec2)

        pwtxt_row = QHBoxLayout()
        self.use_pw_txt_check = QCheckBox("Usa file pw.txt (spuntata = cloud/pw.txt · deselezionata = server locale)")
        self.use_pw_txt_check.setToolTip(
            "Se spuntata carica URL, Password e PIN da pw.txt; se tolta compila per il server locale su Wi-Fi (store_config.json)."
        )
        self.use_pw_txt_check.toggled.connect(self._on_use_pw_txt_toggled)
        self.pw_txt_status_label = QLabel("")
        pwtxt_row.addWidget(self.use_pw_txt_check, 1)
        pwtxt_row.addWidget(self.pw_txt_status_label)
        sl.addLayout(pwtxt_row)

        self.store_url_edit = QLineEdit()
        self.store_url_edit.setPlaceholderText(
            "Opzionale: IP PC LAN o URL HTTPS Render (es. http://192.168.0.198:8787 o https://tuo-store.onrender.com)"
        )
        r_url = QHBoxLayout()
        l_url = QLabel("URL Store Server:")
        l_url.setFixedWidth(210)
        r_url.addWidget(l_url)
        r_url.addWidget(self.store_url_edit, 1)
        sl.addLayout(r_url)

        self.store_pass_edit = QLineEdit()
        self.store_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.store_pass_edit.setPlaceholderText("Password HTTP dello Store (vale per Store e Store Extra; vuota = accesso libero)")
        self.store_pass_edit.setToolTip("Protegge le richieste verso PC / Render sia nello Store normale sia nello Store Extra.")
        self.pass_toggle_btn = QPushButton("Mostra")
        self.pass_toggle_btn.setObjectName("secondaryBtn")
        self.pass_toggle_btn.setCheckable(True)
        self.pass_toggle_btn.setFixedWidth(92)
        self.pass_toggle_btn.toggled.connect(
            lambda checked: self._toggle_secret(self.store_pass_edit, self.pass_toggle_btn, checked)
        )

        r_pw = QHBoxLayout()
        l_pw = QLabel("Password Store Server:")
        l_pw.setFixedWidth(210)
        r_pw.addWidget(l_pw)
        r_pw.addWidget(self.store_pass_edit, 1)
        r_pw.addWidget(self.pass_toggle_btn)
        sl.addLayout(r_pw)

        self.extra_pin_edit = QLineEdit()
        self.extra_pin_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.extra_pin_edit.setMaxLength(6)
        self.extra_pin_edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"^\d{0,6}$")))
        self.extra_pin_edit.setPlaceholderText("PIN 6 cifre su 3DS per sbloccare Store/Libreria Extra (default: 277353)")
        self.extra_pin_edit.setToolTip("PIN a 6 cifre richiesto sul 3DS premendo L/R nella Home per entrare nella sezione Extra (+18).")
        self.extra_pin_toggle_btn = QPushButton("Mostra")
        self.extra_pin_toggle_btn.setObjectName("secondaryBtn")
        self.extra_pin_toggle_btn.setCheckable(True)
        self.extra_pin_toggle_btn.setFixedWidth(92)
        self.extra_pin_toggle_btn.toggled.connect(
            lambda checked: self._toggle_secret(self.extra_pin_edit, self.extra_pin_toggle_btn, checked)
        )

        r_pin = QHBoxLayout()
        l_pin = QLabel("PIN Extra (+18, 6 cifre):")
        l_pin.setFixedWidth(210)
        r_pin.addWidget(l_pin)
        r_pin.addWidget(self.extra_pin_edit, 1)
        r_pin.addWidget(self.extra_pin_toggle_btn)
        sl.addLayout(r_pin)

        srv_hdr = QHBoxLayout()
        srv_hdr.addWidget(QLabel("Server abilitati nello Store (deseleziona quelli non usati / limitati):"), 1)
        self.btn_srv_all = QPushButton("Tutti")
        self.btn_srv_all.setObjectName("miniBtn")
        self.btn_srv_all.clicked.connect(lambda: self._set_all_servers(True))
        self.btn_srv_none = QPushButton("Nessuno")
        self.btn_srv_none.setObjectName("miniBtn")
        self.btn_srv_none.clicked.connect(lambda: self._set_all_servers(False))
        srv_hdr.addWidget(self.btn_srv_all)
        srv_hdr.addWidget(self.btn_srv_none)
        sl.addLayout(srv_hdr)

        srv_grid = QGridLayout()
        srv_grid.setHorizontalSpacing(14)
        srv_grid.setVerticalSpacing(4)
        for idx, (key, label) in enumerate(SERVER_CHECKBOX_SPECS):
            cb = QCheckBox(label)
            cb.setChecked(True)
            cb.toggled.connect(self._on_server_checkbox_toggled)
            self._server_checks[key] = cb
            srv_grid.addWidget(cb, idx // 3, idx % 3)
        sl.addLayout(srv_grid)

        sl.addWidget(QLabel("Link manga da verificare / fissare nello Store (uno per riga):"))
        self.links_edit = QPlainTextEdit()
        self.links_edit.setPlaceholderText(
            "Incolla uno o più link (uno per riga):\n"
            "https://mangadex.org/title/a1c7c817-4e59-43b7-9365-09675a149a6f/one-piece\n"
            "https://www.mangaworld.me/manga/1684/tokyo-revengers\n"
            "https://www.mangaworldadult.org/manga/1234/esempio\n"
            "https://nhentai.net/g/177013/  oppure  177013"
        )
        self.links_edit.setFixedHeight(105)
        sl.addWidget(self.links_edit)

        self.verify_links_btn = QPushButton("Verifica e Salva link nello Store")
        self.verify_links_btn.setObjectName("verifyBtn")
        self.verify_links_btn.clicked.connect(self._on_verify_and_save_links)
        sl.addWidget(self.verify_links_btn)

        self.links_status_box = QTextEdit()
        self.links_status_box.setReadOnly(True)
        self.links_status_box.setPlaceholderText("Esito verifica per riga (Supportato / Non supportato + badge sorgente)...")
        self.links_status_box.setFixedHeight(110)
        sl.addWidget(self.links_status_box)
        return card

    def _update_build_button_label(self) -> None:
        if self.sd_deploy_check.isChecked():
            self.build_btn.setText("Salva metadati, Compila e Invia su SD (.cia + .3dsx)")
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
            self.sd_status_label.setText(f"SD rilevata: {t.root} [{t.label}]")
            self.sd_status_label.setStyleSheet("color: #4ade80; font-weight: 600;")
            return t
        self.sd_status_label.setText("Nessuna SD 3DS rilevata")
        self.sd_status_label.setStyleSheet("color: #fbbf24; font-weight: 600;")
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
        enabled_cnt = sum(1 for cb in self._server_checks.values() if cb.isChecked())
        self.log_box.appendPlainText(f"[STORE] Server abilitati aggiornati: {enabled_cnt}/{len(self._server_checks)} attivi.")

    def _on_server_checkbox_toggled(self, _checked: bool) -> None:
        if self._loading_ui:
            return
        self._save_current_preset(sync_store_cfg=True)
        enabled_cnt = sum(1 for cb in self._server_checks.values() if cb.isChecked())
        self.log_box.appendPlainText(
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
            local_url = str(store.get("local_url") if "local_url" in store else ("" if pw_info else store.get("url") or ""))
            self.store_url_edit.setText(local_url)
            cfg_pw = read_store_config_password(STORE_CONFIG_PATH)
            local_pw = str(store.get("local_password") or "")
            self.store_pass_edit.setText(cfg_pw if cfg_pw else local_pw)
            raw_pin = str(store.get("extra_pin") or "277353").strip()
            self.extra_pin_edit.setText(raw_pin if len(raw_pin) == 6 and raw_pin.isdigit() else "277353")
        return pw_info

    def _on_use_pw_txt_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        store = self._presets.setdefault("_store", {})
        if checked:
            # Stash current local fields before overwriting UI from pw.txt
            store["local_url"] = self.store_url_edit.text().strip()
            store["local_password"] = self.store_pass_edit.text()
        else:
            pass
        self._loading_ui = True
        try:
            pw_info = self._apply_mode_fields(checked)
        finally:
            self._loading_ui = False
        self._save_current_preset(sync_store_cfg=True)
        if checked:
            if pw_info:
                loaded_keys = [k for k in ("password", "extra_pin", "url") if k in pw_info]
                self.log_box.appendPlainText(f"[MODALITÀ CLOUD/PW.TXT] Caricati ({', '.join(loaded_keys)}) da {pw_info['source']}")
            else:
                self.log_box.appendPlainText("[MODALITÀ PW.TXT] pw.txt vuoto o assente.")
        else:
            self.log_box.appendPlainText("[MODALITÀ LOCALE] Impostata compilazione per server PC su Wi-Fi.")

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
        extra_pin = self.extra_pin_edit.text().strip()
        if not extra_pin:
            extra_pin = "277353"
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
            # In modalita cloud/pw.txt preserva la password locale del PC server dentro store_config.json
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
            self.log_box.appendPlainText("[STORE] Configurazione Store sincronizzata (store_config.json / build_meta.json).")
            return

        if valid_manga:
            merged, added, dups = save_pinned_urls(valid_manga, PINNED_URLS_PATH, merge_existing=True)
            html_rows.append(
                f"<div style='margin-top:6px;padding-top:4px;border-top:1px solid #2c3340;color:#93c5fd;'>"
                f"<b>Salvati in store_server/pinned_urls.json:</b> {len(merged)} totali "
                f"({added} nuovi, {dups} duplicati ignorati) · Supportati: {supported_cnt} · Non supportati: {unsupported_cnt}"
                f"</div>"
            )
            self.log_box.appendPlainText(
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
            self.log_box.appendPlainText("[STORE] Verificati link: nessun link manga da aggiungere a pinned_urls.json.")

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
        self.log_box.appendPlainText(
            f"[INFO] Makefile aggiornato ({info['label']} / MANGADS_LANG={code}): "
            f"{info['title']} — {info['description']} ({info['author']})"
        )
        self.log_box.appendPlainText(
            f"[INFO] Store config sincronizzata (password {'attiva' if self.store_pass_edit.text() else 'vuota'}, PIN Extra configurato)."
        )
        self.build_btn.setEnabled(False)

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
        self._worker.log.connect(self.log_box.appendPlainText)
        self._worker.finished.connect(self._on_build_done)
        self._worker.finished.connect(self._thread.quit)
        self._thread.start()

    def _deploy_release_to_sd(self) -> Tuple[Optional[str], Optional[str]]:
        target = self._refresh_sd_status()
        if target is None:
            self.log_box.appendPlainText("[SD] Nessuna SD 3DS rilevata: file comunque pronti in release/.")
            return None, None
        try:
            deployed = deploy_build_to_sd(target.root, RELEASE_DIR)
            lines = [f"Copiati su SD {target.root} ({target.label}):"]
            for item in deployed:
                status_tag = "sostituito" if item["replaced"] else "nuovo"
                self.log_box.appendPlainText(
                    f"[SD] {item['dst']} ({status_tag}, {item['size']} byte, SHA256 OK)"
                )
                lines.append(f"- {item['dst']} ({status_tag})")
            return "\n".join(lines), None
        except Exception as exc:
            err = f"Errore copia su SD ({target.root}): {exc}"
            self.log_box.appendPlainText(f"[SD ERRORE] {err}")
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
        self.build_btn.setEnabled(True)
        self.log_box.appendPlainText(f"[{'OK' if ok else 'ERRORE'}] {msg}")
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
