# -*- coding: utf-8 -*-
"""Transport HTTP e Discovery UDP per MangaDS Store Server."""

from __future__ import annotations

import html as html_lib
import socket
import time
import urllib.parse
import zlib
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler
from typing import Any, Dict, List, Optional, Tuple, Type, Union

from store_common import MangaEntry, UpstreamBusyError, clean_field, get_lan_ip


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
            f"rating={clean_field(e.rating, 16)}",
            f"cover={1 if e.has_cover() else 0}",
            "@END",
        ]
    )


class StoreHandler(BaseHTTPRequestHandler):
    backend: Any = None
    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        super().setup()
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
        except OSError:
            pass

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[HTTP] {self.client_address[0]} {fmt % args}")

    def handle(self) -> None:
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError, TimeoutError):
            print(f"[HTTP] {self.client_address[0]} connessione chiusa dal client")

    def _should_keep_alive(self) -> bool:
        raw = (self.headers.get("Connection") or "").lower()
        tokens = {t.strip() for t in raw.split(",") if t.strip()}
        if "close" in tokens:
            return False
        if self.request_version == "HTTP/1.0":
            return "keep-alive" in tokens
        return True

    def _apply_conn_header(self, force_close: bool = False) -> None:
        keep = (not force_close) and self._should_keep_alive()
        self.close_connection = not keep
        self.send_header("Connection", "keep-alive" if keep else "close")

    def _accepts_gzip(self) -> bool:
        ae = (self.headers.get("Accept-Encoding") or "").lower()
        return "gzip" in ae

    @staticmethod
    def _parse_range_header(range_hdr: str, total_size: int) -> Optional[Union[Tuple[int, int], str]]:
        if not range_hdr or total_size <= 0:
            return None
        spec = range_hdr.strip()
        if not spec.lower().startswith("bytes="):
            return None
        val = spec[6:].strip()
        if not val or "," in val or "-" not in val:
            return None
        s_part, e_part = val.split("-", 1)
        s_part = s_part.strip()
        e_part = e_part.strip()
        if not s_part:
            if not e_part.isdigit():
                return None
            suffix = int(e_part)
            if suffix <= 0:
                return "unsatisfiable"
            start = max(0, total_size - suffix)
            return start, total_size - 1
        if not s_part.isdigit():
            return None
        start = int(s_part)
        if start >= total_size:
            return "unsatisfiable"
        if not e_part:
            return start, total_size - 1
        if not e_part.isdigit():
            return None
        end = min(int(e_part), total_size - 1)
        if start > end:
            return "unsatisfiable"
        return start, end

    def _send_text(
        self,
        text: str,
        code: int = 200,
        ctype: str = "text/plain; charset=utf-8",
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        data = text.encode("utf-8")
        gzipped = False
        if len(data) >= 512 and self._accepts_gzip():
            gz = zlib.compress(data, level=4, wbits=31)
            if len(gz) < len(data):
                data = gz
                gzipped = True
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if gzipped:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        if extra_headers:
            for hk, hv in extra_headers.items():
                self.send_header(hk, hv)
        self._apply_conn_header()
        self.end_headers()
        self.wfile.write(data)

    def _extract_password(self, qs: Dict[str, List[str]]) -> Tuple[str, bool]:
        """Estrae la password da header X-Store-Password, query ?pw= o cookie mangads_pw."""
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
        backend = self.backend
        assert backend is not None
        if not backend.expected_password():
            return True
        pw, _ = self._extract_password(qs)
        if backend.check_password(pw):
            return True
        self._send_text(
            "ERR Password richiesta\n",
            401,
            extra_headers={"WWW-Authenticate": "X-Store-Password", "X-Store-Auth": "1"},
        )
        return False

    def _send_item_detail(self, e: MangaEntry) -> None:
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
                    f"chapters={v.chapters}",
                    "@END",
                ]
            )
        self._send_text("\n".join(lines) + "\n")

    @staticmethod
    def _sources_headers(backend: StoreBackend) -> Dict[str, str]:
        active = backend.active_sources()
        extra_active = backend.extra_sources() if hasattr(backend, "extra_sources") else [("nhentai", "nHentai")]
        return {
            "X-Store-Sources": ",".join(f"{sid}:{lbl}" for sid, lbl in active),
            "X-Store-Extra-Sources": ",".join(f"{sid}:{lbl}" for sid, lbl in extra_active),
        }

    def do_GET(self) -> None:
        backend = self.backend
        assert backend is not None
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        auth_required = bool(backend.expected_password())

        if path == "/ping":
            with backend.lock:
                n = len(backend.local_ids)
            active = backend.active_sources()
            sources_spec = ",".join(f"{sid}:{lbl}" for sid, lbl in active)
            extra_active = backend.extra_sources() if hasattr(backend, "extra_sources") else [("nhentai", "nHentai")]
            extra_spec = ",".join(f"{sid}:{lbl}" for sid, lbl in extra_active)
            self._send_text(
                f"OK\nMANGADS_STORE 1\n{n}\nauth={1 if auth_required else 0}\n"
                f"sources={sources_spec}\nextra_sources={extra_spec}\n",
                200,
                extra_headers={"X-Store-Auth": "1" if auth_required else "0"},
            )
            return

        if path == "/rescan":
            if not self._require_auth(qs):
                return
            n = backend.rescan_local(reload_config=True)
            self._send_text(f"OK {n}\n")
            return

        if path == "/add_url":
            if not self._require_auth(qs):
                return
            url = (qs.get("url") or [""])[0]
            ok, msg = backend.add_pinned_url(url)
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
            raw_genres = (qs.get("genres") or [""])[0]
            genres_list = [g.strip() for g in raw_genres.split(",") if g.strip()] if raw_genres else []
            try:
                min_rating = max(0.0, float((qs.get("min_rating") or ["0"])[0]))
            except ValueError:
                min_rating = 0.0
            try:
                max_rating = max(0.0, float((qs.get("max_rating") or ["0"])[0]))
            except ValueError:
                max_rating = 0.0
            sort_by = (qs.get("sort") or [""])[0].strip().lower()
            try:
                page = max(1, int((qs.get("page") or ["1"])[0]))
            except ValueError:
                page = 1
            try:
                entries, has_next = backend.catalog(
                    src,
                    q,
                    page=page,
                    lang=req_lang,
                    genres=genres_list,
                    min_rating=min_rating,
                    max_rating=max_rating,
                    sort_by=sort_by,
                )
            except UpstreamBusyError as exc:
                self._send_text(
                    f"ERR {clean_field(str(exc), 120)}\n",
                    503,
                    extra_headers=self._sources_headers(backend),
                )
                return
            lines = [f"OK {len(entries)} {page} {1 if has_next else 0}"]
            for e in entries:
                lines.append(format_item(e))
            if src != "local" and entries and not getattr(backend, "cloud_mode", False):
                backend.warm_covers_async(entries, limit=2)
            self._send_text("\n".join(lines) + "\n", 200, extra_headers=self._sources_headers(backend))
            return

        if path == "/suggest":
            if not self._require_auth(qs):
                return
            src = (qs.get("src") or ["all"])[0]
            q = (qs.get("q") or [""])[0]
            req_lang = (qs.get("lang") or [None])[0]
            sugs = backend.suggest(src, q, lang=req_lang)
            lines = [f"OK {len(sugs)}"]
            for s in sugs:
                lines.append(clean_field(s, 40))
            self._send_text("\n".join(lines) + "\n")
            return

        if path.startswith("/item/"):
            if not self._require_auth(qs):
                return
            eid = path[len("/item/"):].strip("/")
            e = backend.get_item(eid)
            if not e:
                self._send_text("ERR Non trovato\n", 404)
                return
            self._send_item_detail(e)
            return

        if path == "/resolve_sd":
            if not self._require_auth(qs):
                return
            web = (qs.get("web") or [""])[0]
            src_hint = (qs.get("src") or [""])[0]
            title = (qs.get("title") or [""])[0]
            req_lang = (qs.get("lang") or [""])[0]
            e = backend.resolve_sd_item(web=web, src_hint=src_hint, title=title, lang=req_lang)
            if not e:
                self._send_text("ERR Sorgente o volumi non trovati\n", 404)
                return
            self._send_item_detail(e)
            return

        if path.startswith("/cover/"):
            if not self._require_auth(qs):
                return
            eid = path[len("/cover/"):].strip("/")
            small = (qs.get("small") or ["0"])[0] == "1"
            jpg = backend.get_cover(eid, small=small)
            if not jpg:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self._apply_conn_header()
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(jpg)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self._apply_conn_header()
            self.end_headers()
            self.wfile.write(jpg)
            return

        if path.startswith("/cancel/"):
            if not self._require_auth(qs):
                return
            vid = path[len("/cancel/"):].strip("/")
            backend.cancel_volume(vid)
            self._send_text("OK\n")
            return

        if path.startswith("/prepare/"):
            if not self._require_auth(qs):
                return
            vid = path[len("/prepare/"):].strip("/")
            job = backend.prepare_volume(vid)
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
            job = backend.prepare_volume(vid)
            if job.state != "ready" or not job.path or not job.path.is_file():
                self._send_text(f"ERR {clean_field(job.msg or 'File non pronto', 120)}\n", 409)
                return
            size = job.path.stat().st_size
            range_res = self._parse_range_header(self.headers.get("Range") or "", size)
            if range_res == "unsatisfiable":
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.send_header("Accept-Ranges", "bytes")
                self._apply_conn_header()
                self.end_headers()
                return
            if isinstance(range_res, tuple):
                start, end = range_res
                length = end - start + 1
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                start = 0
                length = size
                self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.send_header("X-Folder", urllib.parse.quote(job.folder))
            self.send_header("X-Filename", urllib.parse.quote(job.filename))
            self._apply_conn_header()
            self.end_headers()
            if hasattr(backend, "begin_download_stream"):
                backend.begin_download_stream()
            try:
                remaining = length
                with job.path.open("rb") as f:
                    if start > 0:
                        f.seek(start)
                    while remaining > 0:
                        chunk = f.read(min(524288, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                self.close_connection = True
            finally:
                if hasattr(backend, "end_download_stream"):
                    backend.end_download_stream()
            return

        if path == "/":
            pw_val, pw_supplied = self._extract_password(qs)
            extra_hdrs: Dict[str, str] = {}
            if auth_required:
                if not backend.check_password(pw_val):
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

            with backend.lock:
                local_list = [backend.items[i] for i in backend.local_ids if i in backend.items]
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
<p>IP per il 3DS: <b>{get_lan_ip()}:{backend.cfg['port']}</b> · Autenticazione: <b>{auth_badge}</b></p>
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


def make_store_handler(backend: Any) -> Type[StoreHandler]:
    """Crea una sottoclasse di StoreHandler legata allo specifico StoreBackend."""
    return type("BoundStoreHandler", (StoreHandler,), {"backend": backend})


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
