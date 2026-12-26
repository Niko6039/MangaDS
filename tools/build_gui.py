# -*- coding: utf-8 -*-
"""Interfaccia grafica PyQt6 per configurare i metadati multilingue (IT/EN/FR) e compilare MangaDS (.cia / .3dsx)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict

from PyQt6.QtCore import QObject, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
MAKEFILE_PATH = ROOT_DIR / "Makefile"
BUILD_PS1 = ROOT_DIR / "tools" / "build.ps1"
META_PATH = ROOT_DIR / "tools" / "build_meta.json"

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
QLineEdit, QComboBox, QPlainTextEdit {
    background: #101217; border: 1px solid #2c3340; border-radius: 6px; padding: 6px 10px; color: #eef0f6;
}
QPushButton { background: #2563eb; border: 1px solid #3b82f6; border-radius: 6px; padding: 8px 16px; color: #fff; font-weight: 600; }
QPushButton:hover { background: #1d4ed8; }
QPushButton:disabled { background: #171a21; border-color: #222630; color: #5b6270; }
"""


def update_makefile_metadata(title: str, description: str, author: str) -> None:
    text = MAKEFILE_PATH.read_text(encoding="utf-8")
    text = re.sub(r"^APP_TITLE\s*:=.*$", f"APP_TITLE\t:=\t{title}", text, flags=re.M)
    text = re.sub(r"^APP_DESCRIPTION\s*:=.*$", f"APP_DESCRIPTION\t:=\t{description}", text, flags=re.M)
    text = re.sub(r"^APP_AUTHOR\s*:=.*$", f"APP_AUTHOR\t:=\t{author}", text, flags=re.M)
    MAKEFILE_PATH.write_text(text, encoding="utf-8")


class BuildWorker(QObject):
    log = pyqtSignal(str)
    finished = pyqtSignal(bool, str)

    def run(self) -> None:
        try:
            cmd = [
                "powershell",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(BUILD_PS1),
            ]
            proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                self.log.emit(line.rstrip("\r\n"))
            rc = proc.wait()
            if rc == 0:
                self.finished.emit(True, "Build completata: MangaDS.cia e MangaDS.3dsx pronti.")
            else:
                self.finished.emit(False, f"Build fallita (codice {rc}).")
        except Exception as exc:
            self.finished.emit(False, f"Errore: {exc}")


class BuildGuiWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MangaDS — Build Configurator (.cia / .3dsx)")
        self.resize(640, 480)
        self._presets = self._load_presets()
        self._thread: QThread | None = None
        self._worker: BuildWorker | None = None

        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(14, 14, 14, 14)
        main.setSpacing(10)

        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 12, 12, 12)
        cl.setSpacing(8)

        row_lang = QHBoxLayout()
        row_lang.addWidget(QLabel("Lingua metadati (.cia / .3dsx):"))
        self.lang_combo = QComboBox()
        for code in ("it", "en", "fr"):
            info = self._presets[code]
            self.lang_combo.addItem(info["label"], code)
        self.lang_combo.currentIndexChanged.connect(self._on_lang_changed)
        row_lang.addWidget(self.lang_combo, 1)
        cl.addLayout(row_lang)

        self.title_edit = QLineEdit()
        self.desc_edit = QLineEdit()
        self.author_edit = QLineEdit()
        self.store_url_edit = QLineEdit()
        self.store_url_edit.setPlaceholderText("http://127.0.0.1:8787  oppure URL del Manga Store")
        self.store_pass_edit = QLineEdit()
        self.store_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.store_pass_edit.setPlaceholderText("Password opzionale dello store")

        for lbl, widget in (
            ("Titolo (APP_TITLE):", self.title_edit),
            ("Descrizione (APP_DESCRIPTION):", self.desc_edit),
            ("Autore (APP_AUTHOR):", self.author_edit),
            ("Link Manga Store:", self.store_url_edit),
            ("Password Store:", self.store_pass_edit),
        ):
            r = QHBoxLayout()
            l = QLabel(lbl)
            l.setFixedWidth(210)
            r.addWidget(l)
            r.addWidget(widget, 1)
            cl.addLayout(r)

        main.addWidget(card)

        self.build_btn = QPushButton("Salva metadati e Compila (.cia + .3dsx)")
        self.build_btn.clicked.connect(self._on_build)
        main.addWidget(self.build_btn)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setPlaceholderText("Output compilazione Docker (devkitARM)...")
        main.addWidget(self.log_box, 1)

        self._on_lang_changed()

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

    def _save_current_preset(self) -> None:
        code = self.lang_combo.currentData()
        if code in self._presets:
            self._presets[code]["title"] = self.title_edit.text().strip() or "MangaDS"
            self._presets[code]["description"] = self.desc_edit.text().strip() or "MangaDS"
            self._presets[code]["author"] = self.author_edit.text().strip() or "MangaDS"
        self._presets["_store"] = {
            "url": self.store_url_edit.text().strip(),
            "password": self.store_pass_edit.text(),
        }
        META_PATH.write_text(json.dumps(self._presets, indent=2, ensure_ascii=False), encoding="utf-8")

    def _on_lang_changed(self) -> None:
        code = self.lang_combo.currentData()
        info = self._presets.get(code, DEFAULT_PRESETS["it"])
        self.title_edit.setText(info["title"])
        self.desc_edit.setText(info["description"])
        self.author_edit.setText(info["author"])
        store = self._presets.get("_store", {})
        self.store_url_edit.setText(store.get("url", ""))
        self.store_pass_edit.setText(store.get("password", ""))

    def _on_build(self) -> None:
        self._save_current_preset()
        code = self.lang_combo.currentData()
        info = self._presets[code]
        update_makefile_metadata(info["title"], info["description"], info["author"])
        self.log_box.appendPlainText(
            f"[INFO] Makefile aggiornato ({info['label']}): {info['title']} — {info['description']} ({info['author']})"
        )
        self.build_btn.setEnabled(False)

        self._thread = QThread(self)
        self._worker = BuildWorker()
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.log.connect(self.log_box.appendPlainText)
        self._worker.finished.connect(self._on_build_done)
        self._worker.finished.connect(self._thread.quit)
        self._thread.start()

    def _on_build_done(self, ok: bool, msg: str) -> None:
        self.build_btn.setEnabled(True)
        self.log_box.appendPlainText(f"[{'OK' if ok else 'ERRORE'}] {msg}")
        if ok:
            QMessageBox.information(self, "Build completata", msg)
        else:
            QMessageBox.critical(self, "Errore build", msg)


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_CSS)
    win = BuildGuiWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
