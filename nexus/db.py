"""Capa SQLite: esquema, migraciones no destructivas y helpers.

Por qué SQLite: es un único archivo, no necesita servidor (ni XAMPP/MySQL), aguanta
de sobra un puesto de mando local o una oficina pequeña en LAN, y con WAL permite
lecturas concurrentes mientras se escribe.

La migración conserva las bases de Nexus 0.1-0.3: solo crea tablas nuevas y añade
columnas que falten (nunca borra datos).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS projects(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
 read_only INTEGER NOT NULL DEFAULT 1, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 last_scan TEXT, summary TEXT DEFAULT '', description TEXT DEFAULT '', project_text TEXT DEFAULT '',
 status TEXT DEFAULT 'activo');
CREATE TABLE IF NOT EXISTS project_roots(
 id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 path TEXT NOT NULL UNIQUE, label TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 rel_path TEXT NOT NULL, ext TEXT, size INTEGER, mtime REAL, sha256 TEXT, indexed_at TEXT DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(project_id,rel_path));
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
 title TEXT NOT NULL, description TEXT DEFAULT '', priority TEXT DEFAULT 'media', status TEXT DEFAULT 'pendiente',
 due_date TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 title TEXT DEFAULT '', content TEXT NOT NULL, kind TEXT DEFAULT 'nota', pinned INTEGER DEFAULT 0,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
 goal TEXT, status TEXT, report TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
 kind TEXT, content TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY, project_id INTEGER, event TEXT, detail TEXT,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS patches(id INTEGER PRIMARY KEY, project_id INTEGER, rel_path TEXT, old_hash TEXT,
 new_content TEXT, diff TEXT, status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS providers(id INTEGER PRIMARY KEY, name TEXT NOT NULL, endpoint TEXT NOT NULL, api_key TEXT DEFAULT '',
 kind TEXT DEFAULT 'openai-compatible', is_local INTEGER DEFAULT 0, enabled INTEGER DEFAULT 1,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(name,endpoint));
CREATE TABLE IF NOT EXISTS models(id INTEGER PRIMARY KEY, provider_id INTEGER NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
 model_key TEXT NOT NULL, display_name TEXT NOT NULL, capabilities TEXT DEFAULT '["chat"]', enabled INTEGER DEFAULT 1,
 priority INTEGER DEFAULT 100, discovered_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(provider_id,model_key));
CREATE TABLE IF NOT EXISTS model_chains(id INTEGER PRIMARY KEY, name TEXT NOT NULL, purpose TEXT DEFAULT 'chat',
 enabled INTEGER DEFAULT 1, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS model_chain_items(id INTEGER PRIMARY KEY, chain_id INTEGER NOT NULL REFERENCES model_chains(id) ON DELETE CASCADE,
 model_id INTEGER NOT NULL REFERENCES models(id) ON DELETE CASCADE, position INTEGER NOT NULL, UNIQUE(chain_id,position));
CREATE TABLE IF NOT EXISTS agents(id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT DEFAULT '', description TEXT DEFAULT '',
 instructions TEXT DEFAULT '', model_id INTEGER REFERENCES models(id) ON DELETE SET NULL, enabled INTEGER DEFAULT 1,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS skills(id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT DEFAULT '', instructions TEXT NOT NULL,
 category TEXT DEFAULT 'general', created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS agent_skills(agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
 skill_id INTEGER NOT NULL REFERENCES skills(id) ON DELETE CASCADE, PRIMARY KEY(agent_id,skill_id));
CREATE TABLE IF NOT EXISTS chat_messages(id INTEGER PRIMARY KEY, session_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS packages(id INTEGER PRIMARY KEY,slug TEXT UNIQUE NOT NULL,name TEXT NOT NULL,category TEXT DEFAULT '',
 version TEXT DEFAULT '1.0.0',description TEXT DEFAULT '',tags TEXT DEFAULT '[]',payload TEXT NOT NULL,visibility TEXT DEFAULT 'private',
 publisher TEXT DEFAULT 'Local',created_at TEXT DEFAULT CURRENT_TIMESTAMP,updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,display_name TEXT DEFAULT '',email TEXT DEFAULT '',
 password_hash TEXT NOT NULL,role TEXT DEFAULT 'developer',active INTEGER DEFAULT 1,created_at TEXT DEFAULT CURRENT_TIMESTAMP,last_login TEXT);
CREATE TABLE IF NOT EXISTS user_tokens(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 token_hash TEXT UNIQUE NOT NULL,label TEXT DEFAULT '',created_at TEXT DEFAULT CURRENT_TIMESTAMP,last_used TEXT);
CREATE TABLE IF NOT EXISTS project_members(project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,permission TEXT DEFAULT 'read',PRIMARY KEY(project_id,user_id));
CREATE TABLE IF NOT EXISTS team_activity(id INTEGER PRIMARY KEY,user_id INTEGER,event TEXT,detail TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);

-- ── Nuevo en 1.0 (DevonMux integrado) ──────────────────────────────────────
CREATE TABLE IF NOT EXISTS findings(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 hash TEXT UNIQUE NOT NULL, rule_id TEXT, severity TEXT, urgency TEXT, finding_type TEXT, category TEXT, file_path TEXT,
 line_number INTEGER DEFAULT 0, snippet TEXT DEFAULT '', title TEXT, description TEXT DEFAULT '', status TEXT DEFAULT 'abierto',
 source TEXT DEFAULT 'estatico', created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS changelog(id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
 file_path TEXT, action TEXT, description TEXT DEFAULT '', backup_path TEXT DEFAULT '', author TEXT DEFAULT 'local',
 created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS ghost_files(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 file_path TEXT NOT NULL, content TEXT NOT NULL, origin TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(project_id,file_path));
CREATE TABLE IF NOT EXISTS package_installs(id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL, name TEXT, source TEXT DEFAULT 'sistema',
 version TEXT DEFAULT '', created_agents TEXT DEFAULT '[]', created_skills TEXT DEFAULT '[]', reused_agents TEXT DEFAULT '[]',
 installed_at TEXT DEFAULT CURRENT_TIMESTAMP);
-- Registro de todas las acciones sobre el PC (copiloto, IDE, escritorio, Freefall):
-- qué se propuso, quién lo aprobó, cuándo se ejecutó y con qué resultado.
CREATE TABLE IF NOT EXISTS actions(id INTEGER PRIMARY KEY, session_id TEXT DEFAULT 'main', source TEXT DEFAULT 'copiloto',
 tool TEXT NOT NULL, args TEXT DEFAULT '{}', risk TEXT DEFAULT 'bajo', status TEXT DEFAULT 'pendiente', reason TEXT DEFAULT '',
 result TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP, executed_at TEXT);
CREATE TABLE IF NOT EXISTS freefall_runs(id INTEGER PRIMARY KEY, task TEXT NOT NULL, provider TEXT DEFAULT '', mode TEXT DEFAULT 'simulacion',
 status TEXT DEFAULT 'preparado', exit_code INTEGER, pid INTEGER, log TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 finished_at TEXT);
CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY, value TEXT);
-- v1.2 ─ carpetas raíz del sistema (de ellas salen proyectos)
CREATE TABLE IF NOT EXISTS system_folders(id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, label TEXT DEFAULT '',
 notes TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
-- v1.2 ─ acceso de usuarios a una carpeta raíz completa (todos los proyectos que contiene)
CREATE TABLE IF NOT EXISTS folder_members(folder_id INTEGER NOT NULL REFERENCES system_folders(id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, permission TEXT DEFAULT 'read', PRIMARY KEY(folder_id,user_id));
-- v1.2 ─ invitaciones con rango y accesos ya fijados (se guarda solo el hash del token)
CREATE TABLE IF NOT EXISTS invitations(id INTEGER PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL, role TEXT NOT NULL,
 permission TEXT DEFAULT 'read', project_ids TEXT DEFAULT '[]', folder_ids TEXT DEFAULT '[]', note TEXT DEFAULT '',
 max_uses INTEGER DEFAULT 1, uses INTEGER DEFAULT 0, expires_at TEXT, revoked INTEGER DEFAULT 0, created_by INTEGER,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP);
-- v1.2 ─ resultados del trabajo agéntico (archivos, registros, informes, tareas de agentes, comandos)
CREATE TABLE IF NOT EXISTS results(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, summary TEXT DEFAULT '',
 project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL, action_id INTEGER, ref TEXT DEFAULT '', session_id TEXT DEFAULT '',
 created_at TEXT DEFAULT CURRENT_TIMESTAMP);
-- v1.2 ─ idiomas añadidos por paquetes (castellano e inglés vienen de serie)
CREATE TABLE IF NOT EXISTS languages(code TEXT PRIMARY KEY, name TEXT NOT NULL, strings TEXT NOT NULL DEFAULT '{}',
 source TEXT DEFAULT 'paquete', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""

# Columnas añadidas a tablas antiguas (nombre, declaración).
MIGRATIONS = {
    "package_installs": [("created_languages", "TEXT DEFAULT '[]'")],
    "tasks": [("due_date", "TEXT DEFAULT ''"), ("updated_at", "TEXT"), ("source", "TEXT DEFAULT 'manual'"),
              ("finding_id", "INTEGER"), ("completed_at", "TEXT"), ("assignee", "TEXT DEFAULT ''")],
    "agents": [("scope", "TEXT DEFAULT 'proyecto'"), ("icon", "TEXT DEFAULT '✦'")],
    "runs": [("kind", "TEXT DEFAULT 'agentes'"), ("score", "INTEGER"), ("counts", "TEXT DEFAULT '{}'"),
             ("agent_name", "TEXT DEFAULT ''")],
    "files": [("lines", "INTEGER DEFAULT 0"), ("issues", "INTEGER DEFAULT 0")],
    # v1.2: proveedores del catálogo y salud de cada modelo en su cascada.
    "providers": [("catalog_key", "TEXT DEFAULT ''"), ("key_url", "TEXT DEFAULT ''")],
    "models": [("mtype", "TEXT DEFAULT 'chat'"), ("cooldown_until", "TEXT"), ("fail_count", "INTEGER DEFAULT 0"),
               ("last_error", "TEXT DEFAULT ''"), ("last_ok", "TEXT"), ("last_fail", "TEXT")],
    "model_chains": [("mtype", "TEXT DEFAULT 'chat'")],
    "projects": [("description", "TEXT DEFAULT ''"), ("project_text", "TEXT DEFAULT ''"), ("status", "TEXT DEFAULT 'activo'"),
                 ("score", "INTEGER"), ("folder_id", "INTEGER")],
}

# Tipos de resultado que puede producir un modelo. Cada tipo tiene su propia cascada.
# Para añadir uno nuevo en el futuro (p. ej. "3d" ya está reservado) basta con añadirlo aquí.
MODEL_TYPES = {"chat": "Chat y texto", "image": "Imagen", "video": "Vídeo", "audio": "Sonido y voz",
               "3d": "Objetos 3D", "embedding": "Embeddings"}

DEFAULT_AGENTS = [
    ("Arquitecto de proyecto", "Arquitectura", "Reconstruye propósito, módulos, dependencias y flujos.", "proyecto"),
    ("Ingeniero de código", "Desarrollo", "Analiza errores lógicos, calidad y mantenibilidad del archivo y lo que usa.", "archivo_deps"),
    ("Auditor de seguridad", "Auditoría", "Busca riesgos defensivos: secretos, validaciones, OWASP.", "archivo_deps"),
    ("Especialista en bases de datos", "Datos", "Analiza esquemas, relaciones, migraciones y consultas.", "proyecto"),
    ("Ingeniero de reparación", "Reparación", "Propone cambios mínimos, verificables y reversibles como borradores; nunca los aplica sin aprobación.", "archivo"),
    ("Planificador de tareas", "Planificación", "Convierte hallazgos en tareas ordenadas por impacto y esfuerzo.", "carpeta"),
]


@contextmanager
def connect():
    con = sqlite3.connect(config.DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db() -> None:
    with connect() as c:
        c.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for name, decl in cols:
                if name not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        c.execute("INSERT OR IGNORE INTO project_roots(project_id,path,label) SELECT id,path,'principal' FROM projects")
        if c.execute("SELECT COUNT(*) FROM agents").fetchone()[0] == 0:
            c.executemany("INSERT INTO agents(name,role,description,instructions,scope) VALUES(?,?,?,?,?)",
                          [(n, r, d, d, s) for n, r, d, s in DEFAULT_AGENTS])
        if c.execute("SELECT COUNT(*) FROM skills").fetchone()[0] == 0:
            c.execute("INSERT INTO skills(name,description,instructions,category) VALUES(?,?,?,?)",
                      ("PHP seguro", "Reglas base para PHP",
                       "Usa PDO y consultas preparadas. Valida entradas. Escapa salidas HTML. Protege CSRF. "
                       "No expongas credenciales.", "desarrollo"))
        if c.execute("SELECT COUNT(*) FROM model_chains").fetchone()[0] == 0:
            c.execute("INSERT INTO model_chains(name,purpose,mtype) VALUES('Cascada principal','chat','chat')")
        # v1.2: una cascada por tipo de resultado (chat, imagen, vídeo, audio, 3D). Se crean si faltan.
        for mtype, name in MODEL_TYPES.items():
            if not c.execute("SELECT 1 FROM model_chains WHERE mtype=? LIMIT 1", (mtype,)).fetchone():
                c.execute("INSERT INTO model_chains(name,purpose,mtype) VALUES(?,?,?)", (f"Cascada de {name.lower()}", mtype, mtype))
        # Las tareas antiguas con estado 'completada' conservan su significado.
        c.execute("UPDATE tasks SET source='manual' WHERE source IS NULL")


def rows(sql: str, args=()) -> list[dict]:
    with connect() as c:
        return [dict(x) for x in c.execute(sql, args).fetchall()]


def one(sql: str, args=()) -> dict | None:
    with connect() as c:
        x = c.execute(sql, args).fetchone()
        return dict(x) if x else None


def execute(sql: str, args=()) -> int:
    """Ejecuta y devuelve lastrowid (útil para INSERT)."""
    with connect() as c:
        return c.execute(sql, args).lastrowid


def log_activity(project_id, event: str, detail: str = "") -> None:
    execute("INSERT INTO activity(project_id,event,detail) VALUES(?,?,?)", (project_id, event, detail[:1000]))
