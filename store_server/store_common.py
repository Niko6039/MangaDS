# -*- coding: utf-8 -*-
"""Configurazione condivisa, normalizzazione URL e modelli per Store Server e Build GUI."""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import multi_sources  # type: ignore
    HAS_MULTI_SOURCES = True
except Exception:
    multi_sources = None
    HAS_MULTI_SOURCES = False

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "store_config.json"
PINNED_PATH = BASE_DIR / "pinned_urls.json"
PW_TXT_CANDIDATES: Tuple[Path, ...] = (BASE_DIR.parent / "pw.txt", BASE_DIR / "pw.txt")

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

# Coppie (chiave_interna, etichetta_UI) per la griglia dei server manga nella GUI
# (nHentai resta separato su Store Extra dedicato e non compare nello Store normale)
SERVER_CHECKBOX_SPECS: Tuple[Tuple[str, str], ...] = (
    ("enable_mangadex", "MangaDex (IT/EN/FR)"),
    ("enable_mangaworld", "MangaWorld (IT)"),
    ("enable_mangaworldadult", "MangaWorldAdult (Extra +18)"),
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
    "enable_mangaworldadult": True,
    "enable_nhentai": True,
    "enabled_sites": dict(DEFAULT_ENABLED_SITES),
    "mangadex_langs": ["it"],
    "use_doh": True,
    "max_page_width": 1200,
    "jpeg_quality": 85,
    "download_workers": 4,
}

_BAD_SD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_UUID_SEARCH_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
_MW_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?(mangaworld\.me|mangaworldadult\.org)(/manga/\d+(?:/[^/?#]+)?)(?:/read/.*)?/?(?:\?.*)?(?:#.*)?$",
    re.I,
)
_NH_URL_RE = re.compile(r"^(?:https?://)?(?:www\.)?nhentai\.net/g/(\d+)(?:/\d+)?/?(?:\?.*)?(?:#.*)?$", re.I)
_NH_CODE_RE = re.compile(r"^(?:#|(?:nh|nhentai)\s*:\s*)?(\d{1,8})$", re.I)


def merge_enabled_sites(raw: Any) -> Dict[str, bool]:
    merged = dict(DEFAULT_ENABLED_SITES)
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k in merged:
                merged[k] = bool(v)
    return merged


def normalize_pinned_url(raw: str) -> Optional[Tuple[str, str]]:
    """Normalizza e valida un link manga o codice supportato dallo Store.

    Restituisce (source_name, canonical_url) oppure None se non riconosciuto.
    """
    text = (raw or "").strip()
    if not text:
        return None
    if _UUID_RE.match(text):
        return "MangaDex", f"https://mangadex.org/title/{text.lower()}"
    low = text.lower()
    if "mangadex.org" in low:
        m = _UUID_SEARCH_RE.search(text)
        if m:
            return "MangaDex", f"https://mangadex.org/title/{m.group(1).lower()}"
        return None
    m_mw = _MW_URL_RE.match(text)
    if m_mw:
        host = m_mw.group(1).lower()
        path = re.sub(r"/{2,}", "/", m_mw.group(2)).rstrip("/")
        if host == "mangaworldadult.org":
            return "MangaWorldAdult", f"https://www.mangaworldadult.org{path}"
        return "MangaWorld", f"https://www.mangaworld.me{path}"
    m_nh_url = _NH_URL_RE.match(text)
    if m_nh_url:
        return "nHentai", f"https://nhentai.net/g/{m_nh_url.group(1)}/"
    m_nh_code = _NH_CODE_RE.match(text)
    if m_nh_code:
        return "nHentai", f"https://nhentai.net/g/{m_nh_code.group(1)}/"
    if HAS_MULTI_SOURCES and multi_sources is not None:
        ms = multi_sources.normalize_multi_url(text)
        if ms:
            return ms
    return None


def is_cloud_mode() -> bool:
    return bool(
        (os.environ.get("RENDER") or "").strip().lower() in ("1", "true", "yes")
        or (os.environ.get("MANGADS_CLOUD_MODE") or "").strip().lower() in ("1", "true", "yes", "on")
    )


def _is_six_digits(val: str) -> bool:
    return len(val) == 6 and val.isdigit()


def parse_pw_txt_content(text: str) -> Dict[str, str]:
    """Analizza pw.txt (una riga semplice oppure pw=/pin=/url=)."""
    if text.startswith("\ufeff"):
        text = text[1:]
    out: Dict[str, str] = {}
    key_rx = re.compile(r"^(pw|password|store_password|pin|extra_pin|url|server)\s*[=:]\s*(.+)$", re.I)
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        m = key_rx.match(line)
        if m:
            k = m.group(1).lower()
            v = m.group(2).strip()
            if not v:
                continue
            if k in ("pw", "password", "store_password"):
                out["password"] = v
            elif k in ("pin", "extra_pin") and _is_six_digits(v):
                out["extra_pin"] = v
            elif k in ("url", "server") and "://" in v:
                out["url"] = v
            continue
        low = line.lower()
        if low.startswith(("http://", "https://")):
            out.setdefault("url", line)
        elif "password" not in out:
            out["password"] = line
        elif _is_six_digits(line) and "extra_pin" not in out:
            out["extra_pin"] = line
    return out


def read_pw_txt(candidates: Optional[Tuple[Path, ...]] = None) -> Dict[str, str]:
    """Restituisce eventuali password/PIN/URL da pw.txt se presente e non vuoto."""
    for cand in (candidates or PW_TXT_CANDIDATES):
        try:
            if not cand.is_file():
                continue
            parsed = parse_pw_txt_content(cand.read_text(encoding="utf-8", errors="replace"))
            if parsed:
                parsed["source"] = str(cand)
                return parsed
        except OSError:
            continue
    return {}


def apply_runtime_env_overrides(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Applica pw.txt locale e variabili d'ambiente cloud/Render (PORT, MANGADS_STORE_PASSWORD, ecc.)."""
    env_port = (os.environ.get("PORT") or "").strip()
    if env_port.isdigit() and 1 <= int(env_port) <= 65535:
        cfg["port"] = int(env_port)
    if not is_cloud_mode():
        pw_info = read_pw_txt()
        pw_url = (pw_info.get("url") or "").strip().lower()
        is_remote_pw_txt = pw_url.startswith("https://") or ".onrender.com" in pw_url
        if "password" in pw_info and not is_remote_pw_txt:
            cfg["store_password"] = pw_info["password"]
    if "MANGADS_STORE_PASSWORD" in os.environ:
        cfg["store_password"] = os.environ["MANGADS_STORE_PASSWORD"]
    env_lang = (os.environ.get("MANGADS_STORE_LANG") or "").strip().lower()
    if env_lang in ("it", "en", "fr"):
        cfg["store_lang"] = env_lang
        cfg["mangadex_langs"] = [env_lang]
    if is_cloud_mode():
        cfg["local_dirs"] = []
        cfg["download_workers"] = min(6, max(4, int(cfg.get("download_workers", 5))))
        cfg["max_page_width"] = min(640, max(480, int(cfg.get("max_page_width", 640))))
        cfg["jpeg_quality"] = min(74, max(65, int(cfg.get("jpeg_quality", 74))))
    return cfg


def load_config(path: Path = CONFIG_PATH) -> Dict[str, Any]:
    defaults: Dict[str, Any] = dict(PORTABLE_STORE_CONFIG_DEFAULTS)
    defaults["enabled_sites"] = dict(DEFAULT_ENABLED_SITES)
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                defaults.update(loaded)
                defaults["enabled_sites"] = merge_enabled_sites(loaded.get("enabled_sites"))
        except Exception as exc:
            print(f"[AVVISO] Errore lettura {path}: {exc}")
    elif not is_cloud_mode():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(defaults, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return apply_runtime_env_overrides(defaults)


def read_store_config_password(path: Path = CONFIG_PATH) -> str:
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return str(data.get("store_password") or "")
    except Exception:
        pass
    return ""


def read_store_server_flags(path: Path = CONFIG_PATH) -> Dict[str, bool]:
    flags: Dict[str, bool] = {key: True for key, _ in SERVER_CHECKBOX_SPECS}
    if not path.is_file():
        return flags
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for key in ("enable_mangadex", "enable_mangaworld", "enable_mangaworldadult"):
                if key in data:
                    flags[key] = bool(data[key])
            flags["enable_nhentai"] = True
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
    if source_name == "MangaWorld":
        return "enable_mangaworld"
    if source_name == "MangaWorldAdult":
        return "enable_mangaworldadult"
    if source_name == "nHentai":
        return "enable_nhentai"
    if source_name in DEFAULT_ENABLED_SITES:
        return f"site:{source_name}"
    return None


def sync_store_config_password(
    password: str,
    path: Path = CONFIG_PATH,
    lang: str = "it",
    server_flags: Optional[Dict[str, bool]] = None,
) -> None:
    """Sincronizza password, lingua catalogo e checkbox server in store_config.json preservando config portabile."""
    cfg: Dict[str, Any] = dict(PORTABLE_STORE_CONFIG_DEFAULTS)
    cfg["enabled_sites"] = dict(DEFAULT_ENABLED_SITES)
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
                cfg["enabled_sites"] = merge_enabled_sites(loaded.get("enabled_sites"))
        except Exception:
            pass
    cfg["store_password"] = password
    if lang in ("it", "en", "fr"):
        cfg["store_lang"] = lang
        cfg["mangadex_langs"] = [lang]
    if isinstance(server_flags, dict):
        for key in ("enable_mangadex", "enable_mangaworld", "enable_mangaworldadult"):
            if key in server_flags:
                cfg[key] = bool(server_flags[key])
        cfg["enable_nhentai"] = True
        sites_cfg = merge_enabled_sites(cfg.get("enabled_sites"))
        for sname in DEFAULT_ENABLED_SITES:
            fkey = f"site:{sname}"
            if fkey in server_flags:
                sites_cfg[sname] = bool(server_flags[fkey])
        cfg["enabled_sites"] = sites_cfg
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def clean_sd_name(name: str, max_len: int = 90) -> str:
    s = _BAD_SD_CHARS.sub(" ", name or "")
    s = re.sub(r"\s+", " ", s).strip(" .")
    if len(s) > max_len:
        s = s[:max_len].rstrip(" .")
    return s or "Manga"


def clean_field(text: str, max_len: int = 0) -> str:
    if not text:
        return ""
    s = str(text).replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = s.replace("**", "").replace("__", "")
    s = re.sub(r"[ \t]+", " ", s).strip()
    s = s.replace("\n", "\\n")
    if max_len and len(s) > max_len:
        s = s[: max_len - 3].rstrip(" ,;.") + "..."
    return s


def human_size(size: int) -> str:
    if size <= 0:
        return ""
    if size < 1024 * 1024:
        return f"{(size + 1023) // 1024} KB"
    tenths = size * 10 // (1024 * 1024)
    if tenths >= 1000:
        return f"{tenths // 10} MB"
    return f"{tenths // 10}.{tenths % 10} MB"


def short_id(prefix: str, key: str) -> str:
    return f"{prefix}_{hashlib.sha1(key.encode('utf-8')).hexdigest()[:12]}"


def natural_key(text: str) -> List[Any]:
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", text or "")]


def get_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


@dataclass
class VolumeEntry:
    id: str
    label: str
    folder: str
    filename: str
    size: int = 0
    pages: int = 0
    source: str = "local"  # local | mangadex | mangaworld | nhentai | ms:*
    local_path: Optional[Path] = None
    remote_ref: str = ""
    referer: str = ""
    manga_id: str = ""
    chapter_refs: List[Tuple[str, str]] = field(default_factory=list)
    cover_url: str = ""
    volume_num: str = ""
    chapter_num: str = ""
    chapters: int = 0


@dataclass
class MangaEntry:
    id: str
    title: str
    source: str
    genres: str = ""
    desc: str = ""
    status: str = ""
    lang: str = ""
    info: str = ""
    cover_url: str = ""
    cover_path: Optional[Path] = None
    cover_cbz: Optional[Path] = None
    remote_url: str = ""
    remote_id: str = ""
    volumes: List[VolumeEntry] = field(default_factory=list)
    total_size: int = 0
    writer: str = ""
    artist: str = ""
    publisher: str = ""
    year: str = ""
    original_lang: str = ""
    format_tags: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    age_rating: str = ""
    reading_direction: str = ""
    rating: str = ""

    def has_cover(self) -> bool:
        return bool(
            self.cover_url
            or (self.cover_path and self.cover_path.is_file())
            or (self.cover_cbz and self.cover_cbz.is_file())
        )


@dataclass
class PrepareJob:
    state: str = "idle"  # idle | busy | ready | error
    done: int = 0
    total: int = 0
    msg: str = ""
    path: Optional[Path] = None
    size: int = 0
    folder: str = ""
    filename: str = ""
    cancel_event: threading.Event = field(default_factory=threading.Event)
