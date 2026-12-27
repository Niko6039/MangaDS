# -*- coding: utf-8 -*-
"""Rilevamento SD 3DS, deploy verificato SHA256, compilazione ROM e validazione link Store."""

from __future__ import annotations

import ctypes
import hashlib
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

from PyQt6.QtCore import QObject, pyqtSignal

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

import store_common  # noqa: E402

try:
    import multi_sources as _multi_sources  # noqa: E402
except Exception:
    _multi_sources = None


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
    is_local_host = host == "localhost" or host.endswith((".local", ".lan", ".home", ".onrender.com"))
    has_port = parsed.port is not None
    has_store_path = any((parsed.path or "").startswith(p) for p in ("/ping", "/catalog", "/rescan", "/add_url"))
    if not (is_ip or is_local_host or has_port or has_store_path):
        return None
    return urlunparse((parsed.scheme.lower(), parsed.netloc, "", "", "", ""))


def classify_store_link(raw_line: str) -> LinkValidation:
    """Valida una singola riga incollata dall'utente e restituisce esito + badge sorgente."""
    text = (raw_line or "").strip()
    if not text:
        return LinkValidation(raw=raw_line, supported=False, source="Vuoto", message="Riga vuota")

    norm = store_common.normalize_pinned_url(text)
    if norm is not None:
        src, canon = norm
        if src == "MangaDex":
            msg = f"UUID MangaDex -> {canon}" if store_common._UUID_RE.match(text) else "Titolo MangaDex valido"
        elif src == "MangaWorldAdult":
            msg = "Manga MangaWorldAdult (.org) valido"
        elif src == "MangaWorld":
            msg = "Manga MangaWorld (.me) valido"
        elif src == "nHentai":
            code = canon.rstrip("/").split("/")[-1]
            msg = f"Galleria nHentai #{code} valida" if "nhentai.net" in text.lower() else f"Codice nHentai #{code} -> {canon}"
        else:
            lang_hint = "FR" if src in ("FMTeam", "SushiScan", "ScanVF", "LelScans") else "EN"
            msg = f"Titolo {src} ({lang_hint}) supportato"
        return LinkValidation(raw=text, supported=True, source=src, normalized=canon, is_manga=True, message=msg)

    low = text.lower()
    if "mangadex.org" in low:
        return LinkValidation(raw=text, supported=False, source="MangaDex", message="URL MangaDex senza UUID del titolo")
    if "mangaworldadult.org" in low:
        return LinkValidation(raw=text, supported=False, source="MangaWorldAdult", message="Usa un link a un manga specifico (/manga/<id>/...)")
    if "mangaworld.me" in low:
        return LinkValidation(raw=text, supported=False, source="MangaWorld", message="Usa un link a un manga specifico (/manga/<id>/...)")
    if "nhentai.net" in low:
        return LinkValidation(raw=text, supported=False, source="nHentai", message="URL nHentai non valido (atteso /g/<codice>/)")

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

    return LinkValidation(raw=text, supported=False, source="Sconosciuto", message="Link o formato non supportato dallo Store")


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
    """Salva i link manga validi in pinned_urls.json deduplicandoli."""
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
    """Rileva automaticamente la microSD 3DS collegata controllando i marker standard."""
    found: List[SdTargetInfo] = []
    if os.name == "nt":
        get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
        for letter in string.ascii_uppercase:
            if letter == "C":
                continue
            drv = f"{letter}:\\"
            dtype = int(get_drive_type(ctypes.c_wchar_p(drv)))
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
            *([Path("/media") / user, Path("/run/media") / user] if user else []),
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


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def deploy_build_to_sd(sd_root: Path, release_dir: Path = RELEASE_DIR) -> List[Dict[str, Any]]:
    """Copia MangaDS.3dsx in <SD>/3ds/ e MangaDS.cia in <SD>/cia/ sostituendo eventuali file vecchi con verifica SHA256."""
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
        src_sha = sha256_file(src)
        dst_sha = sha256_file(dst)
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

    def __init__(
        self,
        lang: str = "it",
        store_password: str = "",
        store_url: str = "",
        extra_pin: str = "277353",
        use_pw_txt: Optional[bool] = None,
    ) -> None:
        super().__init__()
        self.lang = lang if lang in ("it", "en", "fr") else "it"
        self.store_password = store_password
        self.store_url = store_url.strip()
        self.extra_pin = extra_pin.strip()
        self.use_pw_txt = use_pw_txt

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
            env["MANGADS_STORE_PASSWORD"] = self.store_password
            if self.use_pw_txt is not None:
                env["MANGADS_USE_PW_TXT"] = "1" if self.use_pw_txt else "0"
            else:
                env.pop("MANGADS_USE_PW_TXT", None)
            if self.store_url:
                env["MANGADS_STORE_URL"] = self.store_url
            else:
                env.pop("MANGADS_STORE_URL", None)
            if self.extra_pin:
                env["MANGADS_EXTRA_PIN"] = self.extra_pin
            else:
                env.pop("MANGADS_EXTRA_PIN", None)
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
                self.finished.emit(
                    True,
                    f"Build completata ({self.lang.upper()}): release/MangaDS.cia e release/MangaDS.3dsx pronti.",
                )
            else:
                self.finished.emit(False, f"Build fallita (codice {rc}).")
        except Exception as exc:
            self.finished.emit(False, f"Errore: {exc}")
