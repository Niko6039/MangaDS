# -*- coding: utf-8 -*-
"""Server Wi-Fi locale per lo Store di MangaDS (3DS).

Espone le cartelle manga locali del PC, piu' ricerca/download da MangaDex
(con DoH opzionale) e MangaWorld usando un protocollo HTTP leggero pensato
per il Nintendo 3DS (niente TLS/JSON pesante sulla console).
"""

from __future__ import annotations

import hashlib
import hmac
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
from datetime import datetime, timezone
from http.cookies import SimpleCookie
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

try:
    import multi_sources  # type: ignore
    HAS_MULTI_SOURCES = True
except Exception:
    multi_sources = None
    HAS_MULTI_SOURCES = False

CONFIG_PATH = BASE_DIR / "store_config.json"
PINNED_PATH = BASE_DIR / "pinned_urls.json"
COVER_W, COVER_H = 168, 240
THUMB_W, THUMB_H = 56, 80
IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
COVER_NAMES = ("cover.jpg", "cover.jpeg", "cover.png", "cover.webp", "folder.jpg", "folder.png")
_BAD_SD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_UUID_SEARCH_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
_MW_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?(mangaworld\.me|mangaworldadult\.org)(/manga/\d+(?:/[^/?#]+)?)(?:/read/.*)?/?(?:\?.*)?$",
    re.I,
)
_NH_URL_RE = re.compile(r"^(?:https?://)?(?:www\.)?nhentai\.net/g/(\d+)(?:/\d+)?/?(?:\?.*)?$", re.I)
_NH_CODE_RE = re.compile(r"^(?:#|(?:nh|nhentai)\s*:\s*)?(\d{1,8})$", re.I)
_MAX_3DS_SIDE = 16383
_SAFE_STRIP_HARD_MAX_H = 12000
_SAFE_STRIP_TARGET_MAX_H = 6400

_MD_AGE_RATING_MAP = {
    "safe": "Everyone",
    "suggestive": "Teen",
    "erotica": "Mature 17+",
    "pornographic": "Adults Only 18+",
}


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


def _merge_enabled_sites(raw: Any) -> Dict[str, bool]:
    merged = dict(DEFAULT_ENABLED_SITES)
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k in merged:
                merged[k] = bool(v)
    return merged


def load_config() -> Dict[str, Any]:
    defaults: Dict[str, Any] = {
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
    if CONFIG_PATH.is_file():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            defaults.update(loaded)
            defaults["enabled_sites"] = _merge_enabled_sites(loaded.get("enabled_sites"))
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


def _sniff_img_ext(raw: bytes) -> str:
    if raw.startswith(b"\x89PNG"):
        return ".png"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp"
    return ".jpg"


def _flatten_image_for_jpeg(im: "Image.Image") -> "Image.Image":
    """Converte trasparenze/palette su fondo bianco (come MangaDS) e normalizza modi 16-bit."""
    if im.mode == "P":
        im = im.convert("RGBA" if "transparency" in im.info else "RGB")
    elif im.mode == "RGB" and "transparency" in im.info:
        im = im.convert("RGBA")
    if im.mode in ("RGBA", "LA", "PA"):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    if im.mode.startswith("I") or im.mode == "F":
        return im.convert("L")
    if im.mode not in ("RGB", "L"):
        return im.convert("RGB")
    return im


def _find_gutter_cut_y(gray: "Image.Image", target_y: int, min_y: int, max_y: int) -> int:
    """Cerca una riga uniforme (gutter bianco/nero) vicino a target_y per non tagliare vignette o balloon."""
    lo = max(min_y, target_y - 140)
    hi = min(max_y, target_y + 140)
    if lo >= hi:
        return max(min_y, min(max_y, target_y))
    band = gray.crop((0, lo, gray.width, hi + 1))
    sw = min(160, band.width)
    if sw < band.width:
        band = band.resize((sw, band.height), Image.Resampling.BILINEAR)
    px = band.tobytes()
    best_y = target_y
    best_score = float("inf")
    for idx in range(band.height):
        row = px[idx * sw : (idx + 1) * sw]
        if not row:
            continue
        mean = sum(row) / sw
        var = sum(abs(v - mean) for v in row) / sw
        dist_pen = abs((lo + idx) - target_y) * 0.015
        score = var + dist_pen
        if score < best_score:
            best_score = score
            best_y = lo + idx
    return best_y


def prepare_page_images(
    raw: bytes,
    max_width: int = 1200,
    quality: int = 85,
    max_strip_height: int = _SAFE_STRIP_TARGET_MAX_H,
) -> List[Tuple[str, bytes, int, int]]:
    """Ottimizza una pagina per 3DS (JPEG baseline, alfa su bianco, taglio strisce webtoon ultra-lunghe).

    Restituisce lista di (ext, bytes, width, height) — tipicamente 1 elemento, oppure piu' slice
    verticali senza cuciture se la striscia supera i limiti sicuri del 3DS (kMaxSide = 16383).
    """
    if not HAS_PIL:
        return [(_sniff_img_ext(raw), raw, 0, 0)]
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im)
            im = _flatten_image_for_jpeg(im)
            w, h = im.size
            limit = max_width * 2 if w > h else max_width
            if w > limit and max_width > 0:
                nh = max(1, int(round(h * limit / w)))
                im = im.resize((limit, nh), Image.Resampling.LANCZOS)
                w, h = im.size

            # Decide se servono slice verticali:
            # 1) Mai superare _SAFE_STRIP_HARD_MAX_H (<< kMaxSide=16383 di MangaDS)
            # 2) Strisce webtoon molto lunghe vengono divise mantenendo h/w > 2.5 per auto-scroll MangaDS
            min_tall_slice = max(3200, int(w * 2.7))
            need_slice = h > _SAFE_STRIP_HARD_MAX_H or (
                max_strip_height > 0 and h > max(max_strip_height, min_tall_slice * 2)
            )
            if not need_slice:
                out = io.BytesIO()
                im.save(out, format="JPEG", quality=quality, optimize=True, progressive=False)
                return [(".jpg", out.getvalue(), w, h)]

            target_slice = min(_SAFE_STRIP_HARD_MAX_H, max(min_tall_slice, min(max_strip_height, 5600)))
            n_slices = max(2, (h + target_slice - 1) // target_slice)
            gray = im.convert("L")
            cuts = [0]
            for s in range(1, n_slices):
                ideal = int(round(h * s / n_slices))
                min_y = cuts[-1] + max(400, min_tall_slice // 2)
                max_y = h - max(400, (n_slices - s) * (min_tall_slice // 2))
                if min_y >= max_y:
                    cuts.append(ideal)
                else:
                    cuts.append(_find_gutter_cut_y(gray, ideal, min_y, max_y))
            cuts.append(h)

            slices: List[Tuple[str, bytes, int, int]] = []
            for y0, y1 in zip(cuts[:-1], cuts[1:]):
                if y1 <= y0:
                    continue
                tile = im.crop((0, y0, w, y1))
                out = io.BytesIO()
                tile.save(out, format="JPEG", quality=quality, optimize=True, progressive=False)
                slices.append((".jpg", out.getvalue(), w, y1 - y0))
            if slices:
                return slices
    except Exception:
        pass
    return [(_sniff_img_ext(raw), raw, 0, 0)]


def optimize_page_jpeg(raw: bytes, max_width: int = 1200, quality: int = 85) -> Tuple[str, bytes]:
    if not HAS_PIL:
        return _sniff_img_ext(raw), raw
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im)
            im = _flatten_image_for_jpeg(im)
            w, h = im.size
            limit = max_width * 2 if w > h else max_width
            if w > limit and max_width > 0:
                nh = max(1, int(round(h * limit / w)))
                im = im.resize((limit, nh), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=quality, optimize=True, progressive=False)
            return ".jpg", out.getvalue()
    except Exception:
        return _sniff_img_ext(raw), raw


@dataclass
class VolumeEntry:
    id: str
    label: str
    folder: str
    filename: str
    size: int = 0
    pages: int = 0
    source: str = "local"  # local | mangadex | mangaworld | nhentai
    local_path: Optional[Path] = None
    remote_ref: str = ""  # chapter_id o chapter_url (fallback singolo)
    referer: str = ""
    manga_id: str = ""
    chapter_refs: List[Tuple[str, str]] = field(default_factory=list)  # [(ref, label), ...]
    cover_url: str = ""
    volume_num: str = ""
    chapter_num: str = ""


@dataclass
class MangaEntry:
    id: str
    title: str
    source: str  # Locale | MangaDex | MangaWorld | MangaWorldAdult | nHentai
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


def detect_reading_profile(
    meta: Optional[MangaEntry],
    page_dims: List[Tuple[int, int]],
) -> Dict[str, Any]:
    """Determina direzione di lettura e profilo Webtoon/Manga secondo ComicInfo.xml v2.0 + MangaDS.

    - MangaDS attiva automaticamente la vista Scorrimento quando srcH > srcW * 2.5.
    - ComicInfo v2.0 usa <Manga>YesAndRightToLeft</Manga> per manga giapponesi RTL,
      <Manga>Yes</Manga> + <Format>Webtoon</Format> per webtoon/manhwa/manhua a scorrimento,
      e <Manga>No</Manga> per fumetti occidentali LTR.
    """
    valid_dims = [(w, h) for (w, h) in page_dims if w > 0 and h > 0]
    tall_pages = sum(1 for (w, h) in valid_dims if h * 2 > w * 5)  # h > w * 2.5
    geometry_webtoon = bool(valid_dims) and (
        tall_pages >= max(1, int(len(valid_dims) * 0.4 + 0.5))
    )

    tokens: List[str] = []
    orig_lang = ""
    explicit_dir = ""
    if meta:
        orig_lang = (meta.original_lang or "").strip().lower()
        explicit_dir = (meta.reading_direction or "").strip()
        tokens.extend(meta.format_tags or [])
        tokens.extend(meta.tags or [])
        if meta.genres:
            tokens.extend(p.strip() for p in meta.genres.split(",") if p.strip())
    joined = " | ".join(t.lower() for t in tokens)

    meta_webtoon = any(k in joined for k in ("long strip", "webtoon", "web comic", "vertical scroll"))
    is_manhwa = orig_lang == "ko" or "manhwa" in joined
    is_manhua = orig_lang in ("zh", "zh-hk", "zh-ro") or "manhua" in joined
    is_western = (
        any(k in joined for k in ("western", "bande dessinee", "comics", "fumetto"))
        or (orig_lang in ("en", "fr", "it", "es", "de", "pt") and "manga" not in joined and not meta_webtoon)
    )
    is_webtoon = geometry_webtoon or meta_webtoon

    if explicit_dir in ("YesAndRightToLeft", "Yes", "No", "Unknown"):
        manga_tag = explicit_dir
    elif is_western and not is_webtoon:
        manga_tag = "No"
    elif is_webtoon or is_manhwa or is_manhua:
        manga_tag = "Yes"
    else:
        manga_tag = "YesAndRightToLeft"

    if is_webtoon:
        fmt_tag = "Webtoon"
    elif "oneshot" in joined or "one-shot" in joined:
        fmt_tag = "Oneshot"
    elif "doujinshi" in joined:
        fmt_tag = "Doujinshi"
    elif "4-koma" in joined:
        fmt_tag = "4-Koma"
    elif is_manhwa:
        fmt_tag = "Manhwa"
    elif is_manhua:
        fmt_tag = "Manhua"
    elif manga_tag == "YesAndRightToLeft":
        fmt_tag = "Manga"
    else:
        fmt_tag = ""

    is_color = is_webtoon or any(
        k in joined for k in ("full color", "full-color", "fullcolour", "colored", "artistcg")
    )
    bw_tag = "No" if is_color else ""

    return {
        "is_webtoon": is_webtoon,
        "manga": manga_tag,
        "format": fmt_tag,
        "black_and_white": bw_tag,
        "tall_pages": tall_pages,
        "total_measured": len(valid_dims),
    }


def build_comic_info_xml(
    meta: Optional[MangaEntry],
    vol: VolumeEntry,
    page_records: List[Dict[str, Any]],
    has_cover: bool = False,
) -> bytes:
    """Genera ComicInfo.xml v2.0 completo e compatibile sia con MangaDS che con Komga/Kavita/Mihon."""
    def xe(s: str) -> str:
        return html_lib.escape(str(s or ""), quote=False)

    def xa(s: Any) -> str:
        return html_lib.escape(str(s or ""), quote=True)

    content_dims = [
        (int(p.get("w") or 0), int(p.get("h") or 0))
        for p in page_records
        if not p.get("is_cover")
    ]
    profile = detect_reading_profile(meta, content_dims)

    series = meta.title if meta else vol.folder
    genres_list: List[str] = []
    if meta and meta.genres:
        genres_list = [g.strip() for g in meta.genres.split(",") if g.strip()]
    tags_list: List[str] = []
    seen_tags = set()
    for t in ((meta.format_tags if meta else []) + (meta.tags if meta else [])):
        ts = str(t or "").strip()
        if ts and ts.lower() not in seen_tags:
            seen_tags.add(ts.lower())
            tags_list.append(ts)
    if profile["is_webtoon"] and "webtoon" not in seen_tags:
        tags_list.insert(0, "Webtoon")
        seen_tags.add("webtoon")

    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">',
        f"  <Title>{xe(vol.label)}</Title>",
        f"  <Series>{xe(series)}</Series>",
    ]
    if vol.chapter_num:
        lines.append(f"  <Number>{xe(vol.chapter_num)}</Number>")
    if vol.volume_num:
        lines.append(f"  <Volume>{xe(vol.volume_num)}</Volume>")
    if meta and meta.desc:
        lines.append(f"  <Summary>{xe(meta.desc)}</Summary>")
    notes_parts = [f"Prepared by MangaDS Store ({meta.source if meta else vol.source})"]
    if profile["is_webtoon"]:
        notes_parts.append("Layout: Webtoon/Scroll")
    lines.append(f"  <Notes>{xe(' | '.join(notes_parts))}</Notes>")
    if meta and meta.year and re.match(r"^\d{4}$", str(meta.year).strip()):
        lines.append(f"  <Year>{xe(str(meta.year).strip())}</Year>")
    if meta and meta.writer:
        lines.append(f"  <Writer>{xe(meta.writer)}</Writer>")
    if meta and meta.artist:
        lines.append(f"  <Penciller>{xe(meta.artist)}</Penciller>")
    if meta and meta.publisher:
        lines.append(f"  <Publisher>{xe(meta.publisher)}</Publisher>")
    if genres_list:
        lines.append(f"  <Genre>{xe(', '.join(genres_list))}</Genre>")
    if tags_list:
        lines.append(f"  <Tags>{xe(', '.join(tags_list))}</Tags>")
    if meta and meta.remote_url:
        lines.append(f"  <Web>{xe(meta.remote_url)}</Web>")
    lines.append(f"  <PageCount>{len(page_records)}</PageCount>")
    lang_iso = (meta.lang if meta and meta.lang else "").strip().lower()
    if lang_iso:
        lines.append(f"  <LanguageISO>{xe(lang_iso)}</LanguageISO>")
    if profile["format"]:
        lines.append(f"  <Format>{xe(profile['format'])}</Format>")
    if profile["black_and_white"]:
        lines.append(f"  <BlackAndWhite>{xe(profile['black_and_white'])}</BlackAndWhite>")
    lines.append(f"  <Manga>{xe(profile['manga'])}</Manga>")
    if meta and meta.age_rating:
        lines.append(f"  <AgeRating>{xe(meta.age_rating)}</AgeRating>")
    if meta and meta.status:
        lines.append(f"  <Status>{xe(meta.status)}</Status>")
    if page_records:
        lines.append("  <Pages>")
        for idx, rec in enumerate(page_records):
            attrs = [f'Image="{idx}"']
            if rec.get("is_cover") or (idx == 0 and has_cover):
                attrs.append('Type="FrontCover"')
            pw = int(rec.get("w") or 0)
            ph = int(rec.get("h") or 0)
            psz = int(rec.get("size") or 0)
            if psz > 0:
                attrs.append(f'ImageSize="{xa(psz)}"')
            if pw > 0 and ph > 0:
                attrs.append(f'ImageWidth="{xa(pw)}"')
                attrs.append(f'ImageHeight="{xa(ph)}"')
                if not rec.get("is_cover") and pw > ph:
                    attrs.append('DoublePage="true"')
            lines.append(f"    <Page {' '.join(attrs)} />")
        lines.append("  </Pages>")
    lines.append("</ComicInfo>")
    return ("\n".join(lines) + "\n").encode("utf-8")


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
                out["tags"] = tag("Tags")
                out["desc"] = tag("Summary")
                out["lang"] = tag("LanguageISO").upper()
                out["status"] = tag("Status")
                out["writer"] = tag("Writer")
                out["artist"] = tag("Penciller")
                out["publisher"] = tag("Publisher")
                out["year"] = tag("Year")
                out["web"] = tag("Web")
                out["manga"] = tag("Manga")
                out["format"] = tag("Format")
                out["age_rating"] = tag("AgeRating")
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
        self._config_mtime: int = CONFIG_PATH.stat().st_mtime_ns if CONFIG_PATH.is_file() else 0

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

    def expected_password(self) -> str:
        self._maybe_reload_config()
        return str(self.cfg.get("store_password") or "")

    def check_password(self, candidate: str) -> bool:
        expected = self.expected_password()
        if not expected:
            return True
        if not candidate:
            return False
        return hmac.compare_digest(expected.encode("utf-8"), str(candidate).encode("utf-8"))

    def _maybe_reload_config(self) -> None:
        if not CONFIG_PATH.is_file():
            return
        try:
            st = CONFIG_PATH.stat().st_mtime_ns
        except OSError:
            return
        if st != self._config_mtime:
            self._reload_runtime_config()

    def _reload_runtime_config(self) -> None:
        if CONFIG_PATH.is_file():
            try:
                self._config_mtime = CONFIG_PATH.stat().st_mtime_ns
                loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    if "store_password" in loaded:
                        self.cfg["store_password"] = str(loaded.get("store_password") or "")
                    if loaded.get("store_lang") in ("it", "en", "fr"):
                        self.cfg["store_lang"] = loaded["store_lang"]
                    if isinstance(loaded.get("mangadex_langs"), list) and loaded["mangadex_langs"]:
                        self.cfg["mangadex_langs"] = loaded["mangadex_langs"]
                    if isinstance(loaded.get("local_dirs"), list):
                        self.cfg["local_dirs"] = loaded["local_dirs"]
                    for flag in ("enable_mangadex", "enable_mangaworld", "enable_nhentai"):
                        if flag in loaded:
                            self.cfg[flag] = bool(loaded[flag])
                    if "enabled_sites" in loaded:
                        self.cfg["enabled_sites"] = _merge_enabled_sites(loaded.get("enabled_sites"))
                    if self.cfg.get("enable_mangaworld", True) and self.mw_scraper is None and HAS_MANGAWORLD:
                        self.mw_scraper = MangaWorldScraper(timeout=25)
            except Exception:
                pass
        self.pinned_urls = self._load_pinned()

    def _enabled_localized_sites(self) -> set:
        sites = _merge_enabled_sites(self.cfg.get("enabled_sites"))
        return {k for k, v in sites.items() if v}

    def _load_pinned(self) -> List[str]:
        if not PINNED_PATH.is_file():
            return []
        try:
            data = json.loads(PINNED_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                out: List[str] = []
                seen = set()
                for x in data:
                    s = str(x).strip()
                    if not s:
                        continue
                    norm = normalize_pinned_url(s)
                    canon = norm[1] if norm else s
                    key = canon.lower()
                    if key not in seen:
                        seen.add(key)
                        out.append(canon)
                return out
        except Exception:
            pass
        return []

    def _save_pinned(self) -> None:
        PINNED_PATH.write_text(json.dumps(self.pinned_urls, indent=2, ensure_ascii=False), encoding="utf-8")

    def add_pinned_url(self, url: str) -> Tuple[bool, str]:
        raw = (url or "").strip()
        if not raw:
            return False, "URL vuoto"
        norm = normalize_pinned_url(raw)
        u = norm[1] if norm else raw
        entry = self._fetch_url_entry(u)
        if not entry:
            return False, "URL non supportato o errore di rete"
        with self.lock:
            existing_low = {x.lower() for x in self.pinned_urls}
            if u.lower() not in existing_low:
                self.pinned_urls.append(u)
                self._save_pinned()
            self.items[entry.id] = entry
            if entry.id not in self.local_ids:
                self.local_ids.append(entry.id)
            for v in entry.volumes:
                self.volumes[v.id] = v
        return True, entry.title

    def _fetch_url_entry(self, url: str) -> Optional[MangaEntry]:
        norm = normalize_pinned_url(url)
        if not norm:
            return None
        source_kind, canon = norm
        if source_kind == "MangaDex":
            m = _UUID_SEARCH_RE.search(canon)
            if m:
                return self._md_fetch_manga(m.group(1).lower())
            return None
        if source_kind in ("MangaWorld", "MangaWorldAdult") and self.mw_scraper:
            try:
                info = self.mw_scraper.fetch_manga(canon)
                eid = short_id("mw", info.url)
                vols = self._pack_mw_volumes(info, eid)
                is_adult = getattr(info, "is_adult", False) or source_kind == "MangaWorldAdult"
                raw_genres = list(info.genres or [])
                fmt_tags = [
                    g for g in raw_genres
                    if any(k in g.lower() for k in ("manhwa", "manhua", "webtoon", "oneshot", "doujinshi", "manga", "4-koma"))
                ]
                orig_lang = (
                    "ko" if any("manhwa" in g.lower() for g in raw_genres)
                    else ("zh" if any("manhua" in g.lower() for g in raw_genres) else "ja")
                )
                return MangaEntry(
                    id=eid,
                    title=info.title,
                    source="MangaWorldAdult" if is_adult else "MangaWorld",
                    genres=", ".join(raw_genres[:6]),
                    desc=info.description or "",
                    status=info.status or "",
                    lang=(info.language_iso or "it").upper(),
                    info=(f"{len(vols)} {'volume' if len(vols) == 1 else 'volumi'}" if vols else "Apri per dettagli"),
                    cover_url=info.cover_url or "",
                    remote_url=info.url,
                    volumes=vols,
                    original_lang=orig_lang,
                    format_tags=fmt_tags,
                    age_rating="Adults Only 18+" if is_adult else "",
                )
            except Exception as exc:
                print(f"[MW URL] errore: {exc}")
            return None
        if source_kind == "nHentai":
            m_nh = _NH_URL_RE.match(canon)
            if not m_nh:
                return None
            code = m_nh.group(1)
            e = MangaEntry(
                id=short_id("nh", code),
                title=f"nHentai #{code}",
                source="nHentai",
                remote_id=code,
                remote_url=f"https://nhentai.net/g/{code}/",
                age_rating="Adults Only 18+",
            )
            vols = self._nh_load_gallery(e)
            return e if vols else None
        if HAS_MULTI_SOURCES and multi_sources is not None and self.session:
            try:
                ri = multi_sources.fetch_item_detail(self.session, source_kind, canon)
                if ri:
                    return self._remote_item_to_entry(ri, load_volumes=True)
            except Exception as exc:
                print(f"[MULTI URL] errore {source_kind}: {exc}")
        return None

    def rescan_local(self, reload_config: bool = False) -> int:
        if reload_config:
            self._reload_runtime_config()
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
            writer=str(first_info.get("writer") or ""),
            artist=str(first_info.get("artist") or ""),
            publisher=str(first_info.get("publisher") or ""),
            year=str(first_info.get("year") or ""),
            age_rating=str(first_info.get("age_rating") or ""),
            reading_direction=str(first_info.get("manga") or ""),
        )

    # ---- MangaDex ----
    def _md_get(self, url: str, params: Any = None) -> dict:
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
        format_tags: List[str] = []
        extra_tags: List[str] = []
        for tag in attr.get("tags") or []:
            tattr = tag.get("attributes") or {}
            group = str(tattr.get("group") or "").lower()
            name_en = self._pick_lang(tattr.get("name"), ("en", "it"))
            name_loc = self._pick_lang(tattr.get("name"), ("it", "en"))
            if group in ("genre", "theme"):
                if name_loc:
                    genres_list.append(name_loc)
            elif group == "format":
                if name_en:
                    format_tags.append(name_en)
            elif group == "content":
                if name_en:
                    extra_tags.append(name_en)
        demo = str(attr.get("publicationDemographic") or "").strip()
        if demo:
            extra_tags.append(demo.capitalize())
        status_map = {"ongoing": "In corso", "completed": "Completato", "hiatus": "In pausa", "cancelled": "Cancellato"}
        status = status_map.get(str(attr.get("status") or ""), str(attr.get("status") or ""))
        cover_file = ""
        authors: List[str] = []
        artists: List[str] = []
        for rel in obj.get("relationships") or []:
            rtype = rel.get("type")
            rattr = rel.get("attributes") or {}
            if rtype == "cover_art" and not cover_file:
                cover_file = str(rattr.get("fileName") or "")
            elif rtype == "author":
                nm = str(rattr.get("name") or "").strip()
                if nm and nm not in authors:
                    authors.append(nm)
            elif rtype == "artist":
                nm = str(rattr.get("name") or "").strip()
                if nm and nm not in artists:
                    artists.append(nm)
        cover_url = f"https://uploads.mangadex.org/covers/{mid}/{cover_file}.256.jpg" if cover_file else ""
        langs = attr.get("availableTranslatedLanguages") or []
        lang = "IT" if "it" in langs else ("EN" if "en" in langs else (langs[0].upper() if langs else ""))
        orig_lang = str(attr.get("originalLanguage") or "").strip().lower()
        year = str(attr.get("year") or "").strip()
        cr = str(attr.get("contentRating") or "").strip().lower()
        age_rating = _MD_AGE_RATING_MAP.get(cr, "")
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
            writer=", ".join(authors[:4]),
            artist=", ".join(artists[:4]),
            year=year,
            original_lang=orig_lang,
            format_tags=format_tags,
            tags=extra_tags,
            age_rating=age_rating,
        )

    def _md_fetch_manga(self, mid: str) -> Optional[MangaEntry]:
        try:
            data = self._md_get(
                f"https://api.mangadex.org/manga/{mid}",
                [("includes[]", "cover_art"), ("includes[]", "author"), ("includes[]", "artist")],
            )
            return self._md_entry_from_obj(data["data"])
        except Exception as exc:
            print(f"[MD fetch] errore: {exc}")
            return None

    def search_mangadex(self, query: str, page: int = 1, lang_override: Optional[str] = None) -> Tuple[List[MangaEntry], bool]:
        if not (self.cfg.get("enable_mangadex", True) and self.session):
            return [], False
        page = max(1, page)
        if lang_override in ("it", "en", "fr"):
            allowed_langs = [lang_override]
        else:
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
                ("includes[]", "author"),
                ("includes[]", "artist"),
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
        if "en" not in langs:
            langs.append("en")
        chosen: List[dict] = []
        used_lang = ""
        ratings = ["safe", "suggestive", "erotica"]
        if entry.age_rating == "Adults Only 18+":
            ratings.append("pornographic")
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
                ] + [("contentRating[]", r) for r in ratings]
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
                            chapter_num=f"{c0}-{c1}" if c0 != c1 else c0,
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
            first_ch = str((chs[0].get("attributes") or {}).get("chapter") or "").strip() if chs else ""
            last_ch = str((chs[-1].get("attributes") or {}).get("chapter") or "").strip() if chs else ""
            ch_span = f"{first_ch}-{last_ch}" if (first_ch and last_ch and first_ch != last_ch) else first_ch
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
                    volume_num=vnum,
                    chapter_num=ch_span,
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
                    mv = _NUM_RE.search(vol.name or "") if not vol.is_loose else None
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
                            volume_num=mv.group(1) if mv else "",
                            chapter_num=f"{c0}-{c1}" if c0 != c1 else c0,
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
            mv = _NUM_RE.search(vol.name or "") if not vol.is_loose else None
            mc0 = _NUM_RE.search(chs[0].name) if chs else None
            mc1 = _NUM_RE.search(chs[-1].name) if chs else None
            c0 = mc0.group(1) if mc0 else ""
            c1 = mc1.group(1) if mc1 else ""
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
                    volume_num=mv.group(1) if mv else "",
                    chapter_num=f"{c0}-{c1}" if (c0 and c1 and c0 != c1) else c0,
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
        merged_genres: List[str] = []
        seen_g = set()
        for g in (
            [x.strip() for x in (entry.genres or "").split(",") if x.strip()]
            + [str(x).strip() for x in (info.genres or []) if str(x).strip()]
        ):
            if g.lower() not in seen_g:
                seen_g.add(g.lower())
                merged_genres.append(g)
        if merged_genres:
            entry.genres = ", ".join(merged_genres[:8])
        entry.desc = info.description or entry.desc
        entry.status = info.status or entry.status
        entry.cover_url = info.cover_url or entry.cover_url
        if getattr(info, "is_adult", False) or "mangaworldadult.org" in (entry.remote_url or "").lower():
            entry.source = "MangaWorldAdult"
            entry.age_rating = "Adults Only 18+"
        fmt_tags = [
            g for g in merged_genres
            if any(k in g.lower() for k in ("manhwa", "manhua", "webtoon", "oneshot", "doujinshi", "manga", "4-koma"))
        ]
        if fmt_tags:
            entry.format_tags = fmt_tags
        if not entry.original_lang:
            low_g = " ".join(g.lower() for g in merged_genres)
            entry.original_lang = "ko" if "manhwa" in low_g else ("zh" if "manhua" in low_g else "ja")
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
        groups: List[str] = []
        parodies: List[str] = []
        characters: List[str] = []
        categories: List[str] = []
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
            elif tt == "group":
                groups.append(tn)
            elif tt == "parody":
                parodies.append(tn)
            elif tt == "character":
                characters.append(tn)
            elif tt == "category":
                categories.append(tn)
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
        entry.writer = ", ".join(artists[:4])
        entry.artist = ", ".join(artists[:4])
        entry.publisher = ", ".join(groups[:3])
        entry.age_rating = "Adults Only 18+"
        upload_ts = data.get("upload_date")
        if isinstance(upload_ts, (int, float)) and upload_ts > 0:
            entry.year = str(datetime.fromtimestamp(upload_ts, tz=timezone.utc).year)
        cat_low = [c.lower() for c in categories]
        tag_low = [t.lower() for t in tags]
        entry.format_tags = list(categories)
        if "webtoon" in tag_low and "Webtoon" not in entry.format_tags:
            entry.format_tags.append("Webtoon")
        if "full color" in tag_low and "Full Color" not in entry.format_tags:
            entry.format_tags.append("Full Color")
        entry.tags = list(dict.fromkeys(parodies[:4] + characters[:4] + tags[:16]))
        if "western" in cat_low:
            entry.original_lang = "en"
        elif "webtoon" in tag_low:
            entry.original_lang = "ko"
        else:
            entry.original_lang = "ja"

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

    # ---- Multi-sources EN/FR (sostituiscono MangaWorld su build EN/FR) ----
    def _remote_item_to_entry(self, ri: Any, load_volumes: bool = False) -> MangaEntry:
        eid = short_id("ms", f"{ri.source}|{ri.url}")
        entry = MangaEntry(
            id=eid,
            title=ri.title,
            source=ri.source,
            genres=ri.genres or "",
            desc=ri.desc or f"{ri.source} ({ri.lang})",
            status=ri.status or "",
            lang=ri.lang or "",
            info=ri.source if not ri.chapters else f"{len(ri.chapters)} cap. ({ri.lang})",
            cover_url=ri.cover_url or "",
            remote_url=ri.url,
            writer=ri.writer or "",
            artist=ri.artist or "",
            original_lang=ri.original_lang or "ja",
        )
        if load_volumes and ri.chapters:
            vols = self._pack_remote_chapters(ri, eid)
            entry.volumes = vols
            entry.info = f"{len(vols)} {'volume' if len(vols) == 1 else 'volumi'}" if vols else "Nessun volume"
            with self.lock:
                for v in vols:
                    self.volumes[v.id] = v
        return entry

    def _pack_remote_chapters(self, ri: Any, entry_id: str) -> List[VolumeEntry]:
        chs = list(ri.chapters or [])
        if not chs:
            return []
        vols: List[VolumeEntry] = []
        folder = clean_sd_name(ri.title)
        batches = [chs[i : i + 15] for i in range(0, len(chs), 15)] if len(chs) > 20 else [chs]
        for bi, b in enumerate(batches, 1):
            c0 = (b[0].chapter_num or str((bi - 1) * 15 + 1)).strip()
            c1 = (b[-1].chapter_num or str((bi - 1) * 15 + len(b))).strip()
            if len(batches) > 1:
                base_label = f"Capitoli {c0}-{c1}" if c0 != c1 else f"Capitolo {c0}"
            elif len(b) > 1:
                base_label = f"Capitoli {c0}-{c1}" if (c0 and c1 and c0 != c1) else "Volume Unico"
            else:
                base_label = b[0].name or "Capitolo 1"
            label = f"{base_label} ({len(b)} cap.)" if len(b) > 1 else base_label
            fname = clean_sd_name(f"{ri.title} - {base_label}") + ".cbz"
            refs = [(c.url, c.name) for c in b]
            vid = short_id("msvol", f"{ri.source}|{ri.url}|{base_label}|{len(b)}|{refs[0][0]}")
            vols.append(
                VolumeEntry(
                    id=vid,
                    label=label,
                    folder=folder,
                    filename=fname,
                    source=f"ms:{ri.source}",
                    remote_ref=refs[0][0],
                    referer=ri.url,
                    manga_id=entry_id,
                    chapter_refs=refs,
                    cover_url=ri.cover_url or "",
                    chapter_num=f"{c0}-{c1}" if (c0 and c1 and c0 != c1) else c0,
                )
            )
        return vols

    def _ms_load_chapters(self, entry: MangaEntry) -> List[VolumeEntry]:
        if not (HAS_MULTI_SOURCES and multi_sources is not None and self.session and entry.remote_url):
            return []
        try:
            ri = multi_sources.fetch_item_detail(self.session, entry.source, entry.remote_url)
        except Exception as exc:
            print(f"[MULTI item] {entry.source} errore: {exc}")
            return []
        if not ri:
            return []
        entry.title = ri.title or entry.title
        if ri.genres:
            entry.genres = ri.genres
        if ri.desc:
            entry.desc = ri.desc
        if ri.cover_url:
            entry.cover_url = ri.cover_url
        if ri.writer:
            entry.writer = ri.writer
        if ri.artist:
            entry.artist = ri.artist
        vols = self._pack_remote_chapters(ri, entry.id)
        entry.volumes = vols
        entry.info = f"{len(vols)} {'volume' if len(vols) == 1 else 'volumi'}" if vols else "Nessun volume"
        with self.lock:
            for v in vols:
                self.volumes[v.id] = v
        return vols

    def search_localized(self, lang: str, query: str, page: int = 1) -> Tuple[List[MangaEntry], bool]:
        if not (HAS_MULTI_SOURCES and multi_sources is not None and self.session):
            return [], False
        enabled_sites = self._enabled_localized_sites()
        if not enabled_sites:
            return [], False
        raw_items, has_next = multi_sources.search_localized_catalog(
            self.session, lang, query, page=page, enabled_sources=enabled_sites
        )
        entries: List[MangaEntry] = []
        with self.lock:
            for ri in raw_items:
                e = self._remote_item_to_entry(ri, load_volumes=False)
                prev = self.items.get(e.id)
                if prev and prev.volumes:
                    e.volumes = prev.volumes
                self.items[e.id] = e
                entries.append(e)
        return entries, has_next

    # ---- Catalog / item / cover / prepare ----
    def catalog(self, src: str, query: str, page: int = 1, lang: Optional[str] = None) -> Tuple[List[MangaEntry], bool]:
        self._maybe_reload_config()
        src = (src or "all").lower()
        q = (query or "").strip()
        ql = q.lower()
        page = max(1, page)
        active_lang = (lang or self.cfg.get("store_lang") or "it").lower()
        if active_lang not in ("it", "en", "fr"):
            active_lang = "it"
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

        if src in ("mangaworld", "localized", "en", "fr"):
            loc_lang = src if src in ("en", "fr") else active_lang
            if loc_lang == "it":
                return self.search_mangaworld(q, page=page)
            return self.search_localized(loc_lang, q, page=page)

        if src == "mangadex":
            # MangaDex resta fisso come catalogo multi-lingua
            return self.search_mangadex(q, page=page, lang_override=active_lang)

        if src == "nhentai":
            return self.search_nhentai(q, page=page)

        # src == "all": sorgente localizzata (MangaWorld IT oppure siti EN/FR) + MangaDex fisso
        if active_lang == "it":
            loc_items, loc_next = self.search_mangaworld(q, page=page)
        else:
            loc_items, loc_next = self.search_localized(active_lang, q, page=page)
        out.extend(loc_items)
        md_items, md_next = self.search_mangadex(q, page=page, lang_override=active_lang)
        out.extend(md_items)
        has_next = loc_next or md_next
        return out, has_next

    def get_item(self, eid: str) -> Optional[MangaEntry]:
        with self.lock:
            e = self.items.get(eid)
        if not e:
            return None
        if not e.volumes:
            if e.source == "MangaDex" and e.remote_id:
                self._md_load_chapters(e)
            elif e.source in ("MangaWorld", "MangaWorldAdult") and e.remote_url:
                self._mw_load_chapters(e)
            elif e.source == "nHentai" and e.remote_id:
                self._nh_load_gallery(e)
            elif HAS_MULTI_SOURCES and e.remote_url:
                self._ms_load_chapters(e)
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
        cached = self.cbz_cache_dir / f"{vid}_vol5.cbz"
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
                elif v.source.startswith("ms:") and HAS_MULTI_SOURCES and multi_sources is not None and self.session:
                    urls = multi_sources.fetch_chapter_pages(self.session, v.source[3:], cref)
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
            cover_w, cover_h = 0, 0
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
                            cov_items = prepare_page_images(cr.content, max_width=max_w, quality=qual, max_strip_height=0)
                            if cov_items:
                                cover_ext, cover_bytes, cover_w, cover_h = cov_items[0]
                                break
                    except Exception:
                        continue

            job.total = total_pages
            job.done = 0
            done_lock = threading.Lock()
            page_num = 1
            page_records: List[Dict[str, Any]] = []

            # 3) Scrive capitolo per capitolo nel CBZ (RAM contenuta anche per volumi grandi)
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
                if cover_bytes:
                    zf.writestr(f"0000_cover{cover_ext}", cover_bytes)
                    page_records.append(
                        {"is_cover": True, "w": cover_w, "h": cover_h, "size": len(cover_bytes)}
                    )
                for ci, (cref, urls) in enumerate(ch_pages):
                    headers = (
                        {"Referer": cref}
                        if (v.source == "mangaworld" or v.source.startswith("ms:"))
                        else ({"Referer": "https://nhentai.net/"} if v.source == "nhentai" else {})
                    )
                    ch_results: Dict[int, List[Tuple[str, bytes, int, int]]] = {}

                    def dl_one(
                        idx: int,
                        url: str,
                        ref: str = cref,
                        hdr: Dict[str, str] = headers,
                    ) -> Tuple[int, List[Tuple[str, bytes, int, int]]]:
                        if v.source == "mangaworld" and self.mw_scraper:
                            raw = self.mw_scraper.download_bytes(url, referer=ref)
                        else:
                            r = self.session.get(url, headers=hdr, timeout=25)
                            r.raise_for_status()
                            raw = r.content
                        prepared = prepare_page_images(raw, max_width=max_w, quality=qual)
                        return idx, prepared

                    with ThreadPoolExecutor(max_workers=workers) as ex:
                        futs = [ex.submit(dl_one, i, u) for i, u in enumerate(urls)]
                        for fut in as_completed(futs):
                            idx, prepared = fut.result()
                            ch_results[idx] = prepared
                            with done_lock:
                                job.done += 1
                                job.msg = f"PC: {job.done}/{job.total} pag. (cap.{ci + 1}/{len(ch_pages)})"

                    for i in range(len(urls)):
                        for ext, opt, pw, ph in ch_results[i]:
                            zf.writestr(f"{page_num:04d}{ext}", opt)
                            page_records.append(
                                {"is_cover": False, "w": pw, "h": ph, "size": len(opt)}
                            )
                            page_num += 1

                ci_xml = build_comic_info_xml(meta, v, page_records, has_cover=bool(cover_bytes))
                zf.writestr("ComicInfo.xml", ci_xml)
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

    def _send_text(
        self,
        text: str,
        code: int = 200,
        ctype: str = "text/plain; charset=utf-8",
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        data = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if extra_headers:
            for hk, hv in extra_headers.items():
                self.send_header(hk, hv)
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def _extract_password(self, qs: Dict[str, List[str]]) -> Tuple[str, bool]:
        """Estrae la password da header X-Store-Password, query ?pw= o cookie mangads_pw.

        Restituisce (password, supplied_explicitly).
        """
        hdr_pw = self.headers.get("X-Store-Password")
        if hdr_pw is not None:
            return hdr_pw, True
        if "pw" in qs:
            return (qs.get("pw") or [""])[0], True
        if "password" in qs:
            return (qs.get("password") or [""])[0], True
        raw_cookie = self.headers.get("Cookie")
        if raw_cookie:
            try:
                jar = SimpleCookie()
                jar.load(raw_cookie)
                if "mangads_pw" in jar:
                    return urllib.parse.unquote(jar["mangads_pw"].value), True
            except Exception:
                pass
        return "", False

    def _require_auth(self, qs: Dict[str, List[str]]) -> bool:
        assert BACKEND is not None
        if not BACKEND.expected_password():
            return True
        pw, _ = self._extract_password(qs)
        if BACKEND.check_password(pw):
            return True
        self._send_text(
            "ERR Password richiesta\n",
            401,
            extra_headers={"WWW-Authenticate": "X-Store-Password", "X-Store-Auth": "1"},
        )
        return False

    def do_GET(self) -> None:
        assert BACKEND is not None
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        auth_required = bool(BACKEND.expected_password())

        if path == "/ping":
            with BACKEND.lock:
                n = len(BACKEND.local_ids)
            self._send_text(
                f"OK\nMANGADS_STORE 1\n{n}\nauth={1 if auth_required else 0}\n",
                200,
                extra_headers={"X-Store-Auth": "1" if auth_required else "0"},
            )
            return

        if path == "/rescan":
            if not self._require_auth(qs):
                return
            n = BACKEND.rescan_local(reload_config=True)
            self._send_text(f"OK {n}\n")
            return

        if path == "/add_url":
            if not self._require_auth(qs):
                return
            url = (qs.get("url") or [""])[0]
            ok, msg = BACKEND.add_pinned_url(url)
            if ok:
                self._send_text(f"OK {clean_field(msg, 120)}\n")
            else:
                self._send_text(f"ERR {clean_field(msg, 120)}\n", 400)
            return

        if path == "/catalog":
            if not self._require_auth(qs):
                return
            src = (qs.get("src") or ["all"])[0]
            q = (qs.get("q") or [""])[0]
            req_lang = (qs.get("lang") or [None])[0]
            try:
                page = max(1, int((qs.get("page") or ["1"])[0]))
            except ValueError:
                page = 1
            entries, has_next = BACKEND.catalog(src, q, page=page, lang=req_lang)
            lines = [f"OK {len(entries)} {page} {1 if has_next else 0}"]
            for e in entries:
                lines.append(format_item(e))
            self._send_text("\n".join(lines) + "\n")
            return

        if path.startswith("/item/"):
            if not self._require_auth(qs):
                return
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
            if not self._require_auth(qs):
                return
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
            if not self._require_auth(qs):
                return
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
            pw_val, pw_supplied = self._extract_password(qs)
            extra_hdrs: Dict[str, str] = {}
            if auth_required:
                if not BACKEND.check_password(pw_val):
                    err_html = "<p style='color:#ff7b8a'><b>Password errata. Riprova.</b></p>" if pw_supplied else ""
                    login_page = f"""<!doctype html><html><head><meta charset='utf-8'><title>MangaDS Store — Accesso</title>
<style>body{{font-family:sans-serif;background:#12202a;color:#eef3ee;max-width:520px;margin:48px auto;padding:0 16px}}
input{{width:68%;padding:8px}}button{{padding:8px 14px;background:#ff5c7a;border:0;color:#fff;font-weight:bold;cursor:pointer}}</style></head><body>
<h1>MangaDS Store Server</h1>
<p>Questo store è protetto da password.</p>
{err_html}
<form action='/' method='get'>
<input type='password' name='pw' placeholder='Inserisci password Store' autofocus>
<button type='submit'>Accedi</button>
</form>
</body></html>"""
                    self._send_text(login_page, 401 if pw_supplied else 200, "text/html; charset=utf-8")
                    return
                if "pw" in qs or "password" in qs:
                    extra_hdrs["Set-Cookie"] = f"mangads_pw={urllib.parse.quote(pw_val)}; HttpOnly; SameSite=Lax; Path=/"

            with BACKEND.lock:
                local_list = [BACKEND.items[i] for i in BACKEND.local_ids if i in BACKEND.items]
            rows = "".join(
                f"<li><b>{html_lib.escape(e.title)}</b> ({html_lib.escape(e.source)}) — {html_lib.escape(e.info)}</li>"
                for e in local_list
            )
            hidden_pw = f"<input type='hidden' name='pw' value='{html_lib.escape(pw_val, quote=True)}'>" if auth_required else ""
            rescan_href = f"/rescan?pw={urllib.parse.quote(pw_val)}" if auth_required else "/rescan"
            auth_badge = "Protetto da password" if auth_required else "Accesso libero"
            page = f"""<!doctype html><html><head><meta charset='utf-8'><title>MangaDS Store Server</title>
<style>body{{font-family:sans-serif;background:#12202a;color:#eef3ee;max-width:760px;margin:24px auto;padding:0 16px}}
input{{width:72%;padding:8px}}button{{padding:8px 14px;background:#ff5c7a;border:0;color:#fff;font-weight:bold;cursor:pointer}}
a{{color:#4fbec4}}</style></head><body>
<h1>MangaDS Store Server</h1>
<p>IP per il 3DS: <b>{get_lan_ip()}:{BACKEND.cfg['port']}</b> · Autenticazione: <b>{auth_badge}</b></p>
<form action='/add_url' method='get'>
{hidden_pw}
<input name='url' placeholder='Incolla URL MangaDex, MangaWorld (.me/.org) o link/codice nHentai'>
<button type='submit'>Aggiungi</button>
</form>
<p><a href='{rescan_href}'>Riscansiona cartelle locali e link fissati</a></p>
<h2>Catalogo locale / fissati ({len(local_list)})</h2><ul>{rows or '<li>Nessun manga locale trovato</li>'}</ul>
</body></html>"""
            self._send_text(page, 200, "text/html; charset=utf-8", extra_headers=extra_hdrs)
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
    print(f"  Password Store: {'attiva' if BACKEND.expected_password() else 'nessuna (accesso libero)'}")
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
