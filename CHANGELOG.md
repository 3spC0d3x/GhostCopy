# Cambios

Todos los cambios importantes de GhostCopy. Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/); versiones según [SemVer](https://semver.org/lang/es/).

## [Sin publicar]

### Añadido
- Pruebas automáticas en GitHub Actions (Windows, Python 3.9 y 3.13) con insignia en el README.
- README en inglés (la versión en español pasa a `README.es.md`).
- Análisis de seguridad con CodeQL y avisos de Dependabot para las dependencias.
- GIF de demostración en el README (`assets/demo.gif`, con datos de prueba).

### Corregido
- En Windows con Python 3.13, algunos archivos válidos (p. ej. `app.js?v=3`) se rechazaban de forma intermitente como «ruta local insegura». La comprobación ya no depende de `Path.resolve()`.

## [1.0.0] - 2026-12-13

### Añadido
- Copia de webs para verlas sin conexión: HTML, CSS (con `@import`), imágenes, `srcset`, fuentes y scripts.
- Reescritura de enlaces a rutas locales, respeto de `robots.txt`, redirecciones y gzip.
- Límites de profundidad, páginas y tamaño; detener y reanudar sin volver a descargar.
- Interfaz local en `127.0.0.1` con token por sesión, línea de comandos (`python -m ghostcopy`) e informe HTML.
- 15 pruebas contra una web de prueba local.

[Sin publicar]: https://github.com/3spC0d3x/GhostCopy/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/3spC0d3x/GhostCopy/releases/tag/v1.0.0
