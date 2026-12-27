# -*- coding: utf-8 -*-
"""Resolver DNS-over-HTTPS (Cloudflare 1.1.1.1 / Google 8.8.8.8) per aggirare i blocchi DNS ISP su MangaDex e nHentai."""

from __future__ import annotations

import ipaddress
import socket
import threading
import time
from typing import Dict, List, Optional, Tuple

import requests

DOH_ENDPOINTS = (
    "https://1.1.1.1/dns-query",
    "https://8.8.8.8/dns-query",
)

DOH_BYPASS_DOMAINS = (
    "mangadex.org",
    "mangadex.network",
    "nhentai.net",
    "i.nhentai.net",
    "t.nhentai.net",
)

_ORIG_GETADDRINFO = socket.getaddrinfo
_LOCK = threading.Lock()
_ENABLED = False
_CACHE: Dict[str, Tuple[float, List[str]]] = {}
_DOH_SESSION = requests.Session()
_DOH_SESSION.headers.update({"Accept": "application/dns-json"})


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _should_use_doh(host: str) -> bool:
    if not _ENABLED or not host:
        return False
    h = host.strip().lower().rstrip(".")
    if _is_ip_literal(h):
        return False
    return any(h == d or h.endswith("." + d) for d in DOH_BYPASS_DOMAINS)


def resolve_a_doh(host: str, timeout: float = 5.0) -> List[str]:
    """Risolve record IPv4 (A) via DoH usando IP numerici diretti (niente DNS di sistema)."""
    key = host.strip().lower().rstrip(".")
    now = time.monotonic()

    with _LOCK:
        cached = _CACHE.get(key)
        if cached and cached[0] > now:
            return list(cached[1])

    ips: List[str] = []
    ttl = 300.0
    for endpoint in DOH_ENDPOINTS:
        try:
            resp = _DOH_SESSION.get(
                endpoint,
                params={"name": key, "type": "A"},
                timeout=timeout,
            )
            if resp.status_code != 200:
                continue
            payload = resp.json()
            answers = payload.get("Answer") or []
            found: List[str] = []
            min_ttl: Optional[float] = None
            for ans in answers:
                if ans.get("type") == 1 and ans.get("data"):
                    found.append(str(ans["data"]))
                    ans_ttl = float(ans.get("TTL", 300))
                    min_ttl = ans_ttl if min_ttl is None else min(min_ttl, ans_ttl)
            if found:
                ips = found
                if min_ttl is not None:
                    ttl = max(30.0, min(min_ttl, 3600.0))
                break
        except Exception:
            continue

    if ips:
        with _LOCK:
            _CACHE[key] = (now + ttl, list(ips))
    return ips


def _doh_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    if isinstance(host, bytes):
        host_str = host.decode("idna", errors="ignore")
    else:
        host_str = str(host or "")

    if _should_use_doh(host_str) and family in (0, socket.AF_UNSPEC, socket.AF_INET):
        ips = resolve_a_doh(host_str)
        if ips:
            results = []
            for ip in ips:
                try:
                    results.extend(_ORIG_GETADDRINFO(ip, port, socket.AF_INET, type, proto, flags))
                except socket.gaierror:
                    continue
            if results:
                return results

    return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)


def set_doh_enabled(enabled: bool) -> None:
    """Abilita o disabilita la patch selettiva DoH per i domini MangaDex e nHentai."""
    global _ENABLED
    with _LOCK:
        _ENABLED = bool(enabled)
        if _ENABLED and socket.getaddrinfo is not _doh_getaddrinfo:
            socket.getaddrinfo = _doh_getaddrinfo
        elif not _ENABLED and socket.getaddrinfo is _doh_getaddrinfo:
            socket.getaddrinfo = _ORIG_GETADDRINFO
