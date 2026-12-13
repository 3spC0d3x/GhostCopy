"""URL normalisation, scope rules and URL -> local file path mapping."""
from __future__ import annotations

import fnmatch
import hashlib
import mimetypes
import posixpath
import re
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

SKIP_SCHEMES = ("mailto:", "javascript:", "data:", "tel:", "sms:", "blob:", "about:", "#")

# Characters Windows does not allow in file names, plus control characters.
_BAD_CHARS = re.compile(r'[<>:"|?*\\/\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_MAX_SEGMENT = 80

_EXT_BY_TYPE = {
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "text/css": ".css",
    "application/javascript": ".js",
    "text/javascript": ".js",
    "application/json": ".json",
    "image/svg+xml": ".svg",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/avif": ".avif",
    "image/x-icon": ".ico",
    "image/vnd.microsoft.icon": ".ico",
    "font/woff": ".woff",
    "font/woff2": ".woff2",
    "font/ttf": ".ttf",
    "font/otf": ".otf",
    "application/font-woff": ".woff",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "application/xml": ".xml",
    "text/xml": ".xml",
}


def short_hash(text: str, n: int = 8) -> str:
    return hashlib.sha1(text.encode("utf-8", "surrogatepass")).hexdigest()[:n]


def normalize(url: str, base: str | None = None) -> str | None:
    """Return an absolute, canonical http(s) URL without fragment, or None if not crawlable."""
    if url is None:
        return None
    url = url.strip().replace("\n", "").replace("\r", "").replace("\t", "")
    if not url or url.lower().startswith(SKIP_SCHEMES):
        return None
    if base:
        try:
            url = urljoin(base, url)
        except ValueError:
            return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname:
        return None
    host = parts.hostname.lower()
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    else:
        netloc = host
    path = parts.path or "/"
    # Resolve dot segments that urljoin may leave when url was already absolute.
    if "/." in path:
        trailing = path.endswith("/")
        path = posixpath.normpath(path)
        if not path.startswith("/"):
            path = "/" + path
        if trailing and not path.endswith("/"):
            path += "/"
    # Re-quote consistently (keeps already-escaped sequences).
    path = quote(path, safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="=&%:@!$'()*+,;/?-._~")
    return urlunsplit((scheme, netloc, path, query, ""))


def split_fragment(url: str) -> tuple[str, str]:
    if "#" in url:
        u, f = url.split("#", 1)
        return u, "#" + f
    return url, ""


def host_of(url: str) -> str:
    return urlsplit(url).netloc


def compile_patterns(lines: list[str] | str | None) -> list:
    """Patterns: one per line. 're:<regex>' is a regex, anything else a wildcard (* and ?)."""
    if not lines:
        return []
    if isinstance(lines, str):
        lines = lines.splitlines()
    out = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("re:"):
            out.append(re.compile(line[3:], re.IGNORECASE))
        else:
            if "*" not in line and "?" not in line:
                line = f"*{line}*"  # plain text = "contains"
            out.append(re.compile(fnmatch.translate(line), re.IGNORECASE))
    return out


def matches_any(url: str, patterns: list) -> bool:
    return any(p.search(url) for p in patterns)


class Scope:
    """Decides which URLs are pages to crawl and which resources may be downloaded."""

    def __init__(self, start_url: str, *, subdomains: bool = False, external_resources: bool = True,
                 include: list | None = None, exclude: list | None = None, stay_under_path: bool = False):
        parts = urlsplit(start_url)
        self.host = parts.netloc
        self.base_domain = _registrable_guess(parts.hostname or "")
        self.subdomains = subdomains
        self.external_resources = external_resources
        self.include = include or []
        self.exclude = exclude or []
        path = parts.path or "/"
        self.path_prefix = path if path.endswith("/") else posixpath.dirname(path) + "/"
        if not self.path_prefix.startswith("/"):
            self.path_prefix = "/" + self.path_prefix
        self.stay_under_path = stay_under_path

    def same_site(self, url: str) -> bool:
        parts = urlsplit(url)
        if parts.netloc == self.host:
            return True
        # http <-> https and www. variants of the same host count as the same site
        h = (parts.hostname or "")
        if h.removeprefix("www.") == (urlsplit("//" + self.host).hostname or "").removeprefix("www."):
            return True
        if self.subdomains:
            return h == self.base_domain or h.endswith("." + self.base_domain)
        return False

    def page_reason(self, url: str) -> str | None:
        """None if the URL is a page we may crawl, otherwise the reason it is skipped."""
        if matches_any(url, self.exclude):
            return "excluida por regla"
        if not self.same_site(url):
            return "otro dominio"
        if self.stay_under_path and not urlsplit(url).path.startswith(self.path_prefix):
            return "fuera de la carpeta inicial"
        if self.include and not matches_any(url, self.include):
            return "no coincide con reglas de inclusión"
        return None

    def resource_reason(self, url: str) -> str | None:
        if matches_any(url, self.exclude):
            return "excluida por regla"
        if self.same_site(url) or self.external_resources:
            return None
        return "recurso de otro dominio"


def _registrable_guess(host: str) -> str:
    """Rough eTLD+1 without a public-suffix list (handles co.uk-style two-letter SLDs)."""
    if re.fullmatch(r"[\d.]+|\[.*\]", host):
        return host
    labels = host.split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in {"co", "com", "org", "net", "gov", "edu", "ac", "gob"}:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _clean_segment(seg: str) -> str:
    seg = unquote(seg)
    seg = _BAD_CHARS.sub("_", seg)
    seg = seg.rstrip(" .") or "_"   # also turns "." and ".." into "_" (no path traversal)
    stem = seg.split(".", 1)[0].lower()
    if stem in _RESERVED:
        seg = "_" + seg
    if len(seg) > _MAX_SEGMENT:
        root, ext = posixpath.splitext(seg)
        ext = ext if len(ext) <= 10 else ""
        seg = root[: _MAX_SEGMENT - 9 - len(ext)] + "_" + short_hash(seg) + ext
    return seg


def ext_for_type(content_type: str) -> str:
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct in _EXT_BY_TYPE:
        return _EXT_BY_TYPE[ct]
    return mimetypes.guess_extension(ct) or "" if ct else ""


def local_path_for(url: str, content_type: str = "") -> str:
    """Relative POSIX path (host/...) where the copy of `url` is stored."""
    parts = urlsplit(url)
    host = _clean_segment(parts.netloc.replace(":", "_"))
    raw_path = parts.path or "/"
    segments = [s for s in raw_path.split("/")]
    dirs = [_clean_segment(s) for s in segments[1:-1] if s not in ("", ".", "..")]
    name = segments[-1]
    is_html = (content_type or "").split(";")[0].strip().lower() in ("text/html", "application/xhtml+xml")
    if not name:
        name = "index.html" if (is_html or not content_type) else "index" + ext_for_type(content_type)
    name = _clean_segment(name)
    root, ext = posixpath.splitext(name)
    if parts.query:
        root = f"{root}_{short_hash(parts.query)}"
    if is_html and ext.lower() not in (".html", ".htm"):
        ext = (ext + ".html") if ext and ext.lower() not in (".php", ".asp", ".aspx", ".jsp", ".cgi", ".shtml") else ".html"
    elif not ext:
        ext = ext_for_type(content_type)
    elif content_type and ext.lower() not in (".css",) and ext_for_type(content_type) == ".css":
        ext = ext + ".css"  # e.g. /style.php serving CSS
    name = root + ext
    return "/".join([host, *dirs, name])


def relative_link(from_local: str, to_local: str, fragment: str = "") -> str:
    """Relative, percent-encoded link from one local file to another."""
    rel = posixpath.relpath(to_local, posixpath.dirname(from_local) or ".")
    return quote(rel, safe="/-._~!$&'()*+,;=@") + fragment
