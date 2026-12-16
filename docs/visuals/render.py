"""Genera los diagramas del README (claro y oscuro) a partir de visuals.json.

Sigue el formato del «readme-visual-kit» (manifest v1: overview, architecture y
quickstart, con cada tarjeta respaldada por rangos de líneas del código fuente),
pero con el estilo HUD de Freefall Nexus y sin dependencias: solo Python estándar.

Uso (desde la raíz del proyecto):
    python docs/visuals/render.py           # valida las rutas/líneas y regenera los SVG
    python docs/visuals/render.py --check   # solo valida

Por qué validar: si el código cambia y una tarjeta apunta a líneas que ya no
existen, el diagrama miente. --check falla y te avisa antes de publicar.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

THEMES = {
    "dark": {"bg": "#070b16", "card": "#111a2e", "stroke": "#1f3a5a", "title": "#e6efff", "text": "#9fb2d4",
             "accent": "#22d3ee", "accent2": "#a855f7", "arrow": "#3b6b8f", "cmd_bg": "#050912", "cmd": "#67e8f9",
             "ev": "#5f7397"},
    "light": {"bg": "#f6f8fc", "card": "#ffffff", "stroke": "#cfdbec", "title": "#0b1324", "text": "#44546f",
              "accent": "#0e7490", "accent2": "#7c3aed", "arrow": "#94a9c6", "cmd_bg": "#eef3fa", "cmd": "#0e7490",
              "ev": "#7487a6"},
}
FONT = "Segoe UI, system-ui, -apple-system, Roboto, sans-serif"
MONO = "Cascadia Code, JetBrains Mono, Consolas, monospace"
KIND = {"overview": "PASO", "architecture": "PIEZA", "quickstart": "PASO"}


# ── Validación (mismas reglas básicas que el kit) ───────────────────────────
def validate(manifest: dict) -> list[str]:
    errors = []
    types = [d["type"] for d in manifest["diagrams"]]
    if sorted(types) != ["architecture", "overview", "quickstart"]:
        errors.append("Debe haber exactamente un overview, un architecture y un quickstart.")
    for d in manifest["diagrams"]:
        if not 2 <= len(d["nodes"]) <= 6:
            errors.append(f"{d['type']}: entre 2 y 6 tarjetas.")
        ids = {n["id"] for n in d["nodes"]}
        for e in d.get("edges", []):
            if e["from"] not in ids or e["to"] not in ids:
                errors.append(f"{d['type']}: flecha a una tarjeta inexistente {e}.")
        for n in d["nodes"]:
            if d["type"] == "quickstart" and not n.get("command"):
                errors.append(f"quickstart/{n['id']}: falta command.")
            for ev in n["evidence"]:
                p = (ROOT / ev["path"]).resolve()
                if ROOT not in p.parents or not p.is_file():
                    errors.append(f"{n['id']}: no existe {ev['path']}.")
                    continue
                total = len(p.read_text("utf-8").splitlines())
                if not 1 <= ev["start"] <= ev["end"] <= total or ev["end"] - ev["start"] >= 80:
                    errors.append(f"{n['id']}: líneas {ev['start']}-{ev['end']} fuera de {ev['path']} ({total} líneas).")
    return errors


# ── Utilidades de dibujo ────────────────────────────────────────────────────
def wrap(text: str, size: float, width: float) -> list[str]:
    """Corte de línea aproximado (sin medir fuentes): ~0.53 em por carácter."""
    per = max(8, int(width / (size * 0.53)))
    lines, cur = [], ""
    for word in text.split():
        if len(cur) + len(word) + 1 > per and cur:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    return lines + ([cur] if cur else [])


def card(x, y, w, n, idx, kind, t, compact=False) -> tuple[str, float]:
    """Dibuja una tarjeta y devuelve (svg, alto)."""
    pad = 20
    tsize, dsize = (19, 14.5) if compact else (22, 16)
    title = wrap(n["label"], tsize, w - 2 * pad)
    detail = wrap(n["detail"], dsize, w - 2 * pad)
    h = pad + 18 + 10 + len(title) * (tsize * 1.25) + 6 + len(detail) * (dsize * 1.45) + pad
    if n.get("command"):
        h += 44
    ev = " · ".join(f"{e['path']}:{e['start']}-{e['end']}" for e in n["evidence"][:2])
    h += 22
    out = [f'<g><rect x="{x}" y="{y}" width="{w}" height="{h:.0f}" rx="16" fill="{t["card"]}" stroke="{t["stroke"]}"/>',
           f'<rect x="{x}" y="{y + 18}" width="4" height="22" rx="2" fill="{t["accent"]}"/>',
           f'<text x="{x + pad}" y="{y + pad + 14}" font-size="12.5" font-weight="700" letter-spacing="2" fill="{t["accent"]}">'
           f'{idx:02d} / {KIND[kind]}</text>']
    cy = y + pad + 18 + 10
    for ln in title:
        cy += tsize * 1.2
        out.append(f'<text x="{x + pad}" y="{cy:.1f}" font-size="{tsize}" font-weight="650" fill="{t["title"]}">{escape(ln)}</text>')
    cy += 6
    for ln in detail:
        cy += dsize * 1.45
        out.append(f'<text x="{x + pad}" y="{cy:.1f}" font-size="{dsize}" fill="{t["text"]}">{escape(ln)}</text>')
    if n.get("command"):
        cy += 14
        out.append(f'<rect x="{x + pad}" y="{cy:.1f}" width="{w - 2 * pad}" height="32" rx="8" fill="{t["cmd_bg"]}" stroke="{t["stroke"]}"/>')
        out.append(f'<text x="{x + pad + 12}" y="{cy + 21:.1f}" font-family="{MONO}" font-size="14.5" fill="{t["cmd"]}">'
                   f'&gt; {escape(n["command"])}</text>')
        cy += 32
    out.append(f'<text x="{x + pad}" y="{y + h - 12:.1f}" font-family="{MONO}" font-size="11" fill="{t["ev"]}">{escape(ev)}</text>')
    out.append("</g>")
    return "".join(out), h


def header(m, d, t, width) -> tuple[str, float]:
    out = [f'<rect x="40" y="34" width="6" height="20" rx="3" fill="{t["accent"]}"/>',
           f'<text x="58" y="50" font-size="15" font-weight="700" letter-spacing="1.5" fill="{t["accent"]}">'
           f'{escape(m["project"].upper())} / {d["type"].upper()}</text>']
    y = 70
    for ln in wrap(d["title"], 34, width - 80):
        y += 42
        out.append(f'<text x="40" y="{y}" font-size="34" font-weight="700" fill="{t["title"]}">{escape(ln)}</text>')
    y += 10
    for ln in wrap(m["tagline"], 17, width - 80):
        y += 26
        out.append(f'<text x="40" y="{y}" font-size="17" fill="{t["text"]}">{escape(ln)}</text>')
    return "".join(out), y + 34


def arrow(x1, y1, x2, y2, t) -> str:
    my = (y1 + y2) / 2
    return (f'<path d="M {x1:.0f} {y1:.0f} C {x1:.0f} {my:.0f}, {x2:.0f} {my:.0f}, {x2:.0f} {y2 - 4:.0f}" fill="none" '
            f'stroke="{t["arrow"]}" stroke-width="2" marker-end="url(#a)"/>')


def wrap_svg(body, width, height, t, title, desc) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height:.0f}" viewBox="0 0 {width} {height:.0f}" '
            f'role="img" aria-labelledby="title desc"><title id="title">{escape(title)}</title><desc id="desc">{escape(desc)}</desc>'
            f'<defs><marker id="a" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto">'
            f'<path d="M 0 0 L 7 4 L 0 8" fill="none" stroke="{t["arrow"]}" stroke-width="1.5"/></marker>'
            f'<linearGradient id="g" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{t["accent"]}"/>'
            f'<stop offset="1" stop-color="{t["accent2"]}"/></linearGradient></defs>'
            f'<rect width="{width}" height="{height:.0f}" rx="24" fill="{t["bg"]}"/>'
            f'<rect x="40" y="{height - 26:.0f}" width="{width - 80}" height="3" rx="1.5" fill="url(#g)" opacity=".7"/>'
            f'<g font-family="{FONT}">{body}</g></svg>')


# ── Diagramas ───────────────────────────────────────────────────────────────
def render_linear(m, d, t) -> str:
    width = 820
    body, y = header(m, d, t, width)
    parts, gap = [], 34
    for i, n in enumerate(d["nodes"], 1):
        svg, h = card(40, y, width - 80, n, i, d["type"], t)
        parts.append(svg)
        if i < len(d["nodes"]):
            parts.append(arrow(width / 2, y + h, width / 2, y + h + gap, t))
        y += h + gap
    return wrap_svg(body + "".join(parts), width, y + 20, t, f'{m["project"]} — {d["title"]}',
                    " → ".join(n["label"] for n in d["nodes"]))


def render_arch(m, d, t) -> str:
    width = 1000
    body, y0 = header(m, d, t, width)
    nodes = {n["id"]: n for n in d["nodes"]}
    # Capas por camino más largo (DAG): cada pieza va debajo de todo lo que la usa.
    layer = {k: 0 for k in nodes}
    for _ in nodes:
        for e in d["edges"]:
            layer[e["to"]] = max(layer[e["to"]], layer[e["from"]] + 1)
    rows: dict[int, list[str]] = {}
    for k in nodes:  # conserva el orden del JSON dentro de cada capa
        rows.setdefault(layer[k], []).append(k)
    pos, parts, y, idx, gap = {}, [], y0, 1, 56
    for li in sorted(rows):
        ids = rows[li]
        cols = len(ids)
        w = (width - 80 - (cols - 1) * 24) / cols
        hs = []
        for c, k in enumerate(ids):
            x = 40 + c * (w + 24)
            svg, h = card(x, y, w, nodes[k], idx, "architecture", t, compact=cols > 1)
            idx += 1
            parts.append(svg)
            pos[k] = (x + w / 2, y, h)
            hs.append(h)
        # Alinea la base de la fila (las flechas salen del borde inferior de cada tarjeta).
        y += max(hs) + gap
    arrows = []
    for e in d["edges"]:
        x1, y1, h1 = pos[e["from"]]
        x2, y2, _ = pos[e["to"]]
        arrows.append(arrow(x1, y1 + h1, x2, y2, t))
    desc = "; ".join(f'{nodes[e["from"]]["label"]} → {nodes[e["to"]]["label"]}' for e in d["edges"])
    return wrap_svg(body + "".join(arrows) + "".join(parts), width, y, t, f'{m["project"]} — {d["title"]}', desc)


def main() -> int:
    manifest = json.loads((HERE / "visuals.json").read_text("utf-8"))
    errors = validate(manifest)
    if errors:
        print("\n".join("✗ " + e for e in errors))
        return 1
    print("✓ visuals.json válido: todas las tarjetas apuntan a líneas reales del código.")
    if "--check" in sys.argv:
        return 0
    for d in manifest["diagrams"]:
        for theme, t in THEMES.items():
            svg = render_arch(manifest, d, t) if d["type"] == "architecture" else render_linear(manifest, d, t)
            out = HERE / f'{d["type"]}.{theme}.svg'
            out.write_text(svg, "utf-8")
            print("  →", out.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
