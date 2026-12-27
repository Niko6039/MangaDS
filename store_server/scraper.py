# -*- coding: utf-8 -*-
"""Backend HTTP e parser HTML per MangaWorld (.me) e MangaWorldAdult (.org)."""

from __future__ import annotations

import html as html_lib
import re
import threading
import time
from dataclasses import dataclass, field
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


def _number_sort_key(name: str) -> Tuple[int, float, str]:
    m = _NUMBER_RE.search(name)
    if m:
        try:
            return (0, float(m.group(1)), name.lower())
        except ValueError:
            pass
    return (1, float("inf"), name.lower())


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
        return _number_sort_key(self.name)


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
        return _number_sort_key(self.name)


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
    source: str = "mangaworld"  # mangaworld | mangaworldadult
    language_iso: str = "it"

    @property
    def is_adult(self) -> bool:
        return self.source == "mangaworldadult" or "mangaworldadult.org" in self.site_host


def normalize_manga_url(raw_url: str) -> Tuple[str, str]:
    """Valida e normalizza un URL di MangaWorld o MangaWorldAdult.

    Accetta sia link della pagina manga sia link di un capitolo (/read/...).
    Restituisce (url_manga_normalizzato, base_url).
    """
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("Inserisci un link valido di MangaWorld o MangaWorldAdult.")

    if not cleaned.startswith(("http://", "https://")):
        cleaned = "https://" + cleaned

    parsed = urlparse(cleaned)
    host = parsed.netloc.lower().split(":")[0]
    if host not in ALLOWED_HOSTS:
        raise ValueError(
            "URL non supportato. Usa:\n"
            "• https://www.mangaworld.me/manga/...\n"
            "• https://www.mangaworldadult.org/manga/..."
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

    def fetch_chapter_pages(self, chapter_url: str) -> List[str]:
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
