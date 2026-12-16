"""Diagnóstico de errores (v1.2.1): «🩺 Analizar error» en Freefall y en Operaciones.

Por qué dos capas:
1. **Reglas locales** para los errores conocidos (no gastan IA y funcionan sin modelo):
   p. ej. «provider spec 'gemini' needs a model», claves que faltan, cuota agotada…
2. **La IA de la cascada de chat** lee el final de la consola (con los secretos ocultos)
   y el contexto de Nexus, y devuelve causa, pasos para arreglarlo y si conviene repetir.

Freefall no se usa para diagnosticar: es un agente que mira la pantalla, no un analista de
texto; para leer un traceback basta (y es más barato) un modelo de chat.
"""
from __future__ import annotations

import json
import platform
import re

from .config import VERSION, get_settings
from .db import connect, one, rows
from .copilot import to_html
from .models import chat_cascade, extract_json, resolve_freefall_spec
from .security import redact

# (patrón, causa, pasos) — en castellano; la IA, si la hay, responde en el idioma elegido.
RULES: list[tuple[str, str, list[str]]] = [
    (r"provider spec '([\w-]+)' needs a model",
     "En «Modelo de Freefall» solo se indicó el proveedor ({0}) y Freefall necesita proveedor:modelo.",
     ["Desde la 1.2.1 Nexus completa el modelo solo con el mejor de tu cascada: vuelve a lanzar la tarea.",
      "O deja vacío Ajustes › Modelo de Freefall para usar el primer modelo con visión de tu cascada.",
      "O escribe el modelo completo, por ejemplo gemini:gemini-2.5-flash."]),
    (r"(GEMINI_API_KEY|ANTHROPIC_API_KEY|OPENAI_API_KEY|OPENROUTER_API_KEY).*(not set|missing|required)",
     "Freefall no recibió la clave de API de {0}.",
     ["Comprueba en IA › proveedores y claves que ese proveedor aparece como ACTIVADA.",
      "Si acabas de poner la clave, vuelve a lanzar la tarea."]),
    (r"\b(401|unauthorized|invalid[_ ]api[_ ]key|authentication_error)\b",
     "El proveedor rechazó la clave de API (no válida, caducada o sin saldo).",
     ["Crea una clave nueva en la web del proveedor (botón ↗ Conseguir clave) y pégala con ✎ Editar ficha.",
      "Con Claude, revisa que la Console tenga saldo: la suscripción de claude.ai no sirve para la API."]),
    (r"\b(429|rate.?limit|quota|RESOURCE_EXHAUSTED)\b",
     "El modelo ha superado su cuota o su límite de peticiones.",
     ["Espera unos minutos: Nexus lo pausa y usa el siguiente de la cascada.",
      "Añade otro modelo a la cascada de chat para tener respaldo."]),
    (r"No module named '([\w.]+)'",
     "Falta el módulo de Python «{0}» en el entorno de Nexus.",
     ["Vuelve a ejecutar install.bat (instala Nexus, el motor Freefall y el control de escritorio).",
      "Si sigue, ejecuta run_tests.bat y envía el resultado."]),
    (r"(PermissionError|Access is denied|Acceso denegado)",
     "Windows no dio permiso sobre un archivo o carpeta.",
     ["Comprueba que la carpeta no está abierta en otro programa ni protegida.",
      "Evita carpetas del sistema; para discos externos, revisa que el disco sigue conectado."]),
    (r"(timed out|TimeoutExpired|ReadTimeout)",
     "La operación tardó más del tiempo máximo.",
     ["Divide la tarea en pasos más pequeños.",
      "Sube «Tiempo máximo por comando» en Ajustes si es un comando largo."]),
]


def local_hints(text: str) -> list[dict]:
    """Errores conocidos que se reconocen sin IA."""
    out = []
    for pattern, cause, steps in RULES:
        m = re.search(pattern, text, re.I)
        if m:
            g = m.group(1) if m.groups() else ""
            out.append({"cause": cause.format(g), "steps": steps})
    return out


def _source(kind: str, oid: int) -> dict:
    """Datos de lo que falló: ejecución de Freefall u operación (acción) del registro."""
    if kind == "freefall":
        r = one("SELECT * FROM freefall_runs WHERE id=?", (oid,))
        if not r:
            raise ValueError("Ejecución no encontrada.")
        return {"title": f"Freefall #{r['id']} · {r['task']}", "what": f"Tarea de Freefall ({r['mode']}) con proveedor {r['provider']}",
                "status": r["status"], "log": r["log"] or "", "exit_code": r.get("exit_code")}
    a = one("SELECT * FROM actions WHERE id=?", (oid,))
    if not a:
        raise ValueError("Operación no encontrada.")
    return {"title": f"Operación #{a['id']} · {a['tool']}", "what": f"Herramienta {a['tool']} con argumentos {a['args']}",
            "status": a["status"], "log": a["result"] or "", "exit_code": None}


def _context() -> str:
    s = get_settings()
    try:
        spec, _ = resolve_freefall_spec(s.get("freefall_provider") or "")
    except ValueError as e:
        spec = f"(no válido: {e})"
    models = rows("SELECT p.name provider, m.model_key, m.mtype FROM models m JOIN providers p ON p.id=m.provider_id "
                  "WHERE m.enabled=1 AND p.enabled=1 ORDER BY m.mtype, m.priority LIMIT 40")
    return json.dumps({"nexus": VERSION, "sistema": platform.platform(), "freefall_modelo_ajustes": s.get("freefall_provider") or "",
                       "freefall_modelo_resuelto": spec, "modelos_activos": models}, ensure_ascii=False)


SYSTEM = """Eres el técnico de soporte de Freefall Nexus (app local de Windows que controla el PC con IA y usa el motor Freefall).
Te paso lo que falló, el final de su salida de consola y el contexto de la instalación.
Responde SOLO con JSON: {"html": "explicación para la persona en HTML simple (p, ul, li, b, code), sin markdown",
"cause": "causa en una frase", "steps": ["paso concreto 1", "..."], "retry": true|false}
Sé concreto: nombra el menú exacto de Nexus (Ajustes, IA › proveedores y claves, IA › cascadas por tipo, Freefall › Diagnóstico).
No inventes funciones. Si el error es del propio programa (un fallo de código), dilo claramente. Responde en {lang}."""


async def analyze(kind: str, oid: int, session_id: str = "main") -> dict:
    src = _source(kind, oid)
    tail = redact(src["log"][-6000:])          # nunca enviamos claves a la IA
    hints = local_hints(tail)
    lang = {"es": "español", "en": "English"}.get(get_settings().get("language") or "es", "español")
    out = {"title": src["title"], "hints": hints, "ai": None, "model": None, "ai_error": None}
    try:
        res = await chat_cascade([
            {"role": "system", "content": SYSTEM.replace("{lang}", lang)},
            {"role": "user", "content": f"Qué falló: {src['what']}\nEstado: {src['status']} · código de salida: {src['exit_code']}\n"
                                        f"Contexto: {_context()}\nPistas locales: {json.dumps(hints, ensure_ascii=False)}\n"
                                        f"Final de la consola:\n{tail}"}], temperature=0.1, max_tokens=1500, json_mode=True)
        data = extract_json(res["answer"])
        out["model"] = f"{res['provider']} · {res['model']}"
        if not isinstance(data, dict):
            data = {"html": "", "cause": res["answer"][:1500], "steps": [], "retry": False}
        data["html"] = to_html({"html": str(data.get("html") or "")})   # limpieza en servidor (y otra en el navegador)
        data["steps"] = [str(x)[:400] for x in (data.get("steps") or [])][:10]
        out["ai"] = data
    except Exception as e:                      # sin modelos: quedan las pistas locales
        out["ai_error"] = str(e)[:300]
    cause = (out["ai"] or {}).get("cause") or (hints[0]["cause"] if hints else "Sin causa clara")
    with connect() as c:   # el diagnóstico queda en Resultados como informe
        c.execute("INSERT INTO results(kind,title,summary,ref,session_id) VALUES(?,?,?,?,?)",
                  ("informe", f"Diagnóstico · {src['title']}"[:200], json.dumps({"cause": cause, **out}, ensure_ascii=False)[:4000],
                   f"{kind}:{oid}", session_id))
    return out
