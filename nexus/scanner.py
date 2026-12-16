"""Descubrimiento de carpetas, índice de archivos y explorador.

Correcciones respecto a Nexus 0.3:
- El recorrido tolera carpetas sin permiso, rutas largas de Windows y enlaces
  rotos (antes un solo ``PermissionError`` en ``rglob`` tumbaba la ficha entera
  y por eso fallaba "entrar a explorar la carpeta").
- El explorador lista carpeta a carpeta bajo demanda (rápido en proyectos grandes)
  y los binarios (``.pspimage``, ``.jbf``, ``.rar``...) se muestran como ficha de
  archivo en vez de lanzar un error.
- ``inspect_folder`` detecta si la carpeta elegida es en realidad una colección de
  proyectos (una subcarpeta por proyecto) para preguntar cómo registrarla.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from .config import get_settings
from .db import connect, log_activity
from .security import (IMAGE_EXTS, SENSITIVE_NAMES, TEXT_EXTS, is_sensitive, is_text_file, project_roots, resolve, root_label,
                       safe_root)

PROJECT_MARKERS = {"index.php", "index.html", "index.htm", "composer.json", "package.json", "pyproject.toml",
                   "requirements.txt", "setup.py", "manage.py", "main.py", "app.py", "go.mod", "cargo.toml",
                   "pom.xml", "build.gradle", "readme.md", ".git", "docker-compose.yml", "dockerfile", "*.sln",
                   "*.csproj"}
MAX_INDEX_FILES = 20000


def _excluded_dirs() -> set[str]:
    return set(get_settings()["exclude_dirs"])


def walk(root: Path, max_files: int = MAX_INDEX_FILES):
    """os.walk tolerante a errores: ignora lo que no se puede leer."""
    excludes = _excluded_dirs()
    count = 0
    for base, dirs, files in os.walk(root, followlinks=False, onerror=lambda e: None):
        dirs[:] = sorted(d for d in dirs if d not in excludes and not d.startswith(".nexus"))
        for name in sorted(files):
            p = Path(base) / name
            try:
                if p.is_symlink():
                    continue
                yield p
                count += 1
                if count >= max_files:
                    return
            except OSError:
                continue


def _marker_score(folder: Path) -> tuple[int, list[str]]:
    found = []
    try:
        names = {x.name.lower(): x for x in folder.iterdir()}
    except OSError:
        return 0, []
    for m in PROJECT_MARKERS:
        if m.startswith("*"):
            if any(n.endswith(m[1:]) for n in names):
                found.append(m)
        elif m in names:
            found.append(m)
    return len(found), found


def inspect_folder(path: str) -> dict:
    """Analiza una carpeta antes de registrarla.

    Devuelve estadísticas y una lista de subcarpetas candidatas. Si la raíz no
    parece un proyecto por sí misma pero tiene varias subcarpetas con contenido,
    ``suggest_split`` es True y la interfaz pregunta si crear un proyecto por
    subcarpeta.
    """
    root = safe_root(path)
    excludes = _excluded_dirs()
    root_files, subdirs = 0, []
    try:
        entries = list(root.iterdir())
    except OSError as e:
        raise ValueError(f"No se puede leer la carpeta: {e}") from e
    for e in entries:
        try:
            if e.is_file():
                root_files += 1
            elif e.is_dir() and e.name not in excludes and not e.name.startswith("."):
                n_files, size = 0, 0
                for f in walk(e, max_files=3000):
                    n_files += 1
                    try:
                        size += f.stat().st_size
                    except OSError:
                        pass
                score, markers = _marker_score(e)
                subdirs.append({"name": e.name, "path": str(e), "files": n_files, "bytes": size,
                                "markers": markers, "looks_like_project": score > 0 or n_files > 0})
        except OSError:
            continue
    root_score, root_markers = _marker_score(root)
    candidates = [s for s in subdirs if s["files"] > 0]
    suggest = len(candidates) >= 2 and (root_score == 0 or root_files <= 3)
    from .db import one
    reg = lambda pth: one("SELECT p.id,p.name FROM project_roots r JOIN projects p ON p.id=r.project_id WHERE r.path=?", (pth,)) or \
        one("SELECT id,name FROM projects WHERE path=?", (pth,))  # noqa: E731
    already = reg(str(root))
    for s in subdirs:
        s["already_registered"] = reg(s["path"])
    return {"path": str(root), "name": root.name, "root_files": root_files, "root_markers": root_markers,
            "subfolders": sorted(subdirs, key=lambda s: s["name"].lower()), "suggest_split": suggest,
            "already_registered": already}


def scan_project(project_id: int) -> dict:
    """Reindexa todas las carpetas del proyecto. Nunca lanza por un archivo concreto."""
    roots = project_roots(project_id)
    exts_excluded = set(get_settings()["exclude_extensions"])
    multi = len(roots) > 1
    items, total, size_total, skipped = [], 0, 0, 0
    for r in roots:
        try:
            base = safe_root(r["path"])
        except Exception:
            skipped += 1
            continue
        prefix = root_label(r) + "/" if multi else ""
        for p in walk(base):
            try:
                if p.name.lower() in SENSITIVE_NAMES or p.suffix.lower() in exts_excluded:
                    continue
                st = p.stat()
                rel = prefix + p.relative_to(base).as_posix()
                h = ""
                if p.suffix.lower() in TEXT_EXTS and st.st_size <= 2_000_000:
                    h = hashlib.sha256(p.read_bytes()).hexdigest()
                items.append((project_id, rel, p.suffix.lower(), st.st_size, st.st_mtime, h))
                total += 1
                size_total += st.st_size
            except (OSError, ValueError):
                skipped += 1
    with connect() as c:
        c.execute("DELETE FROM files WHERE project_id=?", (project_id,))
        c.executemany("INSERT OR REPLACE INTO files(project_id,rel_path,ext,size,mtime,sha256) VALUES(?,?,?,?,?,?)", items)
        c.execute("UPDATE projects SET last_scan=CURRENT_TIMESTAMP WHERE id=?", (project_id,))
    log_activity(project_id, "scan", f"{total} archivos indexados en {len(roots)} carpeta(s)")
    return {"files": total, "bytes": size_total, "roots": len(roots), "skipped": skipped}


def list_dir(project_id: int, rel: str = "") -> dict:
    """Lista una carpeta del proyecto (un nivel). Con varias raíces, el nivel 0 son las raíces."""
    roots = project_roots(project_id)
    if len(roots) > 1 and not rel:
        return {"path": "", "parent": None, "entries": [
            {"name": root_label(r), "path": root_label(r), "type": "dir", "size": 0, "root": r["path"]} for r in roots]}
    _base, target, norm = resolve(project_id, rel)
    if not target.is_dir():
        raise ValueError("No es una carpeta.")
    excludes = _excluded_dirs()
    entries = []
    try:
        children = list(target.iterdir())
    except OSError as e:
        raise ValueError(f"Windows no permite leer esta carpeta: {e.strerror or e}") from e
    for ch in children:
        try:
            is_dir = ch.is_dir()
            if is_dir and ch.name in excludes:
                continue
            st = ch.stat()
            entries.append({"name": ch.name, "path": (norm + "/" if norm else "") + ch.name,
                            "type": "dir" if is_dir else "file", "size": 0 if is_dir else st.st_size,
                            "mtime": st.st_mtime, "ext": "" if is_dir else ch.suffix.lower(),
                            "sensitive": is_sensitive(ch)})
        except OSError:
            entries.append({"name": ch.name, "path": (norm + "/" if norm else "") + ch.name, "type": "error",
                            "size": 0, "ext": "", "error": "sin acceso"})
    entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
    parent = None
    if norm:
        parent = norm.rsplit("/", 1)[0] if "/" in norm else ""
    return {"path": norm, "parent": parent, "entries": entries}


def read_file(project_id: int, rel: str, limit: int = 2_000_000) -> dict:
    _base, target, norm = resolve(project_id, rel)
    if target.is_dir():
        raise ValueError("Es una carpeta.")
    st = target.stat()
    info = {"path": norm, "name": target.name, "size": st.st_size, "mtime": st.st_mtime, "ext": target.suffix.lower()}
    if target.suffix.lower() in IMAGE_EXTS and target.suffix.lower() != ".svg":
        return {**info, "kind": "image", "content": None}
    if st.st_size > limit:
        return {**info, "kind": "large", "content": None,
                "message": f"Archivo de {st.st_size/1_048_576:.1f} MB: demasiado grande para el editor."}
    if not is_text_file(target):
        return {**info, "kind": "binary", "content": None,
                "message": "Archivo binario: se puede abrir con su aplicación de Windows, no en el editor."}
    data = target.read_bytes()
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return {**info, "kind": "text", "encoding": enc, "content": data.decode(enc)}
        except UnicodeDecodeError:
            continue
    return {**info, "kind": "binary", "content": None, "message": "Codificación no reconocida."}


def project_map(project_id: int) -> dict:
    """Resumen del proyecto a partir del índice (no recorre disco: rápido y sin errores)."""
    from .db import rows
    counts: dict[str, int] = {}
    manifests, total = [], 0
    files = rows("SELECT rel_path,ext,size FROM files WHERE project_id=?", (project_id,))
    for f in files:
        total += f["size"] or 0
        ext = f["ext"] or "[sin extensión]"
        counts[ext] = counts.get(ext, 0) + 1
        if Path(f["rel_path"]).name.lower() in {"composer.json", "package.json", "pyproject.toml", "requirements.txt",
                                                  "docker-compose.yml", "readme.md"}:
            manifests.append(f["rel_path"])
    largest = sorted(files, key=lambda f: -(f["size"] or 0))[:8]
    return {"extensions": [{"ext": k, "n": v} for k, v in sorted(counts.items(), key=lambda x: -x[1])[:30]],
            "manifests": manifests[:50], "bytes": total, "files": len(files),
            "largest": [{"rel_path": f["rel_path"], "size": f["size"]} for f in largest]}


def php_candidates() -> list[str]:
    found = []
    for p in [os.environ.get("PHP_BINARY"), r"C:\xampp\php\php.exe", r"C:\laragon\bin\php", r"C:\wamp64\bin\php"]:
        if not p:
            continue
        q = Path(p)
        if q.is_file():
            found.append(str(q))
        elif q.is_dir():
            found += [str(x) for x in q.glob("*/php.exe")]
    w = shutil.which("php")
    if w:
        found.append(w)
    return list(dict.fromkeys(found))


def php_lint_file(path: Path) -> tuple[bool, str] | None:
    bins = php_candidates()
    if not bins:
        return None
    try:
        proc = subprocess.run([bins[0], "-l", str(path)], capture_output=True, text=True, timeout=12, shell=False)
        return proc.returncode == 0, (proc.stdout + proc.stderr)[:1500]
    except Exception as e:  # pragma: no cover - depende del sistema
        return False, str(e)
