"""The copy engine: polite multi-threaded crawl, then a link-rewriting pass over HTML and CSS."""
from __future__ import annotations

import codecs
import gzip
import json
import os
import re
import threading
import time
import zlib
from collections import deque
from dataclasses import asdict, dataclass
from email.message import Message
from pathlib import Path
from typing import Callable
from urllib import robotparser
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import __version__
from .links import NONE, PAGE, RES, css_links, html_links, rewrite_css, rewrite_html
from .report import write_open_page, write_report
from .urls import Scope, compile_patterns, local_path_for, normalize, relative_link, short_hash

DEFAULT_UA = f"Mozilla/5.0 (compatible; GhostCopy/{__version__}; offline website copier)"
HTML_TYPES = ("text/html", "application/xhtml+xml")
CSS_TYPES = ("text/css",)
STATE_VERSION = 1


@dataclass
class Settings:
    url: str
    output_dir: str
    project: str = ""
    max_depth: int = 5            # 0 = no limit
    max_pages: int = 500          # 0 = no limit
    max_total_mb: float = 500     # 0 = no limit
    max_file_mb: float = 50       # 0 = no limit
    delay: float = 0.5            # seconds between requests to the same host
    concurrency: int = 2
    timeout: float = 20
    retries: int = 2
    user_agent: str = DEFAULT_UA
    respect_robots: bool = True
    external_resources: bool = True
    subdomains: bool = False
    stay_under_path: bool = False
    include: str = ""
    exclude: str = ""
    resume: bool = True

    @staticmethod
    def from_dict(d: dict) -> "Settings":
        known = {k: d[k] for k in Settings.__dataclass_fields__ if k in d}
        s = Settings(**known)
        s.validate()
        return s

    def validate(self) -> None:
        n = normalize(self.url if "://" in self.url else "https://" + self.url)
        if not n:
            raise ValueError("La URL no es válida (usa http:// o https://).")
        self.url = n
        if not self.project:
            self.project = re.sub(r"[^A-Za-z0-9._-]+", "_", urlsplit(n).netloc) or "copia"
        self.project = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", self.project).strip(" .") or "copia"
        self.max_depth = max(0, int(self.max_depth))
        self.max_pages = max(0, int(self.max_pages))
        self.max_total_mb = max(0.0, float(self.max_total_mb))
        self.max_file_mb = max(0.0, float(self.max_file_mb))
        self.delay = min(60.0, max(0.0, float(self.delay)))
        self.concurrency = min(16, max(1, int(self.concurrency)))
        self.timeout = min(300.0, max(2.0, float(self.timeout)))
        self.retries = min(10, max(0, int(self.retries)))
        self.user_agent = (self.user_agent or DEFAULT_UA).strip()[:300]
        compile_patterns(self.include)  # raises re.error on a bad regex
        compile_patterns(self.exclude)


@dataclass
class Record:
    url: str
    kind: str
    depth: int
    referrer: str = ""
    status: str = "queued"     # queued | ok | error | skipped | redirect
    http: int = 0
    ctype: str = ""
    local: str = ""
    size: int = 0
    reason: str = ""
    final: str = ""            # for redirects: where it ended up
    charset: str = ""          # text encoding of HTML/CSS


class _NoRedirect(HTTPRedirectHandler):
    """We follow redirects ourselves so every hop is checked against scope and robots."""

    def redirect_request(self, *a, **k):
        return None


class FetchError(Exception):
    def __init__(self, reason: str, http: int = 0, retry: bool = False, retry_after: float = 0):
        super().__init__(reason)
        self.reason, self.http, self.retry, self.retry_after = reason, http, retry, retry_after


class Copier:
    def __init__(self, settings: Settings, log: Callable[[str, str], None] | None = None):
        settings.validate()
        self.s = settings
        self.root = Path(settings.output_dir).expanduser().resolve() / settings.project
        self.web = self.root / "web"
        self.meta = self.root / ".ghostcopy"
        self.raw_dir = self.meta / "raw"
        self.scope = Scope(settings.url, subdomains=settings.subdomains,
                           external_resources=settings.external_resources,
                           include=compile_patterns(settings.include),
                           exclude=compile_patterns(settings.exclude),
                           stay_under_path=settings.stay_under_path)
        self._log_cb = log
        self.records: dict[str, Record] = {}
        self.queue: deque[str] = deque()
        self.used_paths: dict[str, str] = {}      # lower-case local path -> url
        self.lock = threading.RLock()
        self.cv = threading.Condition(self.lock)
        self.stop_event = threading.Event()
        self.in_flight: dict[str, float] = {}
        self.host_next: dict[str, float] = {}
        self.host_delay: dict[str, float] = {}
        self.robots: dict[str, robotparser.RobotFileParser | None] = {}
        self.robots_lock = threading.Lock()
        self.pages_done = 0
        self.bytes_done = 0
        self.phase = "preparado"
        self.started = 0.0
        self.finished = 0.0
        self.recent: deque[dict] = deque(maxlen=300)
        self.opener = build_opener(_NoRedirect)
        self._last_save = 0.0

    # ------------------------------------------------------------ logging / state
    def log(self, level: str, msg: str) -> None:
        entry = {"t": time.time(), "level": level, "msg": msg}
        with self.lock:
            self.recent.append(entry)
        if self._log_cb:
            self._log_cb(level, msg)

    def snapshot(self) -> dict:
        with self.lock:
            counts = {"ok": 0, "error": 0, "skipped": 0, "queued": 0, "redirect": 0}
            for r in self.records.values():
                counts[r.status] = counts.get(r.status, 0) + 1
            done = counts["ok"] + counts["error"] + counts["skipped"] + counts["redirect"]
            total = done + len(self.queue) + len(self.in_flight)
            elapsed = (self.finished or time.time()) - self.started if self.started else 0
            return {
                "phase": self.phase,
                "project": self.s.project,
                "root": str(self.root),
                "start_url": self.s.url,
                "counts": counts,
                "queue": len(self.queue),
                "in_flight": list(self.in_flight.keys())[:16],
                "pages": self.pages_done,
                "bytes": self.bytes_done,
                "elapsed": round(elapsed, 1),
                "progress": round(done / total, 4) if total else 0,
                "log": list(self.recent)[-120:],
                "errors": [asdict(r) for r in self.records.values() if r.status == "error"][-200:],
            }

    def _state_path(self) -> Path:
        return self.meta / "state.json"

    def save_state(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self._last_save < 5:
            return
        self._last_save = now
        with self.lock:
            data = {
                "version": STATE_VERSION,
                "tool": __version__,
                "settings": asdict(self.s),
                "records": [asdict(r) for r in self.records.values()],
                "queue": list(self.queue) + list(self.in_flight.keys()),
            }
        self.meta.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._state_path())

    def _load_state(self) -> bool:
        p = self._state_path()
        if not (self.s.resume and p.exists()):
            return False
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.log("warn", "No se pudo leer el estado anterior; se empieza de cero.")
            return False
        if data.get("version") != STATE_VERSION or data.get("settings", {}).get("url") != self.s.url:
            self.log("warn", "El estado guardado es de otra URL o versión; se empieza de cero.")
            return False
        requeue = []
        for rd in data.get("records", []):
            r = Record(**rd)
            if r.status == "ok" and not self._stored_file(r).exists():
                r.status = "queued"
            if r.status == "error" and (r.http == 0 or r.http >= 500 or r.http == 429):
                r.status = "queued"  # transient failures get another try
            if r.status == "skipped" and r.reason.startswith("límite"):
                r.status = "queued"  # limits may have been raised
            self.records[r.url] = r
            if r.status == "ok":
                if r.local:
                    self.used_paths[r.local.lower()] = r.url
                self.bytes_done += r.size
                if r.ctype in HTML_TYPES:
                    self.pages_done += 1
            elif r.status == "queued":
                requeue.append(r.url)
        seen = set()
        for u in list(data.get("queue", [])) + requeue:
            if u in self.records and self.records[u].status == "queued" and u not in seen:
                seen.add(u)
                self.queue.append(u)
        ok = sum(1 for r in self.records.values() if r.status == "ok")
        self.log("info", f"Reanudando: {ok} archivos ya descargados, {len(self.queue)} pendientes.")
        return True

    def _stored_file(self, r: Record) -> Path:
        if r.ctype in HTML_TYPES or r.ctype in CSS_TYPES:
            return self.raw_dir / (short_hash(r.url, 16) + ".bin")
        return self.web / r.local

    # ------------------------------------------------------------ queueing
    def _enqueue(self, url: str, kind: str, depth: int, referrer: str) -> None:
        """Called with the lock held."""
        if url in self.records:
            return
        twin = _index_twin(url)
        if twin and twin in self.records:
            # "/dir/" and "/dir/index.html" are the same document: keep one copy.
            self.records[url] = Record(url=url, kind=kind, depth=depth, referrer=referrer, status="redirect",
                                       final=twin, reason=f"mismo documento que {twin}")
            return
        if kind == PAGE:
            reason = self.scope.page_reason(url)
            if reason is None and self.s.max_depth and depth > self.s.max_depth:
                reason = "profundidad máxima"
        else:
            reason = self.scope.resource_reason(url)
        rec = Record(url=url, kind=kind, depth=depth, referrer=referrer)
        self.records[url] = rec
        if reason:
            rec.status, rec.reason = "skipped", reason
            return
        self.queue.append(url)
        self.cv.notify()

    # ------------------------------------------------------------ robots / politeness
    def _robots_for(self, url: str) -> robotparser.RobotFileParser | None:
        parts = urlsplit(url)
        key = f"{parts.scheme}://{parts.netloc}"
        with self.robots_lock:
            if key in self.robots:
                return self.robots[key]
            rp = robotparser.RobotFileParser()
            try:
                try:
                    body, _final, _ct, _st = self._http_get(key + "/robots.txt", limit=512 * 1024, polite=False)
                except FetchError as e:
                    target = normalize(e.reason, key + "/robots.txt") if 300 <= e.http < 400 else None
                    if not target:
                        raise
                    body, _final, _ct, _st = self._http_get(target, limit=512 * 1024, polite=False)
                rp.parse(body.decode("utf-8", "replace").splitlines())
                cd = rp.crawl_delay(self.s.user_agent)
                if cd:
                    self.host_delay[parts.netloc] = min(30.0, float(cd))
                    self.log("info", f"robots.txt de {parts.netloc} pide {cd}s entre peticiones.")
            except FetchError as e:
                if e.http in (401, 403):
                    rp.disallow_all = True
                else:
                    rp.allow_all = True
            self.robots[key] = rp
            return rp

    def _allowed_by_robots(self, url: str) -> bool:
        if not self.s.respect_robots:
            return True
        rp = self._robots_for(url)
        return rp is None or rp.can_fetch(self.s.user_agent, url)

    def _wait_turn(self, url: str) -> None:
        host = urlsplit(url).netloc
        delay = max(self.s.delay, self.host_delay.get(host, 0))
        while True:
            with self.lock:
                now = time.time()
                nxt = self.host_next.get(host, 0)
                if now >= nxt:
                    self.host_next[host] = now + delay
                    return
                wait = nxt - now
            if self.stop_event.wait(min(wait, 0.5)):
                return

    # ------------------------------------------------------------ HTTP
    def _http_get(self, url: str, limit: int | None = None, polite: bool = True) -> tuple[bytes, str, str, int]:
        """One request, no redirects. Returns (body, url, content-type, status). Redirects raise FetchError
        with http 3xx and the target in reason."""
        if polite:
            self._wait_turn(url)
        req = Request(url, headers={
            "User-Agent": self.s.user_agent,
            "Accept": "text/html,application/xhtml+xml,text/css,*/*;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        })
        try:
            resp = self.opener.open(req, timeout=self.s.timeout)
        except HTTPError as e:
            e.close()
            if e.code in (301, 302, 303, 307, 308):
                loc = e.headers.get("Location", "")
                raise FetchError(loc, http=e.code)
            retry_after = 0.0
            if e.code in (429, 503):
                try:
                    retry_after = min(120.0, float(e.headers.get("Retry-After", "0")))
                except ValueError:
                    retry_after = 10.0
            raise FetchError(f"HTTP {e.code} {e.reason}", http=e.code,
                             retry=e.code >= 500 or e.code == 429, retry_after=retry_after)
        except (URLError, TimeoutError, ConnectionError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise FetchError(f"Error de red: {reason}", retry=True)
        with resp:
            status = resp.status
            ctype = (resp.headers.get("Content-Type") or "").strip()
            length = resp.headers.get("Content-Length")
            if limit and length and length.isdigit() and int(length) > limit:
                raise FetchError(f"archivo demasiado grande ({int(length) // 1024} KB)")
            chunks, total = [], 0
            while True:
                if self.stop_event.is_set():
                    raise FetchError("detenido")
                try:
                    chunk = resp.read(65536)
                except (TimeoutError, OSError) as e:
                    raise FetchError(f"Error de red al leer: {e}", retry=True)
                if not chunk:
                    break
                total += len(chunk)
                if limit and total > limit:
                    raise FetchError(f"archivo demasiado grande (> {limit // 1024} KB)")
                chunks.append(chunk)
            body = b"".join(chunks)
            enc = (resp.headers.get("Content-Encoding") or "").lower()
        try:
            if enc == "gzip":
                body = gzip.decompress(body)
            elif enc == "deflate":
                try:
                    body = zlib.decompress(body)
                except zlib.error:
                    body = zlib.decompress(body, -zlib.MAX_WBITS)
        except (OSError, zlib.error, EOFError) as e:
            raise FetchError(f"respuesta comprimida corrupta: {e}", retry=True)
        if limit and len(body) > limit:
            raise FetchError(f"archivo demasiado grande (> {limit // 1024} KB)")
        return body, url, ctype, status

    def _fetch(self, url: str) -> tuple[bytes, str, str]:
        limit = int(self.s.max_file_mb * 1024 * 1024) or None
        attempt = 0
        while True:
            try:
                body, final, ctype, _ = self._http_get(url, limit=limit)
                return body, final, ctype
            except FetchError as e:
                if 300 <= e.http < 400:
                    raise
                if not e.retry or attempt >= self.s.retries or self.stop_event.is_set():
                    raise
                attempt += 1
                wait = e.retry_after or (1.5 * attempt)
                self.log("warn", f"Reintento {attempt}/{self.s.retries} en {wait:.0f}s: {url} ({e.reason})")
                if self.stop_event.wait(wait):
                    raise

    # ------------------------------------------------------------ worker
    def _worker(self) -> None:
        while True:
            with self.cv:
                while not self.queue and self.in_flight and not self.stop_event.is_set():
                    self.cv.wait(0.5)
                if self.stop_event.is_set() or (not self.queue and not self.in_flight):
                    self.cv.notify_all()
                    return
                url = self.queue.popleft()
                self.in_flight[url] = time.time()
            try:
                self._process(url)
            except Exception as e:  # never let one URL kill the worker
                with self.lock:
                    r = self.records[url]
                    r.status, r.reason = "error", f"Error interno: {e!r}"
                self.log("error", f"Error interno con {url}: {e!r}")
            finally:
                with self.cv:
                    self.in_flight.pop(url, None)
                    self.cv.notify_all()
                self.save_state()

    def _limit_reason(self, rec: Record) -> str | None:
        if self.s.max_total_mb and self.bytes_done >= self.s.max_total_mb * 1024 * 1024:
            return "límite de tamaño total"
        if rec.kind == PAGE and self.s.max_pages and self.pages_done >= self.s.max_pages:
            return "límite de páginas"
        return None

    def _process(self, url: str) -> None:
        rec = self.records[url]
        with self.lock:
            reason = self._limit_reason(rec)
            if reason:
                rec.status, rec.reason = "skipped", reason
                return
        if not self._allowed_by_robots(url):
            rec.status, rec.reason = "skipped", "bloqueada por robots.txt"
            self.log("skip", f"robots.txt: {url}")
            return
        try:
            body, final, ctype = self._fetch(url)
        except FetchError as e:
            if 300 <= e.http < 400:
                self._handle_redirect(rec, e)
                return
            if e.reason == "detenido":
                rec.status = "queued"
                with self.lock:
                    self.queue.appendleft(url)
                return
            rec.status, rec.http, rec.reason = "error", e.http, e.reason
            self.log("error", f"{e.reason}: {url}")
            return

        mime = ctype.split(";")[0].strip().lower()
        if rec.kind == PAGE and mime not in HTML_TYPES and not mime:
            mime = _sniff(body)
        rec.ctype, rec.http, rec.size = mime, 200, len(body)
        if mime in HTML_TYPES or mime in CSS_TYPES:
            rec.charset = _charset(body, ctype)
        with self.lock:
            if mime in HTML_TYPES:
                if rec.kind == PAGE and self.s.max_pages and self.pages_done >= self.s.max_pages:
                    rec.status, rec.reason = "skipped", "límite de páginas"
                    return
                self.pages_done += 1  # reserved now so parallel workers can't overshoot the limit
            rec.local = self._claim_path(url, mime)
        target = self._stored_file(rec)
        if not _inside(self.root, target):
            with self.lock:
                rec.status, rec.reason = "error", "ruta local insegura"
                if mime in HTML_TYPES:
                    self.pages_done -= 1
            return
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        except OSError as e:
            with self.lock:
                rec.status, rec.reason = "error", f"No se pudo guardar: {e}"
                if mime in HTML_TYPES:
                    self.pages_done -= 1
            self.log("error", f"No se pudo guardar {target}: {e}")
            return
        with self.lock:
            rec.status = "ok"
            self.bytes_done += len(body)
        self.log("ok", f"{_human(len(body)):>9}  {url}")

        # discover links
        if mime in HTML_TYPES:
            text = body.decode(rec.charset, "surrogateescape")
            links = html_links(text, url)
            # pages reached from a non-page (e.g. an iframe inside a resource) keep the same depth rules
            with self.lock:
                for link in links:
                    if link.kind == NONE:
                        continue
                    depth = rec.depth + 1 if link.kind == PAGE else rec.depth
                    if rec.kind != PAGE and link.kind == PAGE:
                        continue  # don't crawl pages linked from out-of-scope HTML resources
                    self._enqueue(link.url, link.kind, depth, url)
        elif mime in CSS_TYPES:
            text = body.decode(rec.charset, "surrogateescape")
            with self.lock:
                for link in css_links(text, url):
                    self._enqueue(link.url, RES, rec.depth, url)

    def _handle_redirect(self, rec: Record, e: FetchError) -> None:
        target = normalize(e.reason, rec.url) if e.reason else None
        rec.http = e.http
        if not target or target == rec.url:
            rec.status, rec.reason = "error", f"redirección inválida ({e.http})"
            self.log("error", f"Redirección inválida: {rec.url}")
            return
        rec.status, rec.final, rec.reason = "redirect", target, f"→ {target}"
        with self.lock:
            self._enqueue(target, rec.kind, rec.depth, rec.url)
        self.log("info", f"Redirección {e.http}: {rec.url} → {target}")

    def _claim_path(self, url: str, mime: str) -> str:
        """Reserve a unique local path (case-insensitive, for Windows). Lock must be held."""
        path = local_path_for(url, mime)
        key = path.lower()
        if key in self.used_paths and self.used_paths[key] != url:
            root, dot, ext = path.rpartition(".")
            if not dot or "/" in ext:
                root, ext = path, ""
            path = f"{root}_{short_hash(url)}" + (f".{ext}" if ext else "")
            key = path.lower()
        self.used_paths[key] = url
        return path

    # ------------------------------------------------------------ rewrite pass
    def _resolve_record(self, url: str) -> Record | None:
        seen = 0
        r = self.records.get(url)
        if r is None:
            # same document over the other scheme (http <-> https)
            parts = urlsplit(url)
            alt = urlunsplit(("https" if parts.scheme == "http" else "http",) + tuple(parts[1:]))
            r = self.records.get(alt)
        while r is not None and r.status == "redirect" and seen < 10:
            r = self.records.get(r.final)
            seen += 1
        return r if r is not None and r.status == "ok" else None

    def rewrite_all(self) -> None:
        self.phase = "reescribiendo enlaces"
        todo = [r for r in self.records.values() if r.status == "ok" and (r.ctype in HTML_TYPES or r.ctype in CSS_TYPES)]
        self.log("info", f"Reescribiendo enlaces en {len(todo)} páginas y hojas de estilo…")
        for i, r in enumerate(todo):
            if i and i % 200 == 0:
                self.log("info", f"  {i}/{len(todo)}")
            raw_file = self._stored_file(r)
            try:
                body = raw_file.read_bytes()
            except OSError as e:
                self.log("error", f"No se pudo leer {raw_file}: {e}")
                continue

            def resolve(u: str, frag: str, _from=r.local) -> str | None:
                t = self._resolve_record(u)
                if t is None:
                    return None
                return relative_link(_from, t.local, frag)

            charset = r.charset or _charset(body, r.ctype)
            text = body.decode(charset, "surrogateescape")
            if r.ctype in HTML_TYPES:
                out = rewrite_html(text, r.url, resolve)
            else:
                out = rewrite_css(text, r.url, resolve)
            dest = self.web / r.local
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(out.encode(charset, "surrogateescape"))

    # ------------------------------------------------------------ run
    def stop(self) -> None:
        self.stop_event.set()
        with self.cv:
            self.cv.notify_all()

    def run(self) -> dict:
        self.started = time.time()
        self.phase = "copiando"
        self.root.mkdir(parents=True, exist_ok=True)
        self.web.mkdir(exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        resumed = self._load_state()
        if not resumed:
            with self.lock:
                self._enqueue(self.s.url, PAGE, 0, "")
        self.log("info", f"Copiando {self.s.url} en {self.root}")
        if self.s.respect_robots:
            self.log("info", "Respetando robots.txt.")
        workers = [threading.Thread(target=self._worker, name=f"gc-worker-{i}", daemon=True)
                   for i in range(self.s.concurrency)]
        for w in workers:
            w.start()
        for w in workers:
            w.join()
        stopped = self.stop_event.is_set()
        self.save_state(force=True)
        self.rewrite_all()
        start = self._resolve_record(self.s.url)
        if start:
            write_open_page(self.root, "web/" + start.local)
        self.finished = time.time()
        summary = write_report(self, stopped)
        self.save_state(force=True)
        self.phase = "detenido" if stopped else "terminado"
        c = summary["counts"]
        self.log("done", f"{'Detenido' if stopped else 'Terminado'}: {c['ok']} archivos ({_human(self.bytes_done)}), "
                         f"{c['error']} errores, {c['skipped']} omitidas.")
        return summary


# ---------------------------------------------------------------- helpers
def _index_twin(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.query:
        return None
    path = parts.path
    if path.endswith("/"):
        return urlunsplit(parts._replace(path=path + "index.html"))
    m = re.search(r"/index\.html?$", path)
    if m:
        return urlunsplit(parts._replace(path=path[: m.start() + 1]))
    return None


def _charset(body: bytes, ctype: str) -> str:
    msg = Message()
    msg["content-type"] = ctype or "text/plain"
    cs = msg.get_param("charset")
    if not cs:
        if body.startswith(codecs.BOM_UTF8):
            return "utf-8-sig"
        head = body[:4096].decode("ascii", "replace")
        m = re.search(r"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_\-:.]+)""", head, re.IGNORECASE) \
            or re.search(r"""@charset\s+["']([A-Za-z0-9_\-:.]+)["']""", head, re.IGNORECASE)
        cs = m.group(1) if m else "utf-8"
    try:
        codecs.lookup(str(cs))
        return str(cs)
    except LookupError:
        return "utf-8"


def _inside(root: Path, target: Path) -> bool:
    """True if `target` stays inside `root`, checked on the path text only.

    The old check used Path.resolve(), which reads the disk: on Windows with Python 3.13 it
    sometimes rejected safe files as "ruta local insegura" while other workers were creating
    folders (8 of 25 runs in CI). Both paths come from the same absolute root, so a
    normalised textual check is enough to catch "..", absolute paths or another drive.
    """
    base = os.path.normcase(os.path.abspath(root))
    dest = os.path.normcase(os.path.abspath(target))
    try:
        return os.path.commonpath([base, dest]) == base
    except ValueError:  # different drives on Windows
        return False


def _sniff(body: bytes) -> str:
    head = body[:512].lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html", b"<head", b"<body")):
        return "text/html"
    return ""


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"
