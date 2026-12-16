"""Tests: python -m unittest discover -s tests -v   (desde la carpeta de GhostCopy)."""
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

import servidor_prueba  # noqa: E402
from ghostcopy.crawler import Copier, Settings, _inside  # noqa: E402
from ghostcopy.links import html_links, rewrite_css, rewrite_html  # noqa: E402
from ghostcopy.urls import Scope, compile_patterns, local_path_for, normalize, relative_link  # noqa: E402
from linkcheck import check_copy  # noqa: E402


class InsideTests(unittest.TestCase):
    def test_inside(self):
        root = Path(tempfile.gettempdir()) / "gc-raiz"
        self.assertTrue(_inside(root, root / "web" / "host" / "app_1a2b.js"))
        self.assertTrue(_inside(root, root / "carpeta-que-no-existe" / "x.png"))
        self.assertFalse(_inside(root, root / ".." / "fuera.txt"))
        self.assertFalse(_inside(root, root.parent / "gc-raiz-otra" / "x.txt"))
        self.assertFalse(_inside(root, Path(root.anchor) / "x"))


class UrlTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize("HTTP://Ej.COM:80/a/../b?x=1#f"), "http://ej.com/b?x=1")
        self.assertEqual(normalize("../c", "https://a.com/x/y/z.html"), "https://a.com/x/c")
        self.assertEqual(normalize("//cdn.com/s.js", "https://a.com/"), "https://cdn.com/s.js")
        for bad in ("mailto:a@b", "javascript:x()", "data:image/png;base64,xx", "#top", "ftp://a/b", ""):
            self.assertIsNone(normalize(bad, "https://a.com/"))

    def test_local_paths_are_safe(self):
        for u in ("http://a.com/%2e%2e/%2e%2e/x", "http://a.com/a%2Fb/..%5c..%5cevil", "http://a.com/x/../../../y"):
            p = local_path_for(u)
            self.assertNotIn("..", p.split("/"), p)
            self.assertTrue(p.startswith("a.com/"), p)
        self.assertEqual(local_path_for("http://a.com/con.txt"), "a.com/_con.txt")
        self.assertEqual(local_path_for("http://a.com/d/", "text/html"), "a.com/d/index.html")
        self.assertEqual(local_path_for("http://a.com/about", "text/html"), "a.com/about.html")
        self.assertEqual(local_path_for("http://a.com/s.php", "text/html"), "a.com/s.html")
        self.assertRegex(local_path_for("http://a.com/p?id=2", "text/html"), r"^a\.com/p_[0-9a-f]{8}\.html$")
        self.assertEqual(local_path_for("https://f.com/css?family=X", "text/css")[:10], "f.com/css_")
        self.assertTrue(local_path_for("https://f.com/css?family=X", "text/css").endswith(".css"))
        self.assertTrue(local_path_for("http://a.com/" + "x" * 300 + ".png").endswith(".png"))

    def test_relative_link(self):
        self.assertEqual(relative_link("a.com/b/c.html", "a.com/img/x y.png", "#f"), "../img/x%20y.png#f")
        self.assertEqual(relative_link("a.com/index.html", "cdn.com/s.css"), "../cdn.com/s.css")

    def test_scope_and_patterns(self):
        s = Scope("https://www.a.com/docs/", exclude=compile_patterns("*.zip\nre:/login"),
                  include=compile_patterns(""), stay_under_path=True)
        self.assertIsNone(s.page_reason("https://a.com/docs/x"))           # www. variant = same site
        self.assertEqual(s.page_reason("https://a.com/blog/"), "fuera de la carpeta inicial")
        self.assertEqual(s.page_reason("https://a.com/docs/f.zip"), "excluida por regla")
        self.assertEqual(s.page_reason("https://b.com/docs/"), "otro dominio")
        self.assertIsNone(s.resource_reason("https://cdn.b.com/x.css"))
        sub = Scope("https://a.co.uk/", subdomains=True)
        self.assertIsNone(sub.page_reason("https://blog.a.co.uk/"))
        self.assertEqual(sub.page_reason("https://b.co.uk/"), "otro dominio")


class LinkTests(unittest.TestCase):
    PAGE = "https://a.com/dir/page.html"

    def test_extracts_everything(self):
        html = """<html><head><link rel=stylesheet href='s.css'><link rel="canonical" href="/c">
        <style>@import url("i.css"); .x{background:url(bg.png)}</style>
        <meta http-equiv="refresh" content="3; url=/next"></head>
        <body style="background:url('b.png')"><a href="/x#y">x</a><img srcset="a.png 1x, b%20c.png 2x" src=z.png>
        <iframe src="f.html"></iframe><script src="//cdn.com/j.js"></script><input type=image src=btn.png>
        <svg><image href="svg.png"/></svg></body></html>"""
        got = {(l.url, l.kind) for l in html_links(html, self.PAGE)}
        for u, k in [("https://a.com/dir/s.css", "res"), ("https://a.com/c", "none"), ("https://a.com/dir/i.css", "res"),
                     ("https://a.com/dir/bg.png", "res"), ("https://a.com/next", "page"), ("https://a.com/dir/b.png", "res"),
                     ("https://a.com/x", "page"), ("https://a.com/dir/a.png", "res"), ("https://a.com/dir/b%20c.png", "res"),
                     ("https://a.com/dir/z.png", "res"), ("https://a.com/dir/f.html", "page"), ("https://cdn.com/j.js", "res"),
                     ("https://a.com/dir/btn.png", "res"), ("https://a.com/dir/svg.png", "res")]:
            self.assertIn((u, k), got)

    def test_base_href(self):
        links = html_links('<base href="https://a.com/other/"><a href="p.html">', self.PAGE)
        self.assertEqual(links[0].url, "https://a.com/other/p.html")

    def test_rewrite_keeps_unknown_markup(self):
        html = '<!-- keep --><p class=x data-a="1">ñ &amp; <a href="/x" title="t">a</a><a href=/missing>m</a></p>'
        out = rewrite_html(html, self.PAGE, lambda u, f: "LOCAL" + f if u == "https://a.com/x" else None)
        self.assertEqual(out, '<!-- keep --><p class=x data-a="1">ñ &amp; <a href="LOCAL" title="t">a</a>'
                              '<a href="https://a.com/missing">m</a></p>')

    def test_rewrite_css(self):
        css = "a{background:url( 'x.png' )} @import \"y.css\"; b{src:url(data:font/woff;base64,AAA)}"
        out = rewrite_css(css, "https://a.com/c/s.css", lambda u, f: "L/" + u.rsplit("/", 1)[1])
        self.assertIn("url( 'L/x.png' )", out)
        self.assertIn('@import "L/y.css"', out)
        self.assertIn("data:font/woff;base64,AAA", out)

    def test_malformed_html_does_not_crash(self):
        for junk in ("<a href='x", "<<<>>>", "<img src=>", "<script>if(a<b){}</script><a href=y>", "\x00�"):
            html_links(junk, self.PAGE)
            rewrite_html(junk, self.PAGE, lambda u, f: None)


class SiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = servidor_prueba.start(0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}/"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gc-test-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def copy(self, **kw):
        s = Settings(url=self.base, output_dir=str(self.tmp), project="t", delay=0, concurrency=3, **kw)
        c = Copier(s)
        return c, c.run()

    def test_full_copy(self):
        c, summary = self.copy(max_depth=3)
        web = c.web / c.records[self.base].local.split("/")[0]
        self.assertTrue((c.root / "ABRIR-COPIA.html").exists())
        self.assertTrue((c.root / "informe.html").exists())
        # all local links in the copy resolve
        problems = check_copy(c.web)
        self.assertEqual(problems["broken"], [], problems["broken"])
        idx = (web / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="css/base.css"', idx)
        self.assertNotIn("integrity", idx)
        self.assertIn('href="blog/post.html#comentarios"', idx)
        self.assertIn('href="blog/index.html">Redirige', idx)            # redirect followed
        self.assertIn(f'href="{self.base}no-existe.html"', idx)          # 404 stays absolute
        self.assertIn(f'href="{self.base}privado/secreto.html"', idx)    # robots.txt honoured
        self.assertIn('href="mailto:a@b.c"', idx)
        self.assertIn('srcset="img/foto%201x.png 1x, img/foto-2x.png 2x"', idx)
        self.assertIn("url(&#x27;img/logo.png&#x27;)", idx)            # inline style
        self.assertIn("url(img/inline.png)", idx)                        # <style> block
        self.assertFalse((web / "privado").exists())
        # case-insensitive collision Icono.png / icono.png kept apart
        imgs = sorted(p.name.lower() for p in (web / "img").iterdir())
        self.assertEqual(len([n for n in imgs if n.startswith("icono")]), 2)
        # "/" and "/index.html" are one file, as are "/blog/" and "/blog/index.html"
        self.assertEqual(sorted(p.name for p in web.glob("index*.html")), ["index.html"])
        self.assertEqual(sorted(p.name for p in (web / "blog").glob("index*.html")), ["index.html"])
        # depth 3: nivel3 copied, nivel4 not
        self.assertTrue((web / "nivel3.html").exists())
        self.assertFalse((web / "nivel4.html").exists())
        # CSS rewritten and @import followed (gzip-encoded)
        css = (web / "css" / "base.css").read_text()
        self.assertIn('url("../img/fondo.png")', css)
        self.assertTrue((web / "css" / "tema.css").exists())
        self.assertIn("url('../img/logo.png')", (web / "css" / "tema.css").read_text())
        # latin-1 page keeps its bytes
        self.assertIn("Año, café".encode("latin-1"), (web / "latin.html").read_bytes())
        errores = [(u, r.http, r.reason) for u, r in c.records.items() if r.status == "error"]
        self.assertEqual(summary["counts"]["error"], 1, errores)
        self.assertEqual(summary["skipped_by_reason"].get("bloqueada por robots.txt"), 1)

    def test_ignore_robots_and_exclude(self):
        c, s = self.copy(respect_robots=False, exclude="*nivel*\n*.png")
        web = c.web / c.records[self.base].local.split("/")[0]
        self.assertTrue((web / "privado" / "secreto.html").exists())
        self.assertFalse(list(web.glob("nivel*")))
        self.assertFalse(list(web.rglob("*.png")))

    def test_page_limit(self):
        c, s = self.copy(max_pages=2)
        self.assertEqual(c.pages_done, 2)
        self.assertGreater(s["skipped_by_reason"].get("límite de páginas", 0), 0)
        self.assertEqual(check_copy(c.web)["broken"], [])

    def test_stop_and_resume(self):
        s = Settings(url=self.base, output_dir=str(self.tmp), project="t", delay=0.15, concurrency=1)
        c = Copier(s)
        t = threading.Thread(target=c.run)
        t.start()
        time.sleep(1.2)
        c.stop()
        t.join(30)
        first_ok = sum(1 for r in c.records.values() if r.status == "ok")
        self.assertGreater(first_ok, 0)
        self.assertGreater(len(c.queue), 0, "stopped too late to test resume")
        self.assertTrue((c.root / "informe.html").exists())
        c2 = Copier(Settings(url=self.base, output_dir=str(self.tmp), project="t", delay=0, concurrency=3))
        fetched = []
        orig = c2._http_get
        c2._http_get = lambda url, **kw: (fetched.append(url), orig(url, **kw))[1]
        c2.run()
        self.assertEqual(c2.snapshot()["counts"].get("queued", 0), 0)
        done_before = {u for u, r in c.records.items() if r.status == "ok"}
        self.assertFalse(done_before & set(fetched), "resume re-downloaded finished files")
        self.assertEqual(check_copy(c2.web)["broken"], [])

    def test_file_size_limit(self):
        c, s = self.copy(max_file_mb=0.0005)  # ~500 bytes: index.html (1.1 KB) is too big
        self.assertEqual(c.records[self.base].status, "error")
        self.assertIn("demasiado grande", c.records[self.base].reason)


class ServerTests(unittest.TestCase):
    def test_api_requires_token_and_host(self):
        from http.server import ThreadingHTTPServer
        from ghostcopy.server import App, make_handler
        app = App()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        port = srv.server_address[1]
        srv.RequestHandlerClass = make_handler(app, port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{port}"
            page = urllib.request.urlopen(base + "/").read().decode()
            self.assertIn(app.token, page)
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + "/api/state")
            self.assertEqual(e.exception.code, 403)
            req = urllib.request.Request(base + "/api/state", headers={"X-GC-Token": app.token})
            self.assertFalse(json.loads(urllib.request.urlopen(req).read())["running"])
            req = urllib.request.Request(base + "/", headers={"Host": "evil.com"})
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req)
            self.assertEqual(e.exception.code, 403)
            bad = urllib.request.Request(base + "/api/start", data=b'{"url":"notaurl::"}', headers={
                "X-GC-Token": app.token, "Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(bad)
            self.assertEqual(e.exception.code, 400)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
