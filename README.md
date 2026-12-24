<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/banner-movil.svg">
    <img src="assets/banner.svg" alt="COPY — offline website copier, by 3spC0d3x" width="100%">
  </picture>
</p>

<p align="center">
  <img alt="author" src="https://img.shields.io/badge/BY-3spC0d3x-ffffff?style=for-the-badge&labelColor=000000">
  <img alt="version" src="https://img.shields.io/badge/VERSION-1.0.0-2b2b2b?style=for-the-badge&labelColor=000000">
  <img alt="python" src="https://img.shields.io/badge/PYTHON-3.9%2B%20%C2%B7%20STDLIB-2b2b2b?style=for-the-badge&labelColor=000000">
  <a href="https://github.com/3spC0d3x/GhostCopy/actions/workflows/ci.yml"><img alt="tests" src="https://img.shields.io/github/actions/workflow/status/3spC0d3x/GhostCopy/ci.yml?branch=main&label=TESTS&style=for-the-badge&labelColor=000000&color=2b2b2b"></a>
  <a href="https://github.com/3spC0d3x/GhostCopy/actions/workflows/codeql.yml"><img alt="codeql" src="https://img.shields.io/github/actions/workflow/status/3spC0d3x/GhostCopy/codeql.yml?branch=main&label=CODEQL&style=for-the-badge&labelColor=000000&color=2b2b2b"></a>
  <img alt="license" src="https://img.shields.io/badge/LICENSE-MIT-2b2b2b?style=for-the-badge&labelColor=000000">
</p>

<p align="center"><b>English</b> · <a href="README.es.md">Español</a></p>

<p align="center"><code>// COPY WEBSITES TO BROWSE OFFLINE · NO DEPENDENCIES · EVERYTHING ON YOUR PC //</code></p>

---

## `01 /` What it is

**GHOST//COPY** crawls a website from a URL and saves a browsable copy (HTML, CSS, JS, images,
fonts…) with links rewritten to local paths. Written from scratch in Python with **no dependencies**:
all you need is Python 3.9 or newer.

<p align="center">
  <img src="assets/interfaz.png" alt="GHOST//COPY interface copying a local test site" width="820"><br>
  <sub><code>INTERFACE · COPYING THE LOCAL TEST SITE</code></sub>
</p>

<p align="center">
  <img src="assets/demo.gif" alt="Animated demo" width="820"><br>
  <sub><code>DEMO · LOCAL TEST SITE</code></sub>
</p>

> The interface and the command-line options are in Spanish.

## `02 /` How to use it

1. Download the zip from [**Releases**](../../releases) (or clone the repo) and extract it.
2. Double-click **`GhostCopy.cmd`**. The interface opens at `http://127.0.0.1:8765/`.
3. Type the URL, press **▶ COPIAR** (copy) and watch the progress.
4. When it finishes: **ABRIR COPIA** (open copy), **VER INFORME** (view report) or **ABRIR CARPETA** (open folder).

Closing the black window shuts the tool down. If it was copying, next time it **resumes** where it left off.

```powershell
.\GhostCopy.cmd https://example.com -d 3 --max-paginas 200 -o C:\Copias
py -m ghostcopy --help
```

Options: `-o/--salida` (output), `-n/--nombre` (name), `-d/--profundidad` (depth), `--max-paginas` (pages),
`--max-mb`, `--max-archivo-mb` (per file), `--espera` (delay), `-c/--hilos` (threads), `--user-agent`,
`--ignorar-robots`, `--sin-externos` (no external), `--subdominios`, `--solo-carpeta` (only under start folder),
`-i/--incluir`, `-x/--excluir` (repeatable), `--desde-cero` (start over). `Ctrl+C` stops and saves progress.

## `03 /` What it does

| Feature | Details |
|---|---|
| `SCOPE` | Same site only (`www.` and `http/https` count as the same). Optional: subdomains or "only under the start folder". CDN assets are downloaded so the copy looks right. |
| `RULES` | Include/exclude, one per line: `*` and `?` wildcards, plain text = "contains", `re:` = regular expression. |
| `LIMITS` | Depth, number of pages, total MB, MB per file, delay. |
| `POLITENESS` | Pause between requests, concurrent downloads, configurable User-Agent, honours `robots.txt` and `Crawl-delay`, retries on 5xx/429. |
| `LINKS` | Rewrites `href`, `src`, `srcset`, `poster`, `<style>`, `style=""`, `url()`, `@import`, `meta refresh`, iframes, SVG. Removes `<base href>`, `integrity` and `<meta>` CSP that would break the copy. |
| `WINDOWS` | Safe file names (`CON`, `NUL`, clashing upper/lower case, long paths, `?query`). No URL can write outside the copy folder. |
| `REPORT` | `informe.html` with errors (and which page linked them), skipped URLs by reason and file types. |

```
copias/<project>/
  ABRIR-COPIA.html     ← open this
  informe.html         ← report
  web/<domain>/...     ← the website files
  .ghostcopy/          ← resume state and original, un-rewritten files
```

## `04 /` Tests

```powershell
.\Tests.cmd                                  # or: py -m unittest discover -s tests -v
py tests\linkcheck.py <web folder>           # checks there are no broken local links
```

They start a **local** test site full of tricky cases (redirects, gzip, `robots.txt`, 404, `srcset`,
`@import`, Latin-1, names that clash on Windows, `?query`, `<base href>`…) and check the copy, the
limits, stop/resume without re-downloading, and the security of the interface. No Internet needed.

They run automatically on **GitHub Actions** (Windows, Python 3.9 and 3.13) on every change; the **TESTS**
badge above shows the result. **CodeQL** scans the code for security issues. Version history in [CHANGELOG.md](CHANGELOG.md).

## `05 /` Security and privacy

- The interface only listens on `127.0.0.1`, checks the `Host` header and requires a **random token** per
  session: other websites open in your browser cannot start copies.
- It never runs anything it downloads. It does not log in or keep cookies: it only copies public content.
- No telemetry: nothing leaves your PC except the requests to the site you are copying.

## `06 /` Known limits

- It does not run JavaScript: sites that build their content only with JS (some SPAs) end up incomplete.
- Forms, search boxes and anything that needs a server do not work in the copy.
- Sites with JS modules or `fetch()`: Chrome blocks them from `file://`. Serve the folder with
  `py -m http.server` inside `web\` and open `http://localhost:8000/`.
- Very deep paths can exceed Windows' 260-character limit: use a short output folder (`C:\Copias`).

> ⚠️ Respect copyright and each site's terms: copy for personal use or sites you have permission for.

---

<p align="center">
  <code>© 2026 3spC0d3x · MIT LICENSE</code><br>
  <sub>Use it, change it and share it freely, keeping the copyright notice. See <a href="LICENSE">LICENSE</a>.</sub>
</p>
