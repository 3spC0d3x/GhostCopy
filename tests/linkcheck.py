"""Check that every relative link inside a GhostCopy copy points to a file that exists.

Uso: python tests/linkcheck.py <carpeta web de la copia>
"""
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ghostcopy.links import css_links, html_links  # noqa: E402

FAKE = "http://copia.local/"


def check_copy(web: Path) -> dict:
    web = Path(web)
    broken, local, absolute = [], 0, Counter()
    for f in web.rglob("*"):
        if f.suffix.lower() not in (".html", ".htm", ".css") or not f.is_file():
            continue
        rel = f.relative_to(web).as_posix()
        text = f.read_bytes().decode("utf-8", "replace")
        links = css_links(text, FAKE + rel) if f.suffix.lower() == ".css" else html_links(text, FAKE + rel)
        for link in links:
            if link.url.startswith(FAKE):
                local += 1
                target = web / unquote(urlsplit(link.url).path[1:])
                if not target.exists():
                    broken.append((rel, link.url[len(FAKE):]))
            else:
                absolute[urlsplit(link.url).netloc] += 1
    return {"broken": broken, "local_links": local, "absolute_by_host": dict(absolute)}


if __name__ == "__main__":
    r = check_copy(Path(sys.argv[1]))
    print(f"enlaces locales: {r['local_links']}  rotos: {len(r['broken'])}")
    for b in r["broken"][:50]:
        print("  ROTO", b)
    print("enlaces absolutos (online) por dominio:", r["absolute_by_host"])
    sys.exit(1 if r["broken"] else 0)
