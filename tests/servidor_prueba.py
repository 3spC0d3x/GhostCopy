"""Local test site server: static files plus redirects, gzip, query pages and 404s."""
import gzip
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITE = Path(__file__).parent / "sitio"


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/redir":
            self.send_response(301)
            self.send_header("Location", "/blog/")
            self.end_headers()
            return
        if path == "/pagina":
            body = (SITE / "pagina").read_bytes() + self.path.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")  # no .html extension
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.endswith(".css") and "gzip" in self.headers.get("Accept-Encoding", ""):
            f = SITE / path.lstrip("/")
            if f.exists():
                body = gzip.compress(f.read_bytes())
                self.send_response(200)
                self.send_header("Content-Type", "text/css")
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
        super().do_GET()


def start(port=0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(SITE)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":
    s = start(8000)
    print("http://127.0.0.1:8000/")
    threading.Event().wait()
