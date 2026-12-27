# -*- coding: utf-8 -*-
"""Adapter localizzati EN e FR per MangaDS Store Server.

Siti Inglesi (EN):
  - Dynasty Scans (dynasty-scans.com) — JSON API
  - MangaPill (mangapill.com) — HTML
  - WeebCentral (weebcentral.com) — HTML/HTMX
  - MangaKatana (mangakatana.com) — HTML + thzq JS
  - NamiComi (namicomi.com) — REST API

Siti Francesi (FR):
  - FMTeam (fmteam.fr) — JSON API
  - SushiScan (sushiscan.net) — WP MangaReader
  - Scan-VF (www.scan-vf.net) — HTML
  - LelScans (lelscans.net) — HTML
  - NamiComi FR (namicomi.com/fr) — REST API
"""

from __future__ import annotations

import html as html_lib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse

EN_SOURCES: Tuple[str, ...] = ("MangaPill", "WeebCentral", "MangaKatana", "DynastyScans", "NamiComi")
FR_SOURCES: Tuple[str, ...] = ("FMTeam", "SushiScan", "ScanVF", "LelScans", "NamiComi")
ALL_LOCALIZED_SOURCES: Tuple[str, ...] = (
    "DynastyScans",
    "MangaPill",
    "WeebCentral",
    "MangaKatana",
    "NamiComi",
    "FMTeam",
    "SushiScan",
    "ScanVF",
    "LelScans",
)
SOURCE_LABELS: Dict[str, str] = {
    "DynastyScans": "DynastyScans",
    "MangaPill": "MangaPill",
    "WeebCentral": "WeebCentral",
    "MangaKatana": "MangaKatana",
    "NamiComi": "NamiComi",
    "FMTeam": "FMTeam",
    "SushiScan": "SushiScan",
    "ScanVF": "Scan-VF",
    "LelScans": "LelScans",
}

_UA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/json,*/*;q=0.8",
}
_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")


@dataclass
class RemoteChapter:
    name: str
    url: str
    chapter_num: str = ""
    volume_num: str = ""


@dataclass
class RemoteItem:
    source: str
    title: str
    url: str
    lang: str
    cover_url: str = ""
    genres: str = ""
    desc: str = ""
    status: str = ""
    writer: str = ""
    artist: str = ""
    original_lang: str = "ja"
    rating: str = ""
    chapters: List[RemoteChapter] = field(default_factory=list)


def _clean_html(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", html_lib.unescape(raw or ""))
    return re.sub(r"\s+", " ", txt).strip()


def _num_key(text: str) -> Tuple[int, float, str]:
    m = _NUM_RE.search(text or "")
    if m:
        try:
            return (0, float(m.group(1)), (text or "").lower())
        except ValueError:
            pass
    return (1, 99999.0, (text or "").lower())


def normalize_multi_url(raw_url: str) -> Optional[Tuple[str, str]]:
    """Restituisce `(source_name, canonical_url)` se l'URL appartiene a uno dei siti EN/FR supportati."""
    text = (raw_url or "").strip()
    if not text:
        return None
    if not text.startswith(("http://", "https://")) and "." in text and " " not in text:
        text = "https://" + text
    try:
        p = urlparse(text)
    except Exception:
        return None
    host = (p.netloc or "").lower().split(":")[0]
    path = re.sub(r"/{2,}", "/", p.path or "/")

    if host in ("dynasty-scans.com", "www.dynasty-scans.com"):
        m = re.match(r"^/(series|chapters)/([^/?#]+?)(?:\.json)?/?$", path, re.I)
        if m:
            return "DynastyScans", f"https://dynasty-scans.com/{m.group(1).lower()}/{m.group(2)}"
        return None

    if host in ("mangapill.com", "www.mangapill.com"):
        m = re.match(r"^(/manga/\d+/[^/?#]+)", path, re.I)
        if m:
            return "MangaPill", f"https://mangapill.com{m.group(1)}"
        return None

    if host in ("weebcentral.com", "www.weebcentral.com"):
        m = re.match(r"^(/series/[A-Za-z0-9]+(?:/[^/?#]+)?)", path, re.I)
        if m:
            return "WeebCentral", f"https://weebcentral.com{m.group(1)}"
        return None

    if host in ("mangakatana.com", "www.mangakatana.com"):
        m = re.match(r"^(/manga/[^/?#]+)", path, re.I)
        if m:
            return "MangaKatana", f"https://mangakatana.com{m.group(1)}"
        return None

    if host in ("namicomi.com", "www.namicomi.com"):
        m = re.match(r"^/(?:([a-zA-Z]{2}(?:-[a-zA-Z0-9]+)?)/)?title/([A-Za-z0-9]+)(?:/([^/?#]+))?", path, re.I)
        if m:
            lg = (m.group(1) or "en").lower()
            tid = m.group(2)
            slug = f"/{m.group(3)}" if m.group(3) else ""
            return "NamiComi", f"https://namicomi.com/{lg}/title/{tid}{slug}"
        return None

    if host in ("fmteam.fr", "www.fmteam.fr"):
        m = re.match(r"^/comics/([^/?#]+)", path, re.I)
        if m:
            return "FMTeam", f"https://fmteam.fr/comics/{m.group(1)}"
        return None

    if host in ("sushiscan.net", "www.sushiscan.net"):
        m = re.match(r"^(/catalogue/[^/?#]+/?)", path, re.I)
        if m:
            u = f"https://sushiscan.net{m.group(1)}"
            return "SushiScan", u if u.endswith("/") else u + "/"
        return None

    if host in ("scan-vf.net", "www.scan-vf.net"):
        seg = path.strip("/").split("/")[0] if path.strip("/") else ""
        if seg and seg not in ("manga-list", "latest-release", "search", "contact"):
            return "ScanVF", f"https://www.scan-vf.net/{seg}"
        return None

    if host in ("lelscans.net", "www.lelscans.net"):
        m = re.match(r"^/(?:scan-)?([a-z0-9-]+)(?:/.*)?$", path, re.I)
        if m and m.group(1).lower() not in ("images", "assets", "rss.xml"):
            return "LelScans", f"https://lelscans.net/scan-{m.group(1).lower()}"
        return None

    return None


# ---- Search helpers per source ----

def _dynasty_enrich(session: Any, item: RemoteItem) -> RemoteItem:
    for attempt in range(3):
        try:
            r = session.get(item.url.rstrip("/") + ".json", headers=_UA_HEADERS, timeout=10)
            if r.status_code in (429, 502, 503, 504):
                time.sleep(0.5 * (attempt + 1))
                continue
            if r.ok:
                d = r.json()
                cov = str(d.get("cover") or "").strip()
                if not cov:
                    for t in d.get("taggings") or []:
                        perm = str((t or {}).get("permalink") or "").strip()
                        if perm:
                            rc = session.get(f"https://dynasty-scans.com/chapters/{perm}.json", headers=_UA_HEADERS, timeout=8)
                            if rc.ok:
                                pages = rc.json().get("pages") or []
                                if pages and isinstance(pages[0], dict) and pages[0].get("url"):
                                    cov = str(pages[0]["url"])
                            break
                if cov:
                    item.cover_url = urljoin("https://dynasty-scans.com", cov)
                tags = [str(x.get("name") or "") for x in (d.get("tags") or []) if isinstance(x, dict) and x.get("name")]
                if tags and not item.genres:
                    item.genres = ", ".join(tags[:6])
                desc = _clean_html(str(d.get("description") or ""))
                if desc:
                    item.desc = desc
                break
        except Exception:
            if attempt < 2:
                time.sleep(0.4 * (attempt + 1))
                continue
    return item


def _search_dynasty(session: Any, query: str, page: int) -> List[RemoteItem]:
    out: List[RemoteItem] = []
    q = (query or "").strip()
    if q:
        r = session.get(
            "https://dynasty-scans.com/search",
            params={"q": q, "classes[]": "Series", "page": str(page)},
            headers=_UA_HEADERS,
            timeout=12,
        )
        if not r.ok:
            return out
        blocks = re.split(r"<dd[^>]*>", r.text)[1:]
        for blk in blocks:
            m = re.search(r'href="(/series/[^"]+)"[^>]*class="name"[^>]*>([^<]+)<', blk, re.I)
            if not m:
                continue
            slug_path, title = m.group(1), html_lib.unescape(m.group(2)).strip()
            tags = [html_lib.unescape(t).strip() for t in re.findall(r'href="/tags/[^"]+"[^>]*class="label"[^>]*>([^<]+)<', blk, re.I)]
            out.append(
                RemoteItem(
                    source="DynastyScans",
                    title=title,
                    url="https://dynasty-scans.com" + slug_path,
                    lang="EN",
                    genres=", ".join(tags[:6]),
                    desc="Dynasty Scans (EN)",
                )
            )
            if len(out) >= 10:
                break
    else:
        r = session.get("https://dynasty-scans.com/series.json?view=list", headers=_UA_HEADERS, timeout=12)
        if not r.ok:
            return out
        data = r.json()
        tags = data.get("tags") or []
        flat: List[dict] = []
        for bucket in tags:
            if isinstance(bucket, dict):
                for entries in bucket.values():
                    if isinstance(entries, list):
                        flat.extend(entries)
        start = (page - 1) * 10
        for it in flat[start : start + 10]:
            perm = str(it.get("permalink") or "").strip()
            name = str(it.get("name") or perm).strip()
            if not perm:
                continue
            out.append(
                RemoteItem(
                    source="DynastyScans",
                    title=name,
                    url=f"https://dynasty-scans.com/series/{perm}",
                    lang="EN",
                    desc="Dynasty Scans (EN)",
                )
            )

    if out:
        def _run_staggered(pair):
            idx, it = pair
            if idx > 0:
                time.sleep(0.08 * idx)
            return _dynasty_enrich(session, it)

        with ThreadPoolExecutor(max_workers=2) as ex:
            out = list(ex.map(_run_staggered, enumerate(out)))
    return out


def _search_mangapill(session: Any, query: str, page: int) -> List[RemoteItem]:
    out: List[RemoteItem] = []
    q = (query or "").strip() or "a"
    r = session.get(
        "https://mangapill.com/search",
        params={"q": q, "page": str(page)},
        headers=_UA_HEADERS,
        timeout=12,
    )
    if not r.ok:
        return out
    blocks = re.findall(r'<a[^>]+href="(/manga/\d+/[^"]+)"[^>]*>(.*?)</a>', r.text, re.S | re.I)
    seen = set()
    for href, inner in blocks:
        url = "https://mangapill.com" + href
        if url in seen:
            continue
        title_m = re.search(r'<div[^>]+class="[^"]*font-black[^"]*"[^>]*>(.*?)</div>', inner, re.S | re.I)
        title = _clean_html(title_m.group(1)) if title_m else _clean_html(inner)
        if not title or len(title) < 2:
            continue
        seen.add(url)
        img_m = re.search(r'(?:data-src|src)="([^"]+)"', inner, re.I)
        cov = img_m.group(1) if img_m else ""
        if cov.startswith("/"):
            cov = "https://mangapill.com" + cov
        out.append(
            RemoteItem(
                source="MangaPill",
                title=title,
                url=url,
                lang="EN",
                cover_url=cov,
                desc="MangaPill (EN)",
            )
        )
        if len(out) >= 10:
            break
    return out


def _search_weebcentral(session: Any, query: str, page: int) -> List[RemoteItem]:
    out: List[RemoteItem] = []
    offset = (max(1, page) - 1) * 16
    r = session.get(
        "https://weebcentral.com/search/data",
        params={"text": (query or "").strip(), "sort": "Popularity", "order": "Descending", "display_mode": "Full Display", "offset": str(offset)},
        headers=_UA_HEADERS,
        timeout=12,
    )
    if not r.ok:
        return out
    articles = re.findall(r"<article[^>]*>(.*?)</article>", r.text, re.S | re.I)
    for art in articles:
        m = re.search(r'href="(https://weebcentral\.com/series/[^"]+)"', art, re.I)
        if not m:
            continue
        url = m.group(1)
        tm = re.search(r'alt="([^"]+)"', art, re.I) or re.search(r'<a[^>]+link-hover[^>]*>([^<]+)</a>', art, re.I)
        title = html_lib.unescape(tm.group(1)).strip() if tm else url.rstrip("/").split("/")[-1].replace("-", " ")
        title = re.sub(r"\s+cover$", "", title, flags=re.I).strip()
        im = re.search(r'<img[^>]+src="([^"]+)"', art, re.I)
        cov = im.group(1) if im else ""
        out.append(
            RemoteItem(
                source="WeebCentral",
                title=title,
                url=url,
                lang="EN",
                cover_url=cov,
                desc="WeebCentral (EN)",
            )
        )
        if len(out) >= 10:
            break
    return out


def _search_mangakatana(session: Any, query: str, page: int) -> List[RemoteItem]:
    out: List[RemoteItem] = []
    q = (query or "").strip()
    page = max(1, page)
    if q:
        url = f"https://mangakatana.com/page/{page}" if page > 1 else "https://mangakatana.com/"
        r = session.get(url, params={"search": q, "search_by": "m_name"}, headers=_UA_HEADERS, timeout=12)
    else:
        url = f"https://mangakatana.com/manga/page/{page}" if page > 1 else "https://mangakatana.com/manga"
        r = session.get(url, headers=_UA_HEADERS, timeout=12)
    if not r.ok:
        return out

    # Ricerca esatta: MangaKatana reindirizza direttamente alla pagina /manga/<slug>
    if '<div id="book_list"' not in r.text and '<h1 class="heading"' in r.text and "/manga/" in (r.url or ""):
        tm = re.search(r'<h1[^>]*class="heading"[^>]*>(.*?)</h1>', r.text, re.S | re.I)
        title = _clean_html(tm.group(1)) if tm else q
        im = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', r.text, re.I)
        gm = re.findall(r'href="https://mangakatana\.com/genre/[^"]+"[^>]*>([^<]+)<', r.text, re.I)
        dm = re.search(r'<div[^>]*class="summary"[^>]*>(.*?)</div>', r.text, re.S | re.I)
        if title:
            out.append(
                RemoteItem(
                    source="MangaKatana",
                    title=title,
                    url=r.url,
                    lang="EN",
                    cover_url=im.group(1) if im else "",
                    genres=", ".join(_clean_html(g) for g in gm[:6]),
                    desc=_clean_html(dm.group(1)) if dm else "MangaKatana (EN)",
                )
            )
            return out

    chunks = re.split(r'<div\s+class="item"\s+data-genre="[^"]*"\s+data-id="[^"]*">', r.text)[1:]
    if not chunks:
        chunks = re.findall(r'(<h3\s+class="title".*?</h3>)', r.text, re.S | re.I)
    seen = set()
    for blk in chunks:
        m = re.search(
            r'<h3[^>]*class="title"[^>]*>\s*<a[^>]+href="(https://mangakatana\.com/manga/[^"]+)"[^>]*>(.*?)</a>',
            blk,
            re.S | re.I,
        ) or re.search(r'href="(https://mangakatana\.com/manga/[^"/]+)"[^>]*>(.*?)</a>', blk, re.S | re.I)
        if not m:
            continue
        murl, title = m.group(1), _clean_html(m.group(2))
        if murl in seen or not title:
            continue
        seen.add(murl)
        im = re.search(r'<img[^>]+src="([^"]+)"', blk, re.I)
        cov = im.group(1) if im else ""
        gm = re.findall(r'/genre/[^"]+"[^>]*>([^<]+)<', blk, re.I)
        dm = re.search(r'<div[^>]*class="summary[^"]*"[^>]*>(.*?)</div>', blk, re.S | re.I)
        out.append(
            RemoteItem(
                source="MangaKatana",
                title=title,
                url=murl,
                lang="EN",
                cover_url=cov,
                genres=", ".join(_clean_html(g) for g in gm[:6]),
                desc=_clean_html(dm.group(1)) if dm else "MangaKatana (EN)",
            )
        )
        if len(out) >= 12:
            break
    return out


def _search_namicomi(session: Any, lang: str, query: str, page: int) -> List[RemoteItem]:
    out: List[RemoteItem] = []
    offset = (max(1, page) - 1) * 12
    params: List[Tuple[str, str]] = [
        ("limit", "12"),
        ("offset", str(offset)),
        ("includes[]", "cover_art"),
    ]
    if (query or "").strip():
        params.append(("title", query.strip()))
    r = session.get("https://api.namicomi.com/title", params=params, headers=_UA_HEADERS, timeout=12)
    if not r.ok:
        return out
    for obj in r.json().get("data") or []:
        tid = str(obj.get("id") or "")
        attr = obj.get("attributes") or {}
        if not tid:
            continue
        tmap = attr.get("title") or {}
        title = str(tmap.get(lang) or tmap.get("en") or next(iter(tmap.values()), tid)).strip()
        dmap = attr.get("description") or {}
        desc = str(dmap.get(lang) or dmap.get("en") or "").strip()
        cov_file = ""
        for rel in obj.get("relationships") or []:
            if rel.get("type") == "cover_art":
                cov_file = str((rel.get("attributes") or {}).get("fileName") or "")
                if cov_file:
                    break
        cov_url = f"https://uploads.namicomi.com/covers/{tid}/{cov_file}.512.jpg" if cov_file else ""
        slug = attr.get("slug") or ""
        out.append(
            RemoteItem(
                source="NamiComi",
                title=title,
                url=f"https://namicomi.com/{lang}/title/{tid}" + (f"/{slug}" if slug else ""),
                lang=lang.upper(),
                cover_url=cov_url,
                desc=desc or f"NamiComi ({lang.upper()})",
                status=str(attr.get("publicationStatus") or "").replace("_", " ").capitalize(),
                original_lang=str(attr.get("originalLanguage") or "ja").lower(),
            )
        )
    return out


def _search_fmteam(session: Any, query: str, page: int) -> List[RemoteItem]:
    out: List[RemoteItem] = []
    r = session.get("https://fmteam.fr/api/comics", headers=_UA_HEADERS, timeout=12)
    if not r.ok:
        return out
    comics = r.json().get("comics") or []
    q = (query or "").strip().lower()
    matched = [c for c in comics if not q or q in str(c.get("title") or "").lower()]
    start = (max(1, page) - 1) * 15
    for c in matched[start : start + 15]:
        slug = str(c.get("slug") or "").strip()
        if not slug:
            continue
        out.append(
            RemoteItem(
                source="FMTeam",
                title=str(c.get("title") or slug),
                url=f"https://fmteam.fr/comics/{slug}",
                lang="FR",
                cover_url=str(c.get("thumbnail_small") or c.get("thumbnail") or ""),
                desc=_clean_html(str(c.get("description") or "")) or "FMTeam (FR)",
                writer=str(c.get("author") or ""),
                artist=str(c.get("artist") or ""),
            )
        )
    return out


def _search_sushiscan(session: Any, query: str, page: int) -> List[RemoteItem]:
    out: List[RemoteItem] = []
    q = (query or "").strip()
    if q:
        url = f"https://sushiscan.net/page/{page}/" if page > 1 else "https://sushiscan.net/"
        r = session.get(url, params={"s": q}, headers=_UA_HEADERS, timeout=12)
    else:
        url = f"https://sushiscan.net/catalogue/page/{page}/" if page > 1 else "https://sushiscan.net/catalogue/"
        r = session.get(url, headers=_UA_HEADERS, timeout=12)
    if not r.ok:
        return out
    blocks = re.findall(r'<div class="bsx">(.*?)</a>\s*</div>', r.text, re.S | re.I)
    seen = set()
    for blk in blocks:
        m = re.search(r'href="(https://sushiscan\.net/catalogue/[^"]+)"[^>]*title="([^"]*)"', blk, re.I)
        if not m:
            continue
        murl, title = m.group(1), html_lib.unescape(m.group(2)).strip()
        if murl in seen or not title:
            continue
        seen.add(murl)
        im = re.search(r'<img[^>]+(?:data-src|src)="([^"]+)"', blk, re.I)
        out.append(
            RemoteItem(
                source="SushiScan",
                title=title,
                url=murl,
                lang="FR",
                cover_url=im.group(1) if im else "",
                desc="SushiScan (FR)",
            )
        )
        if len(out) >= 10:
            break
    return out


def _search_scanvf(session: Any, query: str, page: int) -> List[RemoteItem]:
    out: List[RemoteItem] = []
    q = (query or "").strip()
    if q:
        r = session.get("https://www.scan-vf.net/search", params={"query": q}, headers=_UA_HEADERS, timeout=12)
        if r.ok:
            try:
                sugs = (r.json() or {}).get("suggestions") or []
            except Exception:
                sugs = []
            start = (max(1, page) - 1) * 12
            for s in sugs[start : start + 12]:
                if not isinstance(s, dict):
                    continue
                slug = str(s.get("data") or "").strip().strip("/")
                title = html_lib.unescape(str(s.get("value") or slug)).strip()
                if not slug or not title:
                    continue
                out.append(
                    RemoteItem(
                        source="ScanVF",
                        title=title,
                        url=f"https://www.scan-vf.net/{slug}",
                        lang="FR",
                        cover_url=f"https://www.scan-vf.net/uploads/manga/{slug}/cover/cover_250x350.jpg",
                        desc="Scan-VF (FR)",
                    )
                )
            if out:
                return out

    r = session.get("https://www.scan-vf.net/manga-list", headers=_UA_HEADERS, timeout=12)
    if not r.ok:
        return out
    ql = q.lower()
    seen = set()
    matches: List[Tuple[str, str, str]] = []
    # Match blocco media-left: <a href="https://www.scan-vf.net/<slug>" ...><img ... src='...' alt='...'>
    for blk in re.findall(
        r'<a[^>]+href="(https?://www\.scan-vf\.net/([a-z0-9_-]+))"[^>]*>(.*?)</a>',
        r.text,
        re.S | re.I,
    ):
        u, slug, inner = blk[0], blk[1], blk[2]
        if slug in ("manga-list", "latest-release", "search", "contact") or u in seen:
            continue
        am = re.search(r"alt=['\"]([^'\"]+)['\"]", inner, re.I)
        sm = re.search(r"src=['\"]([^'\"]+)['\"]", inner, re.I)
        title = html_lib.unescape(am.group(1)).strip() if am else _clean_html(inner)
        if not title or len(title) < 2:
            continue
        if ql and ql not in title.lower():
            continue
        cov = sm.group(1) if sm else f"https://www.scan-vf.net/uploads/manga/{slug}/cover/cover_250x350.jpg"
        seen.add(u)
        matches.append((title, u, cov))

    start = (max(1, page) - 1) * 12
    for title, u, cov in matches[start : start + 12]:
        out.append(
            RemoteItem(
                source="ScanVF",
                title=title,
                url=u,
                lang="FR",
                cover_url=cov,
                desc="Scan-VF (FR)",
            )
        )
    return out


def _search_lelscans(session: Any, query: str, page: int) -> List[RemoteItem]:
    out: List[RemoteItem] = []
    if page > 1:
        return out
    r = session.get("https://lelscans.net/", headers=_UA_HEADERS, timeout=12)
    if not r.ok:
        return out
    q = (query or "").strip().lower()
    seen = set()
    for m in re.finditer(r'href="/([a-z0-9-]+)/chapitre-\d+/?"[^>]*>(.*?)</a>', r.text, re.S | re.I):
        slug = m.group(1)
        if slug in seen:
            continue
        seen.add(slug)
        title = slug.replace("-", " ").title()
        if q and q not in title.lower():
            continue
        out.append(
            RemoteItem(
                source="LelScans",
                title=title,
                url=f"https://lelscans.net/scan-{slug}",
                lang="FR",
                cover_url=f"https://lelscans.net/mangas/{slug}/thumb_cover.jpg",
                desc="LelScans (FR)",
            )
        )
        if len(out) >= 12:
            break
    return out


def _build_provider_list(
    session: Any, query: str, page: int, lang: str
) -> List[Tuple[str, Callable[[], List[RemoteItem]]]]:
    if lang == "fr":
        return [
            ("FMTeam", lambda: _search_fmteam(session, query, page)),
            ("SushiScan", lambda: _search_sushiscan(session, query, page)),
            ("ScanVF", lambda: _search_scanvf(session, query, page)),
            ("LelScans", lambda: _search_lelscans(session, query, page)),
            ("NamiComi", lambda: _search_namicomi(session, "fr", query, page)),
        ]
    return [
        ("MangaPill", lambda: _search_mangapill(session, query, page)),
        ("WeebCentral", lambda: _search_weebcentral(session, query, page)),
        ("MangaKatana", lambda: _search_mangakatana(session, query, page)),
        ("DynastyScans", lambda: _search_dynasty(session, query, page)),
        ("NamiComi", lambda: _search_namicomi(session, "en", query, page)),
    ]


def _run_providers_parallel(
    providers: List[Tuple[str, Callable[[], List[RemoteItem]]]],
    log_tag: str,
    max_per_source: int = 0,
) -> List[RemoteItem]:
    if not providers:
        return []
    per_source: Dict[str, List[RemoteItem]] = {}
    with ThreadPoolExecutor(max_workers=min(6, len(providers))) as ex:
        fut_map = {ex.submit(fn): src_name for src_name, fn in providers}
        for fut in as_completed(fut_map):
            src_name = fut_map[fut]
            try:
                items = fut.result() or []
                if max_per_source > 0:
                    items = items[:max_per_source]
                if items:
                    per_source[src_name] = items
            except Exception as exc:
                print(f"[{log_tag} {src_name}] errore: {exc}")

    # Intercala round-robin per mostrare risultati di tutti i server abilitati fin dalle prime righe
    ordered_lists = [per_source[name] for name, _ in providers if name in per_source]
    results: List[RemoteItem] = []
    idx = 0
    while True:
        added = False
        for lst in ordered_lists:
            if idx < len(lst):
                results.append(lst[idx])
                added = True
        if not added:
            break
        idx += 1
    return results


_GENRE_EQUIV = {
    "arti marziali": ("arti marziali", "martial arts"),
    "avventura": ("avventura", "adventure"),
    "azione": ("azione", "action"),
    "commedia": ("commedia", "comedy"),
    "drammatico": ("drammatico", "drama"),
    "fantascienza": ("fantascienza", "sci-fi", "sci fi"),
    "sci-fi": ("sci-fi", "fantascienza", "sci fi"),
    "maturo": ("maturo", "mature"),
    "mistero": ("mistero", "mystery"),
    "psicologico": ("psicologico", "psychological"),
    "romantico": ("romantico", "romance"),
    "scolastico": ("scolastico", "school life", "school"),
    "soprannaturale": ("soprannaturale", "supernatural"),
    "storico": ("storico", "historical"),
    "tragico": ("tragico", "tragedy"),
    "adulti": ("adulti", "adult"),
}


def _filter_remote_items(
    items: List[RemoteItem],
    genres: Optional[List[str]] = None,
    min_rating: float = 0.0,
    max_rating: float = 0.0,
    sort_by: str = "",
) -> List[RemoteItem]:
    req_g = [g.strip().lower() for g in (genres or []) if g.strip()]
    min_r = max(0.0, float(min_rating or 0.0))
    max_r = max(0.0, float(max_rating or 0.0))
    if max_r > 0 and min_r > max_r:
        min_r, max_r = max_r, min_r
    out: List[RemoteItem] = []
    for it in items:
        if min_r > 0 or max_r > 0:
            try:
                val = float((it.rating or "").strip() or "0")
            except ValueError:
                val = 0.0
            if min_r > 0 and val < min_r:
                continue
            if max_r > 0 and (val <= 0 or val > max_r):
                continue
        if req_g and it.genres:
            hay = it.genres.lower()
            ok = True
            for g in req_g:
                aliases = _GENRE_EQUIV.get(g, (g,))
                if not any(a in hay for a in aliases):
                    ok = False
                    break
            if not ok:
                continue
        out.append(it)
    sort_l = (sort_by or "").strip().lower()
    want_asc = sort_l in ("asc", "min", "min_to_max", "rating_asc") or (not sort_l and (min_r > 0 or max_r > 0))
    want_desc = sort_l in ("desc", "max", "max_to_min", "rating", "rating_desc")
    if (want_asc or want_desc) and len(out) > 1:
        def _rkey(x: RemoteItem) -> Tuple[int, float]:
            try:
                v = float((x.rating or "").strip() or "0")
            except ValueError:
                v = 0.0
            if v <= 0:
                return (1, 0.0)
            return (0, v if want_asc else -v)
        out.sort(key=_rkey)
    return out


def search_localized_catalog(
    session: Any,
    lang: str,
    query: str,
    page: int = 1,
    enabled_sources: Optional[Set[str]] = None,
    genres: Optional[List[str]] = None,
    min_rating: float = 0.0,
    max_rating: float = 0.0,
    sort_by: str = "",
) -> Tuple[List[RemoteItem], bool]:
    """Cerca nei siti localizzati (EN o FR) filtrando quelli abilitati."""
    lang = (lang or "en").lower()
    providers = [
        (src_name, fn)
        for src_name, fn in _build_provider_list(session, query, page, lang)
        if enabled_sources is None or src_name in enabled_sources
    ]
    results = _filter_remote_items(
        _run_providers_parallel(providers, f"MULTI search {lang}"),
        genres=genres,
        min_rating=min_rating,
        max_rating=max_rating,
        sort_by=sort_by,
    )
    return results, bool(results)


def search_all_enabled_sites(
    session: Any,
    query: str,
    page: int = 1,
    enabled_sources: Optional[Set[str]] = None,
    prefer_lang: str = "it",
    max_per_source: int = 6,
    genres: Optional[List[str]] = None,
    min_rating: float = 0.0,
    max_rating: float = 0.0,
    sort_by: str = "",
) -> Tuple[List[RemoteItem], bool]:
    """Cerca in parallelo su tutti i siti EN e FR abilitati (usato in 'Tutti' o quando abilitati)."""
    nc_lang = "fr" if prefer_lang == "fr" else "en"
    all_providers: List[Tuple[str, Callable[[], List[RemoteItem]]]] = [
        ("MangaPill", lambda: _search_mangapill(session, query, page)),
        ("WeebCentral", lambda: _search_weebcentral(session, query, page)),
        ("MangaKatana", lambda: _search_mangakatana(session, query, page)),
        ("DynastyScans", lambda: _search_dynasty(session, query, page)),
        ("FMTeam", lambda: _search_fmteam(session, query, page)),
        ("SushiScan", lambda: _search_sushiscan(session, query, page)),
        ("ScanVF", lambda: _search_scanvf(session, query, page)),
        ("LelScans", lambda: _search_lelscans(session, query, page)),
        ("NamiComi", lambda: _search_namicomi(session, nc_lang, query, page)),
    ]
    providers = [
        (src_name, fn)
        for src_name, fn in all_providers
        if enabled_sources is None or src_name in enabled_sources
    ]
    results = _filter_remote_items(
        _run_providers_parallel(providers, "MULTI all", max_per_source=max_per_source),
        genres=genres,
        min_rating=min_rating,
        max_rating=max_rating,
        sort_by=sort_by,
    )
    return results, bool(results)


def search_single_source(
    session: Any,
    source_name: str,
    query: str,
    page: int = 1,
    lang: str = "en",
    genres: Optional[List[str]] = None,
    min_rating: float = 0.0,
    max_rating: float = 0.0,
    sort_by: str = "",
) -> Tuple[List[RemoteItem], bool]:
    """Cerca su un singolo sito di multi_sources (es. tab dedicato su 3DS)."""
    key = (source_name or "").strip().lower()
    mapping: Dict[str, Callable[[], List[RemoteItem]]] = {
        "mangapill": lambda: _search_mangapill(session, query, page),
        "weebcentral": lambda: _search_weebcentral(session, query, page),
        "mangakatana": lambda: _search_mangakatana(session, query, page),
        "dynastyscans": lambda: _search_dynasty(session, query, page),
        "namicomi": lambda: _search_namicomi(session, "fr" if lang == "fr" else "en", query, page),
        "fmteam": lambda: _search_fmteam(session, query, page),
        "sushiscan": lambda: _search_sushiscan(session, query, page),
        "scanvf": lambda: _search_scanvf(session, query, page),
        "lelscans": lambda: _search_lelscans(session, query, page),
    }
    fn = mapping.get(key)
    if not fn:
        return [], False
    try:
        items = _filter_remote_items(
            fn() or [], genres=genres, min_rating=min_rating, max_rating=max_rating, sort_by=sort_by
        )
        return items, bool(items)
    except Exception as exc:
        print(f"[MULTI single {key}] errore: {exc}")
        return [], False


def suggest_single_source(
    session: Any,
    source_name: str,
    query: str,
    lang: str = "en",
    limit: int = 12,
) -> List[str]:
    """Suggerimenti dinamici di titoli dal sito corrente."""
    items, _ = search_single_source(session, source_name, query, page=1, lang=lang)
    return [it.title for it in items[:limit] if it.title]


# ---- Series & Chapter Loaders ----

def fetch_item_detail(session: Any, source: str, url: str) -> Optional[RemoteItem]:
    if source == "DynastyScans":
        r = session.get(url.rstrip("/") + ".json", headers=_UA_HEADERS, timeout=14)
        if not r.ok:
            return None
        d = r.json()
        chs: List[RemoteChapter] = []
        for idx, t in enumerate(d.get("taggings") or [], 1):
            perm = t.get("permalink")
            if not perm:
                continue
            title = str(t.get("title") or f"Chapter {idx}")
            chs.append(RemoteChapter(name=title, url=f"https://dynasty-scans.com/chapters/{perm}", chapter_num=str(idx)))
        tags = [str(x.get("name") or "") for x in (d.get("tags") or []) if isinstance(x, dict) and x.get("name")]
        cov = str(d.get("cover") or "")
        if cov.startswith("/"):
            cov = "https://dynasty-scans.com" + cov
        return RemoteItem(
            source="DynastyScans",
            title=str(d.get("name") or url),
            url=url,
            lang="EN",
            cover_url=cov,
            genres=", ".join(tags[:6]),
            desc=_clean_html(str(d.get("description") or "")),
            chapters=chs,
        )

    if source == "MangaPill":
        r = session.get(url, headers=_UA_HEADERS, timeout=14)
        if not r.ok:
            return None
        tm = re.search(r"<h1[^>]*>(.*?)</h1>", r.text, re.S | re.I)
        title = _clean_html(tm.group(1)) if tm else url.rstrip("/").split("/")[-1]
        im = re.search(r'<img[^>]+data-src="([^"]+)"', r.text, re.I)
        dm = re.search(r'<p[^>]+class="[^"]*text-sm[^"]*"[^>]*>(.*?)</p>', r.text, re.S | re.I)
        chs: List[RemoteChapter] = []
        seen = set()
        for m in re.finditer(r'href="(/chapters/\d+-[^"]+)"[^>]*>([^<]+)<', r.text, re.I):
            cu = "https://mangapill.com" + m.group(1)
            if cu in seen:
                continue
            seen.add(cu)
            cname = _clean_html(m.group(2))
            chs.append(RemoteChapter(name=cname, url=cu, chapter_num=cname))
        chs.reverse()
        return RemoteItem(
            source="MangaPill",
            title=title,
            url=url,
            lang="EN",
            cover_url=im.group(1) if im else "",
            desc=_clean_html(dm.group(1)) if dm else "",
            chapters=chs,
        )

    if source == "WeebCentral":
        r = session.get(url, headers=_UA_HEADERS, timeout=14)
        if not r.ok:
            return None
        tm = re.search(r"<h1[^>]*>(.*?)</h1>", r.text, re.S | re.I)
        title = _clean_html(tm.group(1)) if tm else url.rstrip("/").split("/")[-1]
        im = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', r.text, re.I)
        sid = url.split("/series/")[1].split("/")[0]
        r2 = session.get(f"https://weebcentral.com/series/{sid}/full-chapter-list", headers=_UA_HEADERS, timeout=14)
        chs: List[RemoteChapter] = []
        seen = set()
        if r2.ok:
            for m in re.finditer(r'href="([^"]*/chapters/[^"]+)"[^>]*>(.*?)</a>', r2.text, re.S | re.I):
                cu = m.group(1) if m.group(1).startswith("http") else "https://weebcentral.com" + m.group(1)
                if cu in seen:
                    continue
                seen.add(cu)
                cname = _clean_html(m.group(2)) or "Chapter"
                chs.append(RemoteChapter(name=cname, url=cu, chapter_num=cname))
        chs.reverse()
        return RemoteItem(
            source="WeebCentral",
            title=title,
            url=url,
            lang="EN",
            cover_url=im.group(1) if im else "",
            chapters=chs,
        )

    if source == "MangaKatana":
        r = session.get(url, headers=_UA_HEADERS, timeout=14)
        if not r.ok:
            return None
        tm = re.search(r'<h1[^>]*class="heading"[^>]*>(.*?)</h1>', r.text, re.S | re.I) or re.search(r"<h1[^>]*>(.*?)</h1>", r.text, re.S | re.I)
        title = _clean_html(tm.group(1)) if tm else url.rstrip("/").split("/")[-1]
        im = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', r.text, re.I)
        slug_base = url.rstrip("/")
        chs: List[RemoteChapter] = []
        seen = set()
        for m in re.finditer(rf'href="({re.escape(slug_base)}/c[^"]+)"[^>]*>([^<]+)<', r.text, re.I):
            cu, cname = m.group(1), _clean_html(m.group(2))
            if cu in seen:
                continue
            seen.add(cu)
            chs.append(RemoteChapter(name=cname, url=cu, chapter_num=cname))
        chs.reverse()
        return RemoteItem(
            source="MangaKatana",
            title=title,
            url=url,
            lang="EN",
            cover_url=im.group(1) if im else "",
            chapters=chs,
        )

    if source == "NamiComi":
        m = re.match(r"^https?://(?:www\.)?namicomi\.com/(?:([a-zA-Z-]+)/)?title/([A-Za-z0-9]+)", url, re.I)
        if not m:
            return None
        lg = (m.group(1) or "en").lower()
        tid = m.group(2)
        rt = session.get(
            f"https://api.namicomi.com/title/{tid}",
            params={"includes[]": ["cover_art", "tag"]},
            headers=_UA_HEADERS,
            timeout=14,
        )
        if not rt.ok:
            return None
        d = rt.json().get("data") or {}
        attr = d.get("attributes") or {}
        tmap = attr.get("title") or {}
        title = str(tmap.get(lg) or tmap.get("en") or tid).strip()
        dmap = attr.get("description") or {}
        desc = str(dmap.get(lg) or dmap.get("en") or "").strip()
        cov_file = ""
        for rel in d.get("relationships") or []:
            if rel.get("type") == "cover_art":
                cov_file = str((rel.get("attributes") or {}).get("fileName") or "")
                if cov_file:
                    break
        cov = f"https://uploads.namicomi.com/covers/{tid}/{cov_file}.512.jpg" if cov_file else ""
        rc = session.get(
            "https://api.namicomi.com/chapter",
            params={"titleId": tid, "translatedLanguages[]": [lg], "limit": 100, "order[chapter]": "asc"},
            headers=_UA_HEADERS,
            timeout=14,
        )
        chs: List[RemoteChapter] = []
        if rc.ok:
            for ch in rc.json().get("data") or []:
                ca = ch.get("attributes") or {}
                cid = str(ch.get("id") or "")
                if not cid:
                    continue
                cnum = str(ca.get("chapter") or "").strip()
                vnum = str(ca.get("volume") or "").strip()
                cname = str(ca.get("name") or "").strip()
                label = f"Cap. {cnum}" if cnum else "Oneshot"
                if cname:
                    label += f" — {cname}"
                chs.append(
                    RemoteChapter(
                        name=label,
                        url=f"https://namicomi.com/{lg}/chapter/{cid}",
                        chapter_num=cnum,
                        volume_num=vnum,
                    )
                )
        return RemoteItem(
            source="NamiComi",
            title=title,
            url=url,
            lang=lg.upper(),
            cover_url=cov,
            desc=desc,
            chapters=chs,
        )

    if source == "FMTeam":
        slug = url.rstrip("/").split("/")[-1]
        r = session.get(f"https://fmteam.fr/api/comics/{slug}", headers=_UA_HEADERS, timeout=14)
        if not r.ok:
            return None
        comic = r.json().get("comic") or {}
        chs: List[RemoteChapter] = []
        for ch in comic.get("chapters") or []:
            u = str(ch.get("url") or "")
            if not u:
                continue
            cnum = str(ch.get("chapter") or "").strip()
            vnum = str(ch.get("volume") or "").strip()
            cname = f"Chapitre {cnum}" if cnum else str(ch.get("name") or "Chapitre")
            chs.append(
                RemoteChapter(
                    name=cname,
                    url="https://fmteam.fr/api" + u,
                    chapter_num=cnum,
                    volume_num=vnum,
                )
            )
        chs.reverse()
        return RemoteItem(
            source="FMTeam",
            title=str(comic.get("title") or slug),
            url=url,
            lang="FR",
            cover_url=str(comic.get("thumbnail") or ""),
            desc=_clean_html(str(comic.get("description") or "")),
            writer=str(comic.get("author") or ""),
            artist=str(comic.get("artist") or ""),
            chapters=chs,
        )

    if source == "SushiScan":
        r = session.get(url, headers=_UA_HEADERS, timeout=14)
        if not r.ok:
            return None
        tm = re.search(r'<h1[^>]*class="entry-title"[^>]*>(.*?)</h1>', r.text, re.S | re.I)
        title = _clean_html(tm.group(1)) if tm else url.rstrip("/").split("/")[-1]
        im = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', r.text, re.I)
        chs: List[RemoteChapter] = []
        seen = set()
        for m in re.finditer(r'<li[^>]+data-num="([^"]*)"[^>]*>.*?href="(https://sushiscan\.net/[^"]+)"', r.text, re.S | re.I):
            cnum, cu = m.group(1).strip(), m.group(2)
            if cu in seen:
                continue
            seen.add(cu)
            chs.append(RemoteChapter(name=f"Chapitre {cnum}" if cnum else "Chapitre", url=cu, chapter_num=cnum))
        chs.reverse()
        return RemoteItem(
            source="SushiScan",
            title=title,
            url=url,
            lang="FR",
            cover_url=im.group(1) if im else "",
            chapters=chs,
        )

    if source == "ScanVF":
        r = session.get(url, headers=_UA_HEADERS, timeout=14)
        if not r.ok:
            return None
        tm = re.search(r"<h2[^>]*>(.*?)</h2>", r.text, re.S | re.I) or re.search(r"<h1[^>]*>(.*?)</h1>", r.text, re.S | re.I)
        base_slug = url.rstrip("/").split("/")[-1]
        title = _clean_html(tm.group(1)) if tm else base_slug.replace("-", " ").replace("_", " ").title()
        im = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', r.text, re.I) or re.search(
            r'<img[^>]+src=[\'"]([^\'"]+/cover/[^\'"]+)[\'"]', r.text, re.I
        )
        cov = im.group(1) if im else f"https://www.scan-vf.net/uploads/manga/{base_slug}/cover/cover_250x350.jpg"
        chs: List[RemoteChapter] = []
        seen = set()
        for m in re.finditer(rf'href="(https?://www\.scan-vf\.net/{re.escape(base_slug)}/chapitre-[^"]+)"[^>]*>(.*?)</a>', r.text, re.S | re.I):
            cu, cname = m.group(1), _clean_html(m.group(2))
            if cu in seen:
                continue
            seen.add(cu)
            chs.append(RemoteChapter(name=cname or cu.split("/")[-1], url=cu, chapter_num=cname))
        chs.reverse()
        return RemoteItem(
            source="ScanVF",
            title=title,
            url=url,
            lang="FR",
            cover_url=cov,
            chapters=chs,
        )

    if source == "LelScans":
        r = session.get(url, headers=_UA_HEADERS, timeout=14)
        if not r.ok:
            return None
        slug = url.rstrip("/").split("/")[-1].replace("scan-", "")
        chs: List[RemoteChapter] = []
        seen = set()
        for m in re.finditer(rf'href="(https?://lelscans\.net/scan-{re.escape(slug)}/([^"]+))"', r.text, re.I):
            cu, ch_s = m.group(1), m.group(2)
            if cu in seen:
                continue
            seen.add(cu)
            chs.append(RemoteChapter(name=f"Chapitre {ch_s}", url=cu, chapter_num=ch_s))
        chs.sort(key=lambda c: _num_key(c.chapter_num))
        return RemoteItem(
            source="LelScans",
            title=slug.replace("-", " ").title(),
            url=url,
            lang="FR",
            cover_url=f"https://lelscans.net/mangas/{slug}/thumb_cover.jpg",
            chapters=chs,
        )

    return None


def fetch_chapter_pages(session: Any, source: str, chapter_url: str) -> List[str]:
    if source == "DynastyScans":
        r = session.get(chapter_url.rstrip("/") + ".json", headers=_UA_HEADERS, timeout=15)
        r.raise_for_status()
        pages = r.json().get("pages") or []
        return [
            urljoin("https://dynasty-scans.com", str(p.get("url") or ""))
            for p in pages
            if isinstance(p, dict) and p.get("url")
        ]

    if source == "MangaPill":
        r = session.get(chapter_url, headers=_UA_HEADERS, timeout=15)
        r.raise_for_status()
        return [m.strip() for m in re.findall(r'<img[^>]+data-src="([^"]+)"', r.text, re.I) if m.strip()]

    if source == "WeebCentral":
        r = session.get(chapter_url.rstrip("/") + "/images?reading_style=long_strip", headers=_UA_HEADERS, timeout=15)
        r.raise_for_status()
        return [
            m.strip()
            for m in re.findall(r'<img[^>]+src="(https?://[^"]+)"', r.text, re.I)
            if "avatar" not in m.lower() and "icon" not in m.lower()
        ]

    if source == "MangaKatana":
        r = session.get(chapter_url, headers=_UA_HEADERS, timeout=15)
        r.raise_for_status()
        arr = re.findall(r"var thzq\s*=\s*\[([^\]]+)\]", r.text)
        if not arr:
            return []
        return re.findall(r"['\"](https?://[^'\"]+)['\"]", arr[0])

    if source == "NamiComi":
        m = re.match(r"^https?://(?:www\.)?namicomi\.com/(?:[a-zA-Z-]+/)?chapter/([A-Za-z0-9]+)", chapter_url, re.I)
        if not m:
            return []
        cid = m.group(1)
        r = session.get(
            f"https://api.namicomi.com/images/chapter/{cid}",
            params={"newQualities": "true"},
            headers=_UA_HEADERS,
            timeout=15,
        )
        if r.status_code == 402:
            raise RuntimeError(f"Capitolo a pagamento su NamiComi (HTTP 402): {chapter_url}")
        r.raise_for_status()
        data = r.json().get("data") or {}
        base = str(data.get("baseUrl") or "").rstrip("/")
        hsh = str(data.get("hash") or "")
        for q in ("high", "source", "medium", "low"):
            items = data.get(q) or []
            if items:
                return [f"{base}/chapter/{cid}/{hsh}/{q}/{it['filename']}" for it in items if it.get("filename")]
        return []

    if source == "FMTeam":
        r = session.get(chapter_url, headers=_UA_HEADERS, timeout=15)
        r.raise_for_status()
        ch = r.json().get("chapter") or {}
        return [str(u) for u in (ch.get("pages") or []) if u]

    if source == "SushiScan":
        r = session.get(chapter_url, headers=_UA_HEADERS, timeout=15)
        r.raise_for_status()
        m = re.search(r'"images"\s*:\s*(\[[^\]]+\])', r.text)
        if not m:
            return []
        try:
            imgs = json.loads(m.group(1))
            return [str(u).replace("\\/", "/") for u in imgs if u]
        except Exception:
            return []

    if source == "ScanVF":
        r = session.get(chapter_url, headers=_UA_HEADERS, timeout=15)
        r.raise_for_status()
        return [u.strip() for u in re.findall(r"data-src=['\"]\s*([^'\"\s]+)\s*['\"]", r.text, re.I) if u.strip()]

    if source == "LelScans":
        r = session.get(chapter_url, headers=_UA_HEADERS, timeout=15)
        r.raise_for_status()
        imgs = re.findall(r'(/mangas/[a-z0-9-]+/[^"\'\s>]+?\.(?:jpg|jpeg|png|webp))', r.text, re.I)
        seen = set()
        out: List[str] = []
        for p in imgs:
            if "thumb" in p.lower() or p in seen:
                continue
            seen.add(p)
            out.append("https://lelscans.net" + p)
        return out

    return []
