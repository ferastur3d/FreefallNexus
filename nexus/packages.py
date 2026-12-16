"""Paquetes de agentes: biblioteca, instalación con registro y desinstalación limpia.

Novedad 1.0: cada instalación guarda en ``package_installs`` qué agentes y
habilidades CREÓ (no los que reutilizó). Así la lista muestra "Instalado" y la
desinstalación borra exactamente lo que el paquete añadió, conservando lo que ya
existía antes o lo que usan otros agentes. Antes de borrar se muestra una vista
previa para confirmar.
"""
from __future__ import annotations

import json
import re

from .db import connect, one, rows
from .packs_data import PACKS


def seed_packs() -> None:
    with connect() as c:
        for p in PACKS:
            c.execute("""INSERT INTO packages(slug,name,category,version,description,tags,payload,visibility,publisher)
                         VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO UPDATE SET payload=CASE WHEN packages.publisher='Freefall Nexus'
                         THEN excluded.payload ELSE packages.payload END""",
                      (p["slug"], p["name"], p["category"], p["version"], p["description"], json.dumps(p["tags"], ensure_ascii=False),
                       json.dumps(p, ensure_ascii=False), "public", "Freefall Nexus"))


def pack_list() -> list[dict]:
    out = []
    installs = {i["slug"]: i for i in rows("SELECT * FROM package_installs")}
    for x in rows("SELECT id,slug,name,category,version,description,tags,visibility,publisher,updated_at,payload FROM packages ORDER BY category,name"):
        payload = json.loads(x.pop("payload") or "{}")
        inst = installs.get(x["slug"])
        out.append({**x, "tags": json.loads(x["tags"] or "[]"), "agents": len(payload.get("agents", [])),
                    "skills": len(payload.get("skills", [])),
                    "origin": "sistema" if x["publisher"] == "Freefall Nexus" else ("externo" if x["publisher"] == "Importado" else "propio"),
                    "installed": bool(inst), "installed_at": inst["installed_at"] if inst else None})
    return out


def pack_payload(slug: str):
    x = one("SELECT payload FROM packages WHERE slug=?", (slug,))
    return json.loads(x["payload"]) if x else None


def validate_pack(p) -> dict:
    if not isinstance(p, dict) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,60}", str(p.get("slug", ""))):
        raise ValueError("Paquete inválido: slug no válido (minúsculas, números y guiones).")
    if not p.get("name") or not isinstance(p.get("agents"), list) or not isinstance(p.get("skills"), list):
        raise ValueError("El paquete debe incluir nombre, agentes y habilidades.")
    if len(p["agents"]) > 60 or len(p["skills"]) > 120:
        raise ValueError("El paquete supera el límite de componentes.")
    for a in p["agents"]:
        if not a.get("name") or not a.get("instructions"):
            raise ValueError("Cada agente necesita nombre e instrucciones.")
    for s in p["skills"]:
        if not (isinstance(s, (list, tuple)) and len(s) == 3):
            raise ValueError("Cada habilidad debe ser [nombre, categoría, instrucciones].")
    # v1.2 · un paquete puede traer idiomas para la interfaz: [{code, name, strings:{"texto en castellano": "traducción"}}]
    langs = p.get("languages", [])
    if not isinstance(langs, list) or len(langs) > 10:
        raise ValueError("«languages» debe ser una lista (máx. 10 idiomas).")
    for lg in langs:
        if not isinstance(lg, dict) or not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z]{2,4})?", str(lg.get("code", ""))):
            raise ValueError("Cada idioma necesita un código válido (p. ej. fr, pt-BR).")
        if lg["code"] in ("es", "en"):
            raise ValueError("Castellano e inglés vienen de serie: el paquete no puede sustituirlos.")
        st = lg.get("strings")
        if not lg.get("name") or not isinstance(st, dict) or len(st) > 5000 or not all(
                isinstance(k, str) and isinstance(v, str) and len(k) <= 600 and len(v) <= 600 for k, v in st.items()):
            raise ValueError("Cada idioma necesita nombre y un diccionario de textos (máx. 5000, 600 caracteres).")
    return p


def install_pack(payload: dict, source: str = "sistema") -> dict:
    p = validate_pack(payload)
    if one("SELECT 1 FROM package_installs WHERE slug=?", (p["slug"],)):
        raise ValueError("El paquete ya está instalado. Desinstálalo primero si quieres reinstalarlo.")
    created_skills, created_agents, reused_agents, created_langs = [], [], [], []
    with connect() as c:
        for lg in p.get("languages", []):
            # Igual que con agentes: un idioma que ya existía no se toca ni se borra al desinstalar.
            if not c.execute("SELECT 1 FROM languages WHERE code=?", (lg["code"],)).fetchone():
                c.execute("INSERT INTO languages(code,name,strings,source) VALUES(?,?,?,?)",
                          (lg["code"], str(lg["name"])[:60], json.dumps(lg["strings"], ensure_ascii=False), p["slug"]))
                created_langs.append(lg["code"])
        skill_ids = {}
        for name, category, inst in p["skills"]:
            row = c.execute("SELECT id FROM skills WHERE name=?", (name,)).fetchone()
            if row:
                sid = row["id"]
            else:
                sid = c.execute("INSERT INTO skills(name,description,instructions,category) VALUES(?,?,?,?)",
                                (name, category, inst, category)).lastrowid
                created_skills.append(sid)
            skill_ids[name] = sid
        for a in p["agents"]:
            row = c.execute("SELECT id FROM agents WHERE name=?", (a["name"],)).fetchone()
            if row:
                aid = row["id"]
                reused_agents.append(aid)
            else:
                aid = c.execute("INSERT INTO agents(name,role,description,instructions,scope) VALUES(?,?,?,?,?)",
                                (a["name"], a.get("role", ""), a.get("description", ""), a.get("instructions", ""),
                                 a.get("scope", "proyecto"))).lastrowid
                created_agents.append(aid)
            for s in a.get("skills", []):
                if s in skill_ids:
                    c.execute("INSERT OR IGNORE INTO agent_skills(agent_id,skill_id) VALUES(?,?)", (aid, skill_ids[s]))
        c.execute("""INSERT INTO package_installs(slug,name,source,version,created_agents,created_skills,reused_agents,
                     created_languages) VALUES(?,?,?,?,?,?,?,?)""",
                  (p["slug"], p["name"], source, p.get("version", ""), json.dumps(created_agents), json.dumps(created_skills),
                   json.dumps(reused_agents), json.dumps(created_langs)))
        c.execute("INSERT INTO team_activity(event,detail) VALUES(?,?)", ("package_installed", p["slug"]))
    return {"slug": p["slug"], "agents_created": len(created_agents), "agents_reused": len(reused_agents),
            "skills_created": len(created_skills), "languages_created": created_langs}


def uninstall_preview(slug: str) -> dict:
    inst = one("SELECT * FROM package_installs WHERE slug=?", (slug,))
    if not inst:
        raise ValueError("El paquete no está instalado.")
    agent_ids = json.loads(inst["created_agents"] or "[]")
    skill_ids = json.loads(inst["created_skills"] or "[]")
    agents = rows(f"SELECT id,name FROM agents WHERE id IN ({','.join('?' * len(agent_ids)) or 'NULL'})", agent_ids)
    delete_skills, keep_skills = [], []
    for sid in skill_ids:
        s = one("SELECT id,name FROM skills WHERE id=?", (sid,))
        if not s:
            continue
        users = rows("SELECT a.name FROM agent_skills x JOIN agents a ON a.id=x.agent_id WHERE x.skill_id=?", (sid,))
        others = [u["name"] for u in users if u["name"] not in {a["name"] for a in agents}]
        (keep_skills if others else delete_skills).append({**s, "used_by": others})
    langs = json.loads(inst.get("created_languages") or "[]")
    return {"slug": slug, "name": inst["name"], "delete_agents": agents, "delete_skills": delete_skills,
            "keep_skills": keep_skills, "delete_languages": langs}


def uninstall_pack(slug: str) -> dict:
    prev = uninstall_preview(slug)
    with connect() as c:
        for a in prev["delete_agents"]:
            c.execute("DELETE FROM agents WHERE id=?", (a["id"],))
        for s in prev["delete_skills"]:
            c.execute("DELETE FROM skills WHERE id=?", (s["id"],))
        for code in prev["delete_languages"]:
            c.execute("DELETE FROM languages WHERE code=? AND source=?", (code, slug))
        c.execute("DELETE FROM package_installs WHERE slug=?", (slug,))
        c.execute("INSERT INTO team_activity(event,detail) VALUES(?,?)", ("package_uninstalled", slug))
    return {"slug": slug, "agents_deleted": len(prev["delete_agents"]), "skills_deleted": len(prev["delete_skills"]),
            "skills_kept": len(prev["keep_skills"]), "languages_deleted": prev["delete_languages"]}


def save_package(payload: dict, publisher: str, visibility: str = "private") -> None:
    p = validate_pack(payload)
    with connect() as c:
        c.execute("""INSERT INTO packages(slug,name,category,version,description,tags,payload,visibility,publisher)
                     VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO UPDATE SET name=excluded.name,category=excluded.category,
                     version=excluded.version,description=excluded.description,tags=excluded.tags,payload=excluded.payload,
                     visibility=excluded.visibility,updated_at=CURRENT_TIMESTAMP""",
                  (p["slug"], p["name"], p.get("category", ""), p.get("version", "1.0.0"), p.get("description", ""),
                   json.dumps(p.get("tags", []), ensure_ascii=False), json.dumps(p, ensure_ascii=False), visibility, publisher))


def build_custom(slug, name, category, description, agent_ids, skill_ids, tags) -> dict:
    skills = rows(f"SELECT * FROM skills WHERE id IN ({','.join('?' * len(skill_ids)) or 'NULL'})", skill_ids)
    names = {s["id"]: s["name"] for s in skills}
    agents = []
    for a in rows(f"SELECT * FROM agents WHERE id IN ({','.join('?' * len(agent_ids)) or 'NULL'})", agent_ids):
        linked = rows("SELECT skill_id FROM agent_skills WHERE agent_id=?", (a["id"],))
        agents.append({"name": a["name"], "role": a["role"], "description": a["description"],
                       "instructions": a["instructions"] or a["description"] or a["name"], "scope": a.get("scope") or "proyecto",
                       "skills": [names[x["skill_id"]] for x in linked if x["skill_id"] in names]})
    return {"slug": slug, "name": name, "category": category, "version": "1.0.0", "description": description, "tags": tags,
            "agents": agents, "skills": [[s["name"], s["category"], s["instructions"]] for s in skills]}


def delete_package(slug: str) -> None:
    if one("SELECT 1 FROM package_installs WHERE slug=?", (slug,)):
        raise ValueError("Desinstala el paquete antes de eliminarlo de la biblioteca.")
    p = one("SELECT publisher FROM packages WHERE slug=?", (slug,))
    if p and p["publisher"] == "Freefall Nexus":
        raise ValueError("Los paquetes del sistema no se eliminan de la biblioteca (se volverían a crear al arrancar).")
    with connect() as c:
        c.execute("DELETE FROM packages WHERE slug=?", (slug,))
