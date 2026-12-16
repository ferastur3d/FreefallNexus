"""Operaciones del IDE con red de seguridad (portado de DevonMux).

Cada escritura hace copia previa en ``data/backups/<proyecto>/`` (fuera del
proyecto, para no ensuciarlo) y deja rastro en ``changelog``; desde la ficha se
puede restaurar cualquier versión. Los borradores de la IA son "archivos fantasma"
(``ghost_files``): no tocan el disco hasta que se materializan.

También incluye el resolutor de dependencias que usan los agentes del IDE para
inspeccionar "el archivo actual y los archivos que usa".
"""
from __future__ import annotations

import difflib
import re
import shutil
from datetime import datetime
from pathlib import Path

from .config import BACKUPS
from .db import connect, one, rows
from .security import PathError, project_roots, resolve


def _require_writable(project_id: int) -> dict:
    p = one("SELECT * FROM projects WHERE id=?", (project_id,))
    if not p:
        raise ValueError("Proyecto no encontrado.")
    if p["read_only"]:
        raise PermissionError("El proyecto está en solo lectura. Desactívalo en su ficha para poder editar.")
    return p


def _backup(project_id: int, target: Path, rel: str, tag: str) -> str:
    if not target.is_file():
        return ""
    folder = BACKUPS / str(project_id)
    folder.mkdir(parents=True, exist_ok=True)
    name = rel.replace("/", "__") + f".{tag}.{datetime.now():%Y%m%d-%H%M%S}.bak"
    dest = folder / name
    shutil.copy2(target, dest)
    return str(dest)


def _log(project_id, rel, action, desc="", backup="", author="local"):
    with connect() as c:
        c.execute("INSERT INTO changelog(project_id,file_path,action,description,backup_path,author) VALUES(?,?,?,?,?,?)",
                  (project_id, rel, action, desc[:500], backup, author))


def save_file(project_id: int, rel: str, content: str, note: str = "", author="local") -> dict:
    _require_writable(project_id)
    _base, target, norm = resolve(project_id, rel, must_exist=False)
    if target.is_dir():
        raise ValueError("La ruta es una carpeta.")
    target.parent.mkdir(parents=True, exist_ok=True)
    bak = _backup(project_id, target, norm, "UPDATE")
    existed = bool(bak)
    # newline='' conserva los saltos de línea tal como vienen del editor.
    with target.open("w", encoding="utf-8", newline="") as fh:
        fh.write(content)
    _log(project_id, norm, "UPDATE" if existed else "CREATE", note or ("Guardado desde el IDE" if existed else "Archivo creado"), bak, author)
    return {"path": norm, "backup": bak, "created": not existed}


def create_file(project_id: int, rel: str, content: str = "", author="local") -> dict:
    _require_writable(project_id)
    _base, target, norm = resolve(project_id, rel, must_exist=False)
    if target.exists():
        raise ValueError("Ya existe un archivo con ese nombre.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, "utf-8")
    _log(project_id, norm, "CREATE", "Archivo creado", "", author)
    return {"path": norm}


def create_folder(project_id: int, rel: str) -> dict:
    _require_writable(project_id)
    _base, target, norm = resolve(project_id, rel, must_exist=False)
    target.mkdir(parents=True, exist_ok=True)
    _log(project_id, norm, "MKDIR", "Carpeta creada")
    return {"path": norm}


def rename(project_id: int, old: str, new: str) -> dict:
    _require_writable(project_id)
    _b1, src, n_old = resolve(project_id, old)
    _b2, dst, n_new = resolve(project_id, new, must_exist=False)
    if dst.exists():
        raise ValueError("El destino ya existe.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dst)
    _log(project_id, n_new, "RENAME", f"{n_old} → {n_new}")
    with connect() as c:
        c.execute("UPDATE files SET rel_path=? WHERE project_id=? AND rel_path=?", (n_new, project_id, n_old))
    return {"path": n_new}


def delete(project_id: int, rel: str) -> dict:
    _require_writable(project_id)
    base, target, norm = resolve(project_id, rel)
    if target == base:
        raise PathError("No se puede borrar la carpeta raíz del proyecto desde el IDE.")
    if target.is_dir():
        if any(target.iterdir()):
            raise ValueError("La carpeta no está vacía. Bórrala desde el Explorador de Windows si es lo que quieres.")
        target.rmdir()
        bak = ""
    else:
        bak = _backup(project_id, target, norm, "DELETE")
        target.unlink()
    with connect() as c:
        c.execute("DELETE FROM files WHERE project_id=? AND rel_path=?", (project_id, norm))
    _log(project_id, norm, "DELETE", "Eliminado (copia previa guardada)" if bak else "Carpeta vacía eliminada", bak)
    return {"path": norm, "backup": bak}


def restore(change_id: int) -> dict:
    log = one("SELECT * FROM changelog WHERE id=?", (change_id,))
    if not log or not log["backup_path"]:
        raise ValueError("Esa entrada no tiene copia de seguridad.")
    bak = Path(log["backup_path"]).resolve()
    if BACKUPS.resolve() not in bak.parents or not bak.is_file():
        raise ValueError("La copia ya no existe.")
    _require_writable(log["project_id"])
    _base, target, norm = resolve(log["project_id"], log["file_path"], must_exist=False)
    pre = _backup(log["project_id"], target, norm, "PRERESTORE")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(bak, target)
    _log(log["project_id"], norm, "RESTORE", f"Restaurada la versión del cambio #{change_id}", pre)
    return {"path": norm}


# ── Borradores de la IA (archivos fantasma) ────────────────────────────────
def save_ghost(project_id: int, rel: str, content: str, origin: str = "IA") -> None:
    resolve(project_id, rel, must_exist=False)  # valida la ruta
    with connect() as c:
        c.execute("""INSERT INTO ghost_files(project_id,file_path,content,origin) VALUES(?,?,?,?)
                     ON CONFLICT(project_id,file_path) DO UPDATE SET content=excluded.content,origin=excluded.origin,
                     created_at=CURRENT_TIMESTAMP""", (project_id, rel, content, origin))


def ghost_diff(ghost_id: int) -> dict:
    g = one("SELECT * FROM ghost_files WHERE id=?", (ghost_id,))
    if not g:
        raise ValueError("Borrador no encontrado.")
    try:
        _b, target, _n = resolve(g["project_id"], g["file_path"], must_exist=False)
        old = target.read_text("utf-8", errors="replace") if target.is_file() else ""
    except PathError:
        old = ""
    diff = "".join(difflib.unified_diff(old.splitlines(True), g["content"].splitlines(True),
                                        fromfile="actual/" + g["file_path"], tofile="borrador/" + g["file_path"]))
    return {**g, "diff": diff or "(sin diferencias)", "is_new": old == ""}


def materialize(ghost_id: int) -> dict:
    g = one("SELECT * FROM ghost_files WHERE id=?", (ghost_id,))
    if not g:
        raise ValueError("Borrador no encontrado.")
    res = save_file(g["project_id"], g["file_path"], g["content"], f"Aplicado borrador de {g['origin']}", "IA")
    with connect() as c:
        c.execute("DELETE FROM ghost_files WHERE id=?", (ghost_id,))
    return res


def apply_patch_to_ghost(project_id: int, rel: str, search: str, replace: str, origin: str) -> bool:
    """Convierte un parche SEARCH/REPLACE en borrador (sin tocar disco)."""
    _b, target, norm = resolve(project_id, rel)
    current = target.read_text("utf-8", errors="replace")
    g = one("SELECT content FROM ghost_files WHERE project_id=? AND file_path=?", (project_id, norm))
    base = g["content"] if g else current
    if search not in base:
        return False
    save_ghost(project_id, norm, base.replace(search, replace, 1), origin)
    return True


# ── Resolutor de dependencias ──────────────────────────────────────────────
_DEP_PATTERNS = {
    ".py": [r"^\s*from\s+(\.{0,3}[\w\.]*)\s+import", r"^\s*import\s+([\w\.]+)"],
    ".php": [r"(?:include|require)(?:_once)?\s*\(?\s*(?:__DIR__\s*\.\s*)?['\"]([^'\"]+)['\"]"],
    ".js": [r"import\s+(?:[^'\"]+from\s+)?['\"]([^'\"]+)['\"]", r"require\(\s*['\"]([^'\"]+)['\"]\s*\)"],
    ".html": [r"<script[^>]+src=['\"]([^'\"]+)['\"]", r"<link[^>]+href=['\"]([^'\"]+\.css)['\"]",
              r"<(?:a|form)[^>]+(?:href|action)=['\"]([^'\"#?]+\.(?:php|html?))"],
    ".css": [r"@import\s+(?:url\()?['\"]?([^'\")]+)"],
}
_DEP_PATTERNS[".phtml"] = _DEP_PATTERNS[".inc"] = _DEP_PATTERNS[".php"] + _DEP_PATTERNS[".html"]
_DEP_PATTERNS[".htm"] = _DEP_PATTERNS[".html"]
for _e in (".mjs", ".ts", ".tsx", ".jsx"):
    _DEP_PATTERNS[_e] = _DEP_PATTERNS[".js"]


def dependencies(project_id: int, rel: str, depth: int = 2, limit: int = 12) -> list[str]:
    """Archivos locales del proyecto que usa ``rel`` (imports, includes, scripts...)."""
    known = {f["rel_path"] for f in rows("SELECT rel_path FROM files WHERE project_id=?", (project_id,))}
    seen, queue, out = {rel}, [(rel, 0)], []
    while queue and len(out) < limit:
        cur, d = queue.pop(0)
        try:
            _b, target, _n = resolve(project_id, cur)
            text = target.read_text("utf-8", errors="replace")[:200_000]
        except Exception:
            continue
        ext = target.suffix.lower()
        folder = cur.rsplit("/", 1)[0] if "/" in cur else ""
        for pat in _DEP_PATTERNS.get(ext, []):
            for m in re.finditer(pat, text, re.M | re.I):
                for cand in _candidates(m.group(1), folder, ext):
                    if cand in known and cand not in seen:
                        seen.add(cand)
                        out.append(cand)
                        if d + 1 < depth:
                            queue.append((cand, d + 1))
                        break
    return out[:limit]


def _norm(path: str) -> str:
    parts: list[str] = []
    for p in path.replace("\\", "/").split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            if parts:
                parts.pop()
        else:
            parts.append(p)
    return "/".join(parts)


def _candidates(spec: str, folder: str, ext: str) -> list[str]:
    spec = spec.strip()
    if spec.startswith(("http:", "https:", "//", "data:")):
        return []
    if ext == ".py":
        dots = len(spec) - len(spec.lstrip("."))
        mod = spec.lstrip(".").replace(".", "/")
        base = folder
        for _ in range(max(0, dots - 1)):
            base = base.rsplit("/", 1)[0] if "/" in base else ""
        roots = [base] if dots else [folder, ""]
        out = []
        for r in roots:
            stem = _norm(f"{r}/{mod}") if mod else r
            out += [stem + ".py", stem + "/__init__.py"]
        return out
    joined = _norm(spec.lstrip("/")) if spec.startswith("/") else _norm(f"{folder}/{spec}")
    out = [joined]
    if not Path(joined).suffix:
        out += [joined + e for e in (".js", ".ts", ".php", "/index.js", "/index.php")]
    return out


def root_paths(project_id: int) -> list[str]:
    return [r["path"] for r in project_roots(project_id)]
