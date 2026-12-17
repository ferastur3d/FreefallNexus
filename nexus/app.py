"""API HTTP de Freefall Nexus (FastAPI).

Organización por zonas, igual que la interfaz:
  /api/dashboard · /api/projects · /api/ide · /api/tasks · /api/notes · /api/findings · /api/runs
  /api/agents · /api/skills · /api/packages · /api/providers · /api/models · /api/chains
  /api/copilot · /api/actions · /api/pc · /api/freefall · /api/settings · /api/team
"""
from __future__ import annotations

import json
import mimetypes
import platform
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import Response, FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import agents as agents_mod
from . import remote
from . import auditor, copilot, diagnose, freefall_bridge, ide, packages, pccontrol, scanner
from .auth import ROLES, authenticate, create_user, issue_token, verify_password
from .config import CAPTURES, VERSION, encrypt_secret, get_settings, save_settings
from .db import connect, execute, init_db, log_activity, one, rows
from .models import PROVIDER_PRESETS, discover_provider, first_run_discovery, list_models
from .security import PathError, resolve, safe_root

WEB = Path(__file__).resolve().parent.parent / "web"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Arranque: BD y migraciones, paquetes del sistema, ejecuciones huérfanas y
    (solo la primera vez) búsqueda de modelos locales (Ollama / LM Studio)."""
    init_db()
    packages.seed_packs()
    freefall_bridge.mark_orphans()
    _upgrade_v12()
    if not one("SELECT value FROM app_meta WHERE key='first_model_discovery'"):
        await first_run_discovery()
        with connect() as c:
            c.execute("INSERT OR REPLACE INTO app_meta(key,value) VALUES('first_model_discovery','done')")
    yield


def _upgrade_v12() -> None:
    """Una sola vez: clasifica por tipo los modelos detectados con versiones anteriores
    y enlaza los proveedores antiguos con su entrada del catálogo."""
    if one("SELECT value FROM app_meta WHERE key='upgrade_v12'"):
        return
    from .ai_catalog import CATALOG, capabilities_for, classify
    with connect() as c:
        for m in c.execute("SELECT id,model_key FROM models").fetchall():
            t = classify(m["model_key"])
            c.execute("UPDATE models SET mtype=?,capabilities=? WHERE id=?", (t, json.dumps(capabilities_for(t, m["model_key"])), m["id"]))
        for k, spec in CATALOG.items():
            c.execute("UPDATE providers SET catalog_key=?,key_url=? WHERE endpoint=? AND (catalog_key IS NULL OR catalog_key='')",
                      (k, spec["key_url"], spec["endpoint"]))
        c.execute("INSERT OR REPLACE INTO app_meta(key,value) VALUES('upgrade_v12','done')")


app = FastAPI(title="Freefall Nexus", version=VERSION, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB), name="static")


# ── Errores uniformes: siempre {"detail": "..."} en español ────────────────
def _err(e: Exception, status: int = 400):
    if isinstance(e, HTTPException):
        raise e
    if isinstance(e, PermissionError):
        raise HTTPException(403, str(e))
    if isinstance(e, FileNotFoundError):
        raise HTTPException(404, "No existe esa ruta.")
    raise HTTPException(status, str(e) or e.__class__.__name__)


# ── Seguridad en modo equipo ────────────────────────────────────────────────
PUBLIC = ("/api/team/status", "/api/team/bootstrap", "/api/auth/login", "/api/health", "/api/i18n")
HOST_ONLY = ("/api/pc", "/api/freefall", "/api/actions", "/api/copilot", "/api/system", "/api/settings")
GLOBAL_CONFIG = ("/api/providers", "/api/models", "/api/chains", "/api/agents", "/api/skills", "/api/packages",
                 "/api/ai", "/api/folders", "/api/languages")


def _deny(msg, code=403):
    return JSONResponse({"detail": msg}, status_code=code)


# ── Defensa contra otras webs abiertas en el mismo navegador ────────────────
# Una página maliciosa puede intentar hablar con http://127.0.0.1:8790 (CSRF) o
# apuntar su propio dominio a 127.0.0.1 (DNS rebinding) para usar la API, que
# puede ejecutar comandos en el PC. Tres barreras independientes:
#   1. Host: solo se atiende a nombres conocidos (localhost, IP, nombre del equipo,
#      allowed_hosts). Un dominio ajeno que «rebota» a 127.0.0.1 se rechaza.
#   2. Origin: si el navegador manda Origin en un POST/PUT/DELETE, debe ser el nuestro.
#   3. X-Nexus: los métodos que cambian algo exigen esta cabecera propia. Un formulario
#      o un fetch «simple» de otra web no puede añadirla sin una consulta previa CORS,
#      que Nexus nunca autoriza.
UNSAFE = ("POST", "PUT", "PATCH", "DELETE")
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "frame-ancestors 'none'",
}


def _host_name(value: str) -> str:
    """'Ejemplo.com:8790' -> 'ejemplo.com'; '[::1]:8790' -> '::1'."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        return value[1:value.find("]")] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def _is_ip(name: str) -> bool:
    import ipaddress
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def host_allowed(host_header: str, settings: dict) -> bool:
    import socket
    name = _host_name(host_header)
    if not name:
        return False
    if name in LOOPBACK_HOSTS or name.endswith(".localhost") or _is_ip(name):
        return True
    if not settings.get("team_mode"):
        return False
    machine = socket.gethostname().lower()
    raw = settings.get("allowed_hosts") or []
    if isinstance(raw, str):  # tolera "a, b" si alguien edita settings.json a mano
        raw = raw.split(",")
    extra = {str(h).strip().lower() for h in raw if str(h).strip()}
    return name in {machine, machine + ".local", machine + ".lan"} | extra


def _origin_matches(origin: str, host_header: str) -> bool:
    from urllib.parse import urlsplit
    if not origin or origin == "null":
        return False
    return urlsplit(origin).netloc.lower() == (host_header or "").lower()


@app.middleware("http")
async def team_security(request: Request, call_next):
    response = await _guard(request, call_next)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    return response


def _member(project_id: int | None, user: dict) -> dict | None:
    """Permiso del usuario sobre un proyecto: directo o heredado de su carpeta del sistema."""
    if project_id is None:
        return {"permission": "write"}  # objetos sin proyecto (tareas generales)
    direct = one("SELECT permission FROM project_members WHERE project_id=? AND user_id=?", (int(project_id), user["id"]))
    via = one("""SELECT fm.permission FROM projects p JOIN folder_members fm ON fm.folder_id=p.folder_id
                 WHERE p.id=? AND fm.user_id=?""", (int(project_id), user["id"]))
    if direct and via:  # gana el permiso más amplio
        return direct if direct["permission"] == "write" else via
    return direct or via


# Objetos que pertenecen a un proyecto y se piden por su id: /api/<zona>/<id>
OBJECT_TABLES = {"tasks": "tasks", "notes": "notes", "findings": "findings", "runs": "runs",
                 "ghosts": "ghost_files", "changelog": "changelog", "results": "results"}


async def _guard(request: Request, call_next):
    s = get_settings()
    path, method = request.url.path, request.method.upper()
    host = request.headers.get("host", "")
    if path.startswith("/api/") or path == "/":
        if not host_allowed(host, s):
            return _deny("Nombre de host no permitido. Abre Nexus con http://127.0.0.1 o añade el nombre en Ajustes › allowed_hosts.")
    if path.startswith("/api/") and method in UNSAFE:
        origin = request.headers.get("origin")
        if origin is not None and not _origin_matches(origin, host):
            return _deny("Petición de otro origen rechazada.")
        if request.headers.get("x-nexus") != "1":
            return _deny("Falta la cabecera X-Nexus: las acciones solo se aceptan desde la propia interfaz.")
    remote = bool(request.client and request.client.host not in ("127.0.0.1", "::1", "testclient", "localhost"))
    # /api/i18n/<código> es público: la pantalla de acceso también se traduce (solo devuelve textos de la interfaz).
    if not path.startswith("/api/") or path in PUBLIC or path.startswith(("/api/invite/", "/api/i18n/")):
        return await call_next(request)
    if not s.get("team_mode"):
        # Modo individual: solo se atiende desde el propio ordenador.
        if remote:
            return _deny("Activa primero el modo equipo desde el propio ordenador.")
        return await call_next(request)
    token = request.headers.get("authorization", "").replace("Bearer ", "", 1).strip()
    user = authenticate(token)
    if not user:
        return _deny("Sesión necesaria. Inicia sesión con tu cuenta.", 401)
    request.state.user = user
    role, write = user["role"], method not in ("GET", "HEAD", "OPTIONS")
    if path.startswith(HOST_ONLY) and role != "admin":
        return _deny("El control del ordenador anfitrión está reservado a administración.")
    if re.match(r"^/api/projects/\d+/open-native$", path) and role != "admin":
        # Abrir un archivo con su aplicación = ejecutarlo en el anfitrión (.bat, .exe, .ps1...).
        return _deny("Abrir archivos en el ordenador anfitrión está reservado a administración.")
    if write and role == "viewer" and path != "/api/auth/logout":
        return _deny("Tu cuenta es de solo lectura.")
    if write and path.startswith(GLOBAL_CONFIG) and role not in ("admin", "manager"):
        return _deny("Se requieren permisos de responsable para cambiar la configuración global.")
    if role not in ("admin", "manager"):
        pid: int | None = None
        found = False
        m = re.match(r"^/api/(?:projects|ide)/(\d+)(?:/|$)", path)
        if m:
            pid, found = int(m.group(1)), True
        m2 = re.match(r"^/api/(tasks|notes|findings|runs|ghosts|changelog|results)/(\d+)(?:/|$)", path)
        if m2:
            obj = one(f"SELECT project_id FROM {OBJECT_TABLES[m2.group(1)]} WHERE id=?", (int(m2.group(2)),))
            if obj:
                pid, found = obj["project_id"], True
        if found:
            mem = _member(pid, user)
            if not mem:
                return _deny("No tienes acceso asignado a este proyecto.")
            if write and mem["permission"] != "write":
                return _deny("Tienes acceso de lectura a este proyecto.")
    if write and path in ("/api/projects", "/api/projects/inspect") and role not in ("admin", "manager"):
        return _deny("Solo administración o responsables registran proyectos.")
    return await call_next(request)


def require_project_write(request: Request, project_id) -> None:
    """Comprobación para altas/cambios que indican el proyecto en el cuerpo (no en la URL)."""
    u = _user(request)
    if not u or u["role"] in ("admin", "manager") or project_id in (None, "", 0):
        return
    mem = _member(int(project_id), u)
    if not mem or mem["permission"] != "write":
        raise HTTPException(403, "No tienes permiso de escritura en ese proyecto.")


def _user(request: Request):
    return getattr(request.state, "user", None)


def _visible_projects(request: Request) -> set[int] | None:
    u = _user(request)
    if not u or u["role"] in ("admin", "manager"):
        return None
    direct = {x["project_id"] for x in rows("SELECT project_id FROM project_members WHERE user_id=?", (u["id"],))}
    via = {x["id"] for x in rows("SELECT p.id FROM projects p JOIN folder_members fm ON fm.folder_id=p.folder_id WHERE fm.user_id=?",
                                 (u["id"],))}
    return direct | via


def _filter(request: Request, items: list[dict], key="project_id") -> list[dict]:
    allowed = _visible_projects(request)
    return items if allowed is None else [x for x in items if x.get(key) in allowed]


@app.get("/", response_class=HTMLResponse)
def home():
    return (WEB / "index.html").read_text("utf-8")


@app.get("/api/health")
def health():
    return {"ok": True, "version": VERSION, "os": platform.system()}


# ── Panel de control ────────────────────────────────────────────────────────
@app.get("/api/dashboard")
def dashboard(request: Request):
    n = lambda sql, a=(): one(sql, a)["n"]  # noqa: E731
    ff = freefall_bridge.status() if not _visible_projects(request) else {}
    return {
        "projects": n("SELECT COUNT(*) n FROM projects"),
        "tasks_pending": n("SELECT COUNT(*) n FROM tasks WHERE status='pendiente'"),
        "tasks_doing": n("SELECT COUNT(*) n FROM tasks WHERE status='en curso'"),
        "tasks_done": n("SELECT COUNT(*) n FROM tasks WHERE status='completada'"),
        "tasks_overdue": n("SELECT COUNT(*) n FROM tasks WHERE status!='completada' AND due_date!='' AND due_date < date('now')"),
        "actions_pending": n("SELECT COUNT(*) n FROM actions WHERE status='pendiente'"),
        "actions_done_today": n("SELECT COUNT(*) n FROM actions WHERE status='hecho' AND date(executed_at)=date('now')"),
        "results_today": n("SELECT COUNT(*) n FROM results WHERE date(created_at)=date('now')"),
        "findings_critical": n("SELECT COUNT(*) n FROM findings WHERE status='abierto' AND severity IN ('critical','high')"),
        "ghosts": n("SELECT COUNT(*) n FROM ghost_files"),
        "models": n("SELECT COUNT(*) n FROM models WHERE enabled=1"),
        "agents": n("SELECT COUNT(*) n FROM agents WHERE enabled=1"),
        "packages_installed": n("SELECT COUNT(*) n FROM package_installs"),
        "freefall_running": n("SELECT COUNT(*) n FROM freefall_runs WHERE status='ejecutando'"),
        "freefall_installed": ff.get("installed", False),
        "desktop": pccontrol.desktop_status()["supported"],
        "autonomy": get_settings().get("autonomy"),
    }


# ── Proyectos ───────────────────────────────────────────────────────────────
@app.get("/api/projects")
def projects_list(request: Request):
    data = rows("""SELECT p.id,p.name,p.path,p.status,p.read_only,p.score,p.last_scan,p.created_at,
                   (SELECT COUNT(*) FROM files f WHERE f.project_id=p.id) file_count,
                   (SELECT COUNT(*) FROM project_roots r WHERE r.project_id=p.id) root_count,
                   (SELECT COUNT(*) FROM tasks t WHERE t.project_id=p.id AND t.status!='completada') task_count,
                   (SELECT COUNT(*) FROM findings x WHERE x.project_id=p.id AND x.status='abierto' AND x.severity IN ('critical','high')) risk_count
                   FROM projects p ORDER BY p.name COLLATE NOCASE""")
    return _filter(request, data, "id")


@app.post("/api/projects/inspect")
def projects_inspect(data: dict = Body(...)):
    try:
        raw = str(data.get("path", "")).strip()
        target = Path(raw).expanduser()
        if raw and target.is_absolute() and not target.exists():
            # No es un error: al guardar el proyecto la carpeta se creará.
            return {"exists": False, "path": str(target), "name": target.name}
        return {"exists": True, **scanner.inspect_folder(raw)}
    except Exception as e:
        _err(e)


def _create_project(path: str, name: str = "", description: str = "", read_only: bool = True) -> dict:
    root = safe_root(path)
    old = one("SELECT * FROM projects WHERE path=?", (str(root),)) or one(
        "SELECT p.* FROM project_roots r JOIN projects p ON p.id=r.project_id WHERE r.path=?", (str(root),))
    if old:
        return {"project": old, "already_registered": True}
    folder = _folder_of(root)
    with connect() as c:
        pid = c.execute("INSERT INTO projects(name,path,read_only,description,folder_id) VALUES(?,?,?,?,?)",
                        (name.strip() or root.name, str(root), int(read_only), description, folder)).lastrowid
        c.execute("INSERT OR IGNORE INTO project_roots(project_id,path,label) VALUES(?,?,?)", (pid, str(root), root.name))
    scan = scanner.scan_project(pid)
    return {"project": one("SELECT * FROM projects WHERE id=?", (pid,)), "already_registered": False, "scan": scan}


_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _folder_of(path: Path) -> int | None:
    """Carpeta del sistema que contiene la ruta (la más concreta), si la hay."""
    best = None
    for f in rows("SELECT id,path FROM system_folders"):
        fp = Path(f["path"])
        if (path == fp or fp in path.parents) and (best is None or len(f["path"]) > len(best[1])):
            best = (f["id"], f["path"])
    return best[0] if best else None


def _new_project(name: str, path: str, description: str, read_only: bool) -> dict:
    """Proyecto nuevo con nombre y carpeta opcional.
    - Sin carpeta: se crea en la carpeta base de proyectos (Ajustes › projects_base) con el nombre del proyecto.
    - Con carpeta que existe: se asocia tal cual.
    - Con carpeta que no existe: se crea al guardar."""
    from .config import WORKSPACE
    name = (name or "").strip()
    path = (path or "").strip()
    if not path:
        if not name:
            raise ValueError("Escribe un nombre o elige una carpeta.")
        safe = _BAD_CHARS.sub("_", name).strip(" .") or "proyecto"
        base = Path(get_settings().get("projects_base") or (WORKSPACE / "proyectos")).expanduser()
        target = base / safe
    else:
        target = Path(path).expanduser()
        if not target.is_absolute():
            raise ValueError("Indica la ruta completa de la carpeta (por ejemplo C:\\Proyectos\\mi-app).")
    if target.exists() and not target.is_dir():
        raise ValueError("Esa ruta es un archivo, no una carpeta.")
    created = not target.exists()
    target.mkdir(parents=True, exist_ok=True)
    r = _create_project(str(target), name or target.name, description, read_only)
    return {**r, "folder_created": created}


@app.post("/api/projects")
def projects_create(data: dict = Body(...)):
    """mode=new → nombre + carpeta opcional (se crea si no existe);
    mode=single → un proyecto con una carpeta existente; mode=split → uno por cada subcarpeta elegida."""
    try:
        ro = bool(data.get("read_only", True))
        if data.get("mode") == "new":
            return _new_project(str(data.get("name", "")), str(data.get("path", "")), str(data.get("description", "")), ro)
        if data.get("mode") == "split":
            subs = data.get("subfolders") or []
            if not subs:
                raise ValueError("Marca al menos una subcarpeta.")
            parent = safe_root(str(data.get("path", "")))
            created = []
            for sp in subs:
                p = safe_root(sp)
                if parent not in p.parents:
                    raise ValueError(f"{sp} no está dentro de la carpeta elegida.")
                created.append(_create_project(str(p), p.name, "", ro))
            return {"created": created, "count": len(created)}
        return _create_project(str(data.get("path", "")), str(data.get("name", "")), str(data.get("description", "")), ro)
    except Exception as e:
        _err(e)


def _project(pid: int) -> dict:
    p = one("SELECT * FROM projects WHERE id=?", (pid,))
    if not p:
        raise HTTPException(404, "Proyecto no encontrado.")
    return p


@app.get("/api/projects/{pid}")
def project_get(pid: int):
    p = _project(pid)
    counts = {
        "files": one("SELECT COUNT(*) n FROM files WHERE project_id=?", (pid,))["n"],
        "tasks": one("SELECT COUNT(*) n FROM tasks WHERE project_id=? AND status!='completada'", (pid,))["n"],
        "notes": one("SELECT COUNT(*) n FROM notes WHERE project_id=?", (pid,))["n"],
        "findings": one("SELECT COUNT(*) n FROM findings WHERE project_id=? AND status='abierto'", (pid,))["n"],
        "runs": one("SELECT COUNT(*) n FROM runs WHERE project_id=?", (pid,))["n"],
        "changes": one("SELECT COUNT(*) n FROM changelog WHERE project_id=?", (pid,))["n"],
        "ghosts": one("SELECT COUNT(*) n FROM ghost_files WHERE project_id=?", (pid,))["n"],
    }
    return {"project": p, "roots": rows("SELECT * FROM project_roots WHERE project_id=? ORDER BY id", (pid,)),
            "counts": counts, "map": scanner.project_map(pid)}


@app.put("/api/projects/{pid}")
def project_update(pid: int, data: dict = Body(...)):
    p = _project(pid)
    fields = {k: data.get(k, p[k]) for k in ("name", "description", "project_text", "summary", "status")}
    fields["read_only"] = int(bool(data.get("read_only", p["read_only"])))
    with connect() as c:
        c.execute("UPDATE projects SET name=?,description=?,project_text=?,summary=?,status=?,read_only=? WHERE id=?",
                  (*fields.values(), pid))
    return one("SELECT * FROM projects WHERE id=?", (pid,))


@app.delete("/api/projects/{pid}")
def project_delete(pid: int):
    """Da de baja el proyecto en Nexus (tareas, notas, índice…). NO borra archivos del disco."""
    p = _project(pid)
    with connect() as c:
        c.execute("DELETE FROM projects WHERE id=?", (pid,))
    log_activity(None, "project_removed", p["name"])
    return {"ok": True, "name": p["name"]}


@app.post("/api/projects/{pid}/roots")
def project_add_root(pid: int, data: dict = Body(...)):
    _project(pid)
    try:
        r = safe_root(str(data.get("path", "")))
        label = (data.get("label") or r.name).strip().replace("/", "-")
        existing = {x["label"] for x in rows("SELECT label FROM project_roots WHERE project_id=?", (pid,))}
        base, n = label, 2
        while label in existing:
            label, n = f"{base} ({n})", n + 1
        with connect() as c:
            c.execute("INSERT INTO project_roots(project_id,path,label) VALUES(?,?,?)", (pid, str(r), label))
    except Exception as e:
        if "UNIQUE" in str(e):
            raise HTTPException(409, "Esa carpeta ya está asociada a un proyecto.")
        _err(e)
    return scanner.scan_project(pid)


@app.delete("/api/projects/{pid}/roots/{rid}")
def project_remove_root(pid: int, rid: int):
    roots = rows("SELECT * FROM project_roots WHERE project_id=?", (pid,))
    if len(roots) <= 1:
        raise HTTPException(400, "Un proyecto debe conservar al menos una carpeta.")
    with connect() as c:
        c.execute("DELETE FROM project_roots WHERE id=? AND project_id=?", (rid, pid))
        rest = c.execute("SELECT path FROM project_roots WHERE project_id=? ORDER BY id LIMIT 1", (pid,)).fetchone()
        c.execute("UPDATE projects SET path=? WHERE id=?", (rest["path"], pid))
    return scanner.scan_project(pid)


@app.post("/api/projects/{pid}/scan")
def project_scan(pid: int):
    _project(pid)
    return scanner.scan_project(pid)


@app.get("/api/projects/{pid}/tree")
def project_tree(pid: int, path: str = ""):
    try:
        return scanner.list_dir(pid, path)
    except Exception as e:
        _err(e)


@app.get("/api/projects/{pid}/file")
def project_file(pid: int, path: str):
    try:
        return scanner.read_file(pid, path)
    except Exception as e:
        _err(e)


@app.get("/api/projects/{pid}/raw")
def project_raw(pid: int, path: str):
    try:
        _b, p, _n = resolve(pid, path)
        if not p.is_file():
            raise ValueError("No es un archivo.")
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        # El archivo es del proyecto (no confiable): nunca debe ejecutar scripts con el origen de Nexus.
        # sandbox = sin scripts ni cookies; las imágenes de mapa de bits se muestran, lo demás se descarga.
        inline = mime.startswith("image/") and mime != "image/svg+xml"
        headers = {"Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'; style-src 'unsafe-inline'",
                   "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
        if mime == "image/svg+xml":
            inline = True  # el IDE la muestra como <img>, donde los scripts no corren; abierta sola, el sandbox los bloquea
        return FileResponse(p, media_type=mime, headers=headers,
                            content_disposition_type="inline" if inline else "attachment", filename=p.name)
    except Exception as e:
        _err(e)


@app.post("/api/projects/{pid}/open-native")
def project_open_native(pid: int, data: dict = Body(...)):
    """Abre el archivo/carpeta en Windows (Explorador o su aplicación). Acción local pedida con un clic."""
    try:
        _b, p, n = resolve(pid, str(data.get("path", "")))
        res = pccontrol.open_target(str(p))
        with connect() as c:
            c.execute("INSERT INTO actions(source,tool,args,risk,status,reason,result,executed_at) VALUES('explorador','open_path',?,"
                      "'bajo','hecho','Abierto desde el explorador',?,CURRENT_TIMESTAMP)", (json.dumps({"path": str(p)}), json.dumps(res)))
        return res
    except Exception as e:
        _err(e)


@app.get("/api/projects/{pid}/files")
def project_files(pid: int):
    return rows("SELECT rel_path,ext,size,mtime,lines,issues FROM files WHERE project_id=? ORDER BY rel_path", (pid,))


@app.get("/api/projects/{pid}/changelog")
def project_changelog(pid: int):
    return rows("SELECT * FROM changelog WHERE project_id=? ORDER BY id DESC LIMIT 500", (pid,))


@app.get("/api/projects/{pid}/ghosts")
def project_ghosts(pid: int):
    return rows("SELECT id,file_path,origin,created_at,length(content) size FROM ghost_files WHERE project_id=? ORDER BY id DESC", (pid,))


@app.post("/api/projects/{pid}/audit")
def project_audit(pid: int):
    try:
        return auditor.run_audit(pid)
    except Exception as e:
        _err(e)


@app.post("/api/projects/{pid}/agents/run")
async def project_agents(pid: int, data: dict = Body(...)):
    try:
        return await agents_mod.coordinate(pid, str(data.get("goal") or "Análisis general del proyecto"), data.get("agent_ids") or None)
    except Exception as e:
        _err(e)


# ── IDE ─────────────────────────────────────────────────────────────────────
@app.post("/api/ide/{pid}/save")
def ide_save(pid: int, request: Request, data: dict = Body(...)):
    try:
        u = _user(request)
        return ide.save_file(pid, str(data["path"]), str(data.get("content", "")), str(data.get("note", "")), u["username"] if u else "local")
    except Exception as e:
        _err(e)


@app.post("/api/ide/{pid}/create")
def ide_create(pid: int, data: dict = Body(...)):
    try:
        if data.get("kind") == "folder":
            return ide.create_folder(pid, str(data["path"]))
        return ide.create_file(pid, str(data["path"]), str(data.get("content", "")))
    except Exception as e:
        _err(e)


@app.post("/api/ide/{pid}/rename")
def ide_rename(pid: int, data: dict = Body(...)):
    try:
        return ide.rename(pid, str(data["old"]), str(data["new"]))
    except Exception as e:
        _err(e)


@app.post("/api/ide/{pid}/delete")
def ide_delete(pid: int, data: dict = Body(...)):
    try:
        return ide.delete(pid, str(data["path"]))
    except Exception as e:
        _err(e)


@app.get("/api/ide/{pid}/deps")
def ide_deps(pid: int, path: str):
    return {"path": path, "deps": ide.dependencies(pid, path)}


@app.post("/api/ide/{pid}/agent")
async def ide_agent(pid: int, data: dict = Body(...)):
    try:
        return await agents_mod.run_ide_agent(pid, data.get("agent_id"), str(data.get("prompt", "")).strip() or "Revisa y explica.",
                                              str(data.get("scope", "")), str(data.get("file", "")), str(data.get("folder", "")),
                                              data.get("content"), data.get("model_id"))
    except Exception as e:
        _err(e)


@app.get("/api/ghosts/{gid}")
def ghost_get(gid: int):
    try:
        return ide.ghost_diff(gid)
    except Exception as e:
        _err(e, 404)


@app.post("/api/ghosts/{gid}/apply")
def ghost_apply(gid: int):
    try:
        return ide.materialize(gid)
    except Exception as e:
        _err(e)


@app.delete("/api/ghosts/{gid}")
def ghost_delete(gid: int):
    with connect() as c:
        c.execute("DELETE FROM ghost_files WHERE id=?", (gid,))
    return {"ok": True}


@app.post("/api/changelog/{cid}/restore")
def changelog_restore(cid: int):
    try:
        return ide.restore(cid)
    except Exception as e:
        _err(e)


# ── Tareas y notas ──────────────────────────────────────────────────────────
TASK_FIELDS = ("project_id", "title", "description", "priority", "status", "due_date", "assignee")


@app.get("/api/tasks")
def tasks_list(request: Request, status: str = "", project_id: int | None = None):
    q = "SELECT t.*, p.name project_name FROM tasks t LEFT JOIN projects p ON p.id=t.project_id WHERE 1=1"
    a: list = []
    if status == "abiertas":
        q += " AND t.status!='completada'"
    elif status == "vencidas":
        q += " AND t.status!='completada' AND t.due_date!='' AND t.due_date < date('now')"
    elif status:
        q += " AND t.status=?"
        a.append(status)
    if project_id:
        q += " AND t.project_id=?"
        a.append(project_id)
    return _filter(request, rows(q + " ORDER BY CASE t.status WHEN 'en curso' THEN 0 WHEN 'pendiente' THEN 1 ELSE 2 END, "
                                     "CASE t.priority WHEN 'alta' THEN 0 WHEN 'media' THEN 1 ELSE 2 END, t.id DESC", a))


@app.get("/api/tasks/{tid}")
def task_get(tid: int):
    t = one("SELECT t.*, p.name project_name FROM tasks t LEFT JOIN projects p ON p.id=t.project_id WHERE t.id=?", (tid,))
    if not t:
        raise HTTPException(404, "Tarea no encontrada.")
    return t


def _task_values(data: dict, old: dict | None = None) -> dict:
    v = {k: data.get(k, (old or {}).get(k)) for k in TASK_FIELDS}
    if not (v.get("title") or "").strip():
        raise HTTPException(400, "La tarea necesita un título.")
    v["project_id"] = int(v["project_id"]) if v.get("project_id") not in (None, "", 0, "0") else None
    v["priority"] = v.get("priority") or "media"
    v["status"] = v.get("status") or "pendiente"
    v["description"], v["due_date"], v["assignee"] = v.get("description") or "", v.get("due_date") or "", v.get("assignee") or ""
    return v


@app.post("/api/tasks")
def task_create(request: Request, data: dict = Body(...)):
    require_project_write(request, data.get("project_id"))
    v = _task_values(data)
    with connect() as c:
        tid = c.execute(f"INSERT INTO tasks({','.join(v)},source) VALUES({','.join('?' * len(v))},'manual')", list(v.values())).lastrowid
    return task_get(tid)


@app.put("/api/tasks/{tid}")
def task_update(tid: int, request: Request, data: dict = Body(...)):
    old = task_get(tid)
    if "project_id" in data and str(data.get("project_id") or "") != str(old.get("project_id") or ""):
        require_project_write(request, data.get("project_id"))
    v = _task_values(data, old)
    done = v["status"] == "completada" and old["status"] != "completada"
    with connect() as c:
        c.execute(f"UPDATE tasks SET {','.join(k + '=?' for k in v)},updated_at=CURRENT_TIMESTAMP"
                  f"{',completed_at=CURRENT_TIMESTAMP' if done else ''} WHERE id=?", [*v.values(), tid])
        if done and old.get("finding_id"):
            c.execute("UPDATE findings SET status='resuelto',updated_at=CURRENT_TIMESTAMP WHERE id=?", (old["finding_id"],))
    return task_get(tid)


@app.delete("/api/tasks/{tid}")
def task_delete(tid: int):
    with connect() as c:
        c.execute("DELETE FROM tasks WHERE id=?", (tid,))
    return {"ok": True}


@app.get("/api/notes")
def notes_list(request: Request, project_id: int | None = None):
    q = "SELECT n.*, p.name project_name FROM notes n JOIN projects p ON p.id=n.project_id"
    a: list = []
    if project_id:
        q += " WHERE n.project_id=?"
        a.append(project_id)
    return _filter(request, rows(q + " ORDER BY n.pinned DESC, n.updated_at DESC", a))


@app.get("/api/notes/{nid}")
def note_get(nid: int):
    n = one("SELECT n.*, p.name project_name FROM notes n JOIN projects p ON p.id=n.project_id WHERE n.id=?", (nid,))
    if not n:
        raise HTTPException(404, "Nota no encontrada.")
    return n


@app.post("/api/notes")
def note_create(request: Request, data: dict = Body(...)):
    require_project_write(request, data.get("project_id"))
    if not data.get("project_id") or not str(data.get("content", "")).strip():
        raise HTTPException(400, "La nota necesita proyecto y contenido.")
    with connect() as c:
        nid = c.execute("INSERT INTO notes(project_id,title,content,kind,pinned) VALUES(?,?,?,?,?)",
                        (int(data["project_id"]), data.get("title", ""), data["content"], data.get("kind", "nota"), int(bool(data.get("pinned"))))).lastrowid
    return note_get(nid)


@app.put("/api/notes/{nid}")
def note_update(nid: int, request: Request, data: dict = Body(...)):
    old = note_get(nid)
    if "project_id" in data and str(data.get("project_id") or "") != str(old.get("project_id") or ""):
        require_project_write(request, data.get("project_id"))
    with connect() as c:
        c.execute("UPDATE notes SET project_id=?,title=?,content=?,kind=?,pinned=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                  (int(data.get("project_id") or old["project_id"]), data.get("title", old["title"]), data.get("content", old["content"]),
                   data.get("kind", old["kind"]), int(bool(data.get("pinned", old["pinned"]))), nid))
    return note_get(nid)


@app.delete("/api/notes/{nid}")
def note_delete(nid: int):
    with connect() as c:
        c.execute("DELETE FROM notes WHERE id=?", (nid,))
    return {"ok": True}


# ── Hallazgos e informes ────────────────────────────────────────────────────
@app.get("/api/findings")
def findings_list(request: Request, status: str = "abierto", severity: str = "", project_id: int | None = None):
    q = "SELECT f.*, p.name project_name FROM findings f JOIN projects p ON p.id=f.project_id WHERE 1=1"
    a: list = []
    if status:
        q += " AND f.status=?"
        a.append(status)
    if severity == "graves":
        q += " AND f.severity IN ('critical','high')"
    elif severity:
        q += " AND f.severity=?"
        a.append(severity)
    if project_id:
        q += " AND f.project_id=?"
        a.append(project_id)
    q += " ORDER BY CASE f.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, f.id DESC LIMIT 3000"
    return _filter(request, rows(q, a))


@app.get("/api/findings/{fid}")
def finding_get(fid: int):
    f = one("SELECT f.*, p.name project_name FROM findings f JOIN projects p ON p.id=f.project_id WHERE f.id=?", (fid,))
    if not f:
        raise HTTPException(404, "Hallazgo no encontrado.")
    f["task"] = one("SELECT id,title,status FROM tasks WHERE finding_id=?", (fid,))
    return f


@app.put("/api/findings/{fid}")
def finding_update(fid: int, data: dict = Body(...)):
    st = data.get("status")
    if st not in ("abierto", "resuelto", "ignorado"):
        raise HTTPException(400, "Estado no válido.")
    with connect() as c:
        c.execute("UPDATE findings SET status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (st, fid))
        if st != "abierto":
            c.execute("UPDATE tasks SET status='completada',completed_at=CURRENT_TIMESTAMP WHERE finding_id=? AND status!='completada'", (fid,))
    return finding_get(fid)


@app.delete("/api/findings/{fid}")
def finding_delete(fid: int):
    with connect() as c:
        c.execute("DELETE FROM findings WHERE id=?", (fid,))
    return {"ok": True}


@app.get("/api/runs")
def runs_list(request: Request, project_id: int | None = None):
    q = "SELECT r.id,r.project_id,r.goal,r.status,r.kind,r.score,r.agent_name,r.created_at,p.name project_name FROM runs r LEFT JOIN projects p ON p.id=r.project_id"
    a: list = []
    if project_id:
        q += " WHERE r.project_id=?"
        a.append(project_id)
    return _filter(request, rows(q + " ORDER BY r.id DESC LIMIT 1000", a))


@app.get("/api/runs/{rid}")
def run_get(rid: int):
    r = one("SELECT r.*, p.name project_name FROM runs r LEFT JOIN projects p ON p.id=r.project_id WHERE r.id=?", (rid,))
    if not r:
        raise HTTPException(404, "Informe no encontrado.")
    return r


@app.delete("/api/runs/{rid}")
def run_delete(rid: int):
    with connect() as c:
        c.execute("DELETE FROM runs WHERE id=?", (rid,))
    return {"ok": True}


# ── Agentes y habilidades ───────────────────────────────────────────────────
@app.get("/api/agents")
def agents_list():
    data = rows("""SELECT a.*, m.display_name model_name, (SELECT COUNT(*) FROM agent_skills x WHERE x.agent_id=a.id) skill_count
                   FROM agents a LEFT JOIN models m ON m.id=a.model_id ORDER BY a.name COLLATE NOCASE""")
    return data


@app.get("/api/agents/{aid}")
def agent_get(aid: int):
    a = one("SELECT * FROM agents WHERE id=?", (aid,))
    if not a:
        raise HTTPException(404, "Agente no encontrado.")
    a["skill_ids"] = [x["skill_id"] for x in rows("SELECT skill_id FROM agent_skills WHERE agent_id=?", (aid,))]
    a["package"] = next((p["name"] for p in rows("SELECT name,created_agents FROM package_installs")
                         if aid in json.loads(p["created_agents"] or "[]")), None)
    return a


def _save_agent(data: dict, aid: int | None = None) -> int:
    if not str(data.get("name", "")).strip():
        raise HTTPException(400, "El agente necesita un nombre.")
    scope = data.get("scope") if data.get("scope") in agents_mod.SCOPES else "proyecto"
    vals = (data["name"].strip(), data.get("role", ""), data.get("description", ""), data.get("instructions", ""),
            int(data["model_id"]) if data.get("model_id") else None, int(bool(data.get("enabled", True))), scope)
    with connect() as c:
        if aid:
            c.execute("UPDATE agents SET name=?,role=?,description=?,instructions=?,model_id=?,enabled=?,scope=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                      (*vals, aid))
        else:
            aid = c.execute("INSERT INTO agents(name,role,description,instructions,model_id,enabled,scope) VALUES(?,?,?,?,?,?,?)", vals).lastrowid
        c.execute("DELETE FROM agent_skills WHERE agent_id=?", (aid,))
        c.executemany("INSERT OR IGNORE INTO agent_skills(agent_id,skill_id) VALUES(?,?)", [(aid, int(s)) for s in data.get("skill_ids") or []])
    return aid


@app.post("/api/agents")
def agent_create(data: dict = Body(...)):
    return agent_get(_save_agent(data))


@app.put("/api/agents/{aid}")
def agent_update(aid: int, data: dict = Body(...)):
    agent_get(aid)
    return agent_get(_save_agent(data, aid))


@app.delete("/api/agents/{aid}")
def agent_delete(aid: int):
    with connect() as c:
        c.execute("DELETE FROM agents WHERE id=?", (aid,))
    return {"ok": True}


@app.get("/api/agent-scopes")
def agent_scopes():
    return agents_mod.SCOPES


@app.get("/api/skills")
def skills_list():
    return rows("""SELECT s.*, (SELECT COUNT(*) FROM agent_skills x WHERE x.skill_id=s.id) agent_count FROM skills s
                   ORDER BY s.category, s.name COLLATE NOCASE""")


@app.get("/api/skills/{sid}")
def skill_get(sid: int):
    s = one("SELECT * FROM skills WHERE id=?", (sid,))
    if not s:
        raise HTTPException(404, "Habilidad no encontrada.")
    s["agents"] = rows("SELECT a.id,a.name FROM agent_skills x JOIN agents a ON a.id=x.agent_id WHERE x.skill_id=?", (sid,))
    return s


@app.post("/api/skills")
def skill_create(data: dict = Body(...)):
    if not data.get("name") or not data.get("instructions"):
        raise HTTPException(400, "La habilidad necesita nombre e instrucciones.")
    with connect() as c:
        sid = c.execute("INSERT INTO skills(name,description,instructions,category) VALUES(?,?,?,?)",
                        (data["name"], data.get("description", ""), data["instructions"], data.get("category") or "general")).lastrowid
    return skill_get(sid)


@app.put("/api/skills/{sid}")
def skill_update(sid: int, data: dict = Body(...)):
    old = skill_get(sid)
    with connect() as c:
        c.execute("UPDATE skills SET name=?,description=?,instructions=?,category=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                  (data.get("name", old["name"]), data.get("description", old["description"]), data.get("instructions", old["instructions"]),
                   data.get("category", old["category"]), sid))
    return skill_get(sid)


@app.delete("/api/skills/{sid}")
def skill_delete(sid: int):
    with connect() as c:
        c.execute("DELETE FROM skills WHERE id=?", (sid,))
    return {"ok": True}


# ── Paquetes ────────────────────────────────────────────────────────────────
@app.get("/api/packages")
def packages_list():
    return packages.pack_list()


@app.get("/api/packages/{slug}")
def package_get(slug: str):
    p = packages.pack_payload(slug)
    if not p:
        raise HTTPException(404, "Paquete no encontrado.")
    meta = next((x for x in packages.pack_list() if x["slug"] == slug), {})
    return {"meta": meta, "payload": p}


@app.post("/api/packages/{slug}/install")
def package_install(slug: str):
    p = packages.pack_payload(slug)
    if not p:
        raise HTTPException(404, "Paquete no encontrado.")
    meta = next((x for x in packages.pack_list() if x["slug"] == slug), {})
    try:
        return packages.install_pack(p, meta.get("origin", "sistema"))
    except Exception as e:
        _err(e)


@app.get("/api/packages/{slug}/uninstall-preview")
def package_uninstall_preview(slug: str):
    try:
        return packages.uninstall_preview(slug)
    except Exception as e:
        _err(e)


@app.post("/api/packages/{slug}/uninstall")
def package_uninstall(slug: str):
    try:
        return packages.uninstall_pack(slug)
    except Exception as e:
        _err(e)


@app.post("/api/packages/import")
def package_import(data: dict = Body(...)):
    try:
        pkg = data.get("package") if isinstance(data.get("package"), dict) else data
        if pkg.get("format") == "freefall-nexus-package":
            pkg = pkg["package"]
        packages.save_package(pkg, "Importado")
        res = {"slug": pkg["slug"], "imported": True}
        if data.get("install", True):
            res["install"] = packages.install_pack(pkg, "externo")
        return res
    except Exception as e:
        _err(e)


@app.get("/api/packages/{slug}/export")
def package_export(slug: str):
    p = packages.pack_payload(slug)
    if not p:
        raise HTTPException(404, "Paquete no encontrado.")
    return {"format": "freefall-nexus-package", "schema_version": 1, "exported_at": datetime.now().isoformat(), "package": p}


@app.post("/api/packages")
def package_create(request: Request, data: dict = Body(...)):
    try:
        slug = str(data.get("slug") or re.sub(r"[^a-z0-9]+", "-", str(data.get("name", "")).lower()).strip("-"))
        payload = packages.build_custom(slug, data.get("name", ""), data.get("category") or "propio", data.get("description", ""),
                                        [int(x) for x in data.get("agent_ids") or []], [int(x) for x in data.get("skill_ids") or []],
                                        [t.strip() for t in str(data.get("tags", "")).split(",") if t.strip()])
        u = _user(request)
        packages.save_package(payload, (u or {}).get("username", "Local"), data.get("visibility", "private"))
        return {"slug": slug}
    except Exception as e:
        _err(e)


@app.delete("/api/packages/{slug}")
def package_delete(slug: str):
    try:
        packages.delete_package(slug)
        return {"ok": True}
    except Exception as e:
        _err(e)


# ── Modelos ─────────────────────────────────────────────────────────────────
@app.get("/api/provider-presets")
def provider_presets():
    return PROVIDER_PRESETS


@app.get("/api/providers")
def providers_list():
    return rows("""SELECT p.id,p.name,p.endpoint,p.kind,p.is_local,p.enabled,p.created_at, p.api_key!='' has_key,
                   (SELECT COUNT(*) FROM models m WHERE m.provider_id=p.id) model_count FROM providers p ORDER BY p.is_local, p.name""")


@app.get("/api/providers/{pid}")
def provider_get(pid: int):
    p = one("SELECT id,name,endpoint,kind,is_local,enabled,created_at, api_key!='' has_key FROM providers WHERE id=?", (pid,))
    if not p:
        raise HTTPException(404, "Proveedor no encontrado.")
    p["models"] = [m for m in list_models() if m["provider_id"] == pid]
    return p


@app.post("/api/providers")
def provider_create(data: dict = Body(...)):
    if not data.get("name") or not data.get("endpoint"):
        raise HTTPException(400, "Indica nombre y endpoint.")
    try:
        with connect() as c:
            pid = c.execute("INSERT INTO providers(name,endpoint,api_key,kind,is_local) VALUES(?,?,?,?,?)",
                            (data["name"], data["endpoint"].rstrip("/"), encrypt_secret(data.get("api_key", "")),
                             data.get("kind") or "openai-compatible", int(bool(data.get("is_local"))))).lastrowid
    except Exception as e:
        if "UNIQUE" in str(e):
            raise HTTPException(409, "Ya existe un proveedor con ese nombre y endpoint.")
        _err(e)
    return provider_get(pid)


@app.put("/api/providers/{pid}")
def provider_update(pid: int, data: dict = Body(...)):
    old = one("SELECT * FROM providers WHERE id=?", (pid,))
    if not old:
        raise HTTPException(404, "Proveedor no encontrado.")
    key = encrypt_secret(data["api_key"]) if data.get("api_key") else old["api_key"]
    with connect() as c:
        c.execute("UPDATE providers SET name=?,endpoint=?,api_key=?,kind=?,is_local=?,enabled=? WHERE id=?",
                  (data.get("name", old["name"]), str(data.get("endpoint", old["endpoint"])).rstrip("/"), key, data.get("kind", old["kind"]),
                   int(bool(data.get("is_local", old["is_local"]))), int(bool(data.get("enabled", old["enabled"]))), pid))
    return provider_get(pid)


@app.delete("/api/providers/{pid}")
def provider_delete(pid: int):
    with connect() as c:
        c.execute("DELETE FROM providers WHERE id=?", (pid,))
    return {"ok": True}


@app.post("/api/providers/{pid}/discover")
async def provider_discover(pid: int):
    try:
        return {"models": await discover_provider(pid)}
    except Exception as e:
        _err(Exception("No se pudieron detectar modelos: " + str(e)[:300]))


@app.post("/api/system/discover-local")
async def discover_local():
    return {"results": await first_run_discovery()}


@app.get("/api/models")
def models_list():
    return list_models()


@app.put("/api/models/{mid}")
def model_update(mid: int, data: dict = Body(...)):
    with connect() as c:
        c.execute("UPDATE models SET enabled=COALESCE(?,enabled),priority=COALESCE(?,priority),display_name=COALESCE(?,display_name) WHERE id=?",
                  (None if "enabled" not in data else int(bool(data["enabled"])), data.get("priority"), data.get("display_name"), mid))
    return {"ok": True}


@app.get("/api/chains")
def chains_list():
    out = rows("SELECT * FROM model_chains ORDER BY id")
    for x in out:
        x["models"] = rows("""SELECT m.id,m.model_key,m.display_name,p.name provider,ci.position FROM model_chain_items ci
                              JOIN models m ON m.id=ci.model_id JOIN providers p ON p.id=m.provider_id WHERE ci.chain_id=? ORDER BY ci.position""", (x["id"],))
    return out


@app.get("/api/chains/{cid}")
def chain_get(cid: int):
    c = next((x for x in chains_list() if x["id"] == cid), None)
    if not c:
        raise HTTPException(404, "Cascada no encontrada.")
    return c


def _save_chain(data: dict, cid: int | None = None) -> int:
    if not data.get("name"):
        raise HTTPException(400, "La cascada necesita nombre.")
    with connect() as c:
        if cid:
            c.execute("UPDATE model_chains SET name=?,purpose=?,enabled=? WHERE id=?", (data["name"], data.get("purpose", "chat"),
                                                                                      int(bool(data.get("enabled", True))), cid))
        else:
            cid = c.execute("INSERT INTO model_chains(name,purpose) VALUES(?,?)", (data["name"], data.get("purpose", "chat"))).lastrowid
        c.execute("DELETE FROM model_chain_items WHERE chain_id=?", (cid,))
        c.executemany("INSERT INTO model_chain_items(chain_id,model_id,position) VALUES(?,?,?)",
                      [(cid, int(m), i) for i, m in enumerate(data.get("model_ids") or [])])
    return cid


@app.post("/api/chains")
def chain_create(data: dict = Body(...)):
    return chain_get(_save_chain(data))


@app.put("/api/chains/{cid}")
def chain_update(cid: int, data: dict = Body(...)):
    return chain_get(_save_chain(data, cid))


@app.delete("/api/chains/{cid}")
def chain_delete(cid: int):
    with connect() as c:
        c.execute("DELETE FROM model_chains WHERE id=?", (cid,))
    return {"ok": True}


# ── Copiloto y acciones ─────────────────────────────────────────────────────
@app.post("/api/copilot/chat")
async def copilot_chat(data: dict = Body(...)):
    try:
        return await copilot.chat(str(data.get("message", "")), str(data.get("session_id") or "main"),
                                  int(data["project_id"]) if data.get("project_id") else None,
                                  int(data["chain_id"]) if data.get("chain_id") else None)
    except Exception as e:
        _err(e)


@app.get("/api/copilot/history")
def copilot_history(session_id: str = "main"):
    msgs = rows("SELECT id,role,content,created_at FROM chat_messages WHERE session_id=? ORDER BY id DESC LIMIT 80", (session_id,))[::-1]
    return [m for m in msgs if not m["content"].startswith("[Resultado de la acción") and not m["content"].startswith("[La persona RECHAZ")]


@app.delete("/api/copilot/history")
def copilot_clear(session_id: str = "main"):
    with connect() as c:
        c.execute("DELETE FROM chat_messages WHERE session_id=?", (session_id,))
    return {"ok": True}


@app.get("/api/copilot/tools")
def copilot_tools():
    return copilot.tool_catalog()


@app.get("/api/actions")
def actions_list(status: str = "", source: str = ""):
    q, a = "SELECT * FROM actions WHERE 1=1", []
    if status:
        q += " AND status=?"
        a.append(status)
    if source:
        q += " AND source=?"
        a.append(source)
    return rows(q + " ORDER BY CASE status WHEN 'pendiente' THEN 0 ELSE 1 END, id DESC LIMIT 2000", a)


@app.get("/api/actions/{aid}")
def action_get(aid: int):
    a = one("SELECT * FROM actions WHERE id=?", (aid,))
    if not a:
        raise HTTPException(404, "Acción no encontrada.")
    return a


async def _followup(a: dict, data: dict) -> dict | None:
    """Si la acción venía del copiloto y ya no queda nada pendiente, el copiloto continúa solo."""
    if a.get("source") != "copiloto" or data.get("resume") is False:
        return None
    try:
        return await copilot.resume(a["session_id"], int(data["project_id"]) if data.get("project_id") else None)
    except Exception as e:  # la acción ya se hizo: un fallo al continuar no debe ocultarlo
        return {"reply": f"<p>No he podido continuar automáticamente: {copilot.htmlmod.escape(str(e)[:200])}</p>",
                "executed": [], "pending": []}


@app.post("/api/actions/{aid}/approve")
async def action_approve(aid: int, request: Request):
    try:
        data = await request.json() if int(request.headers.get("content-length") or 0) else {}
        u = _user(request)
        done = await copilot.aexecute_action(aid, u["username"] if u else "local")
        return {**done, "followup": await _followup(done, data)}
    except Exception as e:
        _err(e)


@app.post("/api/actions/{aid}/reject")
async def action_reject(aid: int, request: Request):
    data = await request.json() if int(request.headers.get("content-length") or 0) else {}
    a = copilot.reject_action(aid)
    return {**a, "followup": await _followup(a, data) if a else None}


@app.post("/api/copilot/approve-all")
async def copilot_approve_all(request: Request, data: dict = Body(...)):
    """Aprueba en orden todas las acciones pendientes de una conversación y luego continúa."""
    sid = str(data.get("session_id") or "main")
    u = _user(request)
    done = []
    for a in rows("SELECT id FROM actions WHERE session_id=? AND status='pendiente' ORDER BY id", (sid,)):
        done.append(await copilot.aexecute_action(a["id"], u["username"] if u else "local"))
    follow = await copilot.resume(sid, int(data["project_id"]) if data.get("project_id") else None) if done else None
    return {"executed": done, "followup": follow}


@app.delete("/api/actions/{aid}")
def action_delete(aid: int):
    with connect() as c:
        c.execute("DELETE FROM actions WHERE id=? AND status!='ejecutando'", (aid,))
    return {"ok": True}


@app.post("/api/actions/run")
async def action_run(request: Request, data: dict = Body(...)):
    """Acción lanzada desde la interfaz (consola, escritorio, Freefall). La interfaz ya pidió confirmación;
    se registra igualmente en Operaciones para tener trazabilidad."""
    tool = str(data.get("tool", ""))
    if tool not in copilot.TOOLS:
        raise HTTPException(400, "Herramienta desconocida.")
    if copilot.action_risk(tool, data.get("args") or {}) != "lectura" and data.get("confirmed") is not True:
        raise HTTPException(400, "Esta acción necesita confirmación explícita.")
    rec = copilot.record_action(tool, data.get("args") or {}, str(data.get("reason") or "Lanzada desde la interfaz"),
                                source=str(data.get("source") or "interfaz"))
    u = _user(request)
    return await copilot.aexecute_action(rec["id"], u["username"] if u else "local")


# ── Control del PC ──────────────────────────────────────────────────────────
@app.get("/api/pc/status")
def pc_status():
    return {**pccontrol.desktop_status(), "os": platform.platform()}


@app.get("/api/pc/info")
def pc_info():
    return pccontrol.system_info()


@app.get("/api/pc/processes")
def pc_processes(query: str = ""):
    return pccontrol.processes(200, query)


@app.get("/api/pc/windows")
def pc_windows():
    return pccontrol.windows()


@app.get("/api/pc/inspect")
def pc_inspect(title: str = ""):
    try:
        return pccontrol.inspect_window(title or None)
    except Exception as e:
        _err(e)


@app.post("/api/pc/screenshot")
def pc_screenshot():
    try:
        return pccontrol.screenshot()
    except Exception as e:
        _err(e)


@app.get("/api/pc/frame")
def pc_frame():
    try:
        return Response(remote.frame(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    except Exception as e:
        _err(e)


@app.post("/api/pc/input")
def pc_input(data: dict = Body(...)):
    try:
        return remote.handle(data)
    except Exception as e:
        _err(e)


@app.get("/api/pc/captures/{name}")
def pc_capture(name: str):
    p = (CAPTURES / Path(name).name)
    if not p.is_file():
        raise HTTPException(404, "Captura no encontrada.")
    return FileResponse(p, media_type="image/png")


@app.post("/api/system/pick-folder")
def pick_folder():
    """Selector nativo de carpetas (Windows). Se abre en el ordenador que ejecuta Nexus."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askdirectory(title="Seleccionar carpeta para Freefall Nexus", mustexist=True)
        root.destroy()
        return {"cancelled": not bool(path), "path": path}
    except Exception as e:
        raise HTTPException(500, "No se pudo abrir el selector de carpetas: " + str(e))


# ── Freefall ────────────────────────────────────────────────────────────────
@app.get("/api/freefall/status")
def ff_status():
    return freefall_bridge.status()


@app.post("/api/freefall/doctor")
def ff_doctor():
    try:
        return freefall_bridge.doctor()
    except Exception as e:
        _err(e)


@app.get("/api/freefall/runs")
def ff_runs():
    return rows("SELECT id,task,provider,mode,status,exit_code,created_at,finished_at FROM freefall_runs ORDER BY id DESC LIMIT 500")


@app.get("/api/freefall/runs/{rid}")
def ff_run(rid: int):
    r = one("SELECT * FROM freefall_runs WHERE id=?", (rid,))
    if not r:
        raise HTTPException(404, "Ejecución no encontrada.")
    return r


@app.post("/api/freefall/runs/{rid}/diagnose")
async def ff_diagnose(rid: int):
    """🩺 Analizar error: reglas locales + la IA de la cascada de chat leen la consola de la ejecución."""
    try:
        return await diagnose.analyze("freefall", rid)
    except Exception as e:
        _err(e)


@app.post("/api/actions/{aid}/diagnose")
async def action_diagnose(aid: int):
    try:
        return await diagnose.analyze("action", aid)
    except Exception as e:
        _err(e)


@app.post("/api/freefall/runs/{rid}/stop")
def ff_stop(rid: int):
    return freefall_bridge.stop_run(rid)


@app.delete("/api/freefall/runs/{rid}")
def ff_delete(rid: int):
    with connect() as c:
        c.execute("DELETE FROM freefall_runs WHERE id=? AND status!='ejecutando'", (rid,))
    return {"ok": True}


@app.post("/api/freefall/desktop")
def ff_desktop():
    try:
        return freefall_bridge.open_desktop_app()
    except Exception as e:
        _err(e)


# ── Ajustes ─────────────────────────────────────────────────────────────────
@app.get("/api/settings")
def settings_get():
    return {**get_settings(), "php": scanner.php_candidates(), "version": VERSION}


@app.post("/api/settings")
def settings_save(data: dict = Body(...)):
    cur = get_settings()
    if "language" in data and data["language"] not in {x["code"] for x in i18n_list()["languages"]}:
        raise HTTPException(400, "Ese idioma no está instalado.")
    cur.update({k: v for k, v in data.items() if k in cur and k != "team_mode"})
    return save_settings(cur)


# ── Idiomas (v1.2) ──────────────────────────────────────────────────────────
# La interfaz está escrita en castellano; cada idioma es un diccionario «texto en castellano → traducción».
# Inglés viene de serie (web/i18n/en.json); otros idiomas llegan con los paquetes (tabla languages).
I18N_DIR = Path(__file__).resolve().parent.parent / "web" / "i18n"


def _builtin_languages() -> dict:
    out = {"es": {"code": "es", "name": "Castellano", "source": "sistema"}}
    for f in sorted(I18N_DIR.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            out[f.stem] = {"code": f.stem, "name": d.get("name", f.stem), "source": "sistema"}
        except (OSError, ValueError):
            continue
    return out


@app.get("/api/i18n")
def i18n_list():
    langs = _builtin_languages()
    for r in rows("SELECT code,name,source,length(strings) size FROM languages ORDER BY name"):
        langs.setdefault(r["code"], {"code": r["code"], "name": r["name"], "source": r["source"]})
    return {"current": get_settings().get("language", "es"), "languages": list(langs.values())}


@app.get("/api/i18n/{code}")
def i18n_get(code: str):
    if not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z]{2,4})?", code):
        raise HTTPException(400, "Código de idioma no válido.")
    if code == "es":
        return {"code": "es", "name": "Castellano", "strings": {}}
    f = I18N_DIR / f"{code}.json"
    if f.is_file():
        d = json.loads(f.read_text(encoding="utf-8"))
        return {"code": code, "name": d.get("name", code), "strings": d.get("strings", {}), "dt": d.get("dt")}
    r = one("SELECT code,name,strings FROM languages WHERE code=?", (code,))
    if not r:
        raise HTTPException(404, "Idioma no instalado.")
    # Los idiomas de paquetes solo traen textos (se pintan como texto, nunca como HTML).
    return {"code": code, "name": r["name"], "strings": json.loads(r["strings"] or "{}")}


@app.get("/api/languages")
def languages_list():
    return rows("SELECT code,name,source,created_at FROM languages ORDER BY name")


@app.delete("/api/languages/{code}")
def languages_delete(code: str):
    if not one("SELECT 1 FROM languages WHERE code=?", (code,)):
        raise HTTPException(404, "Idioma no instalado.")
    execute("DELETE FROM languages WHERE code=?", (code,))
    s = get_settings()
    if s.get("language") == code:
        s["language"] = "es"
        save_settings(s)
    return {"ok": True}


# ── Equipo ──────────────────────────────────────────────────────────────────
@app.get("/api/team/status")
def team_status():
    s = get_settings()
    return {"enabled": bool(s.get("team_mode")), "users": one("SELECT COUNT(*) n FROM users")["n"]}


@app.post("/api/team/bootstrap")
def team_bootstrap(request: Request, data: dict = Body(...)):
    if request.client and request.client.host not in ("127.0.0.1", "::1", "testclient", "localhost"):
        raise HTTPException(403, "La creación del administrador solo se permite desde el propio ordenador.")
    if one("SELECT id FROM users LIMIT 1"):
        raise HTTPException(409, "El equipo ya está configurado.")
    try:
        u = create_user(str(data.get("username", "")), str(data.get("password", "")), str(data.get("display_name", "Administrador")), "", "admin")
    except Exception as e:
        _err(e)
    s = get_settings()
    s["team_mode"] = True
    save_settings(s)
    return {**u, "token": issue_token(u["id"])}


@app.post("/api/auth/login")
def login(data: dict = Body(...)):
    u = one("SELECT * FROM users WHERE username=? AND active=1", (str(data.get("username", "")),))
    if not u or not verify_password(str(data.get("password", "")), u["password_hash"]):
        raise HTTPException(401, "Usuario o contraseña incorrectos.")
    with connect() as c:
        c.execute("UPDATE users SET last_login=CURRENT_TIMESTAMP WHERE id=?", (u["id"],))
    return {"token": issue_token(u["id"]), "user": {k: u[k] for k in ("id", "username", "display_name", "role")}}


@app.post("/api/auth/logout")
def logout(request: Request):
    u = _user(request)
    if u:
        with connect() as c:
            c.execute("DELETE FROM user_tokens WHERE id=?", (u["token_id"],))
    return {"ok": True}


@app.get("/api/team/me")
def team_me(request: Request):
    u = _user(request)
    return {k: u[k] for k in ("id", "username", "display_name", "role")} if u else {"team_mode": False}


def _require_admin(request: Request):
    u = _user(request)
    if get_settings().get("team_mode") and (not u or u["role"] != "admin"):
        raise HTTPException(403, "Solo administración gestiona cuentas.")


@app.get("/api/team/users")
def users_list(request: Request):
    return rows("""SELECT u.id,u.username,u.display_name,u.email,u.role,u.active,u.created_at,u.last_login,
                   (SELECT COUNT(*) FROM project_members pm WHERE pm.user_id=u.id) projects FROM users u ORDER BY u.username""")


@app.get("/api/team/users/{uid}")
def user_get(uid: int):
    u = one("SELECT id,username,display_name,email,role,active,created_at,last_login FROM users WHERE id=?", (uid,))
    if not u:
        raise HTTPException(404, "Usuario no encontrado.")
    u["members"] = rows("SELECT pm.project_id,p.name,pm.permission FROM project_members pm JOIN projects p ON p.id=pm.project_id WHERE pm.user_id=?", (uid,))
    u["folders"] = rows("SELECT fm.folder_id,f.label,f.path,fm.permission FROM folder_members fm JOIN system_folders f ON f.id=fm.folder_id WHERE fm.user_id=?", (uid,))
    return u


@app.post("/api/team/users")
def user_create(request: Request, data: dict = Body(...)):
    _require_admin(request)
    try:
        u = create_user(str(data.get("username", "")), str(data.get("password", "")), str(data.get("display_name", "")),
                        str(data.get("email", "")), str(data.get("role", "developer")))
        return user_get(u["id"])
    except Exception as e:
        _err(e)


@app.put("/api/team/users/{uid}")
def user_update(uid: int, request: Request, data: dict = Body(...)):
    _require_admin(request)
    if data.get("role") not in ROLES:
        raise HTTPException(400, "Rol no válido.")
    with connect() as c:
        c.execute("UPDATE users SET display_name=?,email=?,role=?,active=? WHERE id=?",
                  (str(data.get("display_name", ""))[:120], str(data.get("email", ""))[:180], data["role"], int(bool(data.get("active", True))), uid))
        c.execute("DELETE FROM project_members WHERE user_id=?", (uid,))
        for m in data.get("members") or []:
            if m.get("permission") in ("read", "write"):
                c.execute("INSERT OR REPLACE INTO project_members(project_id,user_id,permission) VALUES(?,?,?)", (int(m["project_id"]), uid, m["permission"]))
        if "folders" in data:  # acceso a carpetas del sistema completas (todos sus proyectos)
            c.execute("DELETE FROM folder_members WHERE user_id=?", (uid,))
            for m in data.get("folders") or []:
                if m.get("permission") in ("read", "write"):
                    c.execute("INSERT OR REPLACE INTO folder_members(folder_id,user_id,permission) VALUES(?,?,?)", (int(m["folder_id"]), uid, m["permission"]))
    return user_get(uid)


@app.delete("/api/team/users/{uid}")
def user_delete(uid: int, request: Request):
    _require_admin(request)
    u = _user(request)
    if u and u["id"] == uid:
        raise HTTPException(400, "No puedes eliminar tu propia cuenta.")
    with connect() as c:
        c.execute("DELETE FROM users WHERE id=?", (uid,))
    return {"ok": True}


@app.get("/api/activity")
def activity(limit: int = 100):
    return rows("SELECT a.*, p.name project_name FROM activity a LEFT JOIN projects p ON p.id=a.project_id ORDER BY a.id DESC LIMIT ?", (min(limit, 500),))


@app.get("/api/runs/{rid}/markdown", response_class=PlainTextResponse)
def run_markdown(rid: int):
    return run_get(rid)["report"] or ""


# ═══════════════════════════════════════════════════════════════════════════
#  v1.2 · Carpetas del sistema
# ═══════════════════════════════════════════════════════════════════════════
def _folder(fid: int) -> dict:
    f = one("SELECT * FROM system_folders WHERE id=?", (fid,))
    if not f:
        raise HTTPException(404, "Carpeta no encontrada.")
    return f


def _link_projects_to_folders() -> None:
    """Asigna a cada proyecto la carpeta del sistema más concreta que lo contiene."""
    with connect() as c:
        for p in c.execute("SELECT id,path FROM projects").fetchall():
            c.execute("UPDATE projects SET folder_id=? WHERE id=?", (_folder_of(Path(p["path"])), p["id"]))


@app.get("/api/folders")
def folders_list():
    data = rows("""SELECT f.*, (SELECT COUNT(*) FROM projects p WHERE p.folder_id=f.id) project_count
                   FROM system_folders f ORDER BY f.label COLLATE NOCASE, f.path""")
    for f in data:
        f["exists"] = Path(f["path"]).is_dir()
    return data


@app.post("/api/folders")
def folder_create(data: dict = Body(...)):
    try:
        root = safe_root(str(data.get("path", "")))
        if one("SELECT id FROM system_folders WHERE path=?", (str(root),)):
            raise ValueError("Esa carpeta ya está en la lista.")
        with connect() as c:
            fid = c.execute("INSERT INTO system_folders(path,label,notes) VALUES(?,?,?)",
                            (str(root), str(data.get("label") or root.name)[:120], str(data.get("notes", ""))[:2000])).lastrowid
        _link_projects_to_folders()
        return folder_get(fid)
    except Exception as e:
        _err(e)


@app.get("/api/folders/{fid}")
def folder_get(fid: int):
    f = _folder(fid)
    f["exists"] = Path(f["path"]).is_dir()
    f["projects"] = rows("SELECT id,name,path,status FROM projects WHERE folder_id=? ORDER BY name COLLATE NOCASE", (fid,))
    f["inspect"] = None
    if f["exists"]:
        try:
            f["inspect"] = scanner.inspect_folder(f["path"])
        except Exception as e:  # sin permiso, red caída... la ficha se muestra igual
            f["inspect_error"] = str(e)
    return f


@app.put("/api/folders/{fid}")
def folder_update(fid: int, data: dict = Body(...)):
    f = _folder(fid)
    with connect() as c:
        c.execute("UPDATE system_folders SET label=?,notes=? WHERE id=?",
                  (str(data.get("label") or f["label"])[:120], str(data.get("notes", f["notes"]))[:2000], fid))
    return folder_get(fid)


@app.delete("/api/folders/{fid}")
def folder_delete(fid: int):
    """Quita la carpeta de la lista. Sus proyectos y archivos se conservan."""
    _folder(fid)
    with connect() as c:
        c.execute("DELETE FROM system_folders WHERE id=?", (fid,))
    _link_projects_to_folders()
    return {"ok": True}


@app.post("/api/folders/{fid}/projects")
def folder_make_projects(fid: int, data: dict = Body(...)):
    """Crea un proyecto por cada subcarpeta elegida (o por todas las que parecen proyecto si all=true)."""
    try:
        f = _folder(fid)
        info = scanner.inspect_folder(f["path"])
        if data.get("all"):
            subs = [s["path"] for s in info["subfolders"] if s["looks_like_project"] and not s.get("already_registered")]
        else:
            subs = [str(x) for x in data.get("subfolders") or []]
        if not subs:
            raise ValueError("No hay subcarpetas nuevas que registrar.")
        parent = Path(f["path"]).resolve()
        created = []
        for sp in subs:
            p = safe_root(sp)
            if parent not in p.parents:
                raise ValueError(f"{sp} no está dentro de la carpeta.")
            created.append(_create_project(str(p), p.name, "", bool(data.get("read_only", True))))
        return {"created": created, "count": len(created)}
    except Exception as e:
        _err(e)


# ═══════════════════════════════════════════════════════════════════════════
#  v1.2 · IA: catálogo de proveedores, claves y cascadas por tipo
# ═══════════════════════════════════════════════════════════════════════════
from . import ai_catalog  # noqa: E402


@app.get("/api/ai/catalog")
def ai_catalog_list():
    return {"providers": ai_catalog.catalog_status(), "types": ai_catalog.MODEL_TYPES}


@app.post("/api/ai/providers/{ckey}/key")
async def ai_set_key(ckey: str, data: dict = Body(...)):
    """Guarda la clave (cifrada) y detecta los modelos. La clave nunca se devuelve."""
    try:
        key, ep = str(data.get("api_key", "")), data.get("endpoint")
        spec = ai_catalog.CATALOG.get(ckey)
        if not spec:
            raise ValueError("Proveedor desconocido.")
        if not key.strip() and not spec["local"]:
            raise ValueError("Pega la clave API.")
        p = ai_catalog.set_key(ckey, key, ep)
        try:
            found = await discover_provider(p["id"])
            return {"ok": True, "models": len(found), "by_type": _count_types(found)}
        except Exception as e:  # clave guardada, pero el proveedor no respondió
            return {"ok": True, "models": 0, "warning": f"Clave guardada, pero no se pudieron leer los modelos: {str(e)[:200]}"}
    except Exception as e:
        _err(e)


def _count_types(found: list[dict]) -> dict:
    out: dict[str, int] = {}
    for m in found:
        out[m.get("mtype", "chat")] = out.get(m.get("mtype", "chat"), 0) + 1
    return out


@app.delete("/api/ai/providers/{ckey}/key")
def ai_delete_key(ckey: str):
    try:
        return ai_catalog.delete_key(ckey)
    except Exception as e:
        _err(e)


@app.post("/api/ai/providers/{ckey}/sync")
async def ai_sync(ckey: str):
    try:
        p = ai_catalog.ensure_provider(ckey)
        found = await discover_provider(p["id"])
        return {"ok": True, "models": len(found), "by_type": _count_types(found)}
    except Exception as e:
        _err(e)


@app.get("/api/ai/cascades")
def ai_cascades():
    return ai_catalog.cascades()


@app.post("/api/ai/cascades/{mtype}/add")
def ai_cascade_add(mtype: str, data: dict = Body(...)):
    try:
        return ai_catalog.cascade_add(mtype, int(data["model_id"]))
    except Exception as e:
        _err(e)


@app.post("/api/ai/cascades/{mtype}/remove")
def ai_cascade_remove(mtype: str, data: dict = Body(...)):
    try:
        return ai_catalog.cascade_remove(mtype, int(data["model_id"]))
    except Exception as e:
        _err(e)


@app.post("/api/ai/cascades/{mtype}/order")
def ai_cascade_order(mtype: str, data: dict = Body(...)):
    try:
        return ai_catalog.cascade_order(mtype, [int(x) for x in data.get("model_ids") or []])
    except Exception as e:
        _err(e)


@app.post("/api/ai/models/{mid}/type")
def ai_model_type(mid: int, data: dict = Body(...)):
    try:
        return ai_catalog.set_model_type(mid, str(data.get("mtype", "")))
    except Exception as e:
        _err(e)


@app.post("/api/ai/models/{mid}/reset")
def ai_model_reset(mid: int):
    """Quita la pausa por cuota y el contador de fallos (por ejemplo tras recargar saldo)."""
    with connect() as c:
        c.execute("UPDATE models SET cooldown_until=NULL,fail_count=0,last_error='' WHERE id=?", (mid,))
    return {"ok": True}



# ═══════════════════════════════════════════════════════════════════════════
#  v1.2 · Invitaciones: enlace con el rango y los accesos ya fijados
# ═══════════════════════════════════════════════════════════════════════════
import hashlib  # noqa: E402
import secrets  # noqa: E402
import socket  # noqa: E402


def _inv_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _inv_valid(inv: dict | None) -> dict:
    if not inv or inv["revoked"]:
        raise HTTPException(404, "Invitación no válida o anulada.")
    if inv["expires_at"] and inv["expires_at"] < datetime.now().isoformat(timespec="seconds"):
        raise HTTPException(410, "La invitación ha caducado.")
    if inv["uses"] >= inv["max_uses"]:
        raise HTTPException(410, "La invitación ya se ha usado.")
    return inv


@app.get("/api/team/invitations")
def invitations_list(request: Request):
    _require_admin(request)
    data = rows("SELECT id,role,permission,project_ids,folder_ids,note,max_uses,uses,expires_at,revoked,created_at FROM invitations ORDER BY id DESC")
    for i in data:
        i["project_ids"], i["folder_ids"] = json.loads(i["project_ids"] or "[]"), json.loads(i["folder_ids"] or "[]")
        i["state"] = ("anulada" if i["revoked"] else "usada" if i["uses"] >= i["max_uses"]
                      else "caducada" if i["expires_at"] and i["expires_at"] < datetime.now().isoformat(timespec="seconds") else "activa")
    return data


@app.post("/api/team/invitations")
def invitation_create(request: Request, data: dict = Body(...)):
    """Crea el enlace. El token solo se muestra AHORA; en la base de datos se guarda su hash."""
    _require_admin(request)
    if not get_settings().get("team_mode"):
        raise HTTPException(400, "Activa primero el modo equipo (Sistema › Equipo).")
    role = str(data.get("role", "developer"))
    if role not in ROLES:
        raise HTTPException(400, "Rango no válido.")
    perm = "write" if data.get("permission") == "write" else "read"
    days = max(1, min(int(data.get("days") or 7), 90))
    token = secrets.token_urlsafe(32)
    u = _user(request)
    with connect() as c:
        iid = c.execute("""INSERT INTO invitations(token_hash,role,permission,project_ids,folder_ids,note,max_uses,expires_at,created_by)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
                        (_inv_hash(token), role, perm, json.dumps([int(x) for x in data.get("project_ids") or []]),
                         json.dumps([int(x) for x in data.get("folder_ids") or []]), str(data.get("note", ""))[:200],
                         max(1, min(int(data.get("max_uses") or 1), 50)),
                         (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds"), u["id"] if u else None)).lastrowid
    return {"id": iid, "token": token, "path": f"/#/invite/{token}", "lan": _lan_addresses()}


@app.delete("/api/team/invitations/{iid}")
def invitation_revoke(iid: int, request: Request):
    _require_admin(request)
    with connect() as c:
        c.execute("UPDATE invitations SET revoked=1 WHERE id=?", (iid,))
    return {"ok": True}


def _lan_addresses() -> list[str]:
    """IP de este PC en la red local, para que el enlace funcione desde otros equipos."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                ips.add(ip)
    except OSError:
        pass
    return sorted(ips)


@app.get("/api/invite/{token}")
def invite_info(token: str):
    if not get_settings().get("team_mode"):
        raise HTTPException(400, "El modo equipo no está activo en este ordenador.")
    inv = _inv_valid(one("SELECT * FROM invitations WHERE token_hash=?", (_inv_hash(token),)))
    pids, fids = json.loads(inv["project_ids"] or "[]"), json.loads(inv["folder_ids"] or "[]")
    names = [p["name"] for p in rows(f"SELECT name FROM projects WHERE id IN ({','.join('?' * len(pids)) or 'NULL'})", pids)]
    folders = [f["label"] for f in rows(f"SELECT label FROM system_folders WHERE id IN ({','.join('?' * len(fids)) or 'NULL'})", fids)]
    return {"role": inv["role"], "permission": inv["permission"], "projects": names, "folders": folders,
            "expires_at": inv["expires_at"], "note": inv["note"]}


@app.post("/api/invite/{token}/accept")
def invite_accept(token: str, data: dict = Body(...)):
    if not get_settings().get("team_mode"):
        raise HTTPException(400, "El modo equipo no está activo en este ordenador.")
    inv = _inv_valid(one("SELECT * FROM invitations WHERE token_hash=?", (_inv_hash(token),)))
    try:
        u = create_user(str(data.get("username", "")), str(data.get("password", "")), str(data.get("display_name", "")),
                        str(data.get("email", "")), inv["role"])
    except Exception as e:
        if "UNIQUE" in str(e):
            raise HTTPException(409, "Ese nombre de usuario ya existe.")
        _err(e)
    with connect() as c:
        # El uso se cuenta con una condición para que dos altas simultáneas no superen max_uses.
        n = c.execute("UPDATE invitations SET uses=uses+1 WHERE id=? AND uses<max_uses AND revoked=0", (inv["id"],)).rowcount
        if not n:
            c.execute("DELETE FROM users WHERE id=?", (u["id"],))
            raise HTTPException(410, "La invitación ya se ha usado.")
        for pid in json.loads(inv["project_ids"] or "[]"):
            c.execute("INSERT OR REPLACE INTO project_members(project_id,user_id,permission) VALUES(?,?,?)", (pid, u["id"], inv["permission"]))
        for fid in json.loads(inv["folder_ids"] or "[]"):
            c.execute("INSERT OR REPLACE INTO folder_members(folder_id,user_id,permission) VALUES(?,?,?)", (fid, u["id"], inv["permission"]))
        c.execute("INSERT INTO team_activity(user_id,event,detail) VALUES(?,?,?)", (u["id"], "invitacion", f"Alta por invitación #{inv['id']}"))
    return {"user": {k: u[k] for k in ("id", "username", "display_name", "role")}, "token": issue_token(u["id"])}



# ═══════════════════════════════════════════════════════════════════════════
#  v1.2 · Resultados del trabajo agéntico
# ═══════════════════════════════════════════════════════════════════════════
@app.get("/api/results")
def results_list(request: Request, kind: str = "", project_id: int | None = None):
    q = "SELECT r.*, p.name project_name, a.tool FROM results r LEFT JOIN projects p ON p.id=r.project_id LEFT JOIN actions a ON a.id=r.action_id WHERE 1=1"
    args: list = []
    if kind:
        q += " AND r.kind=?"
        args.append(kind)
    if project_id:
        q += " AND r.project_id=?"
        args.append(project_id)
    data = rows(q + " ORDER BY r.id DESC LIMIT 3000", args)
    allowed = _visible_projects(request)
    return data if allowed is None else [x for x in data if x["project_id"] in allowed]


@app.get("/api/results/{rid}")
def result_get(rid: int):
    r = one("SELECT r.*, p.name project_name FROM results r LEFT JOIN projects p ON p.id=r.project_id WHERE r.id=?", (rid,))
    if not r:
        raise HTTPException(404, "Resultado no encontrado.")
    r["action"] = one("SELECT * FROM actions WHERE id=?", (r["action_id"],)) if r["action_id"] else None
    if r["kind"] == "agente" and r["ref"].isdigit():
        r["run"] = one("SELECT id,goal,status,created_at FROM runs WHERE id=?", (int(r["ref"]),))
    return r


@app.delete("/api/results/{rid}")
def result_delete(rid: int):
    """Borra la entrada de la lista (no el archivo ni el registro que produjo)."""
    with connect() as c:
        c.execute("DELETE FROM results WHERE id=?", (rid,))
    return {"ok": True}
