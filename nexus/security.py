"""Utilidades de seguridad compartidas.

- Resolución segura de rutas de proyecto (evita salir de la carpeta con ``..``,
  enlaces simbólicos o rutas absolutas).
- Lista de archivos sensibles que nunca se envían a un modelo de IA.
- Redacción de secretos antes de mandar texto a un proveedor externo.
"""
from __future__ import annotations

import re
from pathlib import Path

from .db import one, rows

SENSITIVE_NAMES = {".env", ".env.local", ".env.production", "secrets.json", "credentials.json", "id_rsa",
                   "id_ed25519", "id_ecdsa", "id_dsa", ".htpasswd", ".secret", "settings.json", "nexus.db",
                   "wp-config.php", ".git-credentials", ".npmrc", ".pypirc", ".netrc", "_netrc", ".pgpass",
                   "credentials", "known_hosts", "authorized_keys", "login data", "cookies", "web data",
                   "key4.db", "logins.json", "nexus.db-wal", "nexus.db-shm"}
# Extensiones de claves y certificados privados.
SENSITIVE_EXTS = {".pem", ".key", ".pfx", ".p12", ".jks", ".keystore", ".kdbx", ".ppk", ".ovpn", ".asc", ".gpg"}
# Carpetas de credenciales (cualquier archivo dentro).
SENSITIVE_DIRS = {".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker"}


def is_sensitive(p: Path) -> bool:
    """True si el archivo puede contener secretos (por nombre, extensión o carpeta)."""
    name = p.name.lower()
    if name in SENSITIVE_NAMES or name.startswith(".env") or p.suffix.lower() in SENSITIVE_EXTS:
        return True
    parts = {x.lower() for x in p.parts}
    return bool(parts & SENSITIVE_DIRS)
# config.php sí se puede abrir en el IDE (es del propietario) pero no viaja a la IA.
AI_BLOCKED_NAMES = SENSITIVE_NAMES | {"config.php", ".htaccess"}

TEXT_EXTS = {".php", ".phtml", ".inc", ".py", ".pyw", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".vue", ".svelte",
             ".html", ".htm", ".css", ".scss", ".less", ".sql", ".json", ".md", ".txt", ".xml", ".yaml", ".yml",
             ".toml", ".ini", ".cfg", ".conf", ".sh", ".bat", ".cmd", ".ps1", ".psm1", ".java", ".cs", ".go", ".rs",
             ".c", ".h", ".cpp", ".hpp", ".rb", ".kt", ".swift", ".dart", ".lua", ".r", ".csv", ".log", ".env",
             ".gitignore", ".htaccess", ".svg", ".twig", ".blade.php", ".tpl", ".jbf_txt"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".svg"}


class PathError(ValueError):
    pass


def safe_root(path: str) -> Path:
    p = Path(path).expanduser().resolve(strict=True)
    if not p.is_dir():
        raise PathError("La ruta seleccionada no es una carpeta.")
    return p


def project_roots(project_id: int) -> list[dict]:
    rs = rows("SELECT * FROM project_roots WHERE project_id=? ORDER BY id", (project_id,))
    if not rs:
        p = one("SELECT path FROM projects WHERE id=?", (project_id,))
        if p:
            rs = [{"id": 0, "path": p["path"], "label": "principal"}]
    return rs


def root_label(root: dict) -> str:
    return (root.get("label") or Path(root["path"]).name or f"carpeta-{root.get('id')}").replace("/", "-")


def resolve(project_id: int, rel: str, must_exist: bool = True) -> tuple[Path, Path, str]:
    """Convierte una ruta relativa de proyecto en (raíz, ruta absoluta, ruta relativa normalizada).

    Con varias carpetas asociadas, la ruta empieza por la etiqueta de la carpeta
    (``etiqueta/sub/archivo``). Con una sola carpeta, es relativa a ella.
    """
    rel = (rel or "").replace("\\", "/").strip().lstrip("/")
    if ".." in Path(rel).parts:
        raise PathError("Ruta no permitida.")
    roots = project_roots(project_id)
    if not roots:
        raise PathError("Proyecto no encontrado.")
    if len(roots) == 1:
        base, sub, prefix = roots[0]["path"], rel, ""
    else:
        label, _, sub = rel.partition("/")
        match = next((r for r in roots if root_label(r) == label), None)
        if not match:
            raise PathError("La ruta debe empezar por la etiqueta de una carpeta del proyecto.")
        base, prefix = match["path"], label + "/"
    base_p = Path(base).resolve()
    target = (base_p / sub).resolve() if sub else base_p
    if target != base_p and base_p not in target.parents:
        raise PathError("Ruta fuera del proyecto.")
    if must_exist and not target.exists():
        raise PathError("El archivo o carpeta ya no existe.")
    norm = (prefix + target.relative_to(base_p).as_posix()).rstrip("/") if target != base_p else prefix.rstrip("/")
    if norm == ".":
        norm = ""
    return base_p, target, norm


def is_text_file(p: Path, sniff: int = 4096) -> bool:
    if p.suffix.lower() in TEXT_EXTS or p.name.lower() in {"dockerfile", "makefile", "license", "readme"}:
        return True
    try:
        with p.open("rb") as fh:
            chunk = fh.read(sniff)
        if b"\x00" in chunk:
            return False
        chunk.decode("utf-8")
        return True
    except Exception:
        return False


_SECRET_PATTERNS = [
    (r"(?i)(api[_-]?key|secret|token|password|passwd|client_secret|db_pass)(\s*[=:]\s*[\"']?)[^\s,;\"']{5,}", r"\1\2[REDACTED]"),
    (r"(?i)(Bearer\s+)[A-Za-z0-9._~+/-]{12,}", r"\1[REDACTED]"),
    (r"\b(sk-[A-Za-z0-9_-]{12,}|sk-ant-[A-Za-z0-9_-]{12,}|AIza[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{12,}|xox[bp]-[A-Za-z0-9-]{10,})\b", "[REDACTED_KEY]"),
]


def redact(text: str) -> str:
    for pattern, repl in _SECRET_PATTERNS:
        text = re.sub(pattern, repl, text)
    return text


def can_send_to_ai(p: Path) -> bool:
    return p.name.lower() not in AI_BLOCKED_NAMES and not is_sensitive(p)
