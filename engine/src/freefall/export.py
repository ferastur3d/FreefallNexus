"""Exportación de consumo de tokens, costes reales por IA y topes a CSV, JSON y HTML."""

from __future__ import annotations

import csv
import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .budget import BudgetGuard
from .config import Config
from .usage import UsageStore


def build_report(store: UsageStore, cfg: Config, *, window: str = "all", session_id: str = "") -> dict[str, Any]:
    totals = store.totals(window=window, session_id=session_id)
    models = store.by_model(window=window, session_id=session_id)
    budgets = BudgetGuard(store, cfg).summary_rows(session_id=session_id)
    entries = store.entries(window=window, session_id=session_id, limit=5000)
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "window": window,
        "summary": totals,
        "by_model": models,
        "budgets": budgets,
        "entries": entries,
    }


def _fmt_cost(cost: float | None, partial: bool = False) -> str:
    if cost is None:
        return "Tarifa no definida"
    suffix = " (+ sin tarifa)" if partial else ""
    return f"${cost:.4f}{suffix}"


def export_csv(store: UsageStore, out_path: str | Path, cfg: Config, *, window: str = "all", session_id: str = "") -> Path:
    rep = build_report(store, cfg, window=window, session_id=session_id)
    path = Path(out_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig para que Excel en Windows abra tildes y símbolos directamente sin caracteres raros.
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["RESUMEN POR MODELO", f"Ventana: {window}", f"Generado: {rep['generated_at']}"])
        w.writerow(
            [
                "Modelo",
                "Proveedor",
                "Llamadas",
                "Tokens Entrada",
                "Tokens Salida",
                "Tokens Totales",
                "Audio (s)",
                "Coste USD",
                "Origen Tarifa",
            ]
        )
        for m in rep["by_model"]:
            w.writerow(
                [
                    m["model"],
                    m["vendor"],
                    m["calls"],
                    m["input_tokens"],
                    m["output_tokens"],
                    m["total_tokens"],
                    m["audio_seconds"],
                    "" if m["cost_usd"] is None else f"{m['cost_usd']:.6f}",
                    m["pricing_source"],
                ]
            )
        w.writerow([])
        w.writerow(["DETALLE DE LLAMADAS"])
        w.writerow(
            [
                "ID",
                "Fecha UTC",
                "Session",
                "Task ID",
                "Rol",
                "Modelo",
                "Tokens Entrada",
                "Tokens Salida",
                "Audio (s)",
                "Coste USD",
                "Origen Tarifa",
            ]
        )
        for e in rep["entries"]:
            ts_str = datetime.fromtimestamp(e["ts"], timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            w.writerow(
                [
                    e["id"],
                    ts_str,
                    e["session_id"],
                    e["task_id"] or "",
                    e["role"],
                    e["model"],
                    e["input_tokens"],
                    e["output_tokens"],
                    e["audio_seconds"],
                    "" if e["cost_usd"] is None else f"{e['cost_usd']:.6f}",
                    e["pricing_source"],
                ]
            )
    return path


def export_json(store: UsageStore, out_path: str | Path, cfg: Config, *, window: str = "all", session_id: str = "") -> Path:
    rep = build_report(store, cfg, window=window, session_id=session_id)
    path = Path(out_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def export_html(store: UsageStore, out_path: str | Path, cfg: Config, *, window: str = "all", session_id: str = "") -> Path:
    rep = build_report(store, cfg, window=window, session_id=session_id)
    s = rep["summary"]
    esc = html.escape
    max_tok = max([m["total_tokens"] for m in rep["by_model"]] or [1])

    model_rows = []
    for m in rep["by_model"]:
        pct = min(100, round(m["total_tokens"] * 100 / max(1, max_tok)))
        cost_txt = _fmt_cost(m["cost_usd"], m["partial_unpriced"])
        badge = "Local / Gratis" if m["pricing_source"] == "local" else esc(m["pricing_source"])
        model_rows.append(
            f"<tr>"
            f"<td><strong>{esc(m['model'])}</strong><br><small class='muted'>{badge}</small></td>"
            f"<td class='num'>{m['calls']}</td>"
            f"<td class='num'>{m['input_tokens']:,}</td>"
            f"<td class='num'>{m['output_tokens']:,}</td>"
            f"<td><div class='bar-wrap'><div class='bar' style='width:{pct}%'></div></div>"
            f"<small>{m['total_tokens']:,} tok</small></td>"
            f"<td class='num cost'>{esc(cost_txt)}</td>"
            f"</tr>"
        )

    budget_cards = ""
    if rep["budgets"]:
        items = []
        for b in rep["budgets"]:
            lim = f"${b['limit_usd']:.2f}" if b["limit_usd"] > 0 else f"{b['token_limit']:,} tok"
            used = f"${b['spent_usd']:.4f}" if b["limit_usd"] > 0 else f"{b['tokens_used']:,} tok"
            pct = (
                min(100, round(b["spent_usd"] * 100 / b["limit_usd"]))
                if b["limit_usd"] > 0
                else min(100, round(b["tokens_used"] * 100 / max(1, b["token_limit"])))
            )
            cls = "danger" if b["exceeded"] else "ok"
            items.append(
                f"<div class='card'><div class='muted'>{esc(b['scope'])} ({esc(b['window'])})</div>"
                f"<div class='big'>{esc(used)} / {esc(lim)}</div>"
                f"<div class='bar-wrap'><div class='bar {cls}' style='width:{pct}%'></div></div></div>"
            )
        budget_cards = "<h2>Topes de gasto</h2><div class='grid'>" + "".join(items) + "</div>"

    unpriced_note = (
        f" (+ {s['unpriced_tokens']:,} tokens sin tarifa definida)" if s["unpriced_calls"] else ""
    )
    doc = f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Freefall — Reporte de uso y costes</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, sans-serif; margin: 32px auto; max-width: 960px; color: #0f172a; background: #f8fafc; padding: 0 16px; }}
  h1, h2 {{ margin: 0 0 12px; }}
  .muted {{ color: #64748b; font-size: 13px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin: 16px 0 24px; }}
  .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 16px; }}
  .big {{ font-size: 24px; font-weight: 700; margin-top: 6px; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; overflow: hidden; }}
  th, td {{ padding: 12px 14px; border-bottom: 1px solid #e2e8f0; text-align: left; font-size: 14px; }}
  th {{ background: #f1f5f9; font-weight: 600; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .cost {{ font-weight: 600; }}
  .bar-wrap {{ height: 8px; background: #e2e8f0; border-radius: 999px; overflow: hidden; margin-bottom: 4px; }}
  .bar {{ height: 100%; background: #2563eb; }}
  .bar.danger {{ background: #dc2626; }}
  .bar.ok {{ background: #16a34a; }}
  @media print {{ body {{ background: #fff; margin: 0; }} .card, table {{ border-color: #cbd5e1; }} }}
</style>
</head>
<body>
  <h1>Freefall — Reporte de Consumo y Costes</h1>
  <div class="muted">Ventana: {esc(window)} · Generado: {esc(rep["generated_at"])}</div>

  <div class="grid">
    <div class="card"><div class="muted">Gasto real calculado</div><div class="big">${s["cost_usd"]:.4f}</div><div class="muted">{esc(unpriced_note.strip())}</div></div>
    <div class="card"><div class="muted">Tokens totales</div><div class="big">{s["total_tokens"]:,}</div><div class="muted">{s["input_tokens"]:,} entrada · {s["output_tokens"]:,} salida</div></div>
    <div class="card"><div class="muted">Llamadas a IA</div><div class="big">{s["calls"]:,}</div><div class="muted">{s["audio_seconds"]:.1f} s de audio STT</div></div>
  </div>

  {budget_cards}

  <h2>Desglose por modelo de IA</h2>
  <table>
    <thead><tr><th>Modelo</th><th class="num">Llamadas</th><th class="num">Entrada</th><th class="num">Salida</th><th>Volumen</th><th class="num">Coste</th></tr></thead>
    <tbody>{"".join(model_rows) or '<tr><td colspan="6" class="muted">Sin registros en esta ventana.</td></tr>'}</tbody>
  </table>
</body>
</html>"""
    path = Path(out_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc, encoding="utf-8")
    return path