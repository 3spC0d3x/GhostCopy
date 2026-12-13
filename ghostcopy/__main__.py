"""Command line: python -m ghostcopy URL [opciones]   ·   sin URL abre la interfaz."""
from __future__ import annotations

import argparse
import signal
import sys

from .crawler import DEFAULT_UA, Copier, Settings


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ghostcopy", description="Copia una web para verla sin conexión.")
    p.add_argument("url", nargs="?", help="URL inicial. Sin URL se abre la interfaz gráfica.")
    p.add_argument("-o", "--salida", default="copias", help="carpeta de salida (por defecto ./copias)")
    p.add_argument("-n", "--nombre", default="", help="nombre del proyecto (por defecto, el dominio)")
    p.add_argument("-d", "--profundidad", type=int, default=5, help="profundidad máxima de páginas (0 = sin límite)")
    p.add_argument("--max-paginas", type=int, default=500, help="0 = sin límite")
    p.add_argument("--max-mb", type=float, default=500, help="tamaño total máximo en MB (0 = sin límite)")
    p.add_argument("--max-archivo-mb", type=float, default=50, help="tamaño máximo por archivo en MB (0 = sin límite)")
    p.add_argument("--espera", type=float, default=0.5, help="segundos entre peticiones al mismo servidor")
    p.add_argument("-c", "--hilos", type=int, default=2, help="descargas simultáneas")
    p.add_argument("--user-agent", default=DEFAULT_UA)
    p.add_argument("--ignorar-robots", action="store_true", help="no respetar robots.txt")
    p.add_argument("--sin-externos", action="store_true", help="no descargar recursos de otros dominios (CDN, fuentes)")
    p.add_argument("--subdominios", action="store_true", help="incluir subdominios del sitio")
    p.add_argument("--solo-carpeta", action="store_true", help="solo páginas bajo la carpeta de la URL inicial")
    p.add_argument("-i", "--incluir", action="append", default=[], help="patrón de páginas a incluir (repetible, * o re:)")
    p.add_argument("-x", "--excluir", action="append", default=[], help="patrón de URLs a excluir (repetible, * o re:)")
    p.add_argument("--desde-cero", action="store_true", help="no reanudar la copia anterior")
    p.add_argument("--puerto", type=int, default=8765, help="puerto de la interfaz (127.0.0.1)")
    p.add_argument("--no-navegador", action="store_true", help="no abrir el navegador al iniciar la interfaz")
    a = p.parse_args(argv)

    if not a.url:
        from .server import serve
        return serve(port=a.puerto, open_browser=not a.no_navegador)

    s = Settings(url=a.url, output_dir=a.salida, project=a.nombre, max_depth=a.profundidad,
                 max_pages=a.max_paginas, max_total_mb=a.max_mb, max_file_mb=a.max_archivo_mb,
                 delay=a.espera, concurrency=a.hilos, user_agent=a.user_agent,
                 respect_robots=not a.ignorar_robots, external_resources=not a.sin_externos,
                 subdomains=a.subdominios, stay_under_path=a.solo_carpeta,
                 include="\n".join(a.incluir), exclude="\n".join(a.excluir), resume=not a.desde_cero)
    try:
        s.validate()
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    def out(level, msg):
        print(f"[{level:5}] {msg}", flush=True)

    c = Copier(s, log=out)
    signal.signal(signal.SIGINT, lambda *_: (print("\nDeteniendo… (se guarda el progreso)"), c.stop()))
    summary = c.run()
    print(f"Informe: {c.root / 'informe.html'}")
    return 0 if summary["counts"].get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
