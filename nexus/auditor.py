"""Auditor estático (portado del Auto-Explorador de DevonMux y ampliado a Python/JS).

Flujo: recorre el proyecto → aplica reglas por línea y por archivo → agrupa
ocurrencias por (regla, archivo) → guarda hallazgos → crea tareas para los
críticos/altos → calcula una puntuación 0-100 → guarda un informe Markdown.

Es heurístico: sirve para priorizar revisión humana, no certifica seguridad.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from .db import connect, log_activity, one, rows
from .scanner import php_lint_file, walk
from .security import project_roots, redact, root_label, safe_root

CODE_EXT = {".php", ".phtml", ".js", ".mjs", ".ts", ".html", ".htm", ".css", ".py", ".sql", ".json", ".md", ".inc"}

# (id, severidad, urgencia, tipo, categoría, regex, título, descripción, extensiones o None=todas)
RULES = [
    ("hardcoded-secret", "critical", "inmediata", "vulnerabilidad", "seguridad",
     r"(api[_-]?key|secret|app_enc_key|db_pass|password|passwd|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]",
     "Posible credencial escrita en el código", "Mover credenciales fuera del código fuente y rotar las claves.", None),
    ("eval-usage", "critical", "inmediata", "vulnerabilidad", "seguridad", r"\b(eval|assert)\s*\(",
     "Ejecución dinámica peligrosa eval()/assert()", "Eliminar eval/assert y sustituir por lógica explícita.",
     {".php", ".phtml", ".js", ".mjs", ".ts", ".inc"}),
    ("cmd-injection", "critical", "inmediata", "vulnerabilidad", "seguridad",
     r"\b(exec|shell_exec|system|passthru|proc_open|popen)\s*\([^)]*\$", "Posible inyección de comandos del sistema",
     "Escapar argumentos (escapeshellarg) o evitar llamadas al sistema.", {".php", ".phtml", ".inc"}),
    ("unsafe-unserialize", "critical", "inmediata", "vulnerabilidad", "seguridad",
     r"\bunserialize\s*\(\s*\$_(GET|POST|COOKIE|REQUEST)", "unserialize() con datos del usuario",
     "Usar json_decode() o allowed_classes => false.", {".php", ".phtml", ".inc"}),
    ("lfi-rfi", "high", "alta", "vulnerabilidad", "seguridad",
     r"\b(include|include_once|require|require_once)\b[^;]*\$_(GET|POST|REQUEST|COOKIE)",
     "Inclusión dinámica de archivos (LFI/RFI)", "Restringir inclusiones a una lista blanca cerrada.", {".php", ".phtml", ".inc"}),
    ("sql-concat", "high", "alta", "vulnerabilidad", "seguridad",
     r"(SELECT|INSERT|UPDATE|DELETE)\b[^;]*(\.\s*\$|\{\s*\$|\$_(GET|POST|REQUEST))",
     "Consulta SQL concatenando variables (riesgo SQLi)", "Usar sentencias preparadas con parámetros.", {".php", ".phtml", ".inc"}),
    ("py-sql-format", "high", "alta", "vulnerabilidad", "seguridad",
     r"(execute|executemany)\s*\(\s*f?['\"].*(SELECT|INSERT|UPDATE|DELETE).*(\{|%s?\s*%|\+\s*\w)",
     "Consulta SQL construida con formato de cadenas", "Pasar los valores como parámetros (?, %s) al execute().", {".py"}),
    ("xss-output", "high", "alta", "vulnerabilidad", "seguridad", r"(echo|print|<\?=)\s+[^;]*\$_(GET|POST|REQUEST|COOKIE)",
     "Salida de entrada de usuario sin escapar (XSS)", "Escapar con htmlspecialchars($v, ENT_QUOTES, 'UTF-8').",
     {".php", ".phtml", ".inc"}),
    ("js-dom-xss", "high", "alta", "vulnerabilidad", "seguridad", r"\.(innerHTML|outerHTML)\s*=|document\.write\s*\(",
     "Inserción DOM potencialmente vulnerable a XSS", "Usar textContent o sanear el HTML.",
     {".js", ".mjs", ".ts", ".html", ".htm", ".php"}),
    ("py-shell-true", "high", "alta", "vulnerabilidad", "seguridad", r"subprocess\.\w+\([^)]*shell\s*=\s*True",
     "subprocess con shell=True", "Pasar una lista de argumentos y shell=False.", {".py"}),
    ("py-unsafe-load", "high", "alta", "vulnerabilidad", "seguridad", r"\bpickle\.loads?\(|yaml\.load\((?![^)]*Loader)",
     "Deserialización insegura (pickle/yaml.load)", "Usar json o yaml.safe_load con datos no confiables.", {".py"}),
    ("tls-off", "medium", "media", "vulnerabilidad", "seguridad", r"verify\s*=\s*False|CURLOPT_SSL_VERIFYPEER\s*,\s*(false|0)",
     "Verificación TLS desactivada", "Activar la verificación de certificados.", None),
    ("file-upload", "high", "alta", "vulnerabilidad", "seguridad", r"\bmove_uploaded_file\s*\(",
     "Subida de archivos: verificar tipo y extensión", "Validar MIME real (finfo), extensión y renombrar.", {".php", ".phtml", ".inc"}),
    ("weak-hash", "medium", "media", "vulnerabilidad", "seguridad", r"\b(md5|sha1)\s*\([^)]*(pass|pwd|clave|secret)",
     "Hash débil para contraseñas", "Usar password_hash()/bcrypt/argon2 o scrypt.", None),
    ("debug-enabled", "medium", "media", "error", "calidad",
     r"(display_errors['\"]?\s*,\s*['\"]?1|var_dump\s*\(|print_r\s*\(|phpinfo\s*\(|DEBUG\s*=\s*True)",
     "Modo debug o volcado de datos en el código", "Desactivar debug en producción y quitar volcados.", None),
    ("http-plain", "low", "baja", "mejora", "seguridad", r"http://(?!localhost|127\.0\.0\.1|www\.w3\.org|schemas\.)",
     "URL externa sin HTTPS", "Actualizar el enlace a HTTPS.", None),
    ("todo-mark", "low", "baja", "mejora", "calidad", r"\b(TODO|FIXME|XXX|HACK)\b",
     "Marca técnica pendiente (TODO/FIXME)", "Revisar y planificar su cierre.", None),
]
_COMPILED = [(r[0], r[1], r[2], r[3], r[4], re.compile(r[5], re.I if r[0] != "todo-mark" else 0), r[6], r[7], r[8]) for r in RULES]
SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _finding(rule, sev, urg, ftype, cat, rel, line, snippet, title, desc):
    return {"rule_id": rule, "severity": sev, "urgency": urg, "finding_type": ftype, "category": cat,
            "file_path": rel, "line_number": line, "snippet": redact(snippet)[:240], "title": title, "description": desc}


def audit_file(path: Path, rel: str) -> tuple[list[dict], int, bool]:
    """Devuelve (hallazgos, nº líneas, sintaxis_ok) de un archivo."""
    out: list[dict] = []
    name, ext = path.name.lower(), path.suffix.lower()
    if name == ".env" or name.startswith(".env."):
        out.append(_finding("exposed-sensitive-file", "high", "alta", "vulnerabilidad", "seguridad", rel, 1, name,
                            "Archivo .env dentro de la carpeta del proyecto", "Sacarlo de la raíz pública o bloquearlo."))
        return out, 0, True
    if ext in {".sql", ".bak"} or name in {"dump.sql", "backup.sql"}:
        out.append(_finding("exposed-sensitive-file", "high", "alta", "vulnerabilidad", "seguridad", rel, 1, name,
                            "Volcado SQL o copia expuesta", "Moverlo fuera de la carpeta pública o protegerlo."))
    if ext not in CODE_EXT:
        return out, 0, True
    try:
        if path.stat().st_size > 1_500_000:
            return out, 0, True
        content = path.read_text("utf-8", errors="replace")
    except OSError:
        return out, 0, True
    lines = content.splitlines()
    syntax_ok = True
    if ext == ".py":
        try:
            ast.parse(content)
        except SyntaxError as e:
            syntax_ok = False
            ln = e.lineno or 1
            out.append(_finding("py-syntax-error", "critical", "inmediata", "error", "sintaxis", rel, ln,
                                lines[ln - 1] if 0 < ln <= len(lines) else "", f"Error de sintaxis Python: {e.msg}",
                                f"El archivo no se puede importar (línea {ln})."))
    elif ext in {".php", ".phtml", ".inc"}:
        lint = php_lint_file(path)
        if lint and not lint[0]:
            syntax_ok = False
            m = re.search(r"on line (\d+)", lint[1])
            ln = int(m.group(1)) if m else 1
            out.append(_finding("php-syntax-error", "critical", "inmediata", "error", "sintaxis", rel, ln,
                                lines[ln - 1] if 0 < ln <= len(lines) else "", "Error de sintaxis PHP",
                                lint[1].strip()[:400]))
    elif ext == ".json":
        try:
            json.loads(content or "null")
        except ValueError as e:
            syntax_ok = False
            out.append(_finding("json-invalid", "high", "alta", "error", "sintaxis", rel, getattr(e, "lineno", 1), "",
                                "JSON no válido", str(e)[:300]))
    if len(lines) > 1500:
        out.append(_finding("large-file", "low", "baja", "mejora", "mantenibilidad", rel, 1, f"{len(lines)} líneas",
                            f"Archivo extenso ({len(lines)} líneas)", "Valorar dividirlo en módulos."))
    if ext in {".php", ".html", ".htm"} and re.search(r"<form[^>]+method=[\"']?post", content, re.I) and not re.search("csrf", content, re.I):
        out.append(_finding("missing-csrf-form", "medium", "media", "vulnerabilidad", "seguridad", rel, 1,
                            "<form method=POST>", "Formulario POST sin token CSRF aparente", "Añadir y verificar un token CSRF."))
    for idx, line in enumerate(lines):
        if len(line) > 2000:
            continue
        for rid, sev, urg, ftype, cat, rx, title, desc, exts in _COMPILED:
            if exts and ext not in exts:
                continue
            if rx.search(line):
                out.append(_finding(rid, sev, urg, ftype, cat, rel, idx + 1, line.strip()[:180], title, desc))
    return out, len(lines), syntax_ok


def _group(findings: list[dict]) -> list[dict]:
    grouped: dict[str, dict] = {}
    for f in findings:
        k = f["rule_id"] + "|" + f["file_path"]
        if k not in grouped:
            grouped[k] = {**f, "lines": [f["line_number"]]}
        else:
            grouped[k]["lines"].append(f["line_number"])
    out = []
    for g in grouped.values():
        n = len(g["lines"])
        if n > 1:
            ls = sorted({x for x in g["lines"] if x})
            g["title"] += f" ({n} ocurrencias)"
            g["snippet"] = "Líneas: " + ", ".join(map(str, ls[:18])) + ("…" if len(ls) > 18 else "") + " | " + g["snippet"]
        out.append(g)
    return sorted(out, key=lambda f: (SEV_ORDER.get(f["severity"], 9), f["file_path"]))


def run_audit(project_id: int, agent_name: str = "Auto-Explorador", create_tasks: bool = True) -> dict:
    project = one("SELECT * FROM projects WHERE id=?", (project_id,))
    if not project:
        raise ValueError("Proyecto no encontrado.")
    roots = project_roots(project_id)
    multi = len(roots) > 1
    findings: list[dict] = []
    files_done = 0
    file_stats = []
    for r in roots:
        try:
            base = safe_root(r["path"])
        except Exception:
            continue
        prefix = root_label(r) + "/" if multi else ""
        for p in walk(base, max_files=5000):
            rel = prefix + p.relative_to(base).as_posix()
            fs, nlines, ok = audit_file(p, rel)
            findings += fs
            files_done += 1
            file_stats.append((nlines, len(fs), project_id, rel))
        if not any((base / n).exists() for n in ("index.php", "index.html", "index.htm", "main.py", "app.py",
                                                    "package.json", "pyproject.toml", "README.md")):
            findings.append(_finding("no-entrypoint", "low", "baja", "mejora", "estructura", prefix or "/", 0, "",
                                     "Sin punto de entrada reconocible en la raíz",
                                     "Añadir index/README o documentar cómo arrancar el proyecto."))
    findings = _group(findings)
    now = datetime.now().isoformat(timespec="seconds")
    counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    tasks_created = 0
    with connect() as c:
        c.executemany("UPDATE files SET lines=?,issues=? WHERE project_id=? AND rel_path=?", file_stats)
        # Los hallazgos estáticos abiertos se recalculan; los resueltos/ignorados se respetan.
        c.execute("DELETE FROM findings WHERE project_id=? AND source='estatico' AND status='abierto'", (project_id,))
        for f in findings:
            counts[f["severity"]] = counts.get(f["severity"], 0) + 1
            h = hashlib.sha1(f"{project_id}|{f['rule_id']}|{f['file_path']}".encode()).hexdigest()
            prev = c.execute("SELECT id,status FROM findings WHERE hash=?", (h,)).fetchone()
            if prev and prev["status"] != "abierto":
                continue
            c.execute("""INSERT INTO findings(project_id,hash,rule_id,severity,urgency,finding_type,category,file_path,
                         line_number,snippet,title,description,status,source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?, 'abierto','estatico')
                         ON CONFLICT(hash) DO UPDATE SET snippet=excluded.snippet,title=excluded.title,line_number=excluded.line_number,
                         updated_at=CURRENT_TIMESTAMP""",
                      (project_id, h, f["rule_id"], f["severity"], f["urgency"], f["finding_type"], f["category"],
                       f["file_path"], f["line_number"], f["snippet"], f["title"], f["description"]))
            fid = c.execute("SELECT id FROM findings WHERE hash=?", (h,)).fetchone()["id"]
            if create_tasks and f["severity"] in ("critical", "high"):
                if not c.execute("SELECT 1 FROM tasks WHERE finding_id=?", (fid,)).fetchone():
                    c.execute("""INSERT INTO tasks(project_id,title,description,priority,status,source,finding_id)
                                 VALUES(?,?,?,?, 'pendiente','auditoria',?)""",
                              (project_id, f"[{f['urgency'].upper()}] {f['title']} — {f['file_path']}"[:200],
                               f["description"] + ("\n" + f["snippet"] if f["snippet"] else ""), "alta", fid))
                    tasks_created += 1
        # Tareas automáticas cuyo hallazgo ya no existe → se cierran solas.
        c.execute("""UPDATE tasks SET status='completada',completed_at=CURRENT_TIMESTAMP WHERE project_id=? AND source='auditoria'
                     AND status!='completada' AND finding_id IS NOT NULL AND finding_id NOT IN (SELECT id FROM findings)""", (project_id,))
        penalty = counts["critical"] * 18 + counts["high"] * 8 + counts["medium"] * 3 + counts["low"]
        score = max(0, min(100, 100 - penalty))
        c.execute("UPDATE projects SET score=? WHERE id=?", (score, project_id))
        body = _report_md(project["name"], agent_name, score, files_done, counts, findings, now)
        rid = c.execute("""INSERT INTO runs(project_id,goal,status,report,kind,score,counts,agent_name)
                           VALUES(?,?,?,?, 'auditoria',?,?,?)""",
                        (project_id, f"Auditoría estática ({files_done} archivos)", "completado", body, score,
                         json.dumps(counts), agent_name)).lastrowid
    log_activity(project_id, "audit", f"Puntuación {score} · {sum(counts.values())} hallazgos · {tasks_created} tareas")
    return {"run_id": rid, "files": files_done, "counts": counts, "score": score, "tasks_created": tasks_created,
            "findings": len(findings)}


def _report_md(name, agent, score, files, counts, findings, now) -> str:
    out = [f"# Informe de auditoría · {name}", "", f"- Fecha: {now}", f"- Agente: {agent}", f"- Archivos analizados: {files}",
           f"- **Puntuación: {score}/100**",
           f"- Críticos {counts['critical']} · Altos {counts['high']} · Medios {counts['medium']} · Bajos {counts['low']}", "",
           "| Severidad | Archivo | Línea | Hallazgo | Recomendación |", "|---|---|---|---|---|"]
    for f in findings[:400]:
        out.append(f"| {f['severity']} | {f['file_path']} | {f['line_number']} | {f['title'].replace('|', '/')} | "
                   f"{f['description'].replace('|', '/')[:160]} |")
    out += ["", "> Análisis heurístico: confirma cada hallazgo antes de corregir."]
    return "\n".join(out)


def findings_for(project_id: int, status: str | None = None) -> list[dict]:
    q = "SELECT * FROM findings WHERE project_id=?"
    args: list = [project_id]
    if status:
        q += " AND status=?"
        args.append(status)
    return rows(q + " ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, file_path", args)
