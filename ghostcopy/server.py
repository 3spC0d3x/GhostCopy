"""Local web interface (127.0.0.1 only) that drives the copier."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .crawler import DEFAULT_UA, Copier, Settings

APP_DIR = Path(__file__).resolve().parent.parent
UI_FILE = Path(__file__).resolve().parent / "ui.html"
DEFAULT_OUT = APP_DIR / "copias"


class App:
    def __init__(self):
        self.token = secrets.token_urlsafe(24)
        self.copier: Copier | None = None
        self.thread: threading.Thread | None = None
        self.summary: dict | None = None
        self.fatal: str = ""
        self.lock = threading.Lock()

    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def start(self, cfg: dict) -> None:
        with self.lock:
            if self.running():
                raise ValueError("Ya hay una copia en marcha.")
            cfg.setdefault("output_dir", str(DEFAULT_OUT))
            s = Settings.from_dict(cfg)
            self.copier = Copier(s)
            self.summary, self.fatal = None, ""

            def run():
                try:
                    self.summary = self.copier.run()
                except Exception as e:  # surface unexpected failures in the UI
                    self.fatal = f"{type(e).__name__}: {e}"
                    self.copier.phase = "error"
                    self.copier.log("error", f"La copia falló: {self.fatal}")

            self.thread = threading.Thread(target=run, name="gc-job", daemon=True)
            self.thread.start()

    def state(self) -> dict:
        snap = self.copier.snapshot() if self.copier else None
        return {"version": __version__, "running": self.running(), "job": snap, "fatal": self.fatal,
                "has_report": bool(self.copier and (self.copier.root / "informe.html").exists()),
                "has_copy": bool(self.copier and (self.copier.root / "ABRIR-COPIA.html").exists())}

    def projects(self, out_dir: str) -> list[dict]:
        base = Path(out_dir or DEFAULT_OUT).expanduser()
        out = []
        if base.is_dir():
            for st in base.glob("*/.ghostcopy/state.json"):
                try:
                    data = json.loads(st.read_text(encoding="utf-8"))
                    out.append({"project": st.parent.parent.name, "url": data["settings"]["url"],
                                "settings": data["settings"], "modified": st.stat().st_mtime,
                                "files": sum(1 for r in data.get("records", []) if r.get("status") == "ok"),
                                "pending": len(data.get("queue", []))})
                except (OSError, ValueError, KeyError):
                    continue
        return sorted(out, key=lambda p: -p["modified"])[:30]


def _open_path(p: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(p))  # noqa: S606 - local path we created
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])


def make_handler(app: App, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        server_version = f"GhostCopy/{__version__}"

        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _guard(self, api: bool) -> bool:
            # Block DNS-rebinding and cross-site requests from other web pages.
            if self.headers.get("Host", "") not in allowed_hosts:
                self._send(403, b"forbidden", "text/plain")
                return False
            if api and not secrets.compare_digest(self.headers.get("X-GC-Token", ""), app.token):
                self._json(403, {"error": "token inválido"})
                return False
            return True

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                raise ValueError("petición demasiado grande")
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                if not self._guard(False):
                    return
                html = UI_FILE.read_text(encoding="utf-8")
                html = html.replace("__TOKEN__", app.token).replace("__VERSION__", __version__)
                html = html.replace("__DEFAULT_OUT__", json.dumps(str(DEFAULT_OUT))[1:-1])
                html = html.replace("__DEFAULT_UA__", DEFAULT_UA)
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            if path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if not self._guard(True):
                return
            if path == "/api/state":
                return self._json(200, app.state())
            self._json(404, {"error": "no encontrado"})

        def do_POST(self):
            if not self._guard(True):
                return
            path = self.path.split("?")[0]
            try:
                body = self._body()
                if path == "/api/start":
                    app.start(body)
                    return self._json(200, {"ok": True})
                if path == "/api/stop":
                    if app.copier:
                        app.copier.stop()
                    return self._json(200, {"ok": True})
                if path == "/api/projects":
                    return self._json(200, {"projects": app.projects(body.get("output_dir", ""))})
                if path == "/api/open":
                    if not app.copier:
                        raise ValueError("No hay ninguna copia.")
                    root = app.copier.root
                    target = {"copy": root / "ABRIR-COPIA.html", "report": root / "informe.html",
                              "folder": root}.get(body.get("what"))
                    if not target or not target.exists():
                        raise ValueError("Todavía no existe.")
                    _open_path(target)
                    return self._json(200, {"ok": True})
                self._json(404, {"error": "no encontrado"})
            except (ValueError, TypeError) as e:
                self._json(400, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": f"{type(e).__name__}: {e}"})

    return H


def serve(port: int = 8765, open_browser: bool = True) -> int:
    app = App()
    httpd = None
    for p in range(port, port + 20):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), make_handler(app, p))
            port = p
            break
        except OSError:
            continue
    if httpd is None:
        print("No hay ningún puerto libre entre", port, "y", port + 19, file=sys.stderr)
        return 1
    httpd.daemon_threads = True
    url = f"http://127.0.0.1:{port}/"
    print(f"GhostCopy {__version__} · interfaz en {url}")
    print("Cierra esta ventana para salir (una copia en marcha se puede reanudar después).")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if app.copier and app.running():
            app.copier.stop()
            t0 = time.time()
            while app.running() and time.time() - t0 < 10:
                time.sleep(0.2)
        httpd.server_close()
    return 0
