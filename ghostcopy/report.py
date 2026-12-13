"""Report (informe.html + informe.json) and the ABRIR-COPIA.html shortcut."""
from __future__ import annotations

import html
import json
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from urllib.parse import quote

from . import __version__

_CSS = """
:root{--bg:#030509;--panel:#0a0c12;--line:#3a0f1a;--red:#ff405c;--cyan:#55f6ff;--yellow:#f5e642;--txt:#c9d1d9;--dim:#6b7280}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);font:14px/1.5 "Cascadia Mono",Consolas,ui-monospace,monospace}
body:after{content:"";position:fixed;inset:0;pointer-events:none;background:repeating-linear-gradient(0deg,rgba(255,255,255,.025) 0 1px,transparent 1px 3px)}
main{max-width:1100px;margin:0 auto;padding:28px}h1{color:var(--red);letter-spacing:.12em;font-size:20px;margin:0 0 4px}
h2{color:var(--cyan);font-size:13px;letter-spacing:.18em;text-transform:uppercase;margin:28px 0 8px}
.sub{color:var(--dim)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-top:18px}
.box{background:var(--panel);border:1px solid var(--line);padding:12px}.box b{display:block;font-size:22px;color:var(--yellow)}
.box span{font-size:11px;letter-spacing:.15em;color:var(--dim);text-transform:uppercase}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);font-size:12px}
td,th{padding:6px 8px;border-bottom:1px solid #1a1d26;text-align:left;vertical-align:top;word-break:break-all}
th{color:var(--dim);font-weight:normal;letter-spacing:.12em;text-transform:uppercase;font-size:11px}
a{color:var(--cyan)}.err{color:var(--red)}.muted{color:var(--dim)}
"""


def write_open_page(root: Path, rel_target: str) -> None:
    href = quote(rel_target, safe="/-._~")
    (root / "ABRIR-COPIA.html").write_text(
        f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url={href}">'
        f'<title>Abrir copia</title><a href="{href}">Abrir la copia</a>\n', encoding="utf-8")


def write_report(c, stopped: bool) -> dict:
    recs = list(c.records.values())
    counts = Counter(r.status for r in recs)
    for k in ("ok", "error", "skipped", "redirect", "queued"):
        counts.setdefault(k, 0)
    skipped_by = Counter(r.reason for r in recs if r.status == "skipped")
    types = Counter((r.ctype or "?") for r in recs if r.status == "ok")
    summary = {
        "tool": f"GhostCopy {__version__}",
        "start_url": c.s.url,
        "stopped": stopped,
        "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(c.started)),
        "duration_s": round(c.finished - c.started, 1),
        "bytes": c.bytes_done,
        "pages": c.pages_done,
        "counts": dict(counts),
        "skipped_by_reason": dict(skipped_by),
        "types": dict(types),
        "settings": asdict(c.s),
        "errors": [asdict(r) for r in recs if r.status == "error"],
        "skipped": [asdict(r) for r in recs if r.status == "skipped"],
    }
    (c.meta / "informe.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    e = html.escape
    def rows(items, cols):
        return "".join("<tr>" + "".join(f"<td>{e(str(getattr(r, k)))}</td>" for k in cols) + "</tr>" for r in items)

    errors = [r for r in recs if r.status == "error"]
    skipped = [r for r in recs if r.status == "skipped"]
    open_link = '<a href="ABRIR-COPIA.html">▶ Abrir la copia</a>' if (c.root / "ABRIR-COPIA.html").exists() else \
        '<span class="err">La página inicial no se pudo descargar.</span>'
    boxes = [("archivos", counts["ok"]), ("páginas", c.pages_done), ("tamaño", _human(c.bytes_done)),
             ("errores", counts["error"]), ("omitidas", counts["skipped"]), ("redirecciones", counts["redirect"]),
             ("pendientes", counts["queued"]), ("duración", f'{summary["duration_s"]} s')]
    doc = f"""<!doctype html><html lang="es"><meta charset="utf-8"><title>Informe GhostCopy · {e(c.s.project)}</title>
<style>{_CSS}</style><main>
<h1>GHOST//COPY · INFORME</h1>
<div class="sub">{e(c.s.url)} · {summary['started']} · {'DETENIDO POR EL USUARIO' if stopped else 'COMPLETADO'}</div>
<p>{open_link}</p>
<div class="grid">{''.join(f'<div class="box"><b>{e(str(v))}</b><span>{e(k)}</span></div>' for k, v in boxes)}</div>
<h2>Omitidas por motivo</h2>
<table><tr><th>motivo</th><th>cantidad</th></tr>{''.join(f'<tr><td>{e(k)}</td><td>{v}</td></tr>' for k, v in skipped_by.most_common())}</table>
<h2>Errores ({len(errors)})</h2>
<table><tr><th>url</th><th>motivo</th><th>enlazada desde</th></tr>{rows(errors[:2000], ('url', 'reason', 'referrer'))}</table>
<h2>Omitidas ({len(skipped)}{', se muestran 2000' if len(skipped) > 2000 else ''})</h2>
<table><tr><th>url</th><th>motivo</th><th>enlazada desde</th></tr>{rows(skipped[:2000], ('url', 'reason', 'referrer'))}</table>
<h2>Tipos de archivo</h2>
<table><tr><th>tipo</th><th>cantidad</th></tr>{''.join(f'<tr><td>{e(k)}</td><td>{v}</td></tr>' for k, v in types.most_common())}</table>
<p class="muted">Generado por GhostCopy {__version__}. Datos completos en .ghostcopy/informe.json</p>
</main></html>"""
    (c.root / "informe.html").write_text(doc, encoding="utf-8")
    return summary


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"
