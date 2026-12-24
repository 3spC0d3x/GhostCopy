<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/banner-movil.es.svg">
    <img src="assets/banner.es.svg" alt="COPY — copiador de webs offline, by 3spC0d3x" width="100%">
  </picture>
</p>

<p align="center">
  <img alt="autor" src="https://img.shields.io/badge/BY-3spC0d3x-ffffff?style=for-the-badge&labelColor=000000">
  <img alt="versión" src="https://img.shields.io/badge/VERSION-1.0.0-2b2b2b?style=for-the-badge&labelColor=000000">
  <img alt="python" src="https://img.shields.io/badge/PYTHON-3.9%2B%20%C2%B7%20STDLIB-2b2b2b?style=for-the-badge&labelColor=000000">
  <a href="https://github.com/3spC0d3x/GhostCopy/actions/workflows/ci.yml"><img alt="tests" src="https://img.shields.io/github/actions/workflow/status/3spC0d3x/GhostCopy/ci.yml?branch=main&label=TESTS&style=for-the-badge&labelColor=000000&color=2b2b2b"></a>
  <a href="https://github.com/3spC0d3x/GhostCopy/actions/workflows/codeql.yml"><img alt="codeql" src="https://img.shields.io/github/actions/workflow/status/3spC0d3x/GhostCopy/codeql.yml?branch=main&label=CODEQL&style=for-the-badge&labelColor=000000&color=2b2b2b"></a>
  <img alt="licencia" src="https://img.shields.io/badge/LICENCIA-MIT-2b2b2b?style=for-the-badge&labelColor=000000">
</p>

<p align="center"><a href="README.md">English</a> · <b>Español</b></p>

<p align="center"><code>// COPIA WEBS PARA VERLAS SIN CONEXIÓN · SIN DEPENDENCIAS · TODO EN TU PC //</code></p>

---

## `01 /` Qué es

**GHOST//COPY** recorre una web a partir de una URL y guarda una copia navegable (HTML, CSS, JS,
imágenes, fuentes…) con los enlaces cambiados a rutas locales. Implementación propia en Python,
**sin dependencias**: solo hace falta Python 3.9 o superior.

<p align="center">
  <img src="assets/interfaz.png" alt="Interfaz de GHOST//COPY copiando un sitio de prueba local" width="820"><br>
  <sub><code>INTERFAZ · COPIA DEL SITIO DE PRUEBA LOCAL</code></sub>
</p>

<p align="center">
  <img src="assets/demo.gif" alt="Demo animada" width="820"><br>
  <sub><code>DEMO · SITIO DE PRUEBA LOCAL</code></sub>
</p>

## `02 /` Cómo se usa

1. Descarga el zip desde [**Releases**](../../releases) (o clona el repo) y descomprímelo.
2. Doble clic en **`GhostCopy.cmd`**. Se abre la interfaz en `http://127.0.0.1:8765/`.
3. Escribe la URL, pulsa **▶ COPIAR** y mira el progreso.
4. Al terminar: **ABRIR COPIA**, **VER INFORME** o **ABRIR CARPETA**.

Cerrar la ventana negra apaga la herramienta. Si estaba copiando, la próxima vez **reanuda** donde se quedó.

```powershell
.\GhostCopy.cmd https://example.com -d 3 --max-paginas 200 -o C:\Copias
py -m ghostcopy --help
```

Opciones: `-o/--salida`, `-n/--nombre`, `-d/--profundidad`, `--max-paginas`, `--max-mb`, `--max-archivo-mb`,
`--espera`, `-c/--hilos`, `--user-agent`, `--ignorar-robots`, `--sin-externos`, `--subdominios`,
`--solo-carpeta`, `-i/--incluir`, `-x/--excluir` (repetibles), `--desde-cero`. `Ctrl+C` para y guarda el progreso.

## `03 /` Qué hace

| Función | Detalle |
|---|---|
| `ALCANCE` | Solo el mismo sitio (`www.` y `http/https` cuentan igual). Opcional: subdominios o «solo bajo la carpeta inicial». Los recursos de CDN se bajan para que la copia se vea bien. |
| `REGLAS` | Incluir/excluir una por línea: `*` y `?` comodines, texto = «contiene», `re:` = expresión regular. |
| `LÍMITES` | Profundidad, nº de páginas, MB totales, MB por archivo, tiempo de espera. |
| `CORTESÍA` | Pausa entre peticiones, descargas simultáneas, User-Agent configurable, respeta `robots.txt` y `Crawl-delay`, reintentos ante 5xx/429. |
| `ENLACES` | Reescribe `href`, `src`, `srcset`, `poster`, `<style>`, `style=""`, `url()`, `@import`, `meta refresh`, iframes, SVG. Quita `<base href>`, `integrity` y CSP de `<meta>` que romperían la copia. |
| `WINDOWS` | Nombres de archivo seguros (`CON`, `NUL`, mayúsculas que chocan, rutas largas, `?query`). Ninguna URL puede escribir fuera de la carpeta de la copia. |
| `INFORME` | `informe.html` con errores (y desde qué página estaban enlazados), omitidas por motivo y tipos de archivo. |

```
copias/<proyecto>/
  ABRIR-COPIA.html     ← abre esto
  informe.html
  web/<dominio>/...    ← los archivos de la web
  .ghostcopy/          ← estado para reanudar y originales sin reescribir
```

## `04 /` Pruebas

```powershell
.\Tests.cmd                                  # o: py -m unittest discover -s tests -v
py tests\linkcheck.py <carpeta web>          # comprueba que no haya enlaces locales rotos
```

Levanta una web de prueba **local** con casos difíciles (redirecciones, gzip, `robots.txt`, 404, `srcset`,
`@import`, Latin-1, nombres que chocan en Windows, `?query`, `<base href>`…) y comprueba la copia, los
límites, detener/reanudar sin volver a descargar y la seguridad de la interfaz. No necesita Internet.

Se ejecutan solas en **GitHub Actions** (Windows, Python 3.9 y 3.13) con cada cambio; la insignia **TESTS** de arriba
muestra el resultado. Historial de versiones en [CHANGELOG.md](CHANGELOG.md).

## `05 /` Seguridad y privacidad

- La interfaz solo escucha en `127.0.0.1`, comprueba la cabecera `Host` y exige un **token aleatorio** por
  sesión: otras webs abiertas en tu navegador no pueden lanzar copias.
- No ejecuta nada de lo que descarga. No inicia sesión ni guarda cookies: solo copia lo público.
- Sin telemetría: nada sale de tu PC salvo las peticiones a la web que copias.

## `06 /` Límites conocidos

- No ejecuta JavaScript: las webs que montan el contenido solo con JS (algunas SPA) quedan incompletas.
- Formularios, buscadores y todo lo que necesite servidor no funciona en la copia.
- Webs con módulos JS o `fetch()`: Chrome los bloquea desde `file://`. Sirve la carpeta con
  `py -m http.server` dentro de `web\` y ábrela en `http://localhost:8000/`.
- Rutas muy profundas pueden superar los 260 caracteres de Windows: usa una salida corta (`C:\Copias`).

> ⚠️ Respeta los derechos de autor y las condiciones de cada web: copia para uso personal o webs con permiso.

---

<p align="center">
  <code>© 2026 3spC0d3x · LICENCIA MIT</code><br>
  <sub>Úsalo, cámbialo y compártelo libremente manteniendo el aviso de copyright. Ver <a href="LICENSE">LICENSE</a>.</sub>
</p>
