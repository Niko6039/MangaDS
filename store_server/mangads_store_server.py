# -*- coding: utf-8 -*-
"""Server Wi-Fi locale per lo Store di MangaDS (3DS).

Espone le cartelle manga locali del PC, piu' ricerca/download da MangaDex
(con DoH opzionale) e MangaWorld usando un protocollo HTTP leggero pensato
per il Nintendo 3DS (niente TLS/JSON pesante sulla console).
"""

from __future__ import annotations

import hashlib
import html as html_lib
import io
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from PIL import Image, ImageOps
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

# Integrazione opzionale con gli strumenti gia' presenti in C:\Agy
BASE_DIR = Path(__file__).resolve().parent
AGY_DIR = BASE_DIR.parent.parent
MDEX_DIR = AGY_DIR / "MangaDex_Translator"
MWORLD_DIR = AGY_DIR / "MangaWorld_Downloader"

for _p in (MDEX_DIR, MWORLD_DIR):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

try:
    from doh_resolver import set_doh_enabled, resolve_a_doh  # type: ignore
    HAS_DOH = True
except Exception:
    HAS_DOH = False
    resolve_a_doh = None

_NHENTAI_API_BASE = "https://nhentai.net/api/v2"
_NHENTAI_IMG_CDN = "https://i.nhentai.net"
_NHENTAI_THUMB_CDN = "https://t.nhentai.net"
_NHENTAI_HOSTS = ("nhentai.net", "i.nhentai.net", "t.nhentai.net")
_ORIG_GETADDRINFO = socket.getaddrinfo
_NH_DOH_LOCK = threading.Lock()
_NH_DOH_ACTIVE = False


def _enable_nhentai_doh() -> None:
    global _NH_DOH_ACTIVE
    if _NH_DOH_ACTIVE or not resolve_a_doh:
        return
    with _NH_DOH_LOCK:
        if _NH_DOH_ACTIVE:
            return
        prev_gai = socket.getaddrinfo

        def patched(host, port, family=0, type=0, proto=0, flags=0):
            hs = host.decode("idna", errors="ignore") if isinstance(host, bytes) else str(host or "")
            hl = hs.strip().lower().rstrip(".")
            if any(hl == d or hl.endswith("." + d) for d in _NHENTAI_HOSTS):
                ips = resolve_a_doh(hl)
                if ips:
                    out = []
                    for ip in ips:
                        try:
                            out.extend(_ORIG_GETADDRINFO(ip, port, socket.AF_INET, type, proto, flags))
                        except socket.gaierror:
                            continue
                    if out:
                        return out
            return prev_gai(host, port, family, type, proto, flags)

        socket.getaddrinfo = patched
        _NH_DOH_ACTIVE = True

try:
    from scraper import MangaWorldScraper  # type: ignore
    HAS_MANGAWORLD = True
except Exception:
    HAS_MANGAWORLD = False

CONFIG_PATH = BASE_DIR / "store_config.json"
PINNED_PATH = BASE_DIR / "pinned_urls.json"
COVER_W, COVER_H = 168, 240
THUMB_W, THUMB_H = 56, 80
IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
COVER_NAMES = ("cover.jpg", "cover.jpeg", "cover.png", "cover.webp", "folder.jpg", "folder.png")
_BAD_SD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")


def load_config() -> Dict[str, Any]:
    defaults: Dict[str, Any] = {
        "port": 8787,
        "discovery_port": 8788,
        "local_dirs": [],
        "cache_dir": "cache",
        "enable_mangadex": True,
        "enable_mangaworld": True,
        "enable_nhentai": True,
        "mangadex_langs": ["it"],
        "use_doh": True,
        "max_page_width": 1200,
        "jpeg_quality": 85,
        "download_workers": 4,
    }
    if CONFIG_PATH.is_file():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            defaults.update(loaded)
        except Exception as exc:
            print(f"[AVVISO] Errore lettura {CONFIG_PATH}: {exc}")
    else:
        CONFIG_PATH.write_text(json.dumps(defaults, indent=2, ensure_ascii=False), encoding="utf-8")
    return defaults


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
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)  # strip markdown links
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


def resize_cover_jpeg(raw: bytes, w: int = COVER_W, h: int = COVER_H) -> Optional[bytes]:
    if not raw:
        return None
    if not HAS_PIL:
        return raw if raw.startswith(b"\xff\xd8") else None
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            # Fill + crop centrato verso l'alto (come Target::Fill in MangaDS)
            sw, sh = im.size
            if sw <= 0 or sh <= 0:
                return None
            scale = max(w / sw, h / sh)
            nw, nh = max(w, int(round(sw * scale))), max(h, int(round(sh * scale)))
            im = im.resize((nw, nh), Image.Resampling.LANCZOS)
            left = max(0, (nw - w) // 2)
            im = im.crop((left, 0, left + w, h))
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=60, optimize=True, progressive=False)
            return out.getvalue()
    except Exception:
        return None


def optimize_page_jpeg(raw: bytes, max_width: int = 1200, quality: int = 85) -> Tuple[str, bytes]:
    if not HAS_PIL:
        ext = ".png" if raw.startswith(b"\x89PNG") else ".webp" if len(raw) >= 12 and raw[8:12] == b"WEBP" else ".jpg"
        return ext, raw
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            w, h = im.size
            limit = max_width * 2 if w > h else max_width
            if w > limit and max_width > 0:
                nh = max(1, int(round(h * limit / w)))
                im = im.resize((limit, nh), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=quality, optimize=True, progressive=False)
            return ".jpg", out.getvalue()
    except Exception:
        ext = ".png" if raw.startswith(b"\x89PNG") else ".jpg"
        return ext, raw


@dataclass
class VolumeEntry:
    id: str
    label: str
    folder: str
    filename: str
    size: int = 0
    pages: int = 0
    source: str = "local"  # local | mangadex | mangaworld
    local_path: Optional[Path] = None
    remote_ref: str = ""  # chapter_id o chapter_url (fallback singolo)
    referer: str = ""
    manga_id: str = ""
    chapter_refs: List[Tuple[str, str]] = field(default_factory=list)  # [(ref, label), ...]
    cover_url: str = ""


@dataclass
class MangaEntry:
    id: str
    title: str
    source: str  # Locale | MangaDex | MangaWorld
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

    def has_cover(self) -> bool:
        return bool(self.cover_url or (self.cover_path and self.cover_path.is_file()) or (self.cover_cbz and self.cover_cbz.is_file()))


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


def parse_comic_info(cbz_path: Path) -> Dict[str, Any]:
    out: Dict[str, Any] = {"pages": 0}
    try:
        with zipfile.ZipFile(cbz_path, "r") as zf:
            names = zf.namelist()
            imgs = [n for n in names if not n.endswith("/") and n.lower().endswith(IMG_EXTS)]
            out["pages"] = len(imgs)
            ci_name = next((n for n in names if os.path.basename(n).lower() == "comicinfo.xml"), None)
            if ci_name:
                root = ET.fromstring(zf.read(ci_name))
                def tag(name: str) -> str:
                    el = root.find(name)
                    return el.text.strip() if el is not None and el.text else ""
                out["series"] = tag("Series")
                out["title"] = tag("Title")
                out["genres"] = tag("Genre")
                out["desc"] = tag("Summary")
                out["lang"] = tag("LanguageISO").upper()
                out["status"] = tag("Status")
                out["writer"] = tag("Writer")
    except Exception:
        pass
    return out


def extract_first_image(cbz_path: Path) -> Optional[bytes]:
    try:
        with zipfile.ZipFile(cbz_path, "r") as zf:
            imgs = sorted(
                (n for n in zf.namelist() if not n.endswith("/") and n.lower().endswith(IMG_EXTS)),
                key=natural_key,
            )
            if imgs:
                return zf.read(imgs[0])
    except Exception:
        pass
    return None


class StoreBackend:
    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.cfg = cfg
        raw_cache = Path(cfg.get("cache_dir") or "cache")
        self.cache_dir = raw_cache if raw_cache.is_absolute() else (BASE_DIR / raw_cache)
        self.covers_dir = self.cache_dir / "covers"
        self.cbz_cache_dir = self.cache_dir / "cbz"
        self.covers_dir.mkdir(parents=True, exist_ok=True)
        self.cbz_cache_dir.mkdir(parents=True, exist_ok=True)

        if HAS_DOH and cfg.get("use_doh", True):
            try:
                set_doh_enabled(True)
                _enable_nhentai_doh()
            except Exception:
                pass

        self.lock = threading.Lock()
        self.items: Dict[str, MangaEntry] = {}
        self.volumes: Dict[str, VolumeEntry] = {}
        self.jobs: Dict[str, PrepareJob] = {}
        self.local_ids: List[str] = []
        self.pinned_urls: List[str] = self._load_pinned()
        self.mw_scraper = MangaWorldScraper(timeout=25) if (HAS_MANGAWORLD and cfg.get("enable_mangaworld", True)) else None
        self.session = requests.Session() if HAS_REQUESTS else None
        if self.session:
            self.session.headers.update({"User-Agent": "MangaDS-Store/1.0"})
        self.md_last_req = 0.0
        self.md_lock = threading.Lock()
        self.md_hosted_path = self.cache_dir / "md_hosted_cache.json"
        self.md_hosted_cache: Dict[str, int] = self._load_md_hosted_cache()
        self.md_page_cursor: Dict[Tuple[str, int], int] = {}
        self.prep_sem = threading.Semaphore(2)  # prepara max 2 volumi in parallelo (attivo + successivo)

        self.rescan_local()

    def _load_md_hosted_cache(self) -> Dict[str, int]:
        if not self.md_hosted_path.is_file():
            return {}
        try:
            data = json.loads(self.md_hosted_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): int(v) for k, v in data.items()}
        except Exception:
            pass
        return {}

    def _save_md_hosted_cache(self) -> None:
        try:
            self.md_hosted_path.write_text(json.dumps(self.md_hosted_cache), encoding="utf-8")
        except Exception:
            pass

    def _md_count_hosted(self, mid: str, allowed_langs: List[str]) -> int:
        key = f"{','.join(allowed_langs)}:{mid}"
        with self.lock:
            cached = self.md_hosted_cache.get(key)
        if cached is not None:
            return cached
        params: List[Tuple[str, str]] = [
            ("limit", "1"),
            ("includeExternalUrl", "0"),
            ("includeEmptyPages", "0"),
            ("contentRating[]", "safe"),
            ("contentRating[]", "suggestive"),
        ]
        for lg in allowed_langs:
            params.append(("translatedLanguage[]", lg))
        tot = -1
        try:
            resp = self.session.get(
                f"https://api.mangadex.org/manga/{mid}/feed",
                params=params,
                timeout=8,
            )
            if resp.ok:
                tot = int(resp.json().get("total") or 0)
        except Exception:
            tot = -1
        if tot >= 0:
            with self.lock:
                self.md_hosted_cache[key] = tot
        return max(0, tot)

    def _load_pinned(self) -> List[str]:
        if not PINNED_PATH.is_file():
            return []
        try:
            data = json.loads(PINNED_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(x).strip() for x in data if str(x).strip()]
        except Exception:
            pass
        return []

    def _save_pinned(self) -> None:
        PINNED_PATH.write_text(json.dumps(self.pinned_urls, indent=2, ensure_ascii=False), encoding="utf-8")

    def add_pinned_url(self, url: str) -> Tuple[bool, str]:
        u = url.strip()
        if not u:
            return False, "URL vuoto"
        entry = self._fetch_url_entry(u)
        if not entry:
            return False, "URL non supportato o errore di rete"
        with self.lock:
            if u not in self.pinned_urls:
                self.pinned_urls.append(u)
                self._save_pinned()
            self.items[entry.id] = entry
            if entry.id not in self.local_ids:
                self.local_ids.append(entry.id)
            for v in entry.volumes:
                self.volumes[v.id] = v
        return True, entry.title

    def _fetch_url_entry(self, url: str) -> Optional[MangaEntry]:
        low = url.lower()
        if "mangadex.org" in low:
            m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", low)
            if m:
                return self._md_fetch_manga(m.group(1))
        if "mangaworld" in low and self.mw_scraper:
            try:
                info = self.mw_scraper.fetch_manga(url)
                eid = short_id("mw", info.url)
                vols = self._pack_mw_volumes(info, eid)
                return MangaEntry(
                    id=eid,
                    title=info.title,
                    source="MangaWorld",
                    genres=", ".join(info.genres[:6]),
                    desc=info.description or "",
                    status=info.status or "",
                    lang=(info.language_iso or "it").upper(),
                    info=(f"{len(vols)} {'volume' if len(vols) == 1 else 'volumi'}" if vols else "Apri per dettagli"),
                    cover_url=info.cover_url or "",
                    remote_url=info.url,
                    volumes=vols,
                )
            except Exception as exc:
                print(f"[MW URL] errore: {exc}")
        return None

    def rescan_local(self) -> int:
        new_items: Dict[str, MangaEntry] = {}
        new_vols: Dict[str, VolumeEntry] = {}
        ordered_ids: List[str] = []

        for raw_dir in self.cfg.get("local_dirs", []):
            root = Path(raw_dir)
            if not root.exists() or not root.is_dir():
                continue
            # Cartelle manga (un livello) + eventuali .cbz diretti in radice
            for child in sorted(root.iterdir(), key=lambda p: natural_key(p.name)):
                if child.name.startswith("."):
                    continue
                if child.is_dir():
                    cbzs = sorted(
                        (p for p in child.rglob("*.cbz") if p.is_file() and not p.name.startswith(".")),
                        key=lambda p: natural_key(p.name),
                    )
                    if not cbzs:
                        continue
                    entry = self._build_local_entry(child.name, child, cbzs)
                    new_items[entry.id] = entry
                    ordered_ids.append(entry.id)
                    for v in entry.volumes:
                        new_vols[v.id] = v
                elif child.is_file() and child.suffix.lower() == ".cbz":
                    entry = self._build_local_entry(child.stem, child.parent, [child])
                    new_items[entry.id] = entry
                    ordered_ids.append(entry.id)
                    for v in entry.volumes:
                        new_vols[v.id] = v

        with self.lock:
            # Mantieni eventuali elementi remoti gia' in cache
            for k, v in self.items.items():
                if v.source != "Locale" and k not in new_items:
                    new_items[k] = v
            for k, v in self.volumes.items():
                if v.source != "local" and k not in new_vols:
                    new_vols[k] = v
            self.items = new_items
            self.volumes = new_vols
            self.local_ids = ordered_ids

        # Carica URL fissati in background (non blocca avvio)
        if self.pinned_urls:
            threading.Thread(target=self._refresh_pinned, daemon=True).start()
        return len(ordered_ids)

    def _refresh_pinned(self) -> None:
        for u in list(self.pinned_urls):
            entry = self._fetch_url_entry(u)
            if not entry:
                continue
            with self.lock:
                self.items[entry.id] = entry
                if entry.id not in self.local_ids:
                    self.local_ids.append(entry.id)
                for v in entry.volumes:
                    self.volumes[v.id] = v

    def _build_local_entry(self, name: str, folder: Path, cbzs: List[Path]) -> MangaEntry:
        eid = short_id("loc", str(cbzs[0].resolve()) if len(cbzs) == 1 else str(folder.resolve()))
        title = name
        genres = ""
        desc = ""
        status = ""
        lang = ""
        cover_path: Optional[Path] = None

        # Sidecar metadata opzionale
        for meta_name in ("info.json", "metadata.json"):
            mp = folder / meta_name
            if mp.is_file() and (len(cbzs) > 1 or mp.parent == folder):
                try:
                    meta = json.loads(mp.read_text(encoding="utf-8"))
                    title = str(meta.get("title") or title)
                    g = meta.get("genres") or ""
                    genres = ", ".join(g) if isinstance(g, list) else str(g)
                    desc = str(meta.get("description") or meta.get("summary") or desc)
                    status = str(meta.get("status") or status)
                    lang = str(meta.get("lang") or meta.get("language") or lang).upper()
                    break
                except Exception:
                    pass

        for cname in COVER_NAMES:
            cp = folder / cname
            if cp.is_file():
                cover_path = cp
                break

        first_info = parse_comic_info(cbzs[0])
        if not genres and first_info.get("genres"):
            genres = first_info["genres"]
        if not desc and first_info.get("desc"):
            desc = first_info["desc"]
        if not status and first_info.get("status"):
            status = first_info["status"]
        if not lang and first_info.get("lang"):
            lang = first_info["lang"]
        if len(cbzs) > 1 and first_info.get("series"):
            title = first_info["series"]
        elif len(cbzs) == 1 and first_info.get("title") and title == cbzs[0].stem:
            title = first_info["series"] or title

        total_size = 0
        vols: List[VolumeEntry] = []
        sd_folder = clean_sd_name(title)
        for p in cbzs:
            st = p.stat()
            total_size += st.st_size
            ci = first_info if p == cbzs[0] else {"pages": 0}
            label = p.stem
            if label.lower().startswith(title.lower()):
                trimmed = label[len(title):].lstrip(" -_:")
                if trimmed:
                    label = trimmed
            vid = short_id("locv", str(p.resolve()))
            vols.append(
                VolumeEntry(
                    id=vid,
                    label=label or p.stem,
                    folder=sd_folder,
                    filename=clean_sd_name(p.stem) + ".cbz",
                    size=st.st_size,
                    pages=int(ci.get("pages") or 0),
                    source="local",
                    local_path=p,
                )
            )

        info_text = f"{len(vols)} {'file' if len(vols) == 1 else 'file'}"
        if total_size > 0:
            info_text = f"{len(vols)} {'volume' if len(vols) == 1 else 'volumi'} \u00b7 {human_size(total_size)}"

        return MangaEntry(
            id=eid,
            title=title,
            source="Locale",
            genres=genres,
            desc=desc or "File locale sul PC pronto per il trasferimento Wi-Fi.",
            status=status,
            lang=lang,
            info=info_text,
            cover_path=cover_path,
            cover_cbz=cbzs[0],
            volumes=vols,
            total_size=total_size,
        )

    # ---- MangaDex ----
    def _md_get(self, url: str, params: Optional[dict] = None) -> dict:
        if not self.session:
            raise RuntimeError("requests non installato")
        with self.md_lock:
            wait = 0.25 - (time.monotonic() - self.md_last_req)
            if wait > 0:
                time.sleep(wait)
            resp = self.session.get(url, params=params, timeout=18)
            self.md_last_req = time.monotonic()
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _pick_lang(mapping: Any, prefer: Tuple[str, ...] = ("it", "en", "ja-ro", "ja")) -> str:
        if not isinstance(mapping, dict):
            return ""
        for k in prefer:
            if mapping.get(k):
                return str(mapping[k]).strip()
        for v in mapping.values():
            if v:
                return str(v).strip()
        return ""

    def _md_entry_from_obj(self, obj: dict) -> MangaEntry:
        mid = str(obj["id"])
        attr = obj.get("attributes") or {}
        title = self._pick_lang(attr.get("title"), ("it", "en", "ja-ro", "ja")) or mid
        desc = self._pick_lang(attr.get("description"), ("it", "en")) or "Nessuna descrizione."
        genres_list: List[str] = []
        for tag in attr.get("tags") or []:
            tattr = tag.get("attributes") or {}
            if tattr.get("group") in ("genre", "theme"):
                name = self._pick_lang(tattr.get("name"), ("it", "en"))
                if name:
                    genres_list.append(name)
        status_map = {"ongoing": "In corso", "completed": "Completato", "hiatus": "In pausa", "cancelled": "Cancellato"}
        status = status_map.get(str(attr.get("status") or ""), str(attr.get("status") or ""))
        cover_file = ""
        for rel in obj.get("relationships") or []:
            if rel.get("type") == "cover_art":
                cover_file = str((rel.get("attributes") or {}).get("fileName") or "")
                break
        cover_url = f"https://uploads.mangadex.org/covers/{mid}/{cover_file}.256.jpg" if cover_file else ""
        langs = attr.get("availableTranslatedLanguages") or []
        lang = "IT" if "it" in langs else ("EN" if "en" in langs else (langs[0].upper() if langs else ""))
        return MangaEntry(
            id=short_id("md", mid),
            title=title,
            source="MangaDex",
            genres=", ".join(genres_list[:6]),
            desc=desc,
            status=status,
            lang=lang,
            info=f"{status}" if status else "MangaDex",
            cover_url=cover_url,
            remote_id=mid,
            remote_url=f"https://mangadex.org/title/{mid}",
        )

    def _md_fetch_manga(self, mid: str) -> Optional[MangaEntry]:
        try:
            data = self._md_get(f"https://api.mangadex.org/manga/{mid}", {"includes[]": "cover_art"})
            return self._md_entry_from_obj(data["data"])
        except Exception as exc:
            print(f"[MD fetch] errore: {exc}")
            return None

    def search_mangadex(self, query: str, page: int = 1) -> Tuple[List[MangaEntry], bool]:
        if not (self.cfg.get("enable_mangadex", True) and self.session):
            return [], False
        page = max(1, page)
        allowed_langs = [str(x).lower() for x in (self.cfg.get("mangadex_langs") or ["it"])]
        qkey = query.strip().lower()
        raw_offset = 0 if page == 1 else self.md_page_cursor.get((qkey, page - 1), (page - 1) * 25)
        raw_batch_size = 25
        target_valid = 15
        max_batches = 4
        t_start = time.monotonic()

        entries: List[MangaEntry] = []
        total = raw_offset
        cache_dirty = False

        for _ in range(max_batches):
            params: List[Tuple[str, str]] = [
                ("limit", str(raw_batch_size)),
                ("offset", str(raw_offset)),
                ("includes[]", "cover_art"),
                ("contentRating[]", "safe"),
                ("contentRating[]", "suggestive"),
                ("hasAvailableChapters", "true"),
            ]
            for lg in allowed_langs:
                params.append(("availableTranslatedLanguage[]", lg))
            if query.strip():
                params.append(("title", query.strip()))
                params.append(("order[relevance]", "desc"))
            else:
                params.append(("order[followedCount]", "desc"))
            try:
                with self.md_lock:
                    wait = 0.22 - (time.monotonic() - self.md_last_req)
                    if wait > 0:
                        time.sleep(wait)
                    resp = self.session.get("https://api.mangadex.org/manga", params=params, timeout=15)
                    self.md_last_req = time.monotonic()
                resp.raise_for_status()
                payload = resp.json()
            except Exception as exc:
                print(f"[MD search] errore: {exc}")
                break

            batch = payload.get("data") or []
            total = int(payload.get("total") or 0)
            if not batch:
                break
            raw_offset += len(batch)

            cands: List[dict] = []
            for obj in batch:
                avail = [str(x).lower() for x in ((obj.get("attributes") or {}).get("availableTranslatedLanguages") or [])]
                if allowed_langs and not any(lg in avail for lg in allowed_langs):
                    continue
                cands.append(obj)

            # Filtra via i titoli con 0 capitoli ospitati realmente scaricabili nella lingua scelta
            def check_obj(o: dict) -> Tuple[dict, int]:
                mid = str(o["id"])
                key = f"{','.join(allowed_langs)}:{mid}"
                was_cached = key in self.md_hosted_cache
                cnt = self._md_count_hosted(mid, allowed_langs)
                return o, (cnt if was_cached else -(cnt + 1))

            checked: Dict[str, int] = {}
            with ThreadPoolExecutor(max_workers=5) as ex:
                for o, val in ex.map(check_obj, cands):
                    mid = str(o["id"])
                    if val < 0:
                        cache_dirty = True
                        checked[mid] = (-val) - 1
                    else:
                        checked[mid] = val

            with self.lock:
                for o in cands:
                    mid = str(o["id"])
                    cnt = checked.get(mid, 0)
                    if cnt <= 0:
                        continue
                    e = self._md_entry_from_obj(o)
                    e.info = f"{cnt} cap. ({allowed_langs[0].upper()})"
                    self.items[e.id] = e
                    entries.append(e)

            if len(entries) >= target_valid or raw_offset >= total or (time.monotonic() - t_start) >= 8.5:
                break

        if cache_dirty:
            self._save_md_hosted_cache()
        self.md_page_cursor[(qkey, page)] = raw_offset
        has_next = raw_offset < total
        return entries, has_next

    def _md_fetch_volume_covers(self, mid: str) -> Dict[str, str]:
        """Ritorna mappa {numero_volume: url_cover_originale} da MangaDex (priorità IT, JA, EN)."""
        rank = {"it": 0, "ja": 1, "en": 2}
        best: Dict[str, Tuple[int, str]] = {}
        try:
            payload = self._md_get(
                "https://api.mangadex.org/cover",
                {"manga[]": mid, "limit": "100", "order[volume]": "asc"},
            )
            for c in payload.get("data") or []:
                a = c.get("attributes") or {}
                vol = str(a.get("volume") or "").strip()
                fname = str(a.get("fileName") or "").strip()
                loc = str(a.get("locale") or "").lower()
                if not vol or not fname:
                    continue
                r = rank.get(loc, 9)
                prev = best.get(vol)
                if prev is None or r < prev[0]:
                    best[vol] = (r, f"https://uploads.mangadex.org/covers/{mid}/{fname}")
        except Exception as exc:
            print(f"[MD covers] errore: {exc}")
        return {k: v[1] for k, v in best.items()}

    def _md_load_chapters(self, entry: MangaEntry) -> List[VolumeEntry]:
        langs = [str(x).lower() for x in (self.cfg.get("mangadex_langs") or ["it"])]
        chosen: List[dict] = []
        used_lang = ""
        for lg in langs:
            offset = 0
            found: List[dict] = []
            while offset < 1500:
                params = [
                    ("limit", "100"),
                    ("offset", str(offset)),
                    ("translatedLanguage[]", lg),
                    ("order[volume]", "asc"),
                    ("order[chapter]", "asc"),
                    ("contentRating[]", "safe"),
                    ("contentRating[]", "suggestive"),
                ]
                try:
                    with self.md_lock:
                        wait = 0.25 - (time.monotonic() - self.md_last_req)
                        if wait > 0:
                            time.sleep(wait)
                        resp = self.session.get(
                            f"https://api.mangadex.org/manga/{entry.remote_id}/feed",
                            params=params,
                            timeout=18,
                        )
                        self.md_last_req = time.monotonic()
                    resp.raise_for_status()
                    payload = resp.json()
                except Exception as exc:
                    print(f"[MD feed] errore: {exc}")
                    break
                batch = payload.get("data") or []
                found.extend(batch)
                if len(batch) < 100 or offset + 100 >= int(payload.get("total") or 0):
                    break
                offset += 100
            best_lg: Dict[str, dict] = {}
            for ch in found:
                attr = ch.get("attributes") or {}
                if attr.get("externalUrl"):
                    continue
                pages = int(attr.get("pages") or 0)
                if pages <= 0:
                    continue
                key = f"{attr.get('volume') or ''}|{attr.get('chapter') or ch['id']}"
                prev = best_lg.get(key)
                if not prev or pages > int((prev.get("attributes") or {}).get("pages") or 0):
                    best_lg[key] = ch
            if best_lg:
                chosen = list(best_lg.values())
                used_lang = lg.upper()
                break

        best: Dict[str, dict] = {
            f"{(c.get('attributes') or {}).get('volume') or ''}|{(c.get('attributes') or {}).get('chapter') or c['id']}": c
            for c in chosen
        }

        def ch_sort_key(c: dict) -> Tuple[int, float, str]:
            cs = str((c.get("attributes") or {}).get("chapter") or "").strip()
            m = _NUM_RE.search(cs)
            if m:
                try:
                    return (0, float(m.group(1)), cs.lower())
                except ValueError:
                    pass
            return (1, 99999.0, cs.lower())

        def vol_sort_key(vnum: str) -> Tuple[int, float, str]:
            if not vnum:
                return (2, 99999.0, "")
            m = _NUM_RE.search(vnum)
            if m:
                try:
                    return (0, float(m.group(1)), vnum.lower())
                except ValueError:
                    pass
            return (1, 99999.0, vnum.lower())

        grouped: Dict[str, List[dict]] = {}
        for ch in best.values():
            vnum = str((ch.get("attributes") or {}).get("volume") or "").strip()
            grouped.setdefault(vnum, []).append(ch)

        vol_covers = self._md_fetch_volume_covers(entry.remote_id) if grouped else {}

        vols: List[VolumeEntry] = []
        folder = clean_sd_name(entry.title)
        tag = f"[{used_lang}] " if used_lang else ""
        for vnum in sorted(grouped.keys(), key=vol_sort_key):
            chs = sorted(grouped[vnum], key=ch_sort_key)
            if not vnum and len(chs) > 20:
                batches = [chs[i : i + 15] for i in range(0, len(chs), 15)]
                for bi, b in enumerate(batches, 1):
                    c0 = str((b[0].get("attributes") or {}).get("chapter") or bi)
                    c1 = str((b[-1].get("attributes") or {}).get("chapter") or bi)
                    base_label = f"Capitoli {c0}-{c1}" if c0 != c1 else f"Capitolo {c0}"
                    label = f"{tag}{base_label} ({len(b)} cap.)"
                    fname = clean_sd_name(f"{entry.title} - {base_label}") + ".cbz"
                    refs = [(str(c["id"]), str((c.get("attributes") or {}).get("chapter") or "")) for c in b]
                    pages = sum(int((c.get("attributes") or {}).get("pages") or 0) for c in b)
                    vid = short_id("mdvol", f"{entry.remote_id}|{used_lang}|{base_label}|{refs[0][0]}")
                    vols.append(
                        VolumeEntry(
                            id=vid,
                            label=label,
                            folder=folder,
                            filename=fname,
                            pages=pages,
                            source="mangadex",
                            remote_ref=refs[0][0],
                            manga_id=entry.id,
                            chapter_refs=refs,
                            cover_url=entry.cover_url,
                        )
                    )
                continue

            if vnum:
                base_label = f"Volume {vnum}"
            elif len(grouped) == 1:
                base_label = "Volume Unico" if len(chs) > 1 else "Capitolo 1"
            else:
                base_label = "Capitoli extra"
            label = f"{tag}{base_label} ({len(chs)} cap.)" if len(chs) > 1 else f"{tag}{base_label}"
            fname = clean_sd_name(f"{entry.title} - {base_label}") + ".cbz"
            refs = [(str(c["id"]), str((c.get("attributes") or {}).get("chapter") or "")) for c in chs]
            pages = sum(int((c.get("attributes") or {}).get("pages") or 0) for c in chs)
            vid = short_id("mdvol", f"{entry.remote_id}|{used_lang}|{base_label}|{len(chs)}|{refs[0][0]}")
            vcover = vol_covers.get(vnum, "") or entry.cover_url
            if not vcover and vnum:
                vcover = vol_covers.get(vnum.lstrip("0") or "0", "")
            vols.append(
                VolumeEntry(
                    id=vid,
                    label=label,
                    folder=folder,
                    filename=fname,
                    pages=pages,
                    source="mangadex",
                    remote_ref=refs[0][0],
                    manga_id=entry.id,
                    chapter_refs=refs,
                    cover_url=vcover,
                )
            )
        entry.volumes = vols
        if vols:
            entry.info = f"{len(vols)} {'volume' if len(vols) == 1 else 'volumi'} ({used_lang})"
        else:
            entry.info = "Nessun volume trovato"
        with self.lock:
            for v in vols:
                self.volumes[v.id] = v
        return vols

    # ---- MangaWorld ----
    def search_mangaworld(self, query: str, page: int = 1) -> Tuple[List[MangaEntry], bool]:
        if not (self.cfg.get("enable_mangaworld", True) and self.session and self.mw_scraper):
            return [], False
        page = max(1, page)
        url = "https://www.mangaworld.me/archive"
        params: Dict[str, str] = {"keyword": query.strip()} if query.strip() else {"sort": "most_read"}
        if page > 1:
            params["page"] = str(page)
        try:
            resp = self.session.get(
                url,
                params=params,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36"},
                timeout=18,
            )
            resp.raise_for_status()
            text = resp.text
        except Exception as exc:
            print(f"[MW search] errore: {exc}")
            return [], False

        entries: List[MangaEntry] = []
        seen = set()
        # Estrae tutte le schede <article class="card archive-card"> della pagina MangaWorld
        blocks = re.findall(r'<article[^>]*class="[^"]*archive-card[^"]*"[^>]*>(.*?)</article>', text, re.S | re.I)
        link_re = re.compile(
            r'href="(https?://www\.mangaworld\.me/manga/[^"]+)"[^>]*title="([^"]*)"',
            re.I,
        )
        for blk in blocks:
            m = link_re.search(blk)
            if not m:
                continue
            murl, title = m.group(1), html_lib.unescape(m.group(2)).strip()
            if murl in seen or not title:
                continue
            seen.add(murl)
            cm = re.search(r'<img[^>]+src="([^"]+)"', blk, re.I)
            cover_url = html_lib.unescape(cm.group(1)) if cm else ""
            sm = re.search(r'class="[^"]*status[^"]*"[^>]*>([^<]+)<', blk, re.I)
            status = html_lib.unescape(sm.group(1)).strip() if sm else ""
            gm = re.findall(r'/archive\?genre=[^"]*"[^>]*>([^<]+)<', blk, re.I)
            genres = ", ".join(html_lib.unescape(g).strip() for g in gm[:6])
            dm = re.search(r'class="[^"]*archive-plot[^"]*"[^>]*>(.*?)</p>', blk, re.S | re.I)
            desc = re.sub(r"<[^>]+>", "", html_lib.unescape(dm.group(1))).strip() if dm else ""
            eid = short_id("mw", murl)
            e = MangaEntry(
                id=eid,
                title=title,
                source="MangaWorld",
                genres=genres,
                desc=desc or "Apri per scaricare dettagli e volumi da MangaWorld.",
                status=status,
                lang="IT",
                info=status or "MangaWorld",
                cover_url=cover_url,
                remote_url=murl,
            )
            entries.append(e)

        has_next = bool(entries) and (
            f"page={page + 1}" in text or 'rel="next"' in text or len(entries) >= 20
        )
        with self.lock:
            for e in entries:
                prev = self.items.get(e.id)
                if prev and prev.volumes:
                    e.volumes = prev.volumes
                self.items[e.id] = e
        return entries, has_next

    def _pack_mw_volumes(self, info: Any, entry_id: str) -> List[VolumeEntry]:
        vols: List[VolumeEntry] = []
        folder = clean_sd_name(info.title)
        sorted_vols = sorted(info.volumes, key=lambda v: v.number_key)
        for vol in sorted_vols:
            chs = sorted(vol.chapters, key=lambda c: c.number_key)
            if not chs:
                continue
            vcover = getattr(vol, "cover_url", "") or info.cover_url or ""
            # Normal manga volumes (<= 25 chapters) stay 100% intact.
            # Giant webtoon seasons (e.g. Tower of God Vol.2 with 338 ch.) split into 15-ch parts
            # so PC packing and 3DS Wi-Fi transfer stay fast and safe.
            if (vol.is_loose and len(chs) > 20) or len(chs) > 25:
                prefix = "" if vol.is_loose or not vol.name else f"{vol.name} - "
                batches = [chs[i : i + 15] for i in range(0, len(chs), 15)]
                for bi, b in enumerate(batches, 1):
                    m0 = _NUM_RE.search(b[0].name)
                    m1 = _NUM_RE.search(b[-1].name)
                    c0 = m0.group(1) if m0 else str((bi - 1) * 15 + 1)
                    c1 = m1.group(1) if m1 else str((bi - 1) * 15 + len(b))
                    span = f"Cap. {c0}-{c1}" if c0 != c1 else f"Cap. {c0}"
                    base_label = f"{prefix}Parte {bi} ({span})" if prefix else f"Capitoli {c0}-{c1}"
                    label = f"{base_label} ({len(b)} cap.)" if not prefix else base_label
                    fname = clean_sd_name(f"{info.title} - {base_label}") + ".cbz"
                    refs = [(c.url, c.name) for c in b]
                    vid = short_id("mwvol", f"{info.url}|{base_label}|{len(b)}|{refs[0][0]}")
                    vols.append(
                        VolumeEntry(
                            id=vid,
                            label=label,
                            folder=folder,
                            filename=fname,
                            source="mangaworld",
                            remote_ref=refs[0][0],
                            referer=info.url,
                            manga_id=entry_id,
                            chapter_refs=refs,
                            cover_url=vcover,
                        )
                    )
                continue

            if not vol.is_loose and vol.name:
                base_label = vol.name
            elif len(sorted_vols) == 1:
                base_label = "Volume Unico" if len(chs) > 1 else chs[0].name
            else:
                base_label = "Capitoli extra"
            label = f"{base_label} ({len(chs)} cap.)" if len(chs) > 1 else base_label
            fname = clean_sd_name(f"{info.title} - {base_label}") + ".cbz"
            refs = [(c.url, c.name) for c in chs]
            vid = short_id("mwvol", f"{info.url}|{base_label}|{len(chs)}|{refs[0][0]}")
            vols.append(
                VolumeEntry(
                    id=vid,
                    label=label,
                    folder=folder,
                    filename=fname,
                    source="mangaworld",
                    remote_ref=refs[0][0],
                    referer=info.url,
                    manga_id=entry_id,
                    chapter_refs=refs,
                    cover_url=vcover,
                )
            )
        return vols

    def _mw_load_chapters(self, entry: MangaEntry) -> List[VolumeEntry]:
        if not self.mw_scraper or not entry.remote_url:
            return []
        try:
            info = self.mw_scraper.fetch_manga(entry.remote_url)
        except Exception as exc:
            print(f"[MW item] errore: {exc}")
            return []
        entry.title = info.title or entry.title
        entry.genres = ", ".join(info.genres[:6]) or entry.genres
        entry.desc = info.description or entry.desc
        entry.status = info.status or entry.status
        entry.cover_url = info.cover_url or entry.cover_url
        vols = self._pack_mw_volumes(info, entry.id)
        entry.volumes = vols
        entry.info = f"{len(vols)} {'volume' if len(vols) == 1 else 'volumi'}" if vols else "Nessun volume"
        with self.lock:
            for v in vols:
                self.volumes[v.id] = v
        return vols

    # ---- nHentai (API v2, con risoluzione DoH se DNS bloccato) ----
    @staticmethod
    def _nh_headers() -> Dict[str, str]:
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/json",
            "Referer": "https://nhentai.net/",
        }

    @staticmethod
    def _nh_detect_lang(title: str) -> str:
        low = (title or "").lower()
        if "[italian]" in low or "[ita]" in low:
            return "IT"
        if "[english]" in low or "[eng]" in low:
            return "EN"
        if "[spanish]" in low:
            return "ES"
        if "[french]" in low:
            return "FR"
        if "[chinese]" in low:
            return "ZH"
        if "[japanese]" in low:
            return "JA"
        return ""

    def _nh_fetch_detail(self, code: str) -> Optional[dict]:
        if not self.session:
            return None
        try:
            resp = self.session.get(
                f"{_NHENTAI_API_BASE}/galleries/{code}",
                headers=self._nh_headers(),
                timeout=18,
            )
            if not resp.ok:
                print(f"[NH detail] #{code} HTTP {resp.status_code}")
                return None
            return resp.json()
        except Exception as exc:
            print(f"[NH detail] #{code} errore: {exc}")
            return None

    def _nh_entry_from_summary(self, obj: dict) -> MangaEntry:
        code = str(obj.get("id") or "").strip()
        title = str(obj.get("english_title") or obj.get("japanese_title") or f"nHentai #{code}").strip()
        thumb = str(obj.get("thumbnail") or "").lstrip("/")
        cover_url = f"{_NHENTAI_THUMB_CDN}/{thumb}" if thumb else ""
        pages = int(obj.get("num_pages") or 0)
        favs = int(obj.get("num_favorites") or 0)
        lang = self._nh_detect_lang(title)
        info_str = f"#{code}" + (f" \u00b7 {pages}p" if pages else "")
        desc = f"Codice: #{code} \u00b7 {pages} pagine \u00b7 Preferiti: {favs}. Apri per tag, artista e download CBZ."
        return MangaEntry(
            id=short_id("nh", code),
            title=title,
            source="nHentai",
            genres="",
            desc=desc,
            status=f"{pages} pagine" if pages else "",
            lang=lang,
            info=info_str,
            cover_url=cover_url,
            remote_id=code,
            remote_url=f"https://nhentai.net/g/{code}/",
        )

    def _nh_load_gallery(self, entry: MangaEntry) -> List[VolumeEntry]:
        if not entry.remote_id:
            return []
        data = self._nh_fetch_detail(entry.remote_id)
        if not data:
            return []
        title_obj = data.get("title") or {}
        if isinstance(title_obj, dict):
            title = (
                (title_obj.get("pretty") or "").strip()
                or (title_obj.get("english") or "").strip()
                or (title_obj.get("japanese") or "").strip()
                or entry.title
            )
        else:
            title = str(title_obj).strip() or entry.title
        cover_obj = data.get("cover") or {}
        cover_path = str(cover_obj.get("path") or "").lstrip("/") if isinstance(cover_obj, dict) else ""
        if cover_path:
            entry.cover_url = f"{_NHENTAI_THUMB_CDN}/{cover_path}"

        artists: List[str] = []
        parodies: List[str] = []
        tags: List[str] = []
        langs: List[str] = []
        lang_code = ""
        for t in data.get("tags") or []:
            if not isinstance(t, dict):
                continue
            tt = str(t.get("type") or "")
            tn = str(t.get("name") or "").strip()
            if not tn:
                continue
            if tt == "artist":
                artists.append(tn)
            elif tt == "parody":
                parodies.append(tn)
            elif tt == "tag":
                tags.append(tn)
            elif tt == "language":
                langs.append(tn)
                if tn.lower() == "italian":
                    lang_code = "IT"
                elif tn.lower() == "english" and not lang_code:
                    lang_code = "EN"
                elif tn.lower() == "japanese" and not lang_code:
                    lang_code = "JA"

        pages_count = int(data.get("num_pages") or len(data.get("pages") or []))
        favs = int(data.get("num_favorites") or 0)
        entry.title = title
        chips: List[str] = []
        if artists:
            chips.append(", ".join(artists[:2]))
        if parodies:
            chips.append(", ".join(parodies[:2]))
        chips.extend(tags[:6])
        entry.genres = ", ".join(chips[:8])
        entry.lang = lang_code or self._nh_detect_lang(title)
        entry.status = f"{pages_count} pagine"
        entry.desc = f"Codice: #{entry.remote_id} \u00b7 Preferiti: {favs}" + (
            f" \u00b7 Lingue: {', '.join(langs)}" if langs else ""
        )
        entry.info = f"#{entry.remote_id} \u00b7 {pages_count}p"

        fname = clean_sd_name(f"#{entry.remote_id} - {title}") + ".cbz"
        vid = short_id("nhvol", entry.remote_id)
        vol = VolumeEntry(
            id=vid,
            label=f"Galleria #{entry.remote_id} ({pages_count} pag.)",
            folder="nHentai",
            filename=fname,
            pages=pages_count,
            source="nhentai",
            remote_ref=entry.remote_id,
            referer="https://nhentai.net/",
            manga_id=entry.id,
            chapter_refs=[(entry.remote_id, f"#{entry.remote_id}")],
            cover_url=entry.cover_url,
        )
        entry.volumes = [vol]
        with self.lock:
            self.volumes[vol.id] = vol
        return [vol]

    def search_nhentai(self, query: str, page: int = 1) -> Tuple[List[MangaEntry], bool]:
        if not (self.cfg.get("enable_nhentai", True) and self.session):
            return [], False
        page = max(1, page)
        q = (query or "").strip()

        # Codice diretto o URL nhentai.net/g/<id>
        m_url = re.search(r"nhentai\.net/g/(\d+)", q, re.I)
        m_code = re.match(r"^(?:#|(?:nh|nhentai):)?(\d{1,8})$", q, re.I)
        if m_url or m_code:
            code = m_url.group(1) if m_url else m_code.group(1)
            e = MangaEntry(
                id=short_id("nh", code),
                title=f"nHentai #{code}",
                source="nHentai",
                remote_id=code,
                remote_url=f"https://nhentai.net/g/{code}/",
            )
            vols = self._nh_load_gallery(e)
            if not vols:
                return [], False
            with self.lock:
                self.items[e.id] = e
            return [e], False

        try:
            if q:
                resp = self.session.get(
                    f"{_NHENTAI_API_BASE}/search",
                    params={"query": q, "page": str(page), "sort": "popular"},
                    headers=self._nh_headers(),
                    timeout=18,
                )
            else:
                resp = self.session.get(
                    f"{_NHENTAI_API_BASE}/galleries",
                    params={"page": str(page)},
                    headers=self._nh_headers(),
                    timeout=18,
                )
            if not resp.ok:
                print(f"[NH search] HTTP {resp.status_code}")
                return [], False
            payload = resp.json()
        except Exception as exc:
            print(f"[NH search] errore: {exc}")
            return [], False

        entries: List[MangaEntry] = []
        batch = payload.get("result") or []
        num_pages = int(payload.get("num_pages") or 0)
        with self.lock:
            for obj in batch:
                if not isinstance(obj, dict) or not obj.get("id"):
                    continue
                e = self._nh_entry_from_summary(obj)
                prev = self.items.get(e.id)
                if prev and prev.volumes:
                    e = prev
                self.items[e.id] = e
                entries.append(e)
        has_next = bool(batch) and (page < num_pages if num_pages else len(batch) >= 20)
        return entries, has_next

    # ---- Catalog / item / cover / prepare ----
    def catalog(self, src: str, query: str, page: int = 1) -> Tuple[List[MangaEntry], bool]:
        src = (src or "all").lower()
        q = (query or "").strip()
        ql = q.lower()
        page = max(1, page)
        out: List[MangaEntry] = []
        has_next = False

        if src == "local":
            matched: List[MangaEntry] = []
            with self.lock:
                for eid in self.local_ids:
                    e = self.items.get(eid)
                    if not e:
                        continue
                    if ql and ql not in e.title.lower() and ql not in e.genres.lower() and ql not in e.desc.lower():
                        continue
                    matched.append(e)
            per_page = 20
            start = (page - 1) * per_page
            return matched[start : start + per_page], (start + per_page < len(matched))

        if src == "all" and page == 1:
            with self.lock:
                for eid in self.local_ids:
                    e = self.items.get(eid)
                    if not e:
                        continue
                    if ql and ql not in e.title.lower() and ql not in e.genres.lower() and ql not in e.desc.lower():
                        continue
                    out.append(e)

        if src == "mangaworld":
            mw_items, mw_next = self.search_mangaworld(q, page=page)
            return mw_items, mw_next

        if src == "mangadex":
            md_items, md_next = self.search_mangadex(q, page=page)
            return md_items, md_next

        if src == "nhentai":
            nh_items, nh_next = self.search_nhentai(q, page=page)
            return nh_items, nh_next

        # src == "all": scorri prima MangaWorld (IT, 168+ pagine) + MangaDex (IT) insieme
        mw_items, mw_next = self.search_mangaworld(q, page=page)
        out.extend(mw_items)
        md_items, md_next = self.search_mangadex(q, page=page)
        out.extend(md_items)
        has_next = mw_next or md_next
        return out, has_next

    def get_item(self, eid: str) -> Optional[MangaEntry]:
        with self.lock:
            e = self.items.get(eid)
        if not e:
            return None
        if not e.volumes:
            if e.source == "MangaDex" and e.remote_id:
                self._md_load_chapters(e)
            elif e.source == "MangaWorld" and e.remote_url:
                self._mw_load_chapters(e)
            elif e.source == "nHentai" and e.remote_id:
                self._nh_load_gallery(e)
        return e

    def get_cover(self, eid: str, small: bool = False) -> Optional[bytes]:
        w, h = (THUMB_W, THUMB_H) if small else (COVER_W, COVER_H)
        cache_file = self.covers_dir / f"{eid}_{w}x{h}.jpg"
        if cache_file.is_file():
            return cache_file.read_bytes()
        with self.lock:
            e = self.items.get(eid)
        if not e:
            return None
        raw: Optional[bytes] = None
        if e.cover_path and e.cover_path.is_file():
            raw = e.cover_path.read_bytes()
        elif e.cover_cbz and e.cover_cbz.is_file():
            raw = extract_first_image(e.cover_cbz)
        elif e.cover_url and self.session:
            try:
                headers = {"Referer": e.remote_url} if e.remote_url else {}
                resp = self.session.get(e.cover_url, headers=headers, timeout=15)
                if resp.ok:
                    raw = resp.content
            except Exception:
                raw = None
        if not raw:
            return None
        jpg = resize_cover_jpeg(raw, w, h)
        if jpg:
            cache_file.write_bytes(jpg)
        return jpg

    def prepare_volume(self, vid: str) -> PrepareJob:
        with self.lock:
            v = self.volumes.get(vid)
            job = self.jobs.get(vid)
        if not v:
            return PrepareJob(state="error", msg="Volume non trovato")
        if v.source == "local" and v.local_path and v.local_path.is_file():
            return PrepareJob(
                state="ready",
                path=v.local_path,
                size=v.local_path.stat().st_size,
                folder=v.folder,
                filename=v.filename,
                msg="Pronto",
            )
        cached = self.cbz_cache_dir / f"{vid}_vol4.cbz"
        if cached.is_file() and cached.stat().st_size > 0:
            return PrepareJob(
                state="ready",
                path=cached,
                size=cached.stat().st_size,
                folder=v.folder,
                filename=v.filename,
                msg="In cache sul PC",
            )
        if job and job.state in ("busy", "ready", "error"):
            return job
        new_job = PrepareJob(state="busy", done=0, total=max(1, v.pages), msg="Avvio download sul PC...")
        with self.lock:
            self.jobs[vid] = new_job
        threading.Thread(target=self._run_prepare, args=(v, cached, new_job), daemon=True).start()
        return new_job

    def _run_prepare(self, v: VolumeEntry, out_path: Path, job: PrepareJob) -> None:
        tmp = out_path.with_suffix(".cbz.part")
        max_w = int(self.cfg.get("max_page_width", 1200))
        qual = int(self.cfg.get("jpeg_quality", 85))
        workers = max(1, min(6, int(self.cfg.get("download_workers", 4))))
        job.msg = "In coda sul PC..."
        acquired = False
        try:
            self.prep_sem.acquire()
            acquired = True
            chapters = v.chapter_refs if v.chapter_refs else [(v.remote_ref, v.label)]
            # 1) Raccogli la lista pagine di tutti i capitoli del volume
            ch_pages: List[Tuple[str, List[str]]] = []
            total_pages = 0
            for ci, (cref, _cname) in enumerate(chapters):
                job.msg = f"Indice cap. {ci + 1}/{len(chapters)}..."
                urls: List[str] = []
                if v.source == "mangadex":
                    payload = self._md_get(f"https://api.mangadex.org/at-home/server/{cref}")
                    base = str(payload.get("baseUrl") or "").rstrip("/")
                    ch = payload.get("chapter") or {}
                    h = str(ch.get("hash") or "")
                    files = ch.get("data") or []
                    urls = [f"{base}/data/{h}/{f}" for f in files]
                elif v.source == "mangaworld" and self.mw_scraper:
                    urls = self.mw_scraper.fetch_chapter_pages(cref)
                elif v.source == "nhentai":
                    nh_data = self._nh_fetch_detail(cref)
                    if nh_data:
                        pages_raw = nh_data.get("pages") or []
                        pages_sorted = sorted(
                            (p for p in pages_raw if isinstance(p, dict) and p.get("path")),
                            key=lambda p: int(p.get("number", 0)),
                        )
                        urls = [f"{_NHENTAI_IMG_CDN}/{p['path'].lstrip('/')}" for p in pages_sorted]
                if urls:
                    ch_pages.append((cref, urls))
                    total_pages += len(urls)
                    job.total = max(1, total_pages)
            if not ch_pages or total_pages == 0:
                raise RuntimeError("Nessuna pagina trovata")

            with self.lock:
                meta = self.items.get(v.manga_id) if v.manga_id else None

            # 2) Scarica la copertina reale (prima quella specifica del volume, poi quella della serie)
            cover_bytes: Optional[bytes] = None
            cover_ext = ".jpg"
            cover_candidates: List[str] = []
            if v.cover_url:
                cover_candidates.append(v.cover_url)
            if meta and meta.cover_url and meta.cover_url not in cover_candidates:
                cover_candidates.append(meta.cover_url)
            if self.session and cover_candidates:
                expanded: List[str] = []
                for cu in cover_candidates:
                    if v.source == "mangadex" and cu.endswith(".256.jpg"):
                        expanded.append(cu[:-8])
                    expanded.append(cu)
                cov_headers = {"Referer": v.referer or (meta.remote_url if meta else "")} if (v.referer or (meta and meta.remote_url)) else {}
                for cu in expanded:
                    try:
                        cr = self.session.get(cu, headers=cov_headers, timeout=15)
                        if cr.ok and cr.content:
                            cover_ext, cover_bytes = optimize_page_jpeg(cr.content, max_width=max_w, quality=qual)
                            break
                    except Exception:
                        continue

            job.total = total_pages
            job.done = 0
            done_lock = threading.Lock()
            page_num = 1

            # 3) Scrive capitolo per capitolo nel CBZ (RAM contenuta anche per volumi grandi)
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
                if cover_bytes:
                    zf.writestr(f"0000_cover{cover_ext}", cover_bytes)
                for ci, (cref, urls) in enumerate(ch_pages):
                    headers = (
                        {"Referer": cref}
                        if v.source == "mangaworld"
                        else ({"Referer": "https://nhentai.net/"} if v.source == "nhentai" else {})
                    )
                    ch_results: Dict[int, Tuple[str, bytes]] = {}

                    def dl_one(idx: int, url: str, ref: str = cref, hdr: Dict[str, str] = headers) -> Tuple[int, str, bytes]:
                        if v.source == "mangaworld" and self.mw_scraper:
                            raw = self.mw_scraper.download_bytes(url, referer=ref)
                        else:
                            r = self.session.get(url, headers=hdr, timeout=25)
                            r.raise_for_status()
                            raw = r.content
                        ext, opt = optimize_page_jpeg(raw, max_width=max_w, quality=qual)
                        return idx, ext, opt

                    with ThreadPoolExecutor(max_workers=workers) as ex:
                        futs = [ex.submit(dl_one, i, u) for i, u in enumerate(urls)]
                        for fut in as_completed(futs):
                            idx, ext, opt = fut.result()
                            ch_results[idx] = (ext, opt)
                            with done_lock:
                                job.done += 1
                                job.msg = f"PC: {job.done}/{job.total} pag. (cap.{ci + 1}/{len(ch_pages)})"

                    for i in range(len(urls)):
                        ext, opt = ch_results[i]
                        zf.writestr(f"{page_num:04d}{ext}", opt)
                        page_num += 1

                if meta:
                    def xe(s: str) -> str:
                        return html_lib.escape(s or "", quote=False)
                    ci_xml = (
                        '<?xml version="1.0" encoding="utf-8"?>\n'
                        "<ComicInfo>\n"
                        f"  <Series>{xe(meta.title)}</Series>\n"
                        f"  <Title>{xe(v.label)}</Title>\n"
                        f"  <Genre>{xe(meta.genres)}</Genre>\n"
                        f"  <Summary>{xe(meta.desc)}</Summary>\n"
                        f"  <LanguageISO>{xe(meta.lang.lower())}</LanguageISO>\n"
                        f"  <Status>{xe(meta.status)}</Status>\n"
                        f"  <PageCount>{total_pages + (1 if cover_bytes else 0)}</PageCount>\n"
                        "</ComicInfo>\n"
                    )
                    zf.writestr("ComicInfo.xml", ci_xml.encode("utf-8"))
            tmp.replace(out_path)
            job.path = out_path
            job.size = out_path.stat().st_size
            job.folder = v.folder
            job.filename = v.filename
            job.state = "ready"
            job.msg = "Pronto"
        except Exception as exc:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
            job.state = "error"
            job.msg = str(exc)[:120]
        finally:
            if acquired:
                self.prep_sem.release()


BACKEND: Optional[StoreBackend] = None


def format_item(e: MangaEntry) -> str:
    return "\n".join(
        [
            "@ITEM",
            f"id={e.id}",
            f"title={clean_field(e.title, 120)}",
            f"source={clean_field(e.source, 24)}",
            f"genres={clean_field(e.genres, 120)}",
            f"desc={clean_field(e.desc, 420)}",
            f"status={clean_field(e.status, 32)}",
            f"lang={clean_field(e.lang, 12)}",
            f"info={clean_field(e.info, 48)}",
            f"cover={1 if e.has_cover() else 0}",
            "@END",
        ]
    )


class StoreHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[HTTP] {self.client_address[0]} {fmt % args}")

    def handle(self) -> None:
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError, TimeoutError):
            print(f"[HTTP] {self.client_address[0]} connessione chiusa dal client")

    def _send_text(self, text: str, code: int = 200, ctype: str = "text/plain; charset=utf-8") -> None:
        data = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        assert BACKEND is not None
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/ping":
            with BACKEND.lock:
                n = len(BACKEND.local_ids)
            self._send_text(f"OK\nMANGADS_STORE 1\n{n}\n")
            return

        if path == "/rescan":
            n = BACKEND.rescan_local()
            self._send_text(f"OK {n}\n")
            return

        if path == "/add_url":
            url = (qs.get("url") or [""])[0]
            ok, msg = BACKEND.add_pinned_url(url)
            if ok:
                self._send_text(f"OK {clean_field(msg, 120)}\n")
            else:
                self._send_text(f"ERR {clean_field(msg, 120)}\n", 400)
            return

        if path == "/catalog":
            src = (qs.get("src") or ["all"])[0]
            q = (qs.get("q") or [""])[0]
            try:
                page = max(1, int((qs.get("page") or ["1"])[0]))
            except ValueError:
                page = 1
            entries, has_next = BACKEND.catalog(src, q, page=page)
            lines = [f"OK {len(entries)} {page} {1 if has_next else 0}"]
            for e in entries:
                lines.append(format_item(e))
            self._send_text("\n".join(lines) + "\n")
            return

        if path.startswith("/item/"):
            eid = path[len("/item/"):].strip("/")
            e = BACKEND.get_item(eid)
            if not e:
                self._send_text("ERR Non trovato\n", 404)
                return
            lines = ["OK", format_item(e)]
            for v in e.volumes:
                lines.extend(
                    [
                        "@VOL",
                        f"id={v.id}",
                        f"label={clean_field(v.label, 80)}",
                        f"folder={clean_field(v.folder, 80)}",
                        f"filename={clean_field(v.filename, 90)}",
                        f"size={v.size}",
                        f"pages={v.pages}",
                        "@END",
                    ]
                )
            self._send_text("\n".join(lines) + "\n")
            return

        if path.startswith("/cover/"):
            eid = path[len("/cover/"):].strip("/")
            small = (qs.get("small") or ["0"])[0] == "1"
            jpg = BACKEND.get_cover(eid, small=small)
            if not jpg:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(jpg)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(jpg)
            return

        if path.startswith("/prepare/"):
            vid = path[len("/prepare/"):].strip("/")
            job = BACKEND.prepare_volume(vid)
            if job.state == "ready":
                self._send_text(
                    f"READY {job.size}\nfolder={clean_field(job.folder, 80)}\nfilename={clean_field(job.filename, 90)}\n"
                )
            elif job.state == "busy":
                self._send_text(f"BUSY {job.done} {job.total} {clean_field(job.msg, 80)}\n")
            else:
                self._send_text(f"ERR {clean_field(job.msg, 120)}\n", 500)
            return

        if path.startswith("/download/"):
            vid = path[len("/download/"):].strip("/")
            job = BACKEND.prepare_volume(vid)
            if job.state != "ready" or not job.path or not job.path.is_file():
                self._send_text(f"ERR {clean_field(job.msg or 'File non pronto', 120)}\n", 409)
                return
            size = job.path.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.send_header("X-Folder", urllib.parse.quote(job.folder))
            self.send_header("X-Filename", urllib.parse.quote(job.filename))
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                with job.path.open("rb") as f:
                    while True:
                        chunk = f.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return

        if path == "/":
            with BACKEND.lock:
                local_list = [BACKEND.items[i] for i in BACKEND.local_ids if i in BACKEND.items]
            rows = "".join(
                f"<li><b>{html_lib.escape(e.title)}</b> ({html_lib.escape(e.source)}) — {html_lib.escape(e.info)}</li>"
                for e in local_list
            )
            page = f"""<!doctype html><html><head><meta charset='utf-8'><title>MangaDS Store Server</title>
<style>body{{font-family:sans-serif;background:#12202a;color:#eef3ee;max-width:760px;margin:24px auto;padding:0 16px}}
input{{width:72%;padding:8px}}button{{padding:8px 14px;background:#ff5c7a;border:0;color:#fff;font-weight:bold;cursor:pointer}}
a{{color:#4fbec4}}</style></head><body>
<h1>MangaDS Store Server</h1>
<p>IP per il 3DS: <b>{get_lan_ip()}:{BACKEND.cfg['port']}</b></p>
<form action='/add_url' method='get'>
<input name='url' placeholder='Incolla URL MangaDex o MangaWorld da aggiungere allo Store'>
<button type='submit'>Aggiungi</button>
</form>
<p><a href='/rescan'>Riscansiona cartelle locali</a></p>
<h2>Catalogo locale / fissati ({len(local_list)})</h2><ul>{rows or '<li>Nessun manga locale trovato</li>'}</ul>
</body></html>"""
            self._send_text(page, 200, "text/html; charset=utf-8")
            return

        self._send_text("ERR Endpoint sconosciuto\n", 404)


def run_discovery(http_port: int, disc_port: int) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", disc_port))
    except Exception as exc:
        print(f"[UDP] Impossibile avviare discovery su porta {disc_port}: {exc}")
        return
    host = socket.gethostname()[:32]
    reply = f"MANGADS_STORE {http_port} {host}".encode("utf-8")
    while True:
        try:
            data, addr = sock.recvfrom(256)
            if data.startswith(b"MANGADS_DISCOVER"):
                sock.sendto(reply, addr)
        except Exception:
            time.sleep(0.1)


def main() -> None:
    global BACKEND
    cfg = load_config()
    port = int(cfg["port"])
    disc_port = int(cfg["discovery_port"])
    BACKEND = StoreBackend(cfg)

    threading.Thread(target=run_discovery, args=(port, disc_port), daemon=True).start()
    ip = get_lan_ip()
    print("=" * 56)
    print("  MangaDS Store Server attivo!")
    print(f"  Indirizzo 3DS : {ip}:{port}")
    print(f"  Pagina web PC : http://{ip}:{port}/")
    print(f"  Discovery UDP : porta {disc_port}")
    print(f"  Locali trovati: {len(BACKEND.local_ids)}")
    print(f"  PIL={HAS_PIL}  requests={HAS_REQUESTS}  DoH={HAS_DOH}  MW={HAS_MANGAWORLD}")
    local_dirs = cfg.get("local_dirs") or []
    if local_dirs:
        print("  Cartelle locali:")
        for d in local_dirs:
            p = Path(d) if Path(d).is_absolute() else (BASE_DIR / d)
            st = "OK" if p.is_dir() else "non trovata"
            print(f"    - {d} ({st})")
    else:
        print("  Cartelle locali: nessuna (store online dinamico)")
    print("=" * 56)

    srv = ThreadingHTTPServer(("0.0.0.0", port), StoreHandler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[STOP] Chiusura server.")
        srv.server_close()


if __name__ == "__main__":
    main()
