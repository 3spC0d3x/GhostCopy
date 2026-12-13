"""Find and rewrite links in HTML and CSS without re-serialising the document.

Edits are applied to the original text by offset, so markup we do not touch is kept byte-for-byte.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Callable, Iterator

from .urls import normalize, split_fragment

PAGE, RES, NONE = "page", "res", "none"

# tag -> [(attribute, kind)]; kind "srcset" is a list of resources.
_URL_ATTRS: dict[str, list[tuple[str, str]]] = {
    "a": [("href", PAGE)],
    "area": [("href", PAGE)],
    "iframe": [("src", PAGE)],
    "frame": [("src", PAGE)],
    "link": [("href", "link")],
    "img": [("src", RES), ("srcset", "srcset"), ("data-src", RES), ("data-srcset", "srcset"), ("lowsrc", RES)],
    "source": [("src", RES), ("srcset", "srcset"), ("data-srcset", "srcset")],
    "script": [("src", RES)],
    "video": [("src", RES), ("poster", RES)],
    "audio": [("src", RES)],
    "track": [("src", RES)],
    "embed": [("src", RES)],
    "object": [("data", RES)],
    "input": [("src", RES)],
    "image": [("href", RES), ("xlink:href", RES)],
    "use": [("href", NONE), ("xlink:href", NONE)],
    "body": [("background", RES)],
    "table": [("background", RES)],
    "td": [("background", RES)],
    "th": [("background", RES)],
    "form": [("action", NONE)],
    "blockquote": [("cite", NONE)],
    "q": [("cite", NONE)],
}
_RESOURCE_RELS = {"stylesheet", "icon", "shortcut", "apple-touch-icon", "apple-touch-icon-precomposed",
                  "preload", "modulepreload", "prefetch", "manifest", "mask-icon", "image_src", "fluid-icon"}

_ATTR_RE = re.compile(r"""(?P<sp>\s+)(?P<name>[^\s=/>"']+)(?:(?P<eq>\s*=\s*)(?:"(?P<dq>[^"]*)"|'(?P<sq>[^']*)'|(?P<uq>[^\s>"']+)))?""")
_CSS_URL_RE = re.compile(r"""url\(\s*(?:"(?P<dq>[^"]*)"|'(?P<sq>[^']*)'|(?P<uq>[^)'"\s]*))\s*\)""", re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(r"""@import\s+(?:"(?P<dq>[^"]*)"|'(?P<sq>[^']*)')""", re.IGNORECASE)
_REFRESH_RE = re.compile(r"""^(?P<pre>\s*\d*\s*[;,]\s*url\s*=\s*['"]?)(?P<url>[^'"]*)(?P<post>['"]?\s*)$""", re.IGNORECASE)


@dataclass
class Link:
    url: str      # absolute, normalised, without fragment
    kind: str     # PAGE, RES or NONE


Resolver = Callable[[str, str], "str | None"]  # (absolute url, fragment) -> replacement or None


# ---------------------------------------------------------------- CSS
def _css_matches(text: str) -> Iterator[tuple[int, int, str]]:
    for rx in (_CSS_URL_RE, _CSS_IMPORT_RE):
        for m in rx.finditer(text):
            g = "dq" if m.group("dq") is not None else "sq" if m.group("sq") is not None else "uq"
            if rx is _CSS_IMPORT_RE and g == "uq":
                continue
            yield m.start(g), m.end(g), m.group(g)


def css_links(text: str, base: str) -> list[Link]:
    out = []
    for _s, _e, raw in _css_matches(text):
        u = normalize(_css_unescape(raw), base)
        if u:
            out.append(Link(split_fragment(u)[0], RES))
    return out


def rewrite_css(text: str, base: str, resolve: Resolver) -> str:
    edits = []
    for s, e, raw in _css_matches(text):
        new = _resolve_one(_css_unescape(raw), base, resolve)
        if new is not None:
            edits.append((s, e, new.replace('"', "%22").replace("'", "%27").replace(")", "%29").replace(" ", "%20")))
    return _apply(text, edits)


def _css_unescape(raw: str) -> str:
    return re.sub(r"\\(.)", r"\1", raw.strip())


# ---------------------------------------------------------------- HTML
class _Collector(HTMLParser):
    def __init__(self, text: str):
        super().__init__(convert_charrefs=False)
        self.text = text
        self._line_starts = [0]
        for m in re.finditer("\n", text):
            self._line_starts.append(m.end())
        self.tags: list[tuple[int, str, str]] = []   # (offset, tag, raw start tag)
        self.styles: list[tuple[int, str]] = []      # (offset, css text)
        self._in_style = False

    def _offset(self) -> int:
        line, col = self.getpos()
        return self._line_starts[line - 1] + col

    def handle_starttag(self, tag, attrs):
        raw = self.get_starttag_text() or ""
        self.tags.append((self._offset(), tag, raw))
        self._in_style = tag == "style"

    def handle_startendtag(self, tag, attrs):
        raw = self.get_starttag_text() or ""
        self.tags.append((self._offset(), tag, raw))

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False

    def handle_data(self, data):
        if self._in_style and data:
            self.styles.append((self._offset(), data))


def _parse(text: str) -> _Collector:
    c = _Collector(text)
    try:
        c.feed(text)
        c.close()
    except Exception:  # malformed markup: keep what was collected
        pass
    return c


def _attrs(raw_tag: str):
    """Yield (name_lower, value_unescaped, value_start, value_end) for each attribute in a raw start tag."""
    m0 = re.match(r"<[^\s/>]+", raw_tag)
    pos = m0.end() if m0 else 0
    for m in _ATTR_RE.finditer(raw_tag, pos):
        g = "dq" if m.group("dq") is not None else "sq" if m.group("sq") is not None else "uq" if m.group("uq") is not None else None
        if g is None:
            yield m.group("name").lower(), None, m.start(), m.end(), m
            continue
        # span covers the quotes too, so we can rewrite with our own quoting
        vs, ve = (m.start(g) - 1, m.end(g) + 1) if g != "uq" else (m.start(g), m.end(g))
        yield m.group("name").lower(), html.unescape(m.group(g)), vs, ve, m


def _link_kind(tag: str, attr: str, kind: str, attrs: dict) -> str:
    if kind == "link":
        rels = set((attrs.get("rel") or "").lower().split())
        return RES if rels & _RESOURCE_RELS else NONE
    if tag == "input" and (attrs.get("type") or "").lower() != "image":
        return NONE
    return kind


def find_base(text: str, page_url: str) -> str:
    c = _parse(text)
    for _off, tag, raw in c.tags:
        if tag == "base":
            for name, value, *_ in _attrs(raw):
                if name == "href" and value:
                    b = normalize(value, page_url)
                    if b:
                        return b
    return page_url


def _iter_html_refs(text: str, page_url: str):
    """Yield (abs_start, abs_end, kind, value, mode) for every URL-bearing spot in the document.

    mode: "attr" (whole quoted value), "srcset", "refresh", "css".
    """
    c = _parse(text)
    base = page_url
    for _off, tag, raw in c.tags:
        if tag == "base":
            for name, value, *_ in _attrs(raw):
                if name == "href" and value:
                    base = normalize(value, page_url) or page_url
            break
    for off, tag, raw in c.tags:
        parsed = list(_attrs(raw))
        amap = {n: v for n, v, *_ in parsed if v is not None}
        spec = dict(_URL_ATTRS.get(tag, []))
        for name, value, vs, ve, _m in parsed:
            if value is None:
                continue
            if name in spec:
                kind = spec[name]
                if kind == "srcset":
                    yield off + vs, off + ve, RES, value, "srcset", base, tag
                else:
                    yield off + vs, off + ve, _link_kind(tag, name, kind, amap), value, "attr", base, tag
            elif name == "style":
                yield off + vs, off + ve, RES, value, "css", base, tag
            elif tag == "meta" and name == "content":
                equiv = (amap.get("http-equiv") or "").lower()
                prop = (amap.get("property") or amap.get("name") or "").lower()
                if equiv == "refresh":
                    yield off + vs, off + ve, PAGE, value, "refresh", base, tag
                elif prop in ("og:image", "twitter:image", "og:image:url", "msapplication-tileimage"):
                    yield off + vs, off + ve, RES, value, "attr", base, tag
    for off, css in c.styles:
        for s, e, raw in _css_matches(css):
            yield off + s, off + e, RES, _css_unescape(raw), "cssraw", base, "style"


def _srcset_urls(value: str) -> list[str]:
    out = []
    for cand in _split_srcset(value):
        cand = cand.strip()
        if cand:
            out.append(cand.split()[0])
    return out


def _split_srcset(value: str) -> list[str]:
    # Commas inside URLs (e.g. Cloudinary transforms) are only separators when followed by whitespace
    # or when they come after a descriptor.
    return re.split(r",(?=\s)|,(?=\s*$)|(?<=\dw),|(?<=\dx),", value)


def html_links(text: str, page_url: str) -> list[Link]:
    out: list[Link] = []
    for _s, _e, kind, value, mode, base, _tag in _iter_html_refs(text, page_url):
        if mode == "srcset":
            urls = _srcset_urls(value)
        elif mode == "refresh":
            m = _REFRESH_RE.match(value)
            urls = [m.group("url")] if m else []
        elif mode == "css":
            out.extend(css_links(value, base))
            continue
        else:
            urls = [value]
        for u in urls:
            n = normalize(u, base)
            if n:
                out.append(Link(split_fragment(n)[0], kind))
    return out


def _resolve_one(value: str, base: str, resolve: Resolver) -> str | None:
    """Return the replacement text for one URL value, or None to leave it untouched."""
    n = normalize(value, base)
    if not n:
        return None
    url, frag = split_fragment(n)
    if not frag and "#" in value:
        frag = "#" + value.split("#", 1)[1]
    local = resolve(url, frag)
    if local is not None:
        return local
    # Not downloaded: make it absolute so it still works from the offline copy (online).
    return url + frag


def rewrite_html(text: str, page_url: str, resolve: Resolver) -> str:
    edits: list[tuple[int, int, str]] = []
    for s, e, kind, value, mode, base, tag in _iter_html_refs(text, page_url):
        if mode == "attr":
            new = _resolve_one(value, base, resolve)
            if new is not None:
                edits.append((s, e, '"' + html.escape(new, quote=True) + '"'))
        elif mode == "srcset":
            parts = []
            for cand in _split_srcset(value):
                bits = cand.strip().split(None, 1)
                if not bits:
                    continue
                new = _resolve_one(bits[0], base, resolve) or bits[0]
                parts.append(new + (" " + bits[1] if len(bits) > 1 else ""))
            edits.append((s, e, '"' + html.escape(", ".join(parts), quote=True) + '"'))
        elif mode == "refresh":
            m = _REFRESH_RE.match(value)
            if m:
                new = _resolve_one(m.group("url"), base, resolve)
                if new is not None:
                    edits.append((s, e, '"' + html.escape(m.group("pre") + new + m.group("post"), quote=True) + '"'))
        elif mode == "css":
            edits.append((s, e, '"' + html.escape(rewrite_css(value, base, resolve), quote=True) + '"'))
        elif mode == "cssraw":
            new = _resolve_one(value, base, resolve)
            if new is not None:
                edits.append((s, e, new.replace('"', "%22").replace("'", "%27").replace(")", "%29").replace(" ", "%20")))
    text = _apply(text, edits)
    return _neutralise(text)


def _neutralise(text: str) -> str:
    """Remove things that break an offline copy: <base href>, SRI hashes, and CSP meta tags."""
    c = _parse(text)
    edits = []
    for off, tag, raw in c.tags:
        if tag in ("base", "link", "script"):
            for name, value, vs, ve, m in _attrs(raw):
                if (tag == "base" and name == "href") or (tag in ("link", "script") and name == "integrity"):
                    edits.append((off + m.start(), off + m.end(), ""))
        elif tag == "meta":
            amap = {n: v for n, v, *_ in _attrs(raw)}
            if (amap.get("http-equiv") or "").lower() == "content-security-policy":
                edits.append((off, off + len(raw), "<!-- CSP eliminada por GhostCopy -->"))
    return _apply(text, edits)


def _apply(text: str, edits: list[tuple[int, int, str]]) -> str:
    if not edits:
        return text
    edits.sort(key=lambda x: x[0])
    out, last = [], 0
    for s, e, new in edits:
        if s < last:  # overlapping edit (should not happen); skip it
            continue
        out.append(text[last:s])
        out.append(new)
        last = e
    out.append(text[last:])
    return "".join(out)
