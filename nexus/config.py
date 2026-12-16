"""Configuración global de Freefall Nexus.

Todo el estado vive en ``data/`` (base SQLite, ajustes, secreto local, copias,
capturas). Así basta con copiar esa carpeta para hacer una copia de seguridad.

Las claves API se guardan cifradas con Fernet usando un secreto local que se
genera la primera vez (``data/.secret``). No es un HSM, pero evita que las
claves queden en texto plano dentro de ``settings.json`` o de la base.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("NEXUS_DATA_DIR", ROOT / "data"))
DB_PATH = DATA / "nexus.db"
CONFIG_PATH = DATA / "settings.json"
SECRET_PATH = DATA / ".secret"
BACKUPS = DATA / "backups"
CAPTURES = DATA / "captures"
WORKSPACE = ROOT / "workspace"          # carpeta libre donde el copiloto puede crear archivos
ENGINE_DIR = ROOT / "engine"            # motor Freefall (código original MIT, vendorizado)
for _d in (DATA, BACKUPS, CAPTURES, WORKSPACE):
    _d.mkdir(parents=True, exist_ok=True)

VERSION = "1.2.1"
DEFAULT_PORT = 8790  # Freefall usa 8765-8767 (serve) y 8770 (pointer lane): evitamos choques.

DEFAULTS: dict = {
    "team_mode": False,
    # Autonomía del copiloto:
    #  manual  -> solo se ejecutan solas las consultas de lectura
    #  asistido-> además las escrituras de riesgo bajo (solo tareas y notas)
    # Las acciones de riesgo alto (comandos, borrar, teclado/ratón, Freefall live)
    # SIEMPRE piden confirmación, sea cual sea el modo.
    "autonomy": "manual",
    "max_context_files": 12,
    "max_file_chars": 14000,
    "command_timeout": 120,
    "shell": "powershell",
    "exclude_dirs": [".git", ".venv", "venv", "node_modules", "vendor", "__pycache__", "dist",
                     "build", ".idea", ".vscode", "_backups", ".mypy_cache", ".pytest_cache"],
    "exclude_extensions": [".pyc", ".pyo", ".dll", ".so", ".exe", ".db", ".sqlite"],
    # Motor Freefall
    "freefall_python": "",              # vacío = el mismo Python que ejecuta Nexus
    "freefall_provider": "",            # p.ej. anthropic:claude-sonnet-5-5 (vacío = el del modelo principal)
    "freefall_decider": "local",
    "freefall_max_turns": 10,
    "language": "es",                   # idioma de la interfaz y del copiloto (es, en o uno de un paquete)
    # Cascadas: segundos de descanso de un modelo que da error de cuota (429) si el proveedor no dice cuánto.
    "cascade_cooldown_s": 300,
    # Carpeta donde se crean los proyectos nuevos que no indican carpeta (vacío = workspace/proyectos).
    "projects_base": "",
    # Nombres extra con los que se puede abrir Nexus en la red local (modo equipo),
    # p. ej. ["mipc.local", "oficina-pc"]. Las IP y el nombre del equipo ya se aceptan.
    # Cualquier otro nombre se rechaza para evitar ataques de «DNS rebinding».
    "allowed_hosts": [],
}


def local_secret() -> str:
    if not SECRET_PATH.exists():
        SECRET_PATH.write_text(secrets.token_urlsafe(48), "utf-8")
    return SECRET_PATH.read_text("utf-8").strip()


def _fernet():
    from cryptography.fernet import Fernet

    key = base64.urlsafe_b64encode(hashlib.sha256(local_secret().encode()).digest())
    return Fernet(key)


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode()).decode()
    except Exception:
        return ""


def get_settings() -> dict:
    if not CONFIG_PATH.exists():
        save_settings(DEFAULTS)
    try:
        data = json.loads(CONFIG_PATH.read_text("utf-8"))
    except Exception:
        data = {}
    return {**DEFAULTS, **data}


def save_settings(data: dict) -> dict:
    # Solo se guardan claves conocidas: evita que un POST meta basura en el JSON.
    clean = {k: data.get(k, v) for k, v in DEFAULTS.items()}
    if clean["autonomy"] not in ("manual", "asistido"):
        clean["autonomy"] = "manual"
    CONFIG_PATH.write_text(json.dumps(clean, ensure_ascii=False, indent=2), "utf-8")
    return clean
