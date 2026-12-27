# -*- coding: utf-8 -*-
"""Server Wi-Fi locale per lo Store di MangaDS (3DS).

Espone le cartelle manga locali del PC, piu' ricerca/download da MangaDex
(con DoH opzionale) e MangaWorld usando un protocollo HTTP leggero pensato
per il Nintendo 3DS (niente TLS/JSON pesante sulla console).
"""

from __future__ import annotations

import argparse
import hmac
import html as html_lib
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.parse
import zipfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait as wait_futures
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from store_common import (
    BASE_DIR,
    CONFIG_PATH,
    HAS_MULTI_SOURCES,
    PINNED_PATH,
    PW_TXT_CANDIDATES,
    MangaEntry,
    PrepareJob,
    UpstreamBusyError,
    VolumeEntry,
    apply_runtime_env_overrides,
    clean_sd_name,
    get_lan_ip,
    human_size,
    is_cloud_mode,
    load_config,
    merge_enabled_sites,
    multi_sources,
    natural_key,
    normalize_pinned_url,
    short_id,
)
from comic_pack import (
    COVER_H,
    COVER_NAMES,
    COVER_W,
    HAS_PIL,
    THUMB_H,
    THUMB_W,
    build_comic_info_xml,
    extract_first_image,
    parse_comic_info,
    prepare_page_images,
    resize_cover_jpeg,
)
from store_http import StoreHandler, make_store_handler, run_discovery

try:
    import requests
    from requests.adapters import HTTPAdapter
    HAS_REQUESTS = True
except ImportError:
    HTTPAdapter = None  # type: ignore
    HAS_REQUESTS = False

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

try:
    from doh_resolver import set_doh_enabled  # type: ignore
    HAS_DOH = True
except Exception:
    HAS_DOH = False

_NHENTAI_API_BASE = "https://nhentai.net/api/v2"
_NHENTAI_IMG_CDN = "https://i.nhentai.net"
_NHENTAI_THUMB_CDN = "https://t.nhentai.net"

try:
    from scraper import MangaWorldScraper  # type: ignore
    HAS_MANGAWORLD = True
except Exception:
    HAS_MANGAWORLD = False

_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")
_UUID_SEARCH_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
_NH_URL_RE = re.compile(r"^(?:https?://)?(?:www\.)?nhentai\.net/g/(\d+)(?:/\d+)?/?(?:\?.*)?$", re.I)
_MD_AGE_RATING_MAP = {
    "safe": "Everyone",
    "suggestive": "Teen",
    "erotica": "Mature 17+",
    "pornographic": "Adults Only 18+",
}


class StoreBackend:
    def __init__(self, cfg: Dict[str, Any], adult_override: Optional[bool] = None) -> None:
        self.cfg = cfg
        self._adult_override = adult_override
        if adult_override is not None:
            self.cfg["enable_mangaworldadult"] = bool(adult_override)
        raw_cache = Path(cfg.get("cache_dir") or "cache")
        self.cache_dir = raw_cache if raw_cache.is_absolute() else (BASE_DIR / raw_cache)
        self.covers_dir = self.cache_dir / "covers"
        self.cbz_cache_dir = self.cache_dir / "cbz"
        self.covers_dir.mkdir(parents=True, exist_ok=True)
        self.cbz_cache_dir.mkdir(parents=True, exist_ok=True)

        if HAS_DOH and cfg.get("use_doh", True):
            try:
                set_doh_enabled(True)
            except Exception:
                pass

        self.lock = threading.Lock()
        self.items: Dict[str, MangaEntry] = {}
        self.volumes: Dict[str, VolumeEntry] = {}
        self.jobs: Dict[str, PrepareJob] = {}
        self.local_ids: List[str] = []
        self.pinned_urls: List[str] = self._load_pinned()
        need_mw = cfg.get("enable_mangaworld", True) or cfg.get("enable_mangaworldadult", True)
        self.mw_scraper = MangaWorldScraper(timeout=25) if (HAS_MANGAWORLD and need_mw) else None
        self.session = requests.Session() if HAS_REQUESTS else None
        if self.session:
            if HTTPAdapter is not None:
                adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20)
                self.session.mount("https://", adapter)
                self.session.mount("http://", adapter)
            self.session.headers.update({"User-Agent": "MangaDS-Store/1.0"})
        self.md_last_req = 0.0
        self.md_lock = threading.Lock()
        self.md_tag_map: Dict[str, str] = {}
        self.md_hosted_path = self.cache_dir / "md_hosted_cache.json"
        self.md_hosted_cache: Dict[str, int] = self._load_md_hosted_cache()
        self.md_page_cursor: Dict[Tuple[str, int], Any] = {}
        self.mw_page_cursor: Dict[Tuple[str, int], int] = {}
        self.cloud_mode = is_cloud_mode()
        self.prep_sem = threading.Semaphore(2)  # 2 slot con finestra RAM limitata (<512 MB anche in cloud)
        self._cover_warm_sem = threading.Semaphore(2)
        self._cover_fail_cache: Dict[str, float] = {}
        self._stream_lock = threading.Lock()
        self._active_downloads = 0
        self._config_mtime: int = CONFIG_PATH.stat().st_mtime_ns if CONFIG_PATH.is_file() else 0
        self._pw_txt_sig: Tuple[Tuple[str, int], ...] = self._pw_txt_signature()
        self._cat_cache_lock = threading.Lock()
        self._cat_cache: Dict[Tuple[Any, ...], Tuple[float, List[MangaEntry], bool]] = {}
        self._cat_cache_ttl = 180.0
        self._nh_cache_lock = threading.Lock()
        self._nh_page_cache: Dict[Tuple[str, str, int], Tuple[float, dict]] = {}
        self._nh_stale_cache: Dict[Tuple[str, str, int], dict] = {}
        self._nh_total_cache: Dict[Tuple[str, str], Tuple[float, int, int, int]] = {}
        self._nh_asc_state: Dict[str, Tuple[int, set]] = {}
        self._nh_last_req = 0.0
        self._nh_cooldown_until = 0.0
        self._nh_cache_ttl = 300.0

        self.rescan_local()

    def invalidate_catalog_cache(self) -> None:
        with self._cat_cache_lock:
            self._cat_cache.clear()
        self.md_page_cursor.clear()
        self.mw_page_cursor.clear()
        with self._nh_cache_lock:
            self._nh_page_cache.clear()
            self._nh_total_cache.clear()
            self._nh_asc_state.clear()

    def prewarm_default_catalogs(self) -> None:
        """Pre-popola in background i cataloghi iniziali per risposte <5ms al primo accesso 3DS."""
        try:
            default_lang = (self.cfg.get("store_lang") or "it").lower()
            targets: List[Tuple[str, Optional[str]]] = []
            if self.cfg.get("enable_mangaworld", True):
                targets.append(("mangaworld", default_lang))
            elif self.cfg.get("enable_mangadex", True):
                targets.append(("mangadex", default_lang))
            targets.append(("nhentai", ""))
            for src_id, lg in targets:
                try:
                    self.catalog(src_id, "", page=1, lang=lg)
                except Exception:
                    pass
        except Exception:
            pass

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

    def _pw_txt_signature(self) -> Tuple[Tuple[str, int], ...]:
        if is_cloud_mode():
            return ()
        sig: List[Tuple[str, int]] = []
        for p in PW_TXT_CANDIDATES:
            try:
                if p.is_file():
                    sig.append((str(p), p.stat().st_mtime_ns))
            except OSError:
                pass
        return tuple(sig)

    def _maybe_reload_config(self) -> None:
        cfg_st = 0
        if CONFIG_PATH.is_file():
            try:
                cfg_st = CONFIG_PATH.stat().st_mtime_ns
            except OSError:
                cfg_st = self._config_mtime
        pw_sig = self._pw_txt_signature()
        if cfg_st != self._config_mtime or pw_sig != self._pw_txt_sig:
            self._pw_txt_sig = pw_sig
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
                    for flag in ("enable_mangadex", "enable_mangaworld", "enable_mangaworldadult"):
                        if flag in loaded:
                            self.cfg[flag] = bool(loaded[flag])
                    if self._adult_override is not None:
                        self.cfg["enable_mangaworldadult"] = bool(self._adult_override)
                    if "enabled_sites" in loaded:
                        self.cfg["enabled_sites"] = merge_enabled_sites(loaded.get("enabled_sites"))
                    need_mw = self.cfg.get("enable_mangaworld", True) or self.cfg.get("enable_mangaworldadult", True)
                    if need_mw and self.mw_scraper is None and HAS_MANGAWORLD:
                        self.mw_scraper = MangaWorldScraper(timeout=25)
            except Exception:
                pass
        apply_runtime_env_overrides(self.cfg)
        self.pinned_urls = self._load_pinned()
        self.invalidate_catalog_cache()

    def _enabled_localized_sites(self) -> set:
        sites = merge_enabled_sites(self.cfg.get("enabled_sites"))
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
        self.invalidate_catalog_cache()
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
        self.invalidate_catalog_cache()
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
            rating=str(first_info.get("rating") or ""),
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

    def _md_entry_from_obj(self, obj: dict, prefer_lang: str = "") -> MangaEntry:
        mid = str(obj["id"])
        attr = obj.get("attributes") or {}
        pref = (prefer_lang or "").strip().lower()
        title = self._pick_lang(attr.get("title"), ("it", "en", "ja-ro", "ja")) or mid
        desc_prefs = (pref, "it", "en") if pref in ("it", "en", "fr") else ("it", "en")
        desc = self._pick_lang(attr.get("description"), desc_prefs) or "Nessuna descrizione."
        genres_list: List[str] = []
        format_tags: List[str] = []
        extra_tags: List[str] = []
        loc_order = ("fr", "en", "it") if pref == "fr" else (("en", "it") if pref == "en" else ("it", "en"))
        for tag in attr.get("tags") or []:
            tattr = tag.get("attributes") or {}
            group = str(tattr.get("group") or "").lower()
            name_en = self._pick_lang(tattr.get("name"), ("en", "it"))
            name_loc = self._pick_lang(tattr.get("name"), loc_order)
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
        langs = [str(x).lower() for x in (attr.get("availableTranslatedLanguages") or [])]
        if pref in ("it", "en", "fr") and (not langs or pref in langs):
            lang = pref.upper()
        elif "it" in langs:
            lang = "IT"
        elif "en" in langs:
            lang = "EN"
        elif "fr" in langs:
            lang = "FR"
        else:
            lang = langs[0].upper() if langs else ""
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

    def _md_fetch_manga(self, mid: str, prefer_lang: str = "") -> Optional[MangaEntry]:
        try:
            data = self._md_get(
                f"https://api.mangadex.org/manga/{mid}",
                [("includes[]", "cover_art"), ("includes[]", "author"), ("includes[]", "artist")],
            )
            e = self._md_entry_from_obj(data["data"], prefer_lang=prefer_lang)
            rscore = self._md_fetch_ratings([mid]).get(mid, 0.0)
            if rscore > 0:
                e.rating = f"{rscore:.2f}"
            return e
        except Exception as exc:
            print(f"[MD fetch] errore: {exc}")
            return None

    def _md_get_tag_map(self) -> Dict[str, str]:
        if self.md_tag_map or not self.session:
            return self.md_tag_map
        try:
            data = self._md_get("https://api.mangadex.org/manga/tag")
            tmap: Dict[str, str] = {}
            for item in data.get("data") or []:
                tid = str(item.get("id") or "")
                names = (item.get("attributes") or {}).get("name") or {}
                if not tid or not isinstance(names, dict):
                    continue
                for val in names.values():
                    k = str(val or "").strip().lower()
                    if k:
                        tmap[k] = tid
            if tmap:
                self.md_tag_map = tmap
        except Exception as exc:
            print(f"[MD tags] errore: {exc}")
        return self.md_tag_map

    def _md_fetch_ratings(self, mids: List[str]) -> Dict[str, float]:
        out: Dict[str, float] = {}
        if not (mids and self.session):
            return out
        try:
            params = [("manga[]", m) for m in mids[:40]]
            resp = self.session.get("https://api.mangadex.org/statistics/manga", params=params, timeout=10)
            if resp.ok:
                stats = resp.json().get("statistics") or {}
                for mid, info in stats.items():
                    r = (info or {}).get("rating") or {}
                    val = r.get("bayesian") or r.get("average")
                    if isinstance(val, (int, float)) and val > 0:
                        out[str(mid)] = float(val)
        except Exception:
            pass
        return out

    def _md_probe_rating_window(
        self,
        base_params: List[Tuple[str, str]],
        offset: int,
        order_dir: str,
    ) -> Tuple[List[float], int]:
        try:
            params = list(base_params) + [
                ("limit", "5"),
                ("offset", str(max(0, offset))),
                ("order[rating]", order_dir),
            ]
            with self.md_lock:
                wait = 0.22 - (time.monotonic() - self.md_last_req)
                if wait > 0:
                    time.sleep(wait)
                resp = self.session.get("https://api.mangadex.org/manga", params=params, timeout=15)
                self.md_last_req = time.monotonic()
            resp.raise_for_status()
            payload = resp.json()
            total = int(payload.get("total") or 0)
            ids = [str(x["id"]) for x in (payload.get("data") or []) if x.get("id")]
            if not ids:
                return [], total
            rmap = self._md_fetch_ratings(ids)
            vals = sorted(v for v in (rmap.get(m, 0.0) for m in ids) if v > 0)
            return vals, total
        except Exception:
            return [], 0

    def _md_choose_rating_scan(
        self,
        base_params: List[Tuple[str, str]],
        min_r: float,
        max_r: float,
        want_asc: bool,
        want_desc: bool,
    ) -> Tuple[str, bool, int, int]:
        """Individua ordine API, direzione scansione e offset iniziale tramite ricerca binaria."""
        if want_asc:
            vals0, total = self._md_probe_rating_window(base_params, 0, "asc")
            if min_r <= 0 or total <= 25 or (vals0 and max(vals0) >= min_r):
                return "asc", False, 0, total
            hi_lim = min(max(0, total - 5), 9970)
            vals_hi, _ = self._md_probe_rating_window(base_params, hi_lim, "asc")
            if vals_hi and max(vals_hi) >= min_r:
                lo, hi, best = 5, hi_lim, hi_lim
                for _ in range(7):
                    if lo > hi:
                        break
                    mid = ((lo + hi) // 2 // 5) * 5
                    vm, _ = self._md_probe_rating_window(base_params, mid, "asc")
                    if not vm:
                        lo = mid + 5
                        continue
                    if max(vm) < min_r:
                        lo = mid + 5
                    else:
                        best = mid
                        if min(vm) >= min_r:
                            hi = mid - 5
                        else:
                            break
                return "asc", False, max(0, best - 10), total
            # Oltre 10k risultati < min_r in asc: aggancia la coda >= min_r in order[rating]=desc e risali al contrario
            lo, hi, best = 0, hi_lim, 0
            for _ in range(7):
                if lo > hi:
                    break
                mid = ((lo + hi) // 2 // 5) * 5
                vm, _ = self._md_probe_rating_window(base_params, mid, "desc")
                if not vm:
                    hi = mid - 5
                    continue
                if max(vm) >= min_r:
                    best = mid
                    lo = mid + 5
                else:
                    hi = mid - 5
            hi_excl = min(total, 10000, best + 25)
            return "desc", True, hi_excl, total

        if want_desc:
            if max_r <= 0 or max_r >= 9.7:
                return "desc", False, 0, 10000
            vals0, total = self._md_probe_rating_window(base_params, 0, "desc")
            if total <= 25 or (vals0 and min(vals0) <= max_r):
                return "desc", False, 0, total
            hi_lim = min(max(0, total - 5), 9970)
            vals_hi, _ = self._md_probe_rating_window(base_params, hi_lim, "desc")
            if vals_hi and min(vals_hi) <= max_r:
                lo, hi, best = 5, hi_lim, hi_lim
                for _ in range(7):
                    if lo > hi:
                        break
                    mid = ((lo + hi) // 2 // 5) * 5
                    vm, _ = self._md_probe_rating_window(base_params, mid, "desc")
                    if not vm:
                        lo = mid + 5
                        continue
                    if min(vm) > max_r:
                        lo = mid + 5
                    else:
                        best = mid
                        if max(vm) <= max_r:
                            hi = mid - 5
                        else:
                            break
                return "desc", False, max(0, best - 10), total
            # Oltre 10k risultati > max_r in desc: aggancia il tetto <= max_r in order[rating]=asc e scendi al contrario
            lo, hi, best = 0, hi_lim, 0
            for _ in range(7):
                if lo > hi:
                    break
                mid = ((lo + hi) // 2 // 5) * 5
                vm, _ = self._md_probe_rating_window(base_params, mid, "asc")
                if not vm:
                    hi = mid - 5
                    continue
                if min(vm) <= max_r:
                    best = mid
                    lo = mid + 5
                else:
                    hi = mid - 5
            hi_excl = min(total, 10000, best + 25)
            return "asc", True, hi_excl, total

        return "desc", False, 0, 10000

    def search_mangadex(
        self,
        query: str,
        page: int = 1,
        lang_override: Optional[str] = None,
        genres: Optional[List[str]] = None,
        min_rating: float = 0.0,
        max_rating: float = 0.0,
        sort_by: str = "",
    ) -> Tuple[List[MangaEntry], bool]:
        if not (self.cfg.get("enable_mangadex", True) and self.session):
            return [], False
        page = max(1, page)
        if lang_override == "all":
            allowed_langs = ["it", "en", "fr"]
        elif lang_override in ("it", "en", "fr"):
            allowed_langs = [lang_override]
        else:
            allowed_langs = [str(x).lower() for x in (self.cfg.get("mangadex_langs") or ["it"])]

        tag_uuids: List[str] = []
        if genres:
            tmap = self._md_get_tag_map()
            alias_map = {
                "arti marziali": "martial arts",
                "avventura": "adventure",
                "azione": "action",
                "commedia": "comedy",
                "drammatico": "drama",
                "fantascienza": "sci-fi",
                "maturo": "mature",
                "mistero": "mystery",
                "psicologico": "psychological",
                "romantico": "romance",
                "scolastico": "school life",
                "soprannaturale": "supernatural",
                "storico": "historical",
                "tragico": "tragedy",
                "slice of life": "slice of life",
            }
            for g in genres:
                gk = g.strip().lower()
                uid = tmap.get(gk) or tmap.get(alias_map.get(gk, gk))
                if uid and uid not in tag_uuids:
                    tag_uuids.append(uid)

        min_r = max(0.0, float(min_rating or 0.0))
        max_r = max(0.0, float(max_rating or 0.0))
        if max_r > 0 and min_r > max_r:
            min_r, max_r = max_r, min_r
        sort_l = (sort_by or "").strip().lower()
        want_asc = sort_l in ("asc", "min", "min_to_max", "rating_asc")
        want_desc = sort_l in ("desc", "max", "max_to_min", "rating", "rating_desc")
        want_newest = sort_l in ("newest", "date", "recent")
        if not (want_asc or want_desc or want_newest) and (min_r > 0 or max_r > 0):
            want_asc = True

        base_params: List[Tuple[str, str]] = [
            ("includes[]", "cover_art"),
            ("includes[]", "author"),
            ("includes[]", "artist"),
            ("contentRating[]", "safe"),
            ("contentRating[]", "suggestive"),
            ("hasAvailableChapters", "true"),
        ]
        for lg in allowed_langs:
            base_params.append(("availableTranslatedLanguage[]", lg))
        for tid in tag_uuids:
            base_params.append(("includedTags[]", tid))
        if query.strip():
            base_params.append(("title", query.strip()))

        qkey = (
            f"{query.strip().lower()}|{'/'.join(allowed_langs)}|{'/'.join(tag_uuids)}|"
            f"{sort_l}|{round(min_r, 2)}|{round(max_r, 2)}"
        )
        cur_state = None if page == 1 else self.md_page_cursor.get((qkey, page - 1))
        if cur_state is None:
            if want_asc or want_desc:
                api_order, rev_scan, raw_cursor, est_total = self._md_choose_rating_scan(
                    base_params, min_r, max_r, want_asc, want_desc
                )
            else:
                api_order, rev_scan, raw_cursor, est_total = ("", False, (page - 1) * 25, 10000)
        else:
            api_order, rev_scan, raw_cursor, est_total = cur_state

        raw_batch_size = 25
        target_valid = 12
        max_batches = 3 if (min_r > 0 or max_r > 0 or rev_scan) else 2
        t_start = time.monotonic()

        entries: List[MangaEntry] = []
        total = est_total
        cache_dirty = False
        past_bound = False
        md_http_err: Optional[str] = None

        for _ in range(max_batches):
            if rev_scan:
                if raw_cursor <= 0:
                    break
                req_off = max(0, raw_cursor - raw_batch_size)
                req_lim = raw_cursor - req_off
                if req_lim <= 0:
                    break
                raw_cursor = req_off
            else:
                if raw_cursor >= 10000:
                    break
                req_off = raw_cursor
                req_lim = min(raw_batch_size, 10000 - req_off)

            params: List[Tuple[str, str]] = [
                ("limit", str(req_lim)),
                ("offset", str(req_off)),
            ] + list(base_params)
            if want_asc or want_desc:
                params.append(("order[rating]", api_order))
            elif want_newest:
                params.append(("order[latestUploadedChapter]", "desc"))
            elif query.strip():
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
                md_http_err = f"MangaDex occupato ({type(exc).__name__})"
                print(f"[MD search] errore: {exc}")
                break

            batch = list(payload.get("data") or [])
            total = int(payload.get("total") or total or 0)
            if not batch:
                break
            if not rev_scan:
                raw_cursor += len(batch)
            else:
                batch.reverse()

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
            with ThreadPoolExecutor(max_workers=8) as ex:
                for o, val in ex.map(check_obj, cands):
                    mid = str(o["id"])
                    if val < 0:
                        cache_dirty = True
                        checked[mid] = (-val) - 1
                    else:
                        checked[mid] = val

            all_ids = [str(o["id"]) for o in cands if o.get("id")]
            ratings_map = self._md_fetch_ratings(all_ids)
            batch_scores = [ratings_map.get(mid, 0.0) for mid in all_ids if ratings_map.get(mid, 0.0) > 0]

            with self.lock:
                for o in cands:
                    mid = str(o["id"])
                    cnt = checked.get(mid, 0)
                    if cnt <= 0:
                        continue
                    rscore = ratings_map.get(mid, 0.0)
                    if min_r > 0 and rscore < min_r:
                        continue
                    if max_r > 0 and (rscore <= 0 or rscore > max_r):
                        continue
                    avail = [str(x).lower() for x in ((o.get("attributes") or {}).get("availableTranslatedLanguages") or [])]
                    chosen_lg = next((lg for lg in allowed_langs if lg in avail), allowed_langs[0] if allowed_langs else "")
                    e = self._md_entry_from_obj(o, prefer_lang=chosen_lg)
                    if rscore > 0:
                        e.rating = f"{rscore:.2f}"
                    e.info = f"{cnt} cap. ({chosen_lg.upper()})" if chosen_lg else f"{cnt} cap."
                    self.items[e.id] = e
                    entries.append(e)

            if batch_scores:
                if want_asc and max_r > 0 and min(batch_scores) > max_r:
                    past_bound = True
                    break
                if want_desc and min_r > 0 and max(batch_scores) < min_r:
                    past_bound = True
                    break

            if not rev_scan and raw_cursor >= min(total, 10000):
                break
            if len(entries) >= target_valid or (time.monotonic() - t_start) >= 5.0:
                break

        if want_asc and len(entries) > 1:
            entries.sort(key=lambda x: (0 if x.rating else 1, float(x.rating or 0.0)))
        elif want_desc and len(entries) > 1:
            entries.sort(key=lambda x: (0 if x.rating else 1, -float(x.rating or 0.0)))

        if not entries and md_http_err:
            raise UpstreamBusyError(md_http_err)

        if cache_dirty:
            self._save_md_hosted_cache()
        self.md_page_cursor[(qkey, page)] = (api_order, rev_scan, raw_cursor, total)
        if past_bound:
            has_next = False
        elif rev_scan:
            has_next = raw_cursor > 0
        else:
            has_next = raw_cursor < min(total, 10000)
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
        pref = (entry.lang or "").strip().lower()
        if pref in ("it", "en", "fr"):
            langs = [pref]
        else:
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
                            chapters=len(b),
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
                    chapters=len(chs),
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

    # ---- MangaWorld & MangaWorldAdult ----
    def _search_mangaworld_site(
        self,
        base_url: str,
        source_name: str,
        query: str,
        page: int = 1,
        genres: Optional[List[str]] = None,
        min_rating: float = 0.0,
        max_rating: float = 0.0,
        sort_by: str = "",
    ) -> Tuple[List[MangaEntry], bool]:
        if not (self.session and self.mw_scraper):
            return [], False
        page = max(1, page)
        url = f"{base_url}/archive"
        min_r = max(0.0, float(min_rating or 0.0))
        max_r = max(0.0, float(max_rating or 0.0))
        if max_r > 0 and min_r > max_r:
            min_r, max_r = max_r, min_r
        sort_l = (sort_by or "").strip().lower()
        want_asc = sort_l in ("asc", "min", "rating_asc", "min_to_max")
        want_desc = sort_l in ("desc", "max", "rating", "rating_desc", "max_to_min")
        want_newest = sort_l in ("newest", "date", "recent")
        if not (want_asc or want_desc or want_newest) and (min_r > 0 or max_r > 0):
            want_asc = True
        need_multi_scan = (min_r > 0 or max_r > 0 or want_asc or want_desc)
        max_scan_pages = (5 if (min_r > 0 or max_r > 0) else 3) if need_multi_scan else 1
        qkey = (
            f"{source_name}|{(query or '').strip().lower()}|{'/'.join(genres or [])}|"
            f"{round(min_r, 2)}|{round(max_r, 2)}|{sort_l}"
        )
        cur_p = (
            page if not need_multi_scan
            else (1 if page == 1 else self.mw_page_cursor.get((qkey, page - 1), (page - 1) * 3 + 1))
        )

        entries: List[MangaEntry] = []
        seen = set()
        host = re.sub(r"^https?://", "", base_url.rstrip("/")).lower()
        host_bare = host[4:] if host.startswith("www.") else host
        link_re = re.compile(
            rf'href="(https?://(?:www\.)?{re.escape(host_bare)}/manga/[^"]+)"[^>]*title="([^"]*)"',
            re.I,
        )
        is_adult = source_name == "MangaWorldAdult"
        more_src_pages = False
        mw_http_err: Optional[str] = None

        for step_i in range(max_scan_pages):
            params: List[Tuple[str, str]] = []
            if query.strip():
                params.append(("keyword", query.strip()))
            else:
                params.append(("sort", "newest" if want_newest else "most_read"))
            for g in genres or []:
                slug = re.sub(r"[^a-z0-9]+", "-", g.strip().lower()).strip("-")
                if slug:
                    params.append(("genre", slug))
            if cur_p > 1:
                params.append(("page", str(cur_p)))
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
                mw_http_err = f"{source_name} non raggiungibile"
                print(f"[{source_name} search] errore: {exc}")
                break

            blocks = re.findall(r'<article[^>]*class="[^"]*archive-card[^"]*"[^>]*>(.*?)</article>', text, re.S | re.I)
            raw_found = 0
            for blk in blocks:
                m = link_re.search(blk)
                if not m:
                    continue
                murl, title = m.group(1), html_lib.unescape(m.group(2)).strip()
                raw_found += 1
                if murl in seen or not title:
                    continue
                seen.add(murl)
                rm = re.search(r'rating-chip[^>]*>.*?<strong>([0-9]+(?:\.[0-9]+)?)</strong>', blk, re.S | re.I)
                rating_str = rm.group(1) if rm else ""
                try:
                    rval = float(rating_str) if rating_str else 0.0
                except ValueError:
                    rval = 0.0
                if min_r > 0 and (not rating_str or rval < min_r):
                    continue
                if max_r > 0 and (not rating_str or rval > max_r):
                    continue
                cm = re.search(r'<img[^>]+src="([^"]+)"', blk, re.I)
                cover_url = html_lib.unescape(cm.group(1)) if cm else ""
                sm = re.search(r'class="[^"]*status[^"]*"[^>]*>([^<]+)<', blk, re.I)
                status = html_lib.unescape(sm.group(1)).strip() if sm else ""
                gm = re.findall(r'/archive\?genre=[^"]*"[^>]*>([^<]+)<', blk, re.I)
                entry_genres = ", ".join(html_lib.unescape(g).strip() for g in gm[:6])
                dm = re.search(r'class="[^"]*archive-plot[^"]*"[^>]*>(.*?)</p>', blk, re.S | re.I)
                desc = re.sub(r"<[^>]+>", "", html_lib.unescape(dm.group(1))).strip() if dm else ""
                eid = short_id("mwa" if is_adult else "mw", murl)
                e = MangaEntry(
                    id=eid,
                    title=title,
                    source=source_name,
                    genres=entry_genres,
                    desc=desc or f"Apri per scaricare dettagli e volumi da {source_name}.",
                    status=status,
                    lang="IT",
                    info=status or source_name,
                    cover_url=cover_url,
                    remote_url=murl,
                    rating=rating_str,
                    age_rating="Adults Only 18+" if is_adult else "",
                )
                entries.append(e)

            page_has_next = bool(raw_found) and (
                f"page={cur_p + 1}" in text or 'rel="next"' in text or raw_found >= 20
            )
            more_src_pages = page_has_next
            cur_p += 1
            if not page_has_next:
                break
            if need_multi_scan and len(entries) >= 16 and step_i >= 1:
                break

        if not entries and mw_http_err:
            raise UpstreamBusyError(mw_http_err)

        if need_multi_scan:
            self.mw_page_cursor[(qkey, page)] = cur_p

        if want_asc and len(entries) > 1:
            entries.sort(key=lambda x: (0 if x.rating else 1, float(x.rating or 0.0)))
        elif want_desc and len(entries) > 1:
            entries.sort(key=lambda x: (0 if x.rating else 1, -float(x.rating or 0.0)))

        has_next = bool(entries) and more_src_pages
        with self.lock:
            for e in entries:
                prev = self.items.get(e.id)
                if prev and prev.volumes:
                    e.volumes = prev.volumes
                self.items[e.id] = e
        return entries, has_next

    def search_mangaworld(
        self,
        query: str,
        page: int = 1,
        genres: Optional[List[str]] = None,
        min_rating: float = 0.0,
        max_rating: float = 0.0,
        sort_by: str = "",
    ) -> Tuple[List[MangaEntry], bool]:
        if not self.cfg.get("enable_mangaworld", True):
            return [], False
        return self._search_mangaworld_site(
            "https://www.mangaworld.me", "MangaWorld", query,
            page=page, genres=genres, min_rating=min_rating, max_rating=max_rating, sort_by=sort_by,
        )

    def search_mangaworldadult(
        self,
        query: str,
        page: int = 1,
        genres: Optional[List[str]] = None,
        min_rating: float = 0.0,
        max_rating: float = 0.0,
        sort_by: str = "",
    ) -> Tuple[List[MangaEntry], bool]:
        if not self.cfg.get("enable_mangaworldadult", True):
            return [], False
        return self._search_mangaworld_site(
            "https://www.mangaworldadult.org", "MangaWorldAdult", query,
            page=page, genres=genres, min_rating=min_rating, max_rating=max_rating, sort_by=sort_by,
        )

    def _pack_mw_volumes(self, info: Any, entry_id: str) -> List[VolumeEntry]:
        vols: List[VolumeEntry] = []
        is_adult = getattr(info, "is_adult", False) or "mangaworldadult.org" in (getattr(info, "url", "") or "").lower()
        clean_title = clean_sd_name(info.title)
        folder = f"nHentai/{clean_title}" if is_adult else clean_title
        vol_source = "mangaworldadult" if is_adult else "mangaworld"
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
                            source=vol_source,
                            chapters=len(b),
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
                    source=vol_source,
                    chapters=len(chs),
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
        for attempt in range(2):
            try:
                resp = self.session.get(
                    f"{_NHENTAI_API_BASE}/galleries/{code}",
                    headers=self._nh_headers(),
                    timeout=18,
                )
                if resp.status_code == 429:
                    with self._nh_cache_lock:
                        self._nh_cooldown_until = max(self._nh_cooldown_until, time.monotonic() + 2.5)
                    if attempt == 0:
                        time.sleep(2.0)
                        continue
                if not resp.ok:
                    print(f"[NH detail] #{code} HTTP {resp.status_code}")
                    return None
                return resp.json()
            except Exception as exc:
                print(f"[NH detail] #{code} errore: {exc}")
                return None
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
            rating=str(favs) if favs > 0 else "",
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
        if favs > 0:
            entry.rating = str(favs)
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
            chapters=1,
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

    def _nh_fetch_search_page(self, query_str: str, api_page: int, api_sort: str) -> Optional[dict]:
        if not self.session:
            return None
        ck = (query_str, api_sort, api_page)
        now = time.monotonic()
        with self._nh_cache_lock:
            hit = self._nh_page_cache.get(ck)
            if hit is not None and (now - hit[0]) < self._nh_cache_ttl:
                return hit[1]

        payload = None
        last_err = ""
        backoffs = (1.5, 2.5, 4.0)
        for attempt in range(4):
            with self._nh_cache_lock:
                t_now = time.monotonic()
                target_t = max(self._nh_last_req + 0.85, self._nh_cooldown_until)
                wait_s = max(0.0, target_t - t_now)
                self._nh_last_req = t_now + wait_s
            if wait_s > 0:
                time.sleep(wait_s)
            try:
                if not query_str and api_sort == "galleries":
                    resp = self.session.get(
                        f"{_NHENTAI_API_BASE}/galleries",
                        params={"page": str(api_page)},
                        headers=self._nh_headers(),
                        timeout=18,
                    )
                else:
                    resp = self.session.get(
                        f"{_NHENTAI_API_BASE}/search",
                        params={"query": query_str or "pages:>0", "page": str(api_page), "sort": api_sort},
                        headers=self._nh_headers(),
                        timeout=18,
                    )
                if resp.status_code in (429, 502, 503, 504):
                    last_err = f"nHentai HTTP {resp.status_code} (troppe richieste, riprova)"
                    ra = resp.headers.get("Retry-After", "").strip()
                    delay = backoffs[min(attempt, len(backoffs) - 1)]
                    if ra.isdigit():
                        delay = min(max(float(ra), 1.0), 8.0)
                    with self._nh_cache_lock:
                        self._nh_cooldown_until = max(self._nh_cooldown_until, time.monotonic() + delay)
                    if attempt < 3:
                        time.sleep(delay)
                        continue
                    break
                if not resp.ok:
                    last_err = f"nHentai HTTP {resp.status_code}"
                    print(f"[NH search] HTTP {resp.status_code} sort={api_sort} page={api_page}")
                    break
                payload = resp.json()
                break
            except Exception as exc:
                last_err = "nHentai temporaneamente non raggiungibile"
                print(f"[NH search] errore: {exc}")
                if attempt < 1:
                    time.sleep(1.0)
                    continue
                break

        if isinstance(payload, dict):
            now_done = time.monotonic()
            num_pages = int(payload.get("num_pages") or 0)
            per_page = max(1, int(payload.get("per_page") or 25))
            total = int(payload.get("total") or 0)
            with self._nh_cache_lock:
                if len(self._nh_page_cache) >= 120:
                    oldest = min(self._nh_page_cache.items(), key=lambda kv: kv[1][0])[0]
                    self._nh_page_cache.pop(oldest, None)
                self._nh_page_cache[ck] = (now_done, payload)
                if len(self._nh_stale_cache) >= 200:
                    self._nh_stale_cache.pop(next(iter(self._nh_stale_cache)), None)
                self._nh_stale_cache[ck] = payload
                if num_pages > 0 or total > 0:
                    self._nh_total_cache[(query_str, api_sort)] = (now_done, num_pages, total, per_page)
            return payload

        with self._nh_cache_lock:
            stale = self._nh_stale_cache.get(ck)
        if stale is not None:
            print(f"[NH search] uso cache precedente per {api_sort} p={api_page} ({last_err})")
            return stale
        raise UpstreamBusyError(last_err or "nHentai occupato, riprova tra poco")

    def search_nhentai(
        self,
        query: str,
        page: int = 1,
        tags: Optional[List[str]] = None,
        lang_filter: str = "",
        min_fav: int = 0,
        max_fav: int = 0,
        sort_by: str = "",
    ) -> Tuple[List[MangaEntry], bool]:
        if not self.session:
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

        min_f = max(0, int(min_fav or 0))
        max_f = max(0, int(max_fav or 0))
        if max_f > 0 and min_f > max_f:
            min_f, max_f = max_f, min_f

        terms: List[str] = []
        if q:
            terms.append(q)
        lf = (lang_filter or "").strip().lower()
        lang_alias = {"en": "english", "ja": "japanese", "jp": "japanese", "zh": "chinese", "cn": "chinese"}
        if lf and lf not in ("all", "auto"):
            if lf in ("it", "italian"):
                terms.append('"[italian]"')
            else:
                terms.append(f"language:{lang_alias.get(lf, lf)}")
        for tg in tags or []:
            ts = tg.strip()
            if ts:
                terms.append(f'tag:"{ts}"' if " " in ts else f"tag:{ts}")
        if min_f > 0:
            terms.append(f"favorites:>={min_f}")
        if max_f > 0:
            terms.append(f"favorites:<={max_f}")
        full_q = " ".join(terms).strip()

        sl = (sort_by or "").strip().lower()
        if sl in ("asc", "min", "min_to_max", "rating_asc"):
            sort_mode = "asc"
        elif sl in ("desc", "max", "max_to_min", "popular", "rating", "rating_desc"):
            sort_mode = "desc"
        elif sl in ("date", "recent", "newest"):
            sort_mode = "date"
        else:
            sort_mode = "asc" if (min_f > 0 or max_f > 0) else "date"

        batch: List[dict] = []
        has_next = False

        if sort_mode == "asc":
            q_use = full_q or "pages:>0"
            now = time.monotonic()
            meta = None
            with self._nh_cache_lock:
                mhit = self._nh_total_cache.get((q_use, "popular"))
                if mhit is not None and (now - mhit[0]) < self._nh_cache_ttl:
                    meta = mhit[1:]
            if meta is None:
                p0 = self._nh_fetch_search_page(q_use, 1, "popular")
                if not p0:
                    return [], False
                meta = (
                    int(p0.get("num_pages") or 0),
                    int(p0.get("total") or 0),
                    max(1, int(p0.get("per_page") or 25)),
                )
            num_pages, total, per_page = meta
            if num_pages <= 0:
                return [], False

            with self._nh_cache_lock:
                if page == 1 or q_use not in self._nh_asc_state:
                    next_api_p = max(1, num_pages - (page - 1))
                    seen_ids: set = set()
                else:
                    next_api_p, seen_ids = self._nh_asc_state[q_use]
                    seen_ids = set(seen_ids)

            collected: List[dict] = []
            cur_ap = next_api_p
            target_cnt = 12
            max_fetches = 2
            fetches = 0
            while cur_ap >= 1 and fetches < max_fetches and len(collected) < target_cnt:
                try:
                    pl = self._nh_fetch_search_page(q_use, cur_ap, "popular")
                except UpstreamBusyError:
                    if collected:
                        break
                    raise
                fetches += 1
                cur_ap -= 1
                if not pl:
                    break
                res = pl.get("result") or []
                for obj in reversed(res):
                    if not isinstance(obj, dict) or not obj.get("id"):
                        continue
                    oid = str(obj["id"])
                    if oid in seen_ids:
                        continue
                    fav = int(obj.get("num_favorites") or 0)
                    if min_f > 0 and fav < min_f:
                        continue
                    if max_f > 0 and fav > max_f:
                        continue
                    seen_ids.add(oid)
                    collected.append(obj)

            collected.sort(key=lambda o: (int(o.get("num_favorites") or 0), int(o.get("id") or 0)))
            with self._nh_cache_lock:
                if len(seen_ids) > 2000:
                    seen_ids = set(list(seen_ids)[-500:])
                self._nh_asc_state[q_use] = (cur_ap, seen_ids)
            batch = collected
            has_next = cur_ap >= 1
        elif sort_mode == "desc":
            q_use = full_q or "pages:>0"
            payload = self._nh_fetch_search_page(q_use, page, "popular")
            if not payload:
                return [], False
            batch = list(payload.get("result") or [])
            batch.sort(key=lambda o: int(o.get("num_favorites") or 0), reverse=True)
            num_pages = int(payload.get("num_pages") or 0)
            has_next = bool(batch) and (page < num_pages if num_pages else len(batch) >= 20)
        else:
            api_sort = "date" if full_q else "galleries"
            payload = self._nh_fetch_search_page(full_q, page, api_sort)
            if not payload:
                return [], False
            batch = list(payload.get("result") or [])
            num_pages = int(payload.get("num_pages") or 0)
            has_next = bool(batch) and (page < num_pages if num_pages else len(batch) >= 20)

        entries: List[MangaEntry] = []
        with self.lock:
            for obj in batch:
                if not isinstance(obj, dict) or not obj.get("id"):
                    continue
                fav = int(obj.get("num_favorites") or 0)
                if min_f > 0 and fav < min_f:
                    continue
                if max_f > 0 and fav > max_f:
                    continue
                e = self._nh_entry_from_summary(obj)
                prev = self.items.get(e.id)
                if prev and prev.volumes:
                    e = prev
                self.items[e.id] = e
                entries.append(e)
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
            rating=getattr(ri, "rating", "") or "",
        )
        if load_volumes and ri.chapters:
            vols = self._pack_remote_chapters(ri, eid)
            entry.volumes = vols
            entry.info = f"{len(vols)} {'volume' if len(vols) == 1 else 'volumi'}" if vols else "Nessun volume"
            with self.lock:
                for v in vols:
                    self.volumes[v.id] = v
        return entry

    @staticmethod
    def _extract_ch_token(ch: Any, fallback: int) -> str:
        raw = str(getattr(ch, "chapter_num", "") or "").strip()
        name = str(getattr(ch, "name", "") or "").strip()
        for src in (raw, name):
            if not src:
                continue
            m = re.search(r"(\d+(?:\.\d+)?)", src)
            if m:
                return m.group(1)
        return str(fallback)

    def _pack_remote_chapters(self, ri: Any, entry_id: str) -> List[VolumeEntry]:
        chs = list(ri.chapters or [])
        if not chs:
            return []
        vols: List[VolumeEntry] = []
        folder = clean_sd_name(ri.title)
        batches = [chs[i : i + 15] for i in range(0, len(chs), 15)] if len(chs) > 20 else [chs]
        for bi, b in enumerate(batches, 1):
            c0 = self._extract_ch_token(b[0], (bi - 1) * 15 + 1)
            c1 = self._extract_ch_token(b[-1], (bi - 1) * 15 + len(b))
            if len(batches) > 1:
                base_label = f"Capitoli {c0}-{c1}" if c0 != c1 else f"Capitolo {c0}"
            elif len(b) > 1:
                base_label = f"Capitoli {c0}-{c1}" if (c0 and c1 and c0 != c1) else "Volume Unico"
            else:
                raw_name = (b[0].name or "").strip()
                base_label = raw_name if (raw_name and len(raw_name) <= 44) else f"Capitolo {c0}"
            label = f"{base_label} ({len(b)} cap.)" if len(b) > 1 else f"{base_label} (1 cap.)"
            fname = clean_sd_name(f"{ri.title} - {base_label}") + ".cbz"
            refs = [(c.url, c.name) for c in b]
            vid = short_id("msvol", f"{ri.source}|{ri.url}|{base_label}|{len(b)}|{refs[0][0]}")
            vols.append(
                VolumeEntry(
                    id=vid,
                    label=label,
                    folder=folder,
                    filename=fname,
                    chapters=len(b),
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
        tot_chs = sum(max(1, v.chapters) for v in vols)
        entry.info = (
            f"{len(vols)} {'volume' if len(vols) == 1 else 'volumi'} \u00b7 {tot_chs} cap."
            if vols
            else "Nessun volume"
        )
        with self.lock:
            for v in vols:
                self.volumes[v.id] = v
        return vols

    def _cache_remote_entries(self, raw_items: List[Any]) -> List[MangaEntry]:
        entries: List[MangaEntry] = []
        with self.lock:
            for ri in raw_items:
                e = self._remote_item_to_entry(ri, load_volumes=False)
                prev = self.items.get(e.id)
                if prev and prev.volumes:
                    e.volumes = prev.volumes
                self.items[e.id] = e
                entries.append(e)
        return entries

    def active_sources(self) -> List[Tuple[str, str]]:
        """Restituisce le sorgenti dello Store manga regolare abilitate secondo store_config.json."""
        self._maybe_reload_config()
        out: List[Tuple[str, str]] = []
        if self.cfg.get("enable_mangaworld", True):
            out.append(("mangaworld", "MangaWorld"))
        if self.cfg.get("enable_mangadex", True):
            out.append(("mangadex", "MangaDex"))
        if HAS_MULTI_SOURCES and multi_sources is not None:
            enabled_sites = self._enabled_localized_sites()
            for site_name in multi_sources.ALL_LOCALIZED_SOURCES:
                if site_name in enabled_sites:
                    label = multi_sources.SOURCE_LABELS.get(site_name, site_name)
                    out.append((site_name.lower(), label))
        with self.lock:
            has_local = bool(self.local_ids)
        if has_local:
            out.append(("local", "PC/Fissati"))
        out.append(("all", "Tutti"))
        return out

    def extra_sources(self) -> List[Tuple[str, str]]:
        """Restituisce le sorgenti dello Store Extra (+18) abilitate."""
        self._maybe_reload_config()
        out: List[Tuple[str, str]] = [("nhentai", "nHentai")]
        if self.cfg.get("enable_mangaworldadult", True):
            out.append(("mangaworldadult", "MangaAdult"))
        return out

    def search_localized(
        self,
        lang: str,
        query: str,
        page: int = 1,
        genres: Optional[List[str]] = None,
        min_rating: float = 0.0,
        max_rating: float = 0.0,
        sort_by: str = "",
    ) -> Tuple[List[MangaEntry], bool]:
        if not (HAS_MULTI_SOURCES and multi_sources is not None and self.session):
            return [], False
        enabled_sites = self._enabled_localized_sites()
        if not enabled_sites:
            return [], False
        raw_items, has_next = multi_sources.search_localized_catalog(
            self.session, lang, query, page=page, enabled_sources=enabled_sites,
            genres=genres, min_rating=min_rating, max_rating=max_rating, sort_by=sort_by,
        )
        return self._cache_remote_entries(raw_items), has_next

    def search_all_enabled_localized(
        self,
        query: str,
        page: int = 1,
        prefer_lang: str = "it",
        genres: Optional[List[str]] = None,
        min_rating: float = 0.0,
        max_rating: float = 0.0,
        sort_by: str = "",
    ) -> Tuple[List[MangaEntry], bool]:
        if not (HAS_MULTI_SOURCES and multi_sources is not None and self.session):
            return [], False
        enabled_sites = self._enabled_localized_sites()
        if not enabled_sites:
            return [], False
        raw_items, has_next = multi_sources.search_all_enabled_sites(
            self.session, query, page=page, enabled_sources=enabled_sites,
            prefer_lang=prefer_lang, genres=genres, min_rating=min_rating,
            max_rating=max_rating, sort_by=sort_by,
        )
        return self._cache_remote_entries(raw_items), has_next

    def search_single_multi(
        self,
        site_key: str,
        query: str,
        page: int = 1,
        lang: str = "en",
        genres: Optional[List[str]] = None,
        min_rating: float = 0.0,
        max_rating: float = 0.0,
        sort_by: str = "",
    ) -> Tuple[List[MangaEntry], bool]:
        if not (HAS_MULTI_SOURCES and multi_sources is not None and self.session):
            return [], False
        enabled_low = {s.lower() for s in self._enabled_localized_sites()}
        if site_key.lower() not in enabled_low:
            return [], False
        raw_items, has_next = multi_sources.search_single_source(
            self.session, site_key, query, page=page, lang=lang,
            genres=genres, min_rating=min_rating, max_rating=max_rating, sort_by=sort_by,
        )
        return self._cache_remote_entries(raw_items), has_next

    def suggest(self, src: str, query: str, lang: Optional[str] = None, limit: int = 14) -> List[str]:
        """Suggerimenti dinamici di titoli/tag dal server attivo corrente."""
        self._maybe_reload_config()
        src = (src or "all").lower()
        q = (query or "").strip()
        ql = q.lower()
        active_lang = (lang or self.cfg.get("store_lang") or "it").lower()
        if active_lang not in ("it", "en", "fr"):
            active_lang = "it"
        out: List[str] = []
        seen = set()

        def push_title(t: str) -> None:
            s = re.sub(r"\s+", " ", str(t or "")).strip()
            if not s or len(s) < 2:
                return
            k = s.lower()
            if k not in seen:
                seen.add(k)
                out.append(s[:40])

        # Prima suggerimenti istantanei già presenti in cache per quella sorgente
        src_match = {
            "mangaworld": ("mangaworld",),
            "mangaworldadult": ("mangaworldadult",),
            "mangadex": ("mangadex",),
            "nhentai": ("nhentai",),
            "extra": ("nhentai", "mangaworldadult"),
        }
        with self.lock:
            for e in self.items.values():
                es = e.source.lower()
                if src == "local" and e.id not in self.local_ids:
                    continue
                elif src in src_match and es not in src_match[src]:
                    continue
                elif src not in ("all", "local") and src not in src_match and es != src:
                    continue
                if not ql or ql in e.title.lower():
                    push_title(e.title)
                    if len(out) >= limit:
                        return out[:limit]

        # Poi interrogazione live sullo specifico server selezionato
        try:
            if src == "nhentai":
                pop_tags = (
                    "full color", "uncensored", "translated", "english", "italian",
                    "sole female", "sole male", "vanilla", "milf", "schoolgirl uniform",
                    "stockings", "glasses", "tankoubon", "netorare", "yuri", "yaoi",
                )
                for tg in pop_tags:
                    if not ql or ql in tg:
                        push_title(tg)
                items, _ = self.search_nhentai(q, page=1, sort_by="popular")
                for e in items:
                    push_title(e.title)
            elif src == "mangaworld":
                items, _ = self.search_mangaworld(q, page=1)
                for e in items:
                    push_title(e.title)
            elif src == "mangaworldadult":
                items, _ = self.search_mangaworldadult(q, page=1)
                for e in items:
                    push_title(e.title)
            elif src == "extra":
                for tg in ("doujinshi", "ecchi", "full color", "uncensored", "vanilla", "harem", "yuri"):
                    if not ql or ql in tg:
                        push_title(tg)
                items, _ = self.catalog("extra", q, page=1, lang=active_lang)
                for e in items:
                    push_title(e.title)
            elif src == "mangadex":
                items, _ = self.search_mangadex(q, page=1, lang_override=active_lang)
                for e in items:
                    push_title(e.title)
            elif HAS_MULTI_SOURCES and multi_sources is not None and src in {s.lower() for s in multi_sources.ALL_LOCALIZED_SOURCES}:
                for t in multi_sources.suggest_single_source(self.session, src, q, lang=active_lang, limit=limit):
                    push_title(t)
            elif src == "all":
                items, _ = self.catalog("all", q, page=1, lang=active_lang)
                for e in items:
                    push_title(e.title)
        except Exception as exc:
            print(f"[SUGGEST {src}] errore: {exc}")
        return out[:limit]

    # ---- Catalog / item / cover / prepare ----
    def catalog(
        self,
        src: str,
        query: str,
        page: int = 1,
        lang: Optional[str] = None,
        genres: Optional[List[str]] = None,
        min_rating: float = 0.0,
        max_rating: float = 0.0,
        sort_by: str = "",
    ) -> Tuple[List[MangaEntry], bool]:
        self._maybe_reload_config()
        src = (src or "mangaworld").lower()
        q = (query or "").strip()
        page = max(1, page)
        raw_lang = (lang or self.cfg.get("store_lang") or "it").lower()
        if src == "local" or page > 2:
            return self._catalog_uncached(
                src, q, page=page, raw_lang=raw_lang, lang=lang, genres=genres,
                min_rating=min_rating, max_rating=max_rating, sort_by=sort_by,
            )
        norm_genres = tuple(sorted(g.strip().lower() for g in (genres or []) if g.strip()))
        cache_key = (
            src, q.lower(), page, raw_lang, norm_genres,
            round(float(min_rating), 2), round(float(max_rating), 2), (sort_by or "").lower(),
        )
        now = time.monotonic()
        with self._cat_cache_lock:
            hit = self._cat_cache.get(cache_key)
            if hit is not None and (now - hit[0]) < self._cat_cache_ttl:
                return list(hit[1]), hit[2]
        entries, has_next = self._catalog_uncached(
            src, q, page=page, raw_lang=raw_lang, lang=lang, genres=genres,
            min_rating=min_rating, max_rating=max_rating, sort_by=sort_by,
        )
        if entries:
            with self._cat_cache_lock:
                if len(self._cat_cache) >= 64:
                    oldest = min(self._cat_cache.items(), key=lambda kv: kv[1][0])[0]
                    self._cat_cache.pop(oldest, None)
                self._cat_cache[cache_key] = (now, list(entries), bool(has_next))
        return entries, has_next

    def _filter_and_sort_local(
        self,
        ql: str,
        raw_lang: str,
        genres: Optional[List[str]],
        min_rating: float,
        max_rating: float,
        sort_by: str,
    ) -> List[MangaEntry]:
        req_g = [g.strip().lower() for g in (genres or []) if g.strip()]
        min_r = max(0.0, float(min_rating or 0.0))
        max_r = max(0.0, float(max_rating or 0.0))
        if max_r > 0 and min_r > max_r:
            min_r, max_r = max_r, min_r
        matched: List[MangaEntry] = []
        with self.lock:
            for eid in self.local_ids:
                e = self.items.get(eid)
                if not e:
                    continue
                if ql and ql not in e.title.lower() and ql not in e.genres.lower() and ql not in e.desc.lower():
                    continue
                if raw_lang in ("it", "en", "fr") and e.lang and e.lang.lower() != raw_lang:
                    continue
                if req_g and not all(g in e.genres.lower() for g in req_g):
                    continue
                if (min_r > 0 or max_r > 0) and e.rating:
                    try:
                        rv = float(str(e.rating).strip())
                    except ValueError:
                        rv = 0.0
                    if rv > 0:
                        if min_r > 0 and rv < min_r:
                            continue
                        if max_r > 0 and rv > max_r:
                            continue
                matched.append(e)
        sl = (sort_by or "").strip().lower()
        want_asc = sl in ("asc", "min", "min_to_max", "rating_asc") or (not sl and (min_r > 0 or max_r > 0))
        want_desc = sl in ("desc", "max", "max_to_min", "rating", "rating_desc")
        if want_asc:
            matched.sort(key=lambda x: (0 if x.rating else 1, float(x.rating or 0.0)))
        elif want_desc:
            matched.sort(key=lambda x: (0 if x.rating else 1, -float(x.rating or 0.0)))
        return matched

    def _catalog_uncached(
        self,
        src: str,
        q: str,
        page: int = 1,
        raw_lang: str = "it",
        lang: Optional[str] = None,
        genres: Optional[List[str]] = None,
        min_rating: float = 0.0,
        max_rating: float = 0.0,
        sort_by: str = "",
    ) -> Tuple[List[MangaEntry], bool]:
        ql = q.lower()
        active_lang = raw_lang if raw_lang in ("it", "en", "fr", "all") else "it"
        out: List[MangaEntry] = []

        if src == "local":
            matched = self._filter_and_sort_local(ql, raw_lang, genres, min_rating, max_rating, sort_by)
            per_page = 20
            start = (page - 1) * per_page
            return matched[start : start + per_page], (start + per_page < len(matched))

        if src == "all" and page == 1:
            out.extend(self._filter_and_sort_local(ql, raw_lang, genres, min_rating, max_rating, sort_by))

        if src in ("localized", "en", "fr"):
            loc_lang = src if src in ("en", "fr") else ("en" if active_lang == "all" else active_lang)
            return self.search_localized(
                loc_lang, q, page=page, genres=genres,
                min_rating=min_rating, max_rating=max_rating, sort_by=sort_by,
            )

        if src == "mangaworld":
            if raw_lang in ("en", "fr"):
                # Filtro lingua esplicito su EN/FR: MangaWorld è solo IT
                return [], False
            if self.cfg.get("enable_mangaworld", True):
                return self.search_mangaworld(
                    q, page=page, genres=genres, min_rating=min_rating, max_rating=max_rating, sort_by=sort_by
                )
            return [], False

        if src == "mangadex":
            return self.search_mangadex(
                q, page=page, lang_override=active_lang, genres=genres,
                min_rating=min_rating, max_rating=max_rating, sort_by=sort_by,
            )

        if src == "nhentai":
            nh_lang = (lang or "").strip().lower()
            if sort_by in ("asc", "min", "min_to_max", "desc", "max", "max_to_min", "date", "recent", "newest"):
                nh_fav = int(min_rating)
                nh_sort = sort_by
            else:
                nh_fav = int(min_rating) if min_rating >= 10 else ({1: 0, 2: 100, 3: 500, 4: 1000}.get(int(min_rating), 0))
                nh_sort = sort_by or ("asc" if nh_fav > 0 else "")
            nh_max = int(max_rating) if max_rating >= 1 else 0
            return self.search_nhentai(
                q, page=page, tags=genres, lang_filter=nh_lang, min_fav=nh_fav, max_fav=nh_max, sort_by=nh_sort
            )

        if src == "mangaworldadult":
            if raw_lang in ("en", "fr", "english", "japanese", "chinese"):
                return [], False
            mw_min = float(min_rating) if (0 < min_rating <= 10) else 0.0
            mw_max = float(max_rating) if (0 < max_rating <= 10) else 0.0
            return self.search_mangaworldadult(
                q, page=page, genres=genres, min_rating=mw_min, max_rating=mw_max, sort_by=sort_by
            )

        if src == "extra":
            nh_lang = (lang or "").strip().lower()
            nh_fav = int(min_rating) if min_rating >= 10 else 0
            nh_max = int(max_rating) if max_rating >= 1 else 0
            nh_sort = sort_by or ("asc" if nh_fav > 0 else "")
            mw_min = float(min_rating) if (0 < min_rating <= 10) else 0.0
            mw_max = float(max_rating) if (0 < max_rating <= 10) else 0.0
            it_genre_map = {
                "arti marziali": "martial arts",
                "avventura": "adventure",
                "azione": "action",
                "commedia": "comedy",
                "drammatico": "drama",
                "fantascienza": "sci-fi",
                "mistero": "mystery",
                "psicologico": "psychological",
                "romantico": "romance",
                "scolastico": "school life",
                "soprannaturale": "supernatural",
                "storico": "historical",
                "tragico": "tragedy",
                "adulti": "",
                "maturo": "",
            }
            nh_tags: List[str] = []
            for g in genres or []:
                gl = g.strip().lower()
                mapped = it_genre_map.get(gl, gl)
                if mapped:
                    nh_tags.append(mapped)
            buckets_x: List[List[MangaEntry]] = []
            has_next_x = False
            busy_exc_x: Optional[Exception] = None
            with ThreadPoolExecutor(max_workers=2) as ex:
                fut_nh = ex.submit(self.search_nhentai, q, page, nh_tags, nh_lang, nh_fav, nh_max, nh_sort)
                fut_mwa = (
                    ex.submit(self.search_mangaworldadult, q, page, genres, mw_min, mw_max, sort_by)
                    if nh_lang in ("", "all", "auto", "it", "italian")
                    else None
                )
                for f in (fut_mwa, fut_nh):
                    if f is None:
                        continue
                    try:
                        part, pnext = f.result()
                        if part:
                            buckets_x.append(part)
                        has_next_x = has_next_x or pnext
                    except Exception as exc:
                        busy_exc_x = exc
                        print(f"[CATALOG extra] errore: {exc}")
            if not buckets_x and isinstance(busy_exc_x, UpstreamBusyError):
                raise busy_exc_x
            out_x: List[MangaEntry] = []
            idx_x = 0
            while True:
                added_x = False
                for b in buckets_x:
                    if idx_x < len(b):
                        out_x.append(b[idx_x])
                        added_x = True
                if not added_x:
                    break
                idx_x += 1
            return out_x, has_next_x

        if HAS_MULTI_SOURCES and multi_sources is not None:
            known_sites = {s.lower() for s in multi_sources.ALL_LOCALIZED_SOURCES}
            if src in known_sites:
                site_items, site_next = self.search_single_multi(
                    src, q, page=page, lang=("fr" if active_lang == "fr" else "en"),
                    genres=genres, min_rating=min_rating, max_rating=max_rating, sort_by=sort_by,
                )
                if raw_lang in ("it", "en", "fr"):
                    site_items = [x for x in site_items if not x.lang or x.lang.lower() == raw_lang]
                return site_items, site_next

        # src == "all": esegue in parallelo tutti i server SFW abilitati (MangaWorld + MangaDex + siti EN/FR)
        buckets: List[List[MangaEntry]] = []
        has_next = False
        busy_exc: Optional[Exception] = None
        tasks: List[Tuple[str, Any]] = []
        with ThreadPoolExecutor(max_workers=3) as ex:
            if self.cfg.get("enable_mangaworld", True) and raw_lang in ("it", "all", "auto", ""):
                tasks.append(("mw", ex.submit(self.search_mangaworld, q, page, genres, min_rating, max_rating, sort_by)))
            if self.cfg.get("enable_mangadex", True):
                tasks.append(("md", ex.submit(self.search_mangadex, q, page, active_lang, genres, min_rating, max_rating, sort_by)))
            if self._enabled_localized_sites() and raw_lang in ("en", "fr", "all", "auto", ""):
                pref = "fr" if raw_lang == "fr" else "en"
                if raw_lang in ("en", "fr"):
                    tasks.append(("ms", ex.submit(self.search_localized, raw_lang, q, page, genres, min_rating, max_rating, sort_by)))
                else:
                    tasks.append(("ms", ex.submit(self.search_all_enabled_localized, q, page, pref, genres, min_rating, max_rating, sort_by)))
            for _tag, fut in tasks:
                try:
                    items_part, part_next = fut.result()
                    if items_part:
                        buckets.append(items_part)
                    has_next = has_next or part_next
                except Exception as exc:
                    busy_exc = exc
                    print(f"[CATALOG all {_tag}] errore: {exc}")
        if not out and not buckets and isinstance(busy_exc, UpstreamBusyError):
            raise busy_exc

        idx = 0
        while True:
            added = False
            for b in buckets:
                if idx < len(b):
                    out.append(b[idx])
                    added = True
            if not added:
                break
            idx += 1

        sl = (sort_by or "").strip().lower()
        want_asc = sl in ("asc", "min", "min_to_max", "rating_asc") or (not sl and (min_rating > 0 or max_rating > 0))
        want_desc = sl in ("desc", "max", "max_to_min", "rating", "rating_desc")
        if want_asc and len(out) > 1:
            out.sort(key=lambda x: (0 if x.rating else 1, float(x.rating or 0.0)))
        elif want_desc and len(out) > 1:
            out.sort(key=lambda x: (0 if x.rating else 1, -float(x.rating or 0.0)))
        return out, has_next

    @staticmethod
    def _match_title_score(target: str, candidate: str) -> float:
        a = re.sub(r"\s+", " ", (target or "").strip().lower())
        b = re.sub(r"\s+", " ", (candidate or "").strip().lower())
        if not a or not b:
            return 0.0
        if a == b:
            return 100.0
        an = re.sub(r"[^a-z0-9]+", " ", a).strip()
        bn = re.sub(r"[^a-z0-9]+", " ", b).strip()
        if an and an == bn:
            return 90.0
        if an and bn and (an in bn or bn in an):
            return 70.0 - min(20.0, abs(len(an) - len(bn)) * 0.3)
        ta = {t for t in an.split() if len(t) > 1}
        tb = {t for t in bn.split() if len(t) > 1}
        if not ta or not tb:
            return 0.0
        return 50.0 * (len(ta & tb) / max(1, len(ta | tb)))

    def resolve_sd_item(
        self,
        web: str = "",
        src_hint: str = "",
        title: str = "",
        lang: str = "",
    ) -> Optional[MangaEntry]:
        """Risolve un manga salvato su SD alla sorgente originale e ne carica tutti i volumi."""
        self._maybe_reload_config()
        raw_web = (web or "").strip()
        req_lang = (lang or "").strip().lower()
        if req_lang not in ("it", "en", "fr"):
            req_lang = ""

        # Estrae il nome sorgente da eventuale <Notes> ComicInfo ("Prepared by MangaDS Store (Sorgente)")
        raw_hint = (src_hint or "").strip()
        m_notes = re.search(r"Prepared by MangaDS Store\s*\(([^)]+)\)", raw_hint, re.I)
        if m_notes:
            raw_hint = m_notes.group(1).strip()

        clean_title = (title or "").strip()
        clean_title = re.sub(
            r"\s*[-:]\s*(?:vol(?:ume)?\.?\s*\d+|cap(?:itol[oi])?\.?\s*[\d.-]+|volume unico|capitolo\s*\d+).*$",
            "",
            clean_title,
            flags=re.I,
        ).strip() or clean_title

        def register_entry(e: Optional[MangaEntry]) -> Optional[MangaEntry]:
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
            if not e.volumes:
                return None
            with self.lock:
                self.items[e.id] = e
                for v in e.volumes:
                    self.volumes[v.id] = v
            return e

        # 1) Risoluzione diretta tramite URL salvato in <Web>
        if raw_web:
            m_md = _UUID_SEARCH_RE.search(raw_web) if "mangadex" in raw_web.lower() else None
            if m_md:
                entry = register_entry(self._md_fetch_manga(m_md.group(1).lower(), prefer_lang=req_lang))
                if entry:
                    return entry
            entry = register_entry(self._fetch_url_entry(raw_web))
            if entry:
                return entry

        # 2) Fallback per sorgente indicata in <Notes> + titolo
        if not clean_title:
            return None

        src_key = re.sub(r"[^a-z0-9]+", "", raw_hint.lower())
        best_entry: Optional[MangaEntry] = None

        def pick_best(cands: List[MangaEntry], min_score: float = 20.0) -> Optional[MangaEntry]:
            best_sc = 0.0
            best_it: Optional[MangaEntry] = None
            for it in cands:
                sc = self._match_title_score(clean_title, it.title)
                if sc > best_sc:
                    best_sc = sc
                    best_it = it
            return best_it if best_sc >= min_score else (cands[0] if (min_score <= 0 and cands) else None)

        if src_key == "mangadex":
            for lg in ([req_lang, "all"] if req_lang else ["it", "all"]):
                cands, _ = self.search_mangadex(clean_title, page=1, lang_override=lg)
                best_entry = pick_best(cands, 25.0)
                if best_entry:
                    break
        elif src_key == "mangaworldadult":
            cands, _ = self.search_mangaworldadult(clean_title, page=1)
            best_entry = pick_best(cands, 25.0)
        elif src_key == "mangaworld":
            cands, _ = self.search_mangaworld(clean_title, page=1)
            best_entry = pick_best(cands, 25.0)
        elif HAS_MULTI_SOURCES and multi_sources is not None and self.session:
            site_map = {s.lower(): s for s in multi_sources.ALL_LOCALIZED_SOURCES}
            if src_key in site_map:
                site_name = site_map[src_key]
                raw_items, _ = multi_sources.search_single_source(
                    self.session,
                    site_name,
                    clean_title,
                    page=1,
                    lang=("fr" if req_lang == "fr" else "en"),
                )
                cands = self._cache_remote_entries(raw_items)
                best_entry = pick_best(cands, 25.0)

        if best_entry:
            resolved = register_entry(best_entry)
            if resolved:
                return resolved

        # 3) Ultimo fallback: ricerca generale sui server attivi per titolo (es. CBZ senza <Notes>/<Web>)
        if src_key in ("", "locale", "sd"):
            cands, _ = self.catalog("all", clean_title, page=1, lang=req_lang or "it")
            best_entry = pick_best(cands, 45.0)
            if best_entry:
                return register_entry(best_entry)

        return None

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

    def begin_download_stream(self) -> None:
        with self._stream_lock:
            self._active_downloads += 1

    def end_download_stream(self) -> None:
        with self._stream_lock:
            self._active_downloads = max(0, self._active_downloads - 1)

    def has_active_downloads(self) -> bool:
        with self._stream_lock:
            return self._active_downloads > 0

    def _fetch_image_bytes(self, img_url: str, referer: str = "", timeout: int = 15) -> Optional[bytes]:
        if not (self.session and img_url):
            return None
        host = (urllib.parse.urlparse(img_url).netloc or "").lower()
        if "mangadex.org" in host or "mangadex.network" in host:
            # uploads.mangadex.org reindirizza a /edge/challenge con User-Agent browser/Referer finti
            headers: Dict[str, str] = {
                "User-Agent": "MangaDS-Store/1.0",
                "Accept": "image/jpeg,image/png,image/*,*/*;q=0.8",
            }
        else:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "Accept": "image/webp,image/png,image/jpeg,image/*,*/*;q=0.8",
            }
            if referer:
                headers["Referer"] = referer
        try:
            resp = self.session.get(img_url, headers=headers, timeout=timeout)
            if not getattr(resp, "ok", False) or not resp.content:
                return None
            resp_hdrs = getattr(resp, "headers", None) or {}
            ct = str(resp_hdrs.get("content-type") or "").lower()
            if "text/html" in ct:
                return None
            return resp.content
        except Exception:
            return None

    def get_cover(self, eid: str, small: bool = False) -> Optional[bytes]:
        w, h = (THUMB_W, THUMB_H) if small else (COVER_W, COVER_H)
        cache_key = f"{eid}_{w}x{h}"
        cache_file = self.covers_dir / f"{cache_key}.jpg"
        if cache_file.is_file():
            return cache_file.read_bytes()
        with self.lock:
            fail_ts = self._cover_fail_cache.get(cache_key, 0.0)
            if fail_ts and (time.monotonic() - fail_ts) < 60.0:
                return None
            e = self.items.get(eid)
        if not e:
            return None
        raw: Optional[bytes] = None
        if not e.cover_url and not e.cover_path and not e.cover_cbz and HAS_MULTI_SOURCES and multi_sources is not None and e.remote_url and self.session:
            try:
                ri = multi_sources.fetch_item_detail(self.session, e.source, e.remote_url)
                if ri and ri.cover_url:
                    with self.lock:
                        e.cover_url = ri.cover_url
                        if ri.genres and not e.genres:
                            e.genres = ri.genres
            except Exception:
                pass
        if e.cover_path and e.cover_path.is_file():
            raw = e.cover_path.read_bytes()
        elif e.cover_cbz and e.cover_cbz.is_file():
            raw = extract_first_image(e.cover_cbz)
        elif e.cover_url:
            raw = self._fetch_image_bytes(e.cover_url, referer=e.remote_url or "", timeout=12)
        if not raw:
            with self.lock:
                self._cover_fail_cache[cache_key] = time.monotonic()
            return None
        jpg = resize_cover_jpeg(raw, w, h, fast_mode=self.cloud_mode)
        if jpg:
            cache_file.write_bytes(jpg)
        else:
            with self.lock:
                self._cover_fail_cache[cache_key] = time.monotonic()
        return jpg

    def cancel_volume(self, vid: str) -> bool:
        with self.lock:
            job = self.jobs.get(vid)
            if not job:
                return False
            job.cancel_event.set()
            if job.state == "busy":
                job.msg = "Annullato"
            return True

    def warm_covers_async(self, entries: List[MangaEntry], limit: int = 6) -> None:
        if self.has_active_downloads():
            return
        max_warm = min(limit, 3) if self.cloud_mode else limit
        cands = [e.id for e in entries if e and e.has_cover() and e.source != "Locale"][:max_warm]
        if not cands:
            return

        def _worker() -> None:
            for eid in cands:
                if self.has_active_downloads():
                    break
                cf = self.covers_dir / f"{eid}_{COVER_W}x{COVER_H}.jpg"
                if cf.is_file():
                    continue
                if not self._cover_warm_sem.acquire(timeout=2):
                    break
                try:
                    self.get_cover(eid, small=False)
                except Exception:
                    pass
                finally:
                    self._cover_warm_sem.release()

        threading.Thread(target=_worker, daemon=True).start()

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
            if job.cancel_event.is_set():
                raise InterruptedError("Download annullato")
            chapters = v.chapter_refs if v.chapter_refs else [(v.remote_ref, v.label)]

            def fetch_ch_urls(cref: str) -> List[str]:
                if job.cancel_event.is_set():
                    raise InterruptedError("Download annullato")
                if v.source == "mangadex":
                    payload = self._md_get(f"https://api.mangadex.org/at-home/server/{cref}")
                    base = str(payload.get("baseUrl") or "").rstrip("/")
                    ch = payload.get("chapter") or {}
                    h = str(ch.get("hash") or "")
                    files_ds = ch.get("dataSaver") or []
                    if self.cloud_mode and files_ds:
                        return [f"{base}/data-saver/{h}/{f}" for f in files_ds]
                    files = ch.get("data") or []
                    return [f"{base}/data/{h}/{f}" for f in files]
                if v.source in ("mangaworld", "mangaworldadult") and self.mw_scraper:
                    return self.mw_scraper.fetch_chapter_pages(cref)
                if v.source.startswith("ms:") and HAS_MULTI_SOURCES and multi_sources is not None and self.session:
                    return multi_sources.fetch_chapter_pages(self.session, v.source[3:], cref)
                if v.source == "nhentai":
                    nh_data = self._nh_fetch_detail(cref)
                    if nh_data:
                        pages_raw = nh_data.get("pages") or []
                        pages_sorted = sorted(
                            (p for p in pages_raw if isinstance(p, dict) and p.get("path")),
                            key=lambda p: int(p.get("number", 0)),
                        )
                        return [f"{_NHENTAI_IMG_CDN}/{p['path'].lstrip('/')}" for p in pages_sorted]
                return []

            # 1) Raccogli la lista pagine dei capitoli (in parallelo dove non c'e' rate-limit stretto)
            ch_pages: List[Tuple[str, List[str]]] = []
            total_pages = 0
            if v.pages <= 0:
                job.total = max(1, len(chapters))
                job.done = 0
            if len(chapters) > 1 and v.source != "mangadex":
                idx_urls: Dict[int, List[str]] = {}
                with ThreadPoolExecutor(max_workers=min(4, len(chapters))) as idx_ex:
                    fut_map = {idx_ex.submit(fetch_ch_urls, cref): ci for ci, (cref, _cn) in enumerate(chapters)}
                    done_idx = 0
                    for fut in as_completed(fut_map):
                        if job.cancel_event.is_set():
                            raise InterruptedError("Download annullato")
                        ci = fut_map[fut]
                        idx_urls[ci] = fut.result()
                        done_idx += 1
                        if v.pages <= 0:
                            job.done = done_idx
                        job.msg = f"Indice cap. {done_idx}/{len(chapters)}..."
                for ci, (cref, _cname) in enumerate(chapters):
                    urls = idx_urls.get(ci) or []
                    if urls:
                        ch_pages.append((cref, urls))
                        total_pages += len(urls)
            else:
                for ci, (cref, _cname) in enumerate(chapters):
                    if job.cancel_event.is_set():
                        raise InterruptedError("Download annullato")
                    job.msg = f"Indice cap. {ci + 1}/{len(chapters)}..."
                    urls = fetch_ch_urls(cref)
                    if v.pages <= 0:
                        job.done = ci + 1
                    if urls:
                        ch_pages.append((cref, urls))
                        total_pages += len(urls)
            if not ch_pages or total_pages == 0:
                raise RuntimeError("Nessuna pagina trovata")
            job.total = max(1, total_pages)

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
                cov_ref = v.referer or (meta.remote_url if meta else "")
                for cu in expanded:
                    raw_cov = self._fetch_image_bytes(cu, referer=cov_ref, timeout=12)
                    if raw_cov:
                        cov_items = prepare_page_images(
                            raw_cov,
                            max_width=max_w,
                            quality=qual,
                            max_strip_height=0,
                            fast_mode=self.cloud_mode,
                        )
                        if cov_items:
                            cover_ext, cover_bytes, cover_w, cover_h = cov_items[0]
                            break

            job.total = total_pages
            job.done = 0
            page_num = 1
            page_records: List[Dict[str, Any]] = []

            # 3) Finestra scorrevole su un solo pool di worker per azzerare i tempi morti tra capitoli
            flat_tasks: List[Tuple[int, str, str, Dict[str, str]]] = []
            for ci, (cref, urls) in enumerate(ch_pages):
                headers = (
                    {"Referer": cref}
                    if (v.source in ("mangaworld", "mangaworldadult") or v.source.startswith("ms:"))
                    else ({"Referer": "https://nhentai.net/"} if v.source == "nhentai" else {})
                )
                for u in urls:
                    flat_tasks.append((ci, cref, u, headers))

            def dl_one(
                idx: int,
                ci: int,
                url: str,
                ref: str,
                hdr: Dict[str, str],
            ) -> Tuple[int, int, List[Tuple[str, bytes, int, int]]]:
                if job.cancel_event.is_set():
                    raise InterruptedError("Download annullato")
                if v.source in ("mangaworld", "mangaworldadult") and self.mw_scraper:
                    raw = self.mw_scraper.download_bytes(url, referer=ref, cancel_event=job.cancel_event)
                else:
                    r = self.session.get(url, headers=hdr, timeout=25)
                    r.raise_for_status()
                    raw = r.content
                if job.cancel_event.is_set():
                    raise InterruptedError("Download annullato")
                prepared = prepare_page_images(
                    raw,
                    max_width=max_w,
                    quality=qual,
                    fast_mode=self.cloud_mode,
                )
                return idx, ci, prepared

            window = max(workers * 2, 6)
            next_submit = 0
            next_write = 0
            ready_buf: Dict[int, List[Tuple[str, bytes, int, int]]] = {}
            inflight: Dict[Any, int] = {}

            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
                if cover_bytes:
                    zf.writestr(f"0000_cover{cover_ext}", cover_bytes)
                    page_records.append(
                        {"is_cover": True, "w": cover_w, "h": cover_h, "size": len(cover_bytes)}
                    )
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    while next_write < len(flat_tasks):
                        if job.cancel_event.is_set():
                            raise InterruptedError("Download annullato")
                        while next_submit < len(flat_tasks) and (next_submit - next_write) < window and len(inflight) < window:
                            ci_t, cref_t, u_t, hdr_t = flat_tasks[next_submit]
                            fut = ex.submit(dl_one, next_submit, ci_t, u_t, cref_t, hdr_t)
                            inflight[fut] = next_submit
                            next_submit += 1
                        done_set, _ = wait_futures(inflight.keys(), timeout=0.5, return_when=FIRST_COMPLETED)
                        if not done_set:
                            continue
                        for fut in done_set:
                            inflight.pop(fut, None)
                            idx_r, ci_r, prepared = fut.result()
                            ready_buf[idx_r] = prepared
                            job.done += 1
                            job.msg = f"PC: {job.done}/{job.total} pag. (cap.{ci_r + 1}/{len(ch_pages)})"
                        while next_write in ready_buf:
                            for ext, opt, pw, ph in ready_buf.pop(next_write):
                                zf.writestr(f"{page_num:04d}{ext}", opt)
                                page_records.append(
                                    {"is_cover": False, "w": pw, "h": ph, "size": len(opt)}
                                )
                                page_num += 1
                            next_write += 1

                ci_xml = build_comic_info_xml(meta, v, page_records, has_cover=bool(cover_bytes))
                zf.writestr("ComicInfo.xml", ci_xml)
            tmp.replace(out_path)
            job.path = out_path
            job.size = out_path.stat().st_size
            job.folder = v.folder
            job.filename = v.filename
            job.state = "ready"
            job.msg = "Pronto"
            if self.cloud_mode:
                _trim_cache_files(self.cbz_cache_dir, max_bytes=120 * 1024 * 1024, keep_path=out_path)
                _trim_cache_files(self.covers_dir, max_bytes=25 * 1024 * 1024)
        except Exception as exc:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
            job.state = "error"
            job.msg = str(exc)[:120]
            if job.cancel_event.is_set():
                with self.lock:
                    if self.jobs.get(v.id) is job:
                        self.jobs.pop(v.id, None)
        finally:
            if acquired:
                self.prep_sem.release()


class StoreHTTPServer(ThreadingHTTPServer):
    """Server HTTP con bind esclusivo su Windows e reuse standard su container Linux."""

    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True
    request_queue_size = 64
    block_on_close = False

    def server_bind(self) -> None:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()


def _trim_cache_files(folder: Path, max_bytes: int, keep_path: Optional[Path] = None) -> None:
    try:
        files = [(p.stat().st_mtime, p.stat().st_size, p) for p in folder.iterdir() if p.is_file()]
    except OSError:
        return
    total = sum(sz for _, sz, _ in files)
    if total <= max_bytes:
        return
    files.sort(key=lambda t: t[0])
    for _mt, sz, p in files:
        if total <= max_bytes:
            break
        if keep_path is not None and p == keep_path:
            continue
        try:
            p.unlink(missing_ok=True)
            total -= sz
        except OSError:
            pass


def _parse_adult_override(argv: List[str]) -> Optional[bool]:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--show-adult", "--adult", dest="show_adult", action="store_true")
    parser.add_argument("--hide-adult", "--no-adult", dest="hide_adult", action="store_true")
    ns, _ = parser.parse_known_args(argv)
    if ns.hide_adult:
        return False
    if ns.show_adult:
        return True
    env_val = (os.environ.get("MANGADS_ENABLE_MANGAWORLDADULT") or "").strip().lower()
    if env_val in ("0", "false", "no", "off"):
        return False
    if env_val in ("1", "true", "yes", "on"):
        return True
    return None


BACKEND: Optional[StoreBackend] = None


def main() -> None:
    global BACKEND
    cfg = load_config()
    adult_override = _parse_adult_override(sys.argv[1:])
    port = int(cfg["port"])
    disc_port = int(cfg["discovery_port"])
    BACKEND = StoreBackend(cfg, adult_override=adult_override)
    StoreHandler.backend = BACKEND

    cloud = is_cloud_mode()
    if not cloud:
        threading.Thread(target=run_discovery, args=(port, disc_port), daemon=True).start()
    ip = get_lan_ip()
    mwa_on = bool(BACKEND.cfg.get("enable_mangaworldadult", True))
    print("=" * 56)
    print("  MangaDS Store Server attivo!")
    if cloud:
        print(f"  Modalita Cloud: ON (porta {port}, workers={BACKEND.cfg.get('download_workers', 2)})")
    else:
        print(f"  Indirizzo 3DS : {ip}:{port}")
        print(f"  Pagina web PC : http://{ip}:{port}/")
        print(f"  Discovery UDP : porta {disc_port}")
    print(f"  Password Store: {'attiva' if BACKEND.expected_password() else 'nessuna (accesso libero)'}")
    print(f"  Store Extra   : nHentai=attivo | MangaAdult={'visibile' if mwa_on else 'nascosto'}")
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

    handler_cls = make_store_handler(BACKEND)
    try:
        srv = StoreHTTPServer(("0.0.0.0", port), handler_cls)
    except OSError as exc:
        print(f"\n[ERRORE] Impossibile aprire la porta {port}: {exc}")
        print("[INFO] Chiudi eventuali altre finestre/istanze di MangaDS_Store.exe gia' aperte e riprova.")
        sys.exit(1)
    threading.Thread(target=BACKEND.prewarm_default_catalogs, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[STOP] Chiusura server.")
        srv.server_close()


if __name__ == "__main__":
    main()
