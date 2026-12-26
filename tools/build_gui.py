# -*- coding: utf-8 -*-
"""Interfaccia grafica PyQt6 per configurare metadati multilingue (IT/EN/FR), Store Server e compilare MangaDS (.cia / .3dsx)."""

from __future__ import annotations

import ctypes
import hashlib
import html as html_lib
import ipaddress
import json
import os
import re
import shutil
import string
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

from PyQt6.QtCore import QObject, QThread, pyqtSignal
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

ROOT_DIR = Path(__file__).resolve().parent.parent
MAKEFILE_PATH = ROOT_DIR / "Makefile"
BUILD_PS1 = ROOT_DIR / "tools" / "build.ps1"
META_PATH = ROOT_DIR / "tools" / "build_meta.json"
RELEASE_DIR = ROOT_DIR / "release"
STORE_DIR = ROOT_DIR / "store_server"
STORE_CONFIG_PATH = STORE_DIR / "store_config.json"
PINNED_URLS_PATH = STORE_DIR / "pinned_urls.json"

if str(STORE_DIR) not in sys.path:
    sys.path.insert(0, str(STORE_DIR))

try:
    import multi_sources as _multi_sources
except Exception:
    _multi_sources = None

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

DEFAULT_ENABLED_SITES: Dict[str, bool] = {
    "DynastyScans": True,
    "MangaPill": True,
    "WeebCentral": True,
    "MangaKatana": True,
    "NamiComi": True,
    "FMTeam": True,
    "SushiScan": True,
    "ScanVF": True,
    "LelScans": True,
}

# Coppie (chiave_interna, etichetta_UI) per la griglia 3x4 dei server Store
SERVER_CHECKBOX_SPECS: Tuple[Tuple[str, str], ...] = (
    ("enable_mangadex", "MangaDex (IT/EN/FR)"),
    ("enable_mangaworld", "MangaWorld (IT)"),
    ("enable_nhentai", "nHentai (+18)"),
    ("site:MangaPill", "MangaPill (EN)"),
    ("site:WeebCentral", "WeebCentral (EN)"),
    ("site:MangaKatana", "MangaKatana (EN)"),
    ("site:DynastyScans", "DynastyScans (EN)"),
    ("site:NamiComi", "NamiComi (EN/FR)"),
    ("site:FMTeam", "FMTeam (FR)"),
    ("site:SushiScan", "SushiScan (FR)"),
    ("site:ScanVF", "Scan-VF (FR)"),
    ("site:LelScans", "LelScans (FR)"),
)

PORTABLE_STORE_CONFIG_DEFAULTS: Dict[str, Any] = {
    "port": 8787,
    "discovery_port": 8788,
    "local_dirs": [],
    "cache_dir": "cache",
    "store_password": "",
    "store_lang": "it",
    "enable_mangadex": True,
    "enable_mangaworld": True,
    "enable_nhentai": True,
    "enabled_sites": dict(DEFAULT_ENABLED_SITES),
    "mangadex_langs": ["it"],
    "use_doh": True,
    "max_page_width": 1200,
    "jpeg_quality": 85,
    "download_workers": 4,
}

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_UUID_SEARCH_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
_MW_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?(mangaworld\.me|mangaworldadult\.org)(/manga/\d+(?:/[^/?#]+)?)(?:/read/.*)?/?(?:\?.*)?(?:#.*)?$",
    re.I,
)
_NH_URL_RE = re.compile(r"^(?:https?://)?(?:www\.)?nhentai\.net/g/(\d+)(?:/\d+)?/?(?:\?.*)?(?:#.*)?$", re.I)
_NH_CODE_RE = re.compile(r"^(?:#|(?:nh|nhentai)\s*:\s*)?(\d{1,8})$", re.I)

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
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid #3b4454; background: #101217; }
QCheckBox::indicator:hover { border-color: #60a5fa; }
QCheckBox::indicator:checked { background: #2563eb; border-color: #3b82f6; }
"""


@dataclass
class LinkValidation:
    raw: str
    supported: bool
    source: str
    normalized: str = ""
    is_manga: bool = False
    is_store_url: bool = False
    message: str = ""


def _is_store_server_url(raw: str) -> Optional[str]:
    """Riconosce un URL HTTP/HTTPS dello Store Server locale/LAN (IP, localhost, .local o porta esplicita)."""
    text = raw.strip()
    if not text.lower().startswith(("http://", "https://")):
        return None
    parsed = urlparse(text)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return None
    host = parsed.hostname.lower()
    known_manga_hosts = (
        "mangadex.org",
        "mangaworld.me",
        "mangaworldadult.org",
        "nhentai.net",
        "dynasty-scans.com",
        "mangapill.com",
        "weebcentral.com",
        "mangakatana.com",
        "namicomi.com",
        "fmteam.fr",
        "sushiscan.net",
        "scan-vf.net",
        "lelscans.net",
    )
    if any(host == d or host.endswith("." + d) for d in known_manga_hosts):
        return None
    is_ip = False
    try:
        ipaddress.ip_address(host)
        is_ip = True
    except ValueError:
        is_ip = False
    is_local_host = host == "localhost" or host.endswith((".local", ".lan", ".home"))
    has_port = parsed.port is not None
    store_paths = ("/ping", "/catalog", "/rescan", "/add_url")
    has_store_path = any((parsed.path or "").startswith(p) for p in store_paths)
    if not (is_ip or is_local_host or has_port or has_store_path):
        return None
    netloc = parsed.netloc
    clean_url = urlunparse((parsed.scheme.lower(), netloc, "", "", "", ""))
    return clean_url


def classify_store_link(raw_line: str) -> LinkValidation:
    """Valida una singola riga incollata dall'utente e restituisce esito + badge sorgente."""
    text = (raw_line or "").strip()
    if not text:
        return LinkValidation(raw=raw_line, supported=False, source="Vuoto", message="Riga vuota")

    # 1) MangaDex bare UUID
    if _UUID_RE.match(text):
        uuid_lo = text.lower()
        return LinkValidation(
            raw=text,
            supported=True,
            source="MangaDex",
            normalized=f"https://mangadex.org/title/{uuid_lo}",
            is_manga=True,
            message=f"UUID MangaDex -> https://mangadex.org/title/{uuid_lo}",
        )

    low = text.lower()

    # 2) MangaDex URL
    if "mangadex.org" in low:
        m = _UUID_SEARCH_RE.search(text)
        if m:
            uuid_lo = m.group(1).lower()
            return LinkValidation(
                raw=text,
                supported=True,
                source="MangaDex",
                normalized=f"https://mangadex.org/title/{uuid_lo}",
                is_manga=True,
                message="Titolo MangaDex valido",
            )
        return LinkValidation(
            raw=text,
            supported=False,
            source="MangaDex",
            message="URL MangaDex senza UUID del titolo",
        )

    # 3) MangaWorld (.me) e MangaWorldAdult (.org)
    m_mw = _MW_URL_RE.match(text)
    if m_mw:
        host = m_mw.group(1).lower()
        path = re.sub(r"/{2,}", "/", m_mw.group(2)).rstrip("/")
        if host == "mangaworldadult.org":
            norm = f"https://www.mangaworldadult.org{path}"
            return LinkValidation(
                raw=text,
                supported=True,
                source="MangaWorldAdult",
                normalized=norm,
                is_manga=True,
                message="Manga MangaWorldAdult (.org) valido",
            )
        norm = f"https://www.mangaworld.me{path}"
        return LinkValidation(
            raw=text,
            supported=True,
            source="MangaWorld",
            normalized=norm,
            is_manga=True,
            message="Manga MangaWorld (.me) valido",
        )

    if "mangaworldadult.org" in low:
        return LinkValidation(
            raw=text,
            supported=False,
            source="MangaWorldAdult",
            message="Usa un link a un manga specifico (/manga/<id>/...)",
        )
    if "mangaworld.me" in low:
        return LinkValidation(
            raw=text,
            supported=False,
            source="MangaWorld",
            message="Usa un link a un manga specifico (/manga/<id>/...)",
        )

    # 4) nHentai URL o codice
    m_nh_url = _NH_URL_RE.match(text)
    if m_nh_url:
        code = m_nh_url.group(1)
        return LinkValidation(
            raw=text,
            supported=True,
            source="nHentai",
            normalized=f"https://nhentai.net/g/{code}/",
            is_manga=True,
            message=f"Galleria nHentai #{code} valida",
        )
    if "nhentai.net" in low:
        return LinkValidation(
            raw=text,
            supported=False,
            source="nHentai",
            message="URL nHentai non valido (atteso /g/<codice>/)",
        )
    m_nh_code = _NH_CODE_RE.match(text)
    if m_nh_code:
        code = m_nh_code.group(1)
        return LinkValidation(
            raw=text,
            supported=True,
            source="nHentai",
            normalized=f"https://nhentai.net/g/{code}/",
            is_manga=True,
            message=f"Codice nHentai #{code} -> https://nhentai.net/g/{code}/",
        )

    # 5) Siti EN / FR supportati in sostituzione di MangaWorld
    if _multi_sources is not None:
        ms = _multi_sources.normalize_multi_url(text)
        if ms:
            src_name, norm_u = ms
            lang_hint = "FR" if src_name in ("FMTeam", "SushiScan", "ScanVF", "LelScans") else "EN"
            return LinkValidation(
                raw=text,
                supported=True,
                source=src_name,
                normalized=norm_u,
                is_manga=True,
                message=f"Titolo {src_name} ({lang_hint}) supportato",
            )

    # 6) HTTP Store Server URL
    store_url = _is_store_server_url(text)
    if store_url:
        return LinkValidation(
            raw=text,
            supported=True,
            source="Store Server",
            normalized=store_url,
            is_manga=False,
            is_store_url=True,
            message="URL Store Server HTTP riconosciuto (non aggiunto a pinned_urls.json)",
        )

    return LinkValidation(
        raw=text,
        supported=False,
        source="Sconosciuto",
        message="Link o formato non supportato dallo Store",
    )


def load_pinned_urls(path: Path = PINNED_URLS_PATH) -> List[str]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(x).strip() for x in data if str(x).strip()]
    except Exception:
        pass
    return []


def save_pinned_urls(
    new_urls: List[str],
    path: Path = PINNED_URLS_PATH,
    merge_existing: bool = True,
) -> Tuple[List[str], int, int]:
    """Salva i link manga validi in pinned_urls.json deduplicandoli.

    Restituisce (lista_finale, nuovi_aggiunti, duplicati_saltati).
    """
    existing = load_pinned_urls(path) if merge_existing else []
    merged: List[str] = []
    seen = set()
    for u in existing:
        res = classify_store_link(u)
        canon = res.normalized if (res.supported and res.is_manga and res.normalized) else u.strip()
        key = canon.lower()
        if canon and key not in seen:
            seen.add(key)
            merged.append(canon)

    added = 0
    dups = 0
    for u in new_urls:
        canon = u.strip()
        if not canon:
            continue
        key = canon.lower()
        if key in seen:
            dups += 1
            continue
        seen.add(key)
        merged.append(canon)
        added += 1

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return merged, added, dups


def read_store_config_password(path: Path = STORE_CONFIG_PATH) -> str:
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return str(data.get("store_password") or "")
    except Exception:
        pass
    return ""


def read_store_server_flags(path: Path = STORE_CONFIG_PATH) -> Dict[str, bool]:
    flags: Dict[str, bool] = {key: True for key, _ in SERVER_CHECKBOX_SPECS}
    if not path.is_file():
        return flags
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for key in ("enable_mangadex", "enable_mangaworld", "enable_nhentai"):
                if key in data:
                    flags[key] = bool(data[key])
            sites = data.get("enabled_sites")
            if isinstance(sites, dict):
                for sname in DEFAULT_ENABLED_SITES:
                    if sname in sites:
                        flags[f"site:{sname}"] = bool(sites[sname])
    except Exception:
        pass
    return flags


def source_to_server_key(source_name: str) -> Optional[str]:
    if source_name == "MangaDex":
        return "enable_mangadex"
    if source_name in ("MangaWorld", "MangaWorldAdult"):
        return "enable_mangaworld"
    if source_name == "nHentai":
        return "enable_nhentai"
    if source_name in DEFAULT_ENABLED_SITES:
        return f"site:{source_name}"
    return None


def sync_store_config_password(
    password: str,
    path: Path = STORE_CONFIG_PATH,
    lang: str = "it",
    server_flags: Optional[Dict[str, bool]] = None,
) -> None:
    """Sincronizza password, lingua catalogo e checkbox server in store_server/store_config.json preservando config portabile."""
    cfg: Dict[str, Any] = dict(PORTABLE_STORE_CONFIG_DEFAULTS)
    cfg["enabled_sites"] = dict(DEFAULT_ENABLED_SITES)
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
                if isinstance(loaded.get("enabled_sites"), dict):
                    merged_sites = dict(DEFAULT_ENABLED_SITES)
                    for k, v in loaded["enabled_sites"].items():
                        if k in merged_sites:
                            merged_sites[k] = bool(v)
                    cfg["enabled_sites"] = merged_sites
        except Exception:
            pass
    cfg["store_password"] = password
    if lang in ("it", "en", "fr"):
        cfg["store_lang"] = lang
        cfg["mangadex_langs"] = [lang]
    if isinstance(server_flags, dict):
        for key in ("enable_mangadex", "enable_mangaworld", "enable_nhentai"):
            if key in server_flags:
                cfg[key] = bool(server_flags[key])
        sites_cfg = dict(cfg.get("enabled_sites") or DEFAULT_ENABLED_SITES)
        for sname in DEFAULT_ENABLED_SITES:
            fkey = f"site:{sname}"
            if fkey in server_flags:
                sites_cfg[sname] = bool(server_flags[fkey])
        cfg["enabled_sites"] = sites_cfg
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def update_makefile_metadata(title: str, description: str, author: str) -> None:
    text = MAKEFILE_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")
    text = re.sub(r"^APP_TITLE\s*:=.*$", f"APP_TITLE\t:=\t{title}", text, flags=re.M)
    text = re.sub(r"^APP_DESCRIPTION\s*:=.*$", f"APP_DESCRIPTION\t:=\t{description}", text, flags=re.M)
    text = re.sub(r"^APP_AUTHOR\s*:=.*$", f"APP_AUTHOR\t:=\t{author}", text, flags=re.M)
    MAKEFILE_PATH.write_text(text, encoding="utf-8", newline="\n")


@dataclass
class SdTargetInfo:
    root: Path
    label: str
    score: int
    removable: bool


def _windows_volume_label(drive_root: str) -> str:
    try:
        buf = ctypes.create_unicode_buffer(261)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(drive_root),
            buf,
            len(buf),
            None,
            None,
            None,
            None,
            0,
        )
        return buf.value.strip() if ok else ""
    except Exception:
        return ""


def _score_3ds_sd_root(root: Path, removable: bool) -> int:
    score = 0
    if (root / "Nintendo 3DS").is_dir():
        score += 10
    if (root / "3ds").is_dir():
        score += 5
    if (root / "luma").is_dir():
        score += 5
    if (root / "boot.firm").is_file():
        score += 5
    if (root / "boot.3dsx").is_file():
        score += 5
    if (root / "cia").is_dir():
        score += 3
    if score > 0 and removable:
        score += 2
    return score


def detect_3ds_sd_cards() -> List[SdTargetInfo]:
    """Rileva automaticamente la microSD 3DS collegata controllando i marker standard (Nintendo 3DS, 3ds, luma, boot.firm, cia)."""
    found: List[SdTargetInfo] = []
    if os.name == "nt":
        get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
        for letter in string.ascii_uppercase:
            if letter == "C":
                continue
            drv = f"{letter}:\\"
            dtype = int(get_drive_type(ctypes.c_wchar_p(drv)))
            # 2 = DRIVE_REMOVABLE, 3 = DRIVE_FIXED (lettori USB/SD visti come fissi)
            if dtype not in (2, 3):
                continue
            root = Path(drv)
            try:
                if not root.is_dir():
                    continue
            except OSError:
                continue
            removable = dtype == 2
            score = _score_3ds_sd_root(root, removable)
            if score >= 3:
                lbl = _windows_volume_label(drv) or "SD 3DS"
                found.append(SdTargetInfo(root=root, label=lbl, score=score, removable=removable))
    else:
        user = os.environ.get("USER") or ""
        bases = [
            Path("/Volumes"),
            Path("/mnt"),
            Path("/media"),
            *( [Path("/media") / user, Path("/run/media") / user] if user else [] ),
        ]
        seen = set()
        for base in bases:
            if not base.is_dir():
                continue
            try:
                for cand in base.iterdir():
                    if not cand.is_dir():
                        continue
                    rc = cand.resolve()
                    if rc in seen:
                        continue
                    seen.add(rc)
                    score = _score_3ds_sd_root(cand, True)
                    if score >= 3:
                        found.append(SdTargetInfo(root=cand, label=cand.name, score=score, removable=True))
            except OSError:
                continue

    found.sort(key=lambda x: (x.score, x.removable), reverse=True)
    return found


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def deploy_build_to_sd(sd_root: Path, release_dir: Path = RELEASE_DIR) -> List[Dict[str, Any]]:
    """Copia MangaDS.3dsx in <SD>/3ds/ e MangaDS.cia in <SD>/cia/ sostituendo eventuali file precedenti e verificando SHA256."""
    pairs = [
        (release_dir / "MangaDS.3dsx", sd_root / "3ds" / "MangaDS.3dsx"),
        (release_dir / "MangaDS.cia", sd_root / "cia" / "MangaDS.cia"),
    ]
    for src, _ in pairs:
        if not src.is_file():
            raise FileNotFoundError(f"File build mancante: {src}")

    results: List[Dict[str, Any]] = []
    for src, dst in pairs:
        replaced = dst.exists()
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(f".{dst.name}.tmp")
        try:
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        src_sha = _sha256_file(src)
        dst_sha = _sha256_file(dst)
        if src_sha != dst_sha:
            raise RuntimeError(f"Verifica SHA256 fallita per {dst}")
        results.append(
            {
                "src": str(src),
                "dst": str(dst),
                "replaced": replaced,
                "size": dst.stat().st_size,
                "sha256": dst_sha,
            }
        )
    return results


class BuildWorker(QObject):
    log = pyqtSignal(str)
    finished = pyqtSignal(bool, str)

    def __init__(self, lang: str = "it") -> None:
        super().__init__()
        self.lang = lang if lang in ("it", "en", "fr") else "it"

    def run(self) -> None:
        try:
            cmd = [
                "powershell",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(BUILD_PS1),
            ]
            env = os.environ.copy()
            env["MANGADS_LANG"] = self.lang
            proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT_DIR),
                env=env,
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
                self.finished.emit(True, f"Build completata ({self.lang.upper()}): release/MangaDS.cia e release/MangaDS.3dsx pronti.")
            else:
                self.finished.emit(False, f"Build fallita (codice {rc}).")
        except Exception as exc:
            self.finished.emit(False, f"Errore: {exc}")


class BuildGuiWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MangaDS — Build & Store Configurator (.cia / .3dsx)")
        self.resize(820, 840)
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

        # ---- Card 1: Metadati ROM (.cia / .3dsx) ----
        meta_card = QFrame()
        meta_card.setObjectName("card")
        ml = QVBoxLayout(meta_card)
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

        main.addWidget(meta_card)

        # ---- Card 2: Store Server & Verifica Multi-Link ----
        store_card = QFrame()
        store_card.setObjectName("card")
        sl = QVBoxLayout(store_card)
        sl.setContentsMargins(12, 12, 12, 12)
        sl.setSpacing(8)

        sec2 = QLabel("2. Store Server & Link Manga da Fissare")
        sec2.setObjectName("sectionTitle")
        sl.addWidget(sec2)

        self.store_url_edit = QLineEdit()
        self.store_url_edit.setPlaceholderText("Opzionale: IP/URL del tuo PC Server (es. http://192.168.0.198:8787)")
        r_url = QHBoxLayout()
        l_url = QLabel("URL Store Server:")
        l_url.setFixedWidth(210)
        r_url.addWidget(l_url)
        r_url.addWidget(self.store_url_edit, 1)
        sl.addLayout(r_url)

        self.store_pass_edit = QLineEdit()
        self.store_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.store_pass_edit.setPlaceholderText("Password opzionale dello Store (vuota = accesso libero)")
        self.pass_toggle_btn = QPushButton("Mostra")
        self.pass_toggle_btn.setObjectName("secondaryBtn")
        self.pass_toggle_btn.setCheckable(True)
        self.pass_toggle_btn.setFixedWidth(92)
        self.pass_toggle_btn.toggled.connect(self._on_toggle_password)

        r_pw = QHBoxLayout()
        l_pw = QLabel("Password Store:")
        l_pw.setFixedWidth(210)
        r_pw.addWidget(l_pw)
        r_pw.addWidget(self.store_pass_edit, 1)
        r_pw.addWidget(self.pass_toggle_btn)
        sl.addLayout(r_pw)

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
        self.links_status_box.setPlaceholderText(
            "Esito verifica per riga (Supportato / Non supportato + badge sorgente)..."
        )
        self.links_status_box.setFixedHeight(110)
        sl.addWidget(self.links_status_box)

        main.addWidget(store_card)

        # ---- SD 3DS Deploy + Build Action + Output ----
        sd_row = QHBoxLayout()
        self.sd_deploy_check = QCheckBox(
            "Invia automaticamente su SD 3DS rilevata (3ds/MangaDS.3dsx + cia/MangaDS.cia, sostituisce i vecchi)"
        )
        self.sd_deploy_check.setChecked(True)
        self.sd_deploy_check.toggled.connect(self._on_sd_deploy_toggled)
        self.sd_status_label = QLabel("")
        self.sd_refresh_btn = QPushButton("Aggiorna SD")
        self.sd_refresh_btn.setObjectName("miniBtn")
        self.sd_refresh_btn.clicked.connect(self._refresh_sd_status)
        sd_row.addWidget(self.sd_deploy_check, 1)
        sd_row.addWidget(self.sd_status_label)
        sd_row.addWidget(self.sd_refresh_btn)
        main.addLayout(sd_row)

        self.build_btn = QPushButton("Salva metadati, Compila e Invia su SD (.cia + .3dsx)")
        self.build_btn.clicked.connect(self._on_build)
        main.addWidget(self.build_btn)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setPlaceholderText("Output compilazione (devkitARM MSYS2 / Docker)...")
        main.addWidget(self.log_box, 1)

        # Carica valori iniziali
        self._load_store_fields()
        self._load_lang_fields("it")
        self._loading_ui = False
        self._refresh_sd_status()
        self._update_build_button_label()
        self.lang_combo.currentIndexChanged.connect(self._on_lang_changed)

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
        self.log_box.appendPlainText(
            f"[STORE] Server abilitati aggiornati: {enabled_cnt}/{len(self._server_checks)} attivi."
        )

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

    def _load_store_fields(self) -> None:
        store = self._presets.get("_store", {})
        self.store_url_edit.setText(str(store.get("url") or ""))
        cfg_pw = read_store_config_password(STORE_CONFIG_PATH)
        meta_pw = str(store.get("password") or "")
        self.store_pass_edit.setText(cfg_pw if cfg_pw else meta_pw)
        cfg_flags = read_store_server_flags(STORE_CONFIG_PATH)
        meta_servers = store.get("servers") if isinstance(store.get("servers"), dict) else {}
        self._loading_ui = True
        try:
            self.sd_deploy_check.setChecked(bool(store.get("auto_deploy_sd", True)))
            for key, cb in self._server_checks.items():
                val = cfg_flags.get(key, bool(meta_servers.get(key, True)))
                cb.setChecked(bool(val))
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
        pw = self.store_pass_edit.text()
        server_flags = self._collect_server_flags()
        self._presets["_store"] = {
            "url": self.store_url_edit.text().strip(),
            "password": pw,
            "servers": server_flags,
            "auto_deploy_sd": self.sd_deploy_check.isChecked(),
        }
        META_PATH.parent.mkdir(parents=True, exist_ok=True)
        META_PATH.write_text(json.dumps(self._presets, indent=2, ensure_ascii=False), encoding="utf-8")
        if sync_store_cfg:
            sync_store_config_password(
                pw,
                STORE_CONFIG_PATH,
                lang=self._current_lang,
                server_flags=server_flags,
            )

    def _on_lang_changed(self) -> None:
        self._stash_current_lang_edits()
        code = str(self.lang_combo.currentData() or "it")
        self._load_lang_fields(code)

    def _on_toggle_password(self, checked: bool) -> None:
        if checked:
            self.store_pass_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.pass_toggle_btn.setText("Nascondi")
        else:
            self.store_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.pass_toggle_btn.setText("Mostra")

    def _on_verify_and_save_links(self) -> None:
        raw_lines = [ln.strip() for ln in self.links_edit.toPlainText().splitlines() if ln.strip()]
        results: List[LinkValidation] = [classify_store_link(ln) for ln in raw_lines]

        valid_manga: List[str] = []
        detected_store_url = ""
        supported_cnt = 0
        unsupported_cnt = 0
        html_rows: List[str] = []

        badge_colors = {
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

        for idx, res in enumerate(results, 1):
            if res.supported:
                supported_cnt += 1
                st_color = "#22c55e"
                st_label = "SUPPORTATO"
                if res.is_manga and res.normalized:
                    valid_manga.append(res.normalized)
                elif res.is_store_url and res.normalized and not detected_store_url:
                    detected_store_url = res.normalized
            else:
                unsupported_cnt += 1
                st_color = "#f87171"
                st_label = "NON SUPPORTATO"

            bg = badge_colors.get(res.source, "#475569")
            raw_esc = html_lib.escape(res.raw)
            msg_esc = html_lib.escape(res.message)
            src_esc = html_lib.escape(res.source)
            srv_key = source_to_server_key(res.source) if res.supported and res.is_manga else None
            srv_off = bool(srv_key and srv_key in self._server_checks and not self._server_checks[srv_key].isChecked())
            disabled_note = (
                " <span style='color:#fbbf24;'>(spunta server disattivata)</span>" if srv_off else ""
            )
            html_rows.append(
                f"<div style='margin:2px 0;'>"
                f"<span style='color:{st_color};font-weight:700;'>[{st_label}]</span> "
                f"<span style='background:{bg};color:#fff;padding:1px 6px;border-radius:4px;font-weight:600;'>{src_esc}</span> "
                f"<span style='color:#e2e8f0;'>{raw_esc}</span> "
                f"<span style='color:#94a3b8;'>— {msg_esc}</span>{disabled_note}"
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
            summary = (
                f"<div style='margin-top:6px;padding-top:4px;border-top:1px solid #2c3340;color:#93c5fd;'>"
                f"<b>Salvati in store_server/pinned_urls.json:</b> {len(merged)} totali "
                f"({added} nuovi, {dups} duplicati ignorati) · Supportati: {supported_cnt} · Non supportati: {unsupported_cnt}"
                f"</div>"
            )
            html_rows.append(summary)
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
            self.log_box.appendPlainText(
                f"[STORE] Verificati {len(results)} link: nessun link manga da aggiungere a pinned_urls.json."
            )

        self.links_status_box.setHtml("".join(html_rows))

    def _on_build(self) -> None:
        self._save_current_preset(sync_store_cfg=True)
        code = str(self.lang_combo.currentData() or "it")
        info = self._presets[code]
        update_makefile_metadata(info["title"], info["description"], info["author"])
        self.log_box.appendPlainText(
            f"[INFO] Makefile aggiornato ({info['label']} / MANGADS_LANG={code}): "
            f"{info['title']} — {info['description']} ({info['author']})"
        )
        self.log_box.appendPlainText(
            f"[INFO] Store config sincronizzata (password {'attiva' if self.store_pass_edit.text() else 'vuota'})."
        )
        self.build_btn.setEnabled(False)

        self._thread = QThread(self)
        self._worker = BuildWorker(lang=code)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.log.connect(self.log_box.appendPlainText)
        self._worker.finished.connect(self._on_build_done)
        self._worker.finished.connect(self._thread.quit)
        self._thread.start()

    def _on_build_done(self, ok: bool, msg: str) -> None:
        self.build_btn.setEnabled(True)
        self.log_box.appendPlainText(f"[{'OK' if ok else 'ERRORE'}] {msg}")
        if not ok:
            QMessageBox.critical(self, "Errore build", msg)
            return

        final_msg = msg
        if self.sd_deploy_check.isChecked():
            target = self._refresh_sd_status()
            if target is None:
                warn = "[SD] Nessuna SD 3DS rilevata: file comunque pronti in release/."
                self.log_box.appendPlainText(warn)
                final_msg += "\n\nNessuna SD 3DS rilevata: file salvati solo in release/."
            else:
                try:
                    deployed = deploy_build_to_sd(target.root, RELEASE_DIR)
                    lines = [f"Copiati su SD {target.root} ({target.label}):"]
                    for item in deployed:
                        status_tag = "sostituito" if item["replaced"] else "nuovo"
                        self.log_box.appendPlainText(
                            f"[SD] {item['dst']} ({status_tag}, {item['size']} byte, SHA256 OK)"
                        )
                        lines.append(f"- {item['dst']} ({status_tag})")
                    final_msg += "\n\n" + "\n".join(lines)
                except Exception as exc:
                    err = f"Errore copia su SD ({target.root}): {exc}"
                    self.log_box.appendPlainText(f"[SD ERRORE] {err}")
                    QMessageBox.warning(self, "Build OK, errore copia SD", f"{msg}\n\n{err}")
                    return

        QMessageBox.information(self, "Build completata", final_msg)


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_CSS)
    win = BuildGuiWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
