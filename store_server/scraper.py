# -*- coding: utf-8 -*-
"""Backend HTTP e parser HTML per MangaWorld (.me) e MangaWorldAdult (.org)."""

from __future__ import annotations

import html as html_lib
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse, urlunparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ALLOWED_HOSTS = {
    "mangaworld.me": "https://www.mangaworld.me",
    "www.mangaworld.me": "https://www.mangaworld.me",
    "mangaworldadult.org": "https://www.mangaworldadult.org",
    "www.mangaworldadult.org": "https://www.mangaworldadult.org",
}

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
}

_NUMBER_RE = re.compile(r"(\d+(?:\.\d+)?)")
_GENERIC_OG_TYPES = {"website", "article", "book", "video", "profile", "object"}
_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img",
    "input", "link", "meta", "param", "source", "track", "wbr",
}
_NHENTAI_API_BASE = "https://nhentai.net/api/v2/galleries"
_NHENTAI_IMG_CDN = "https://i.nhentai.net"
_NHENTAI_THUMB_CDN = "https://t.nhentai.net"
_NAMICOMI_API_BASE = "https://api.namicomi.com"
_NAMICOMI_UPLOADS_BASE = "https://uploads.namicomi.com"
_LANG_ISO_MAP = {
    "italian": "it",
    "english": "en",
    "japanese": "ja",
    "chinese": "zh",
    "korean": "ko",
    "spanish": "es",
    "french": "fr",
    "german": "de",
    "russian": "ru",
    "portuguese": "pt",
}


@dataclass
class Chapter:
    id: str
    name: str
    url: str
    date: str = ""
    volume_name: str = ""
    pages: Optional[List[str]] = None
    filename_override: Optional[str] = None

    @property
    def number_key(self) -> Tuple[int, float, str]:
        m = _NUMBER_RE.search(self.name)
        if m:
            try:
                return (0, float(m.group(1)), self.name.lower())
            except ValueError:
                pass
        return (1, float("inf"), self.name.lower())


@dataclass
class Volume:
    name: str
    chapters: List[Chapter] = field(default_factory=list)
    cover_url: str = ""
    is_loose: bool = False

    @property
    def number_key(self) -> Tuple[int, float, str]:
        if self.is_loose:
            return (2, float("inf"), self.name.lower())
        m = _NUMBER_RE.search(self.name)
        if m:
            try:
                return (0, float(m.group(1)), self.name.lower())
            except ValueError:
                pass
        return (1, float("inf"), self.name.lower())


@dataclass
class MangaInfo:
    title: str
    url: str
    site_host: str
    base_url: str
    cover_url: str = ""
    alt_titles: str = ""
    description: str = ""
    genres: List[str] = field(default_factory=list)
    status: str = ""
    volumes: List[Volume] = field(default_factory=list)
    source: str = "mangaworld"  # mangaworld | mangaworldadult | nhentai
    language_iso: str = "it"

    @property
    def total_chapters(self) -> int:
        return sum(len(v.chapters) for v in self.volumes)

    @property
    def real_volume_count(self) -> int:
        return sum(1 for v in self.volumes if not v.is_loose)

    @property
    def is_adult(self) -> bool:
        return self.source in ("mangaworldadult", "nhentai") or "mangaworldadult.org" in self.site_host


def extract_nhentai_codes(raw_input: str) -> List[str]:
    """Riconosce codici numerici nHentai (singoli o multipli) o URL nhentai.net/g/<id>.

    Restituisce lista di codici unici preservando l'ordine, oppure [] se non è un input nHentai.
    """
    text = raw_input.strip()
    if not text:
        return []

    # Caso URL singolo nhentai.net/g/<id>
    url_tokens = re.findall(
        r"(?:https?://)?(?:www\.)?nhentai\.net/g/(\d+)(?:/\d+)?/?",
        text,
        flags=re.I,
    )
    if url_tokens:
        # Verifica che l'input contenga solo URL nHentai / separatori / codici numerici
        leftover = re.sub(
            r"(?:https?://)?(?:www\.)?nhentai\.net/g/\d+(?:/\d+)?/?",
            "",
            text,
            flags=re.I,
        )
        extra_codes = re.findall(r"(?:#|(?:nh|nhentai)\s*:\s*)?(\d{1,8})", leftover, flags=re.I)
        cleaned_leftover = re.sub(
            r"(?:#|(?:nh|nhentai)\s*:\s*)?\d{1,8}|[\s,;]+",
            "",
            leftover,
            flags=re.I,
        )
        if not cleaned_leftover:
            return list(dict.fromkeys(url_tokens + extra_codes))

    # Caso soli codici numerici (es. "177013", "#177013", "nh:177013", "177013, 228922")
    parts = [p.strip() for p in re.split(r"[\s,;]+", text) if p.strip()]
    codes: List[str] = []
    for p in parts:
        m = re.match(r"^(?:#|(?:nh|nhentai):)?(\d{1,8})$", p, flags=re.I)
        if not m:
            return []
        codes.append(m.group(1))
    return list(dict.fromkeys(codes))


def extract_namicomi_info(raw_input: str) -> Optional[Tuple[str, str]]:
    """Restituisce `(title_id, lang)` se l'input è un URL NamiComi, altrimenti None."""
    text = (raw_input or "").strip()
    if not text:
        return None
    if not text.startswith(("http://", "https://")) and "namicomi.com/" in text.lower():
        text = "https://" + text
    m = re.match(
        r"^https?://(?:www\.)?namicomi\.com/(?:([a-zA-Z]{2}(?:-[a-zA-Z0-9]+)?)/)?title/([A-Za-z0-9]+)(?:/|$|\?)",
        text,
        flags=re.I,
    )
    if not m:
        return None
    lang = (m.group(1) or "en").lower()
    title_id = m.group(2)
    return title_id, lang


def _nc_pick_localized(mapping: Optional[dict], prefer: Tuple[str, ...]) -> str:
    if not isinstance(mapping, dict):
        return ""
    for lang in prefer:
        val = mapping.get(lang)
        if val:
            return str(val).strip()
    for val in mapping.values():
        if val:
            return str(val).strip()
    return ""


def normalize_manga_url(raw_url: str) -> Tuple[str, str]:
    """Valida e normalizza un URL di MangaWorld o MangaWorldAdult.

    Accetta sia link della pagina manga sia link di un capitolo (/read/...).
    Restituisce (url_manga_normalizzato, base_url).
    """
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("Inserisci un link valido o un codice nHentai.")

    if not cleaned.startswith(("http://", "https://")):
        cleaned = "https://" + cleaned

    parsed = urlparse(cleaned)
    host = parsed.netloc.lower().split(":")[0]
    if host not in ALLOWED_HOSTS:
        raise ValueError(
            "Input non supportato. Usa:\n"
            "• https://www.mangaworld.me/manga/...\n"
            "• https://www.mangaworldadult.org/manga/...\n"
            "• https://namicomi.com/en/title/...\n"
            "• Un codice nHentai (es. 177013 oppure 177013, 228922)\n"
            "• Un link https://nhentai.net/g/..."
        )

    base_url = ALLOWED_HOSTS[host]
    canonical_host = urlparse(base_url).netloc

    path = re.sub(r"/{2,}", "/", parsed.path).rstrip("/")
    m = re.match(r"^(/manga/\d+(?:/[^/]+)?)(?:/read/.*)?$", path)
    if not m:
        raise ValueError(
            "Il link deve puntare a un manga specifico, ad esempio:\n"
            f"{base_url}/manga/1684/tokyo-revengers"
        )

    normalized_path = m.group(1)
    normalized = urlunparse(("https", canonical_host, normalized_path, "", "", ""))
    return normalized, base_url


def _has_class(attrs_dict: Dict[str, str], target: str) -> bool:
    cls = attrs_dict.get("class", "")
    return target in cls.split()


class _MangaPageParser(HTMLParser):
    """Parser DOM per la pagina del manga (nuovo layout MangaWorld / MangaWorldAdult)."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url

        self.title_parts: List[str] = []
        self._in_title_h1 = False

        self.alt_parts: List[str] = []
        self._in_alt_p = False

        self.meta_og_title = ""
        self.meta_og_image = ""
        self.meta_description = ""
        self.genres: List[str] = []
        self.status = ""

        # Stack per tracciare profondità dei tag rilevanti
        self._depth = 0
        self._chapters_list_depth: Optional[int] = None
        self._volume_depth: Optional[int] = None
        self._ch_row_depth: Optional[int] = None

        self._in_volume_name = False
        self._in_ch_name = False
        self._in_ch_date = False

        self._current_volume: Optional[Volume] = None
        self._current_volume_name_parts: List[str] = []

        self._current_ch_id = ""
        self._current_ch_url = ""
        self._current_ch_name_parts: List[str] = []
        self._current_ch_date_parts: List[str] = []

        self.volumes: List[Volume] = []
        self.loose_chapters: List[Chapter] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        is_void = tag in _VOID_TAGS
        if not is_void:
            self._depth += 1
        d = {k.lower(): (v or "") for k, v in attrs}

        if tag == "meta":
            prop = d.get("property", "").lower()
            name = d.get("name", "").lower()
            content = d.get("content", "").strip()
            if prop == "og:title" and content:
                self.meta_og_title = content
            elif prop == "og:image" and content:
                self.meta_og_image = urljoin(self.base_url, content)
            elif prop == "og:description" and content and not self.meta_description:
                self.meta_description = content
            elif name == "description" and content and not self.meta_description:
                self.meta_description = content
            elif prop == "og:type" and content and content.lower() not in _GENERIC_OG_TYPES:
                if content not in self.genres:
                    self.genres.append(content)
            return

        if tag == "h1" and _has_class(d, "manga-title"):
            self._in_title_h1 = True
            return

        if tag == "p" and _has_class(d, "manga-alt"):
            self._in_alt_p = True
            return

        if tag == "div" and (
            _has_class(d, "volume-list") or "data-chapters-list" in d
        ):
            if self._chapters_list_depth is None:
                self._chapters_list_depth = self._depth
            return

        if self._chapters_list_depth is None:
            return

        if tag == "div" and _has_class(d, "volume") and self._volume_depth is None:
            self._volume_depth = self._depth
            self._current_volume = Volume(name="")
            self._current_volume_name_parts = []
            return

        if self._volume_depth is not None and self._current_volume is not None:
            if tag == "img" and d.get("data-cover") and not self._current_volume.cover_url:
                self._current_volume.cover_url = urljoin(self.base_url, d["data-cover"])
            elif tag == "span" and _has_class(d, "volume-name"):
                self._in_volume_name = True
                return

        if tag == "li" and _has_class(d, "ch-row") and self._ch_row_depth is None:
            self._ch_row_depth = self._depth
            self._current_ch_id = d.get("data-chapter", "").strip()
            self._current_ch_url = ""
            self._current_ch_name_parts = []
            self._current_ch_date_parts = []
            return

        if self._ch_row_depth is not None:
            if tag == "a" and (_has_class(d, "ch") or "/read/" in d.get("href", "")):
                href = d.get("href", "").strip()
                if href:
                    self._current_ch_url = urljoin(self.base_url, href).split("?")[0]
            elif tag == "span" and _has_class(d, "ch-name"):
                self._in_ch_name = True
            elif tag == "span" and _has_class(d, "ch-date"):
                self._in_ch_date = True

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        d = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            self.handle_starttag(tag, attrs)
        elif tag == "img" and self._volume_depth is not None and self._current_volume is not None:
            if d.get("data-cover") and not self._current_volume.cover_url:
                self._current_volume.cover_url = urljoin(self.base_url, d["data-cover"])

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID_TAGS:
            return
        if tag == "h1" and self._in_title_h1:
            self._in_title_h1 = False
        elif tag == "p" and self._in_alt_p:
            self._in_alt_p = False
        elif tag == "span" and self._in_volume_name:
            self._in_volume_name = False
            if self._current_volume is not None:
                self._current_volume.name = _collapse_ws(
                    "".join(self._current_volume_name_parts)
                )
        elif tag == "span" and self._in_ch_name:
            self._in_ch_name = False
        elif tag == "span" and self._in_ch_date:
            self._in_ch_date = False

        if self._ch_row_depth is not None and self._depth == self._ch_row_depth and tag == "li":
            ch_url = self._current_ch_url
            ch_name = _collapse_ws("".join(self._current_ch_name_parts))
            ch_date = _collapse_ws("".join(self._current_ch_date_parts))
            if ch_url:
                if not ch_name:
                    ch_name = f"Capitolo {self._current_ch_id[:6] or '?'}"
                ch_id = self._current_ch_id or ch_url.rstrip("/").split("/")[-1]
                if self._current_volume is not None:
                    vol_name = self._current_volume.name or "Volume"
                    self._current_volume.chapters.append(
                        Chapter(
                            id=ch_id,
                            name=ch_name,
                            url=ch_url,
                            date=ch_date,
                            volume_name=vol_name,
                        )
                    )
                else:
                    self.loose_chapters.append(
                        Chapter(
                            id=ch_id,
                            name=ch_name,
                            url=ch_url,
                            date=ch_date,
                            volume_name="Capitoli sciolti",
                        )
                    )
            self._ch_row_depth = None

        if self._volume_depth is not None and self._depth == self._volume_depth and tag == "div":
            if self._current_volume is not None and self._current_volume.chapters:
                if not self._current_volume.name:
                    self._current_volume.name = f"Volume {len(self.volumes) + 1}"
                for ch in self._current_volume.chapters:
                    ch.volume_name = self._current_volume.name
                self.volumes.append(self._current_volume)
            self._current_volume = None
            self._volume_depth = None

        if (
            self._chapters_list_depth is not None
            and self._depth == self._chapters_list_depth
            and tag == "div"
        ):
            self._chapters_list_depth = None

        if self._depth > 0:
            self._depth -= 1

    def handle_data(self, data: str) -> None:
        if self._in_title_h1:
            self.title_parts.append(data)
        if self._in_alt_p:
            self.alt_parts.append(data)
        if self._in_volume_name:
            self._current_volume_name_parts.append(data)
        if self._in_ch_name:
            self._current_ch_name_parts.append(data)
        if self._in_ch_date:
            self._current_ch_date_parts.append(data)


class _ReaderPageParser(HTMLParser):
    """Estrae le immagini delle pagine dal reader MangaWorld / MangaWorldAdult."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.images: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag != "img":
            return
        d = {k.lower(): (v or "") for k, v in attrs}
        if _has_class(d, "reader-page") or "data-reader-image" in d or _has_class(d, "page-image"):
            src = d.get("src") or d.get("data-src") or d.get("data-lazy-src") or ""
            src = src.strip()
            if src and not src.startswith("data:"):
                self.images.append(urljoin(self.base_url, src))


def _collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


class MangaWorldScraper:
    """Client HTTP resiliente per MangaWorld e MangaWorldAdult."""

    def __init__(self, timeout: int = 25) -> None:
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        self._rate_lock = threading.Lock()
        self._cooldown_until = 0.0
        self._last_nh_req = 0.0

        # Non mettiamo 429 nella Retry di urllib3 perché lo gestiamo noi con cooldown condiviso tra i thread
        retry = Retry(
            total=3,
            backoff_factor=0.6,
            status_forcelist=(500, 502, 503, 504),
            allowed_methods=("GET",),
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=16, pool_maxsize=16)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def fetch_manga(self, raw_url: str) -> MangaInfo:
        nc_info = extract_namicomi_info(raw_url)
        if nc_info:
            return self._fetch_namicomi_title(nc_info[0], nc_info[1])

        nh_codes = extract_nhentai_codes(raw_url)
        if nh_codes:
            if len(nh_codes) == 1:
                return self._fetch_nhentai_single(nh_codes[0])
            return self._fetch_nhentai_batch(nh_codes)

        manga_url, base_url = normalize_manga_url(raw_url)
        site_host = urlparse(base_url).netloc

        resp = self.session.get(manga_url, timeout=self.timeout)
        if resp.status_code == 404:
            raise ValueError("Manga non trovato (404). Controlla che il link sia corretto.")
        if resp.status_code == 403:
            raise RuntimeError(
                "Accesso negato dal sito (HTTP 403). Il sito potrebbe richiedere una verifica nel browser."
            )
        resp.raise_for_status()
        resp.encoding = resp.encoding or "utf-8"
        page_html = resp.text

        parser = _MangaPageParser(base_url)
        parser.feed(page_html)
        parser.close()

        title = _collapse_ws("".join(parser.title_parts))
        if not title and parser.meta_og_title:
            title = re.sub(r"\s+Scan\s+ITA\s*-\s*MangaWorld(?:Adult)?$", "", parser.meta_og_title, flags=re.I).strip()
        if not title:
            title = manga_url.rstrip("/").split("/")[-1].replace("-", " ").title()

        alt_titles = _collapse_ws("".join(parser.alt_parts))
        alt_titles = re.sub(r"^Titoli alternativi:\s*", "", alt_titles, flags=re.I).strip()

        desc = _collapse_ws(parser.meta_description)
        # Rimuove suffisso ripetitivo del sito se presente
        desc = re.sub(r"\s*-\s*[^-]+Scan ITA\.?$", "", desc, flags=re.I).strip()

        volumes: List[Volume] = list(parser.volumes)

        # Deduplica eventuali capitoli duplicati preservando l'ordine
        for vol in volumes:
            seen_ids = set()
            deduped: List[Chapter] = []
            for ch in vol.chapters:
                key = ch.id or ch.url
                if key not in seen_ids:
                    seen_ids.add(key)
                    deduped.append(ch)
            vol.chapters = sorted(deduped, key=lambda c: c.number_key)

        volumes.sort(key=lambda v: v.number_key)

        if parser.loose_chapters:
            seen_ids = set()
            deduped_loose: List[Chapter] = []
            for ch in parser.loose_chapters:
                key = ch.id or ch.url
                if key not in seen_ids:
                    seen_ids.add(key)
                    deduped_loose.append(ch)
            deduped_loose.sort(key=lambda c: c.number_key)
            loose_title = "Capitoli sciolti" if volumes else "Capitoli"
            for ch in deduped_loose:
                ch.volume_name = loose_title
            volumes.append(
                Volume(
                    name=loose_title,
                    chapters=deduped_loose,
                    is_loose=True,
                )
            )

        # Fallback regex se la struttura del contenitore fosse leggermente diversa
        if not volumes:
            fallback_links = re.findall(
                r'href="([^"]*/manga/\d+/[^"]+/read/[a-zA-Z0-9]+)[^"]*"[^>]*title="([^"]*)"',
                page_html,
            )
            seen = set()
            fallback_chapters: List[Chapter] = []
            for href, label in fallback_links:
                abs_url = urljoin(base_url, href).split("?")[0]
                ch_id = abs_url.rstrip("/").split("/")[-1]
                if ch_id in seen:
                    continue
                seen.add(ch_id)
                clean_label = _collapse_ws(label)
                ch_match = re.search(r"(Capitolo\s+[\d.,]+[^\n]*)", clean_label, re.I)
                ch_name = ch_match.group(1).replace("Scan ITA", "").strip() if ch_match else clean_label
                fallback_chapters.append(
                    Chapter(
                        id=ch_id,
                        name=ch_name or f"Capitolo {ch_id[:6]}",
                        url=abs_url,
                        volume_name="Capitoli",
                    )
                )
            if fallback_chapters:
                fallback_chapters.sort(key=lambda c: c.number_key)
                volumes.append(
                    Volume(name="Capitoli", chapters=fallback_chapters, is_loose=True)
                )

        if not volumes:
            raise RuntimeError(
                "Nessun capitolo trovato nella pagina. La struttura HTML del sito potrebbe essere cambiata."
            )

        # Estrai eventuale stato dalla pagina (es. In corso / Finito / Droppato)
        status = ""
        m_status = re.search(
            r'Stato\s*[:<][^>]*>\s*(?:<[^>]+>\s*)*(In corso|Finito|Completato|Pausa|Cancellato|Droppato|Oneshot)',
            page_html,
            re.I,
        )
        if m_status:
            status = m_status.group(1).strip()

        source = "mangaworldadult" if "mangaworldadult.org" in site_host else "mangaworld"

        return MangaInfo(
            title=title,
            url=manga_url,
            site_host=site_host,
            base_url=base_url,
            cover_url=parser.meta_og_image,
            alt_titles=alt_titles,
            description=desc,
            genres=parser.genres,
            status=status,
            volumes=volumes,
            source=source,
            language_iso="it",
        )

    def _fetch_nhentai_gallery_data(self, code: str) -> dict:
        api_url = f"{_NHENTAI_API_BASE}/{code}"
        resp = self.session.get(
            api_url,
            headers={"Referer": "https://nhentai.net/", "Accept": "application/json"},
            timeout=self.timeout,
        )
        if resp.status_code == 404:
            raise ValueError(f"Codice nHentai #{code} non trovato (404).")
        if resp.status_code == 403:
            raise RuntimeError(
                f"Accesso negato dall'API nHentai per #{code} (HTTP 403)."
            )
        if resp.status_code == 429:
            raise RuntimeError(
                f"Troppe richieste verso nHentai (HTTP 429). Attendi qualche secondo e riprova."
            )
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _parse_nhentai_entry(data: dict) -> Tuple[str, str, str, List[str], str, str, str, List[str]]:
        code = str(data.get("id", ""))
        title_obj = data.get("title") or {}
        if isinstance(title_obj, dict):
            pretty = (title_obj.get("pretty") or "").strip()
            english = (title_obj.get("english") or "").strip()
            japanese = (title_obj.get("japanese") or "").strip()
            title = pretty or english or japanese or f"nHentai #{code}"
            alts = [t for t in (english, japanese) if t and t != title]
            alt_titles = " | ".join(alts)
        else:
            title = str(title_obj).strip() or f"nHentai #{code}"
            alt_titles = ""

        cover_obj = data.get("cover") or {}
        cover_path = cover_obj.get("path", "") if isinstance(cover_obj, dict) else ""
        cover_url = f"{_NHENTAI_THUMB_CDN}/{cover_path.lstrip('/')}" if cover_path else ""

        upload_ts = data.get("upload_date")
        date_str = ""
        if isinstance(upload_ts, (int, float)) and upload_ts > 0:
            date_str = datetime.fromtimestamp(upload_ts, tz=timezone.utc).strftime("%d/%m/%Y")

        tags_raw = data.get("tags") or []
        languages: List[str] = []
        artists: List[str] = []
        parodies: List[str] = []
        tags: List[str] = []
        lang_iso = "en"

        for t in tags_raw:
            if not isinstance(t, dict):
                continue
            t_type = t.get("type", "")
            t_name = (t.get("name") or "").strip()
            if not t_name:
                continue
            if t_type == "language":
                languages.append(t_name)
                if t_name.lower() in _LANG_ISO_MAP:
                    lang_iso = _LANG_ISO_MAP[t_name.lower()]
            elif t_type == "artist":
                artists.append(t_name)
            elif t_type == "parody":
                parodies.append(t_name)
            elif t_type == "tag":
                tags.append(t_name)

        meta_chips: List[str] = []
        if artists:
            meta_chips.append(f"Artista: {', '.join(artists[:3])}")
        if parodies:
            meta_chips.append(f"Parodia: {', '.join(parodies[:2])}")
        meta_chips.extend(tags[:12])

        status = f"Lingua: {', '.join(languages)}" if languages else ""

        pages_raw = data.get("pages") or []
        pages_sorted = sorted(
            (p for p in pages_raw if isinstance(p, dict) and p.get("path")),
            key=lambda p: int(p.get("number", 0)),
        )
        page_urls = [
            f"{_NHENTAI_IMG_CDN}/{p['path'].lstrip('/')}"
            for p in pages_sorted
        ]
        return title, alt_titles, cover_url, meta_chips, status, lang_iso, date_str, page_urls

    def _fetch_nhentai_single(self, code: str) -> MangaInfo:
        data = self._fetch_nhentai_gallery_data(code)
        title, alt_titles, cover_url, genres, status, lang_iso, date_str, page_urls = (
            self._parse_nhentai_entry(data)
        )
        num_pages = len(page_urls) or int(data.get("num_pages") or 0)
        gallery_url = f"https://nhentai.net/g/{code}/"

        ch = Chapter(
            id=f"nh-{code}",
            name=f"#{code} — {num_pages} pagine",
            url=gallery_url,
            date=date_str,
            volume_name="Galleria nHentai",
            pages=page_urls,
            filename_override=f"#{code} - {title}",
        )
        vol = Volume(name="Galleria nHentai", chapters=[ch], cover_url=cover_url, is_loose=True)

        return MangaInfo(
            title=title,
            url=gallery_url,
            site_host="nhentai.net",
            base_url="https://nhentai.net",
            cover_url=cover_url,
            alt_titles=alt_titles,
            description=f"Codice: #{code}  •  Preferiti: {data.get('num_favorites', 0)}" + (f"  •  {alt_titles}" if alt_titles else ""),
            genres=genres,
            status=status,
            volumes=[vol],
            source="nhentai",
            language_iso=lang_iso,
        )

    def _fetch_nhentai_batch(self, codes: List[str]) -> MangaInfo:
        chapters: List[Chapter] = []
        first_cover = ""
        errors: List[str] = []

        for code in codes:
            try:
                data = self._fetch_nhentai_gallery_data(code)
                title, _, cover_url, _, status, _, date_str, page_urls = (
                    self._parse_nhentai_entry(data)
                )
                if not first_cover and cover_url:
                    first_cover = cover_url
                num_pages = len(page_urls) or int(data.get("num_pages") or 0)
                lang_note = f" [{status.replace('Lingua: ', '')}]" if status else ""
                chapters.append(
                    Chapter(
                        id=f"nh-{code}",
                        name=f"#{code} — {title} ({num_pages} pag.){lang_note}",
                        url=f"https://nhentai.net/g/{code}/",
                        date=date_str,
                        volume_name="Codici nHentai",
                        pages=page_urls,
                        filename_override=f"#{code} - {title}",
                    )
                )
            except Exception as exc:
                errors.append(f"#{code}: {exc}")

        if not chapters:
            raise RuntimeError("Nessun codice nHentai valido trovato:\n" + "\n".join(errors))

        vol = Volume(name="Codici nHentai", chapters=chapters, cover_url=first_cover, is_loose=True)
        desc = f"{len(chapters)}/{len(codes)} gallerie caricate."
        if errors:
            desc += " Errori: " + "; ".join(errors)

        return MangaInfo(
            title="nHentai",
            url=", ".join(codes),
            site_host="nhentai.net",
            base_url="https://nhentai.net",
            cover_url=first_cover,
            description=desc,
            status=f"Batch: {len(chapters)} codici",
            volumes=[vol],
            source="nhentai",
            language_iso="en",
        )

    def _fetch_namicomi_title(self, title_id: str, lang: str = "en") -> MangaInfo:
        resp = self.session.get(
            f"{_NAMICOMI_API_BASE}/title/{title_id}",
            params={"includes[]": ["cover_art", "tag"]},
            timeout=self.timeout,
        )
        if resp.status_code == 404:
            raise ValueError(f"Titolo NamiComi non trovato (404): {title_id}")
        resp.raise_for_status()
        data = resp.json().get("data") or {}
        attrs = data.get("attributes") or {}
        rels = data.get("relationships") or []

        prefer = (lang, "en", "it", "ja-ro", "ja")
        title = _nc_pick_localized(attrs.get("title"), prefer) or title_id
        desc = _nc_pick_localized(attrs.get("description"), prefer)
        status = (attrs.get("publicationStatus") or "").replace("_", " ").capitalize()

        genres: List[str] = []
        cover_file = ""
        for rel in rels:
            rtype = rel.get("type")
            rattrs = rel.get("attributes") or {}
            if rtype == "cover_art" and not cover_file and rattrs.get("fileName"):
                cover_file = str(rattrs["fileName"])
            elif rtype == "tag":
                tname = _nc_pick_localized(rattrs.get("name"), ("en", lang))
                if tname and tname not in genres:
                    genres.append(tname)

        cover_url = f"{_NAMICOMI_UPLOADS_BASE}/covers/{title_id}/{cover_file}.512.jpg" if cover_file else ""
        slug = attrs.get("slug") or ""
        page_url = f"https://namicomi.com/{lang}/title/{title_id}" + (f"/{slug}" if slug else "")

        def _load_chapters(filter_lang: Optional[str]) -> List[dict]:
            items: List[dict] = []
            offset = 0
            limit = 100
            while True:
                params = {
                    "titleId": title_id,
                    "limit": limit,
                    "offset": offset,
                    "order[chapter]": "asc",
                }
                if filter_lang:
                    params["translatedLanguages[]"] = [filter_lang]
                r_ch = self.session.get(f"{_NAMICOMI_API_BASE}/chapter", params=params, timeout=self.timeout)
                r_ch.raise_for_status()
                payload = r_ch.json()
                batch = payload.get("data") or []
                items.extend(batch)
                total = int((payload.get("meta") or {}).get("total", len(items)))
                offset += len(batch)
                if not batch or offset >= total:
                    break
            return items

        raw_chapters = _load_chapters(lang)
        used_lang = lang
        if not raw_chapters:
            raw_chapters = _load_chapters(None)
            used_lang = ""

        vol_map: Dict[str, Volume] = {}
        for item in raw_chapters:
            cid = str(item.get("id") or "")
            if not cid:
                continue
            ca = item.get("attributes") or {}
            ch_num = str(ca.get("chapter") or "").strip()
            vol_num = str(ca.get("volume") or "").strip()
            ch_title = str(ca.get("name") or "").strip()
            ch_lang = str(ca.get("translatedLanguage") or used_lang or lang).strip()
            pub_date = str(ca.get("publishAt") or "")[:10]
            pages_count = int(ca.get("pages") or 0)

            vol_name = f"Volume {vol_num}" if vol_num and vol_num.lower() != "none" else "Capitoli"
            is_loose = vol_name == "Capitoli"
            label_num = f"Capitolo {ch_num}" if ch_num else "Oneshot"
            full_name = f"{label_num} — {ch_title}" if ch_title else label_num
            if not used_lang and ch_lang:
                full_name += f" [{ch_lang}]"
            if pages_count > 0:
                full_name += f" ({pages_count} pag.)"

            ch = Chapter(
                id=f"nc-{cid}",
                name=full_name,
                url=f"https://namicomi.com/{ch_lang}/chapter/{cid}",
                date=pub_date,
                volume_name=vol_name,
            )
            if vol_name not in vol_map:
                vol_map[vol_name] = Volume(name=vol_name, is_loose=is_loose)
            vol_map[vol_name].chapters.append(ch)

        volumes = list(vol_map.values())
        if not volumes:
            raise RuntimeError(f"Nessun capitolo disponibile su NamiComi per '{title}'.")
        for vol in volumes:
            vol.chapters.sort(key=lambda c: c.number_key)
        volumes.sort(key=lambda v: v.number_key)

        return MangaInfo(
            title=title,
            url=page_url,
            site_host="namicomi.com",
            base_url="https://namicomi.com",
            cover_url=cover_url,
            description=desc,
            genres=genres,
            status=status,
            volumes=volumes,
            source="namicomi",
            language_iso=lang.split("-")[0] if lang else "en",
        )

    def fetch_chapter_pages(self, chapter_url: str) -> List[str]:
        nc_match = re.match(
            r"^https?://(?:www\.)?namicomi\.com/(?:[a-zA-Z-]+/)?chapter/([A-Za-z0-9]+)",
            chapter_url,
            flags=re.I,
        )
        if nc_match:
            cid = nc_match.group(1)
            resp = self.session.get(
                f"{_NAMICOMI_API_BASE}/images/chapter/{cid}",
                params={"newQualities": "true"},
                timeout=self.timeout,
            )
            if resp.status_code == 402:
                raise RuntimeError(f"Capitolo a pagamento su NamiComi (HTTP 402): {chapter_url}")
            if resp.status_code == 403:
                raise RuntimeError(f"Capitolo NamiComi non accessibile (HTTP 403): {chapter_url}")
            resp.raise_for_status()
            data = resp.json().get("data") or {}
            base_url = str(data.get("baseUrl") or "").rstrip("/")
            ch_hash = str(data.get("hash") or "").strip()
            if not base_url or not ch_hash:
                raise RuntimeError(f"Risposta immagini NamiComi non valida per capitolo {cid}")
            for quality in ("high", "source", "medium", "low"):
                items = data.get(quality) or []
                if isinstance(items, list) and items:
                    urls = [
                        f"{base_url}/chapter/{cid}/{ch_hash}/{quality}/{it['filename']}"
                        for it in items
                        if isinstance(it, dict) and it.get("filename")
                    ]
                    if urls:
                        return urls
            raise RuntimeError(f"Nessuna immagine trovata per NamiComi capitolo {cid}")

        nh_match = re.match(r"^https?://(?:www\.)?nhentai\.net/g/(\d+)", chapter_url, flags=re.I)
        if nh_match:
            data = self._fetch_nhentai_gallery_data(nh_match.group(1))
            _, _, _, _, _, _, _, page_urls = self._parse_nhentai_entry(data)
            if not page_urls:
                raise RuntimeError(f"Nessuna immagine trovata per nHentai #{nh_match.group(1)}")
            return page_urls

        reader_url = chapter_url.split("?")[0] + "?style=list"
        parsed = urlparse(reader_url)
        base_url = f"{parsed.scheme}://{parsed.netloc}"

        resp = self.session.get(
            reader_url,
            headers={"Referer": base_url + "/"},
            timeout=self.timeout,
        )
        if resp.status_code == 403:
            raise RuntimeError(f"Accesso negato (403) al capitolo: {chapter_url}")
        resp.raise_for_status()
        resp.encoding = resp.encoding or "utf-8"
        ch_html = resp.text

        parser = _ReaderPageParser(base_url)
        parser.feed(ch_html)
        parser.close()

        images = parser.images
        if not images:
            # Fallback: cerca URL diretti verso /chapters/ su CDN mangaworld
            images = re.findall(
                r'https?://cdn\.mangaworld(?:adult)?\.(?:me|org)/chapters/[^\s"\'<>\\]+?\.(?:jpg|jpeg|png|webp)(?:\?[^\s"\'<>\\]*)?',
                ch_html,
                re.I,
            )

        # Deduplica preservando l'ordine
        seen = set()
        unique: List[str] = []
        for url in images:
            if url not in seen:
                seen.add(url)
                unique.append(url)

        if not unique:
            raise RuntimeError(f"Nessuna immagine trovata nel capitolo: {chapter_url}")
        return unique

    def _wait_cooldown(self, url: str, cancel_event: Optional[threading.Event] = None) -> None:
        is_nh = "nhentai.net" in url
        # 1. Attendi eventuale cooldown globale (es. dopo un HTTP 429)
        while True:
            with self._rate_lock:
                wait = self._cooldown_until - time.monotonic()
            if wait <= 0:
                break
            step = min(wait, 0.25)
            if cancel_event is not None:
                if cancel_event.wait(step):
                    raise InterruptedError("Download annullato")
            else:
                time.sleep(step)

        # 2. Pacing leggero per richieste successive verso nHentai (uno slot per chiamata)
        if is_nh:
            with self._rate_lock:
                now = time.monotonic()
                slot = max(now, self._last_nh_req + 0.20)
                self._last_nh_req = slot
                wait_slot = slot - now
            if wait_slot > 0:
                if cancel_event is not None:
                    if cancel_event.wait(wait_slot):
                        raise InterruptedError("Download annullato")
                else:
                    time.sleep(wait_slot)

    def download_bytes(
        self,
        url: str,
        referer: str,
        cancel_event: Optional[threading.Event] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> bytes:
        max_attempts = 7
        for attempt in range(1, max_attempts + 1):
            self._wait_cooldown(url, cancel_event=cancel_event)
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Download annullato")

            resp = self.session.get(
                url,
                headers={
                    "Referer": referer,
                    "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.8",
                },
                timeout=self.timeout,
            )
            if resp.status_code == 429 or resp.status_code == 503:
                if attempt >= max_attempts:
                    resp.raise_for_status()
                retry_after_hdr = resp.headers.get("Retry-After", "").strip()
                if retry_after_hdr.isdigit():
                    delay = min(max(float(retry_after_hdr), 2.0), 45.0)
                else:
                    delay = min(2.5 * (2 ** (attempt - 1)), 30.0)
                with self._rate_lock:
                    self._cooldown_until = max(self._cooldown_until, time.monotonic() + delay)
                if on_log is not None:
                    on_log(
                        f"[WAIT] Limite richieste (HTTP {resp.status_code}), pausa condivisa di {delay:.0f}s (tentativo {attempt}/{max_attempts})..."
                    )
                continue

            resp.raise_for_status()
            return resp.content

        raise RuntimeError(f"Download fallito dopo {max_attempts} tentativi: {url}")

    def download_cover(self, cover_url: str, referer: str) -> Optional[bytes]:
        if not cover_url:
            return None
        try:
            return self.download_bytes(cover_url, referer=referer)
        except Exception:
            return None
