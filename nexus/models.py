"""Proveedores, catálogo de modelos y cascada con respaldo.

Una cascada es una lista ordenada de modelos: si el primero falla (sin red, sin
saldo, modelo apagado...) se intenta el siguiente. Así el puesto de mando sigue
funcionando con un Ollama local aunque caiga el proveedor cloud.
"""
from __future__ import annotations

import asyncio
import json
import re

import httpx

from datetime import datetime, timedelta

from .ai_catalog import capabilities_for, classify, demote
from .config import decrypt_secret, get_settings
from .db import connect, one, rows

LOCAL_PRESETS = [
    ("Ollama", "http://127.0.0.1:11434/v1", "ollama", 1),
    ("LM Studio", "http://127.0.0.1:1234/v1", "lmstudio", 1),
    ("llama.cpp", "http://127.0.0.1:8080/v1", "llamacpp", 1),
    ("Jan", "http://127.0.0.1:1337/v1", "jan", 1),
    ("vLLM", "http://127.0.0.1:8000/v1", "vllm", 1),
]

PROVIDER_PRESETS = [
    {"name": "OpenAI", "kind": "openai-compatible", "endpoint": "https://api.openai.com/v1"},
    {"name": "Anthropic Claude", "kind": "claude", "endpoint": "https://api.anthropic.com/v1"},
    {"name": "Google Gemini", "kind": "gemini", "endpoint": "https://generativelanguage.googleapis.com/v1beta"},
    {"name": "OpenRouter", "kind": "openai-compatible", "endpoint": "https://openrouter.ai/api/v1"},
    {"name": "DeepSeek", "kind": "openai-compatible", "endpoint": "https://api.deepseek.com/v1"},
    {"name": "Ollama (local)", "kind": "ollama", "endpoint": "http://127.0.0.1:11434/v1"},
    {"name": "LM Studio (local)", "kind": "lmstudio", "endpoint": "http://127.0.0.1:1234/v1"},
]


async def discover_provider(provider_id: int) -> list[dict]:
    p = one("SELECT * FROM providers WHERE id=?", (provider_id,))
    if not p:
        raise ValueError("Proveedor no encontrado")
    key = decrypt_secret(p["api_key"])
    kind = p["kind"]
    endpoint = p["endpoint"].rstrip("/")
    async with httpx.AsyncClient(timeout=12) as client:
        if kind == "gemini":
            r = await client.get("https://generativelanguage.googleapis.com/v1beta/models", params={"key": key})
            r.raise_for_status()
            items = []
            for item in r.json().get("models", []):
                mid = str(item.get("name", "")).replace("models/", "")
                if mid:
                    # Se guardan también Imagen/Veo (predict / predictLongRunning) para las cascadas de imagen y vídeo.
                    items.append({"id": mid, "name": item.get("displayName") or mid,
                                  "methods": item.get("supportedGenerationMethods", [])})
        elif kind == "claude":
            r = await client.get("https://api.anthropic.com/v1/models",
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
            r.raise_for_status()
            items = [{"id": x.get("id"), "name": x.get("display_name") or x.get("id")} for x in r.json().get("data", [])]
        else:
            headers = {"Authorization": "Bearer " + key} if key else {}
            r = await client.get(endpoint + "/models", headers=headers)
            r.raise_for_status()
            data = r.json()
            items = data.get("data", data.get("models", [])) if isinstance(data, dict) else []
    found = []
    with connect() as c:
        for item in items:
            mid = item.get("id") or item.get("name")
            if not mid:
                continue
            mid = str(mid)
            mtype = classify(mid, item.get("methods"))
            caps = capabilities_for(mtype, mid)
            name = item.get("name") or item.get("display_name") or mid
            if item.get("methods") is not None:
                name = item.get("name") or mid
            # ON CONFLICT no toca mtype: si la persona corrigió el tipo a mano, se respeta.
            c.execute("""INSERT INTO models(provider_id,model_key,display_name,capabilities,mtype) VALUES(?,?,?,?,?)
                         ON CONFLICT(provider_id,model_key) DO UPDATE SET display_name=excluded.display_name,
                         discovered_at=CURRENT_TIMESTAMP""",
                      (provider_id, mid, str(name), json.dumps(caps), mtype))
            found.append({"model_key": mid, "display_name": str(name), "capabilities": caps, "mtype": mtype})
        # Si la cascada principal está vacía se rellena sola con los modelos de chat.
        chain = c.execute("SELECT id FROM model_chains WHERE mtype='chat' ORDER BY id LIMIT 1").fetchone()
        if chain and not c.execute("SELECT 1 FROM model_chain_items WHERE chain_id=? LIMIT 1", (chain["id"],)).fetchone():
            chat_rows = c.execute("SELECT id FROM models WHERE mtype='chat' AND enabled=1 AND provider_id=? ORDER BY priority,id LIMIT 5",
                                  (provider_id,)).fetchall()
            c.executemany("INSERT OR IGNORE INTO model_chain_items(chain_id,model_id,position) VALUES(?,?,?)",
                          [(chain["id"], r["id"], i) for i, r in enumerate(chat_rows)])
    return found


async def first_run_discovery() -> list[dict]:
    async def probe(preset):
        name, endpoint, kind, local = preset
        try:
            from .ai_catalog import ensure_provider
            pid = ensure_provider(kind)["id"]  # kind coincide con la clave del catálogo (ollama, lmstudio...)
            found = await discover_provider(pid)
            return {"provider": name, "status": "ok", "models": len(found)}
        except Exception as e:
            return {"provider": name, "status": "offline", "models": 0, "detail": str(e)[:160]}
    return await asyncio.gather(*(probe(p) for p in LOCAL_PRESETS))


def list_models() -> list[dict]:
    data = rows("SELECT m.*,p.name provider,p.endpoint,p.is_local,p.kind FROM models m JOIN providers p ON p.id=m.provider_id ORDER BY m.priority,m.id")
    for m in data:
        try:
            m["capabilities"] = json.loads(m["capabilities"])
        except Exception:
            m["capabilities"] = ["chat"]
    return data


_SELECT = "SELECT m.*,p.endpoint,p.api_key,p.kind,p.name provider FROM models m JOIN providers p ON p.id=m.provider_id"


def _candidates(chain_id=None, preferred_model_id=None, mtype: str = "chat") -> tuple[list[dict], int | None]:
    """Modelos a probar, en orden, y la cascada de la que salen."""
    if not chain_id:
        d = one("SELECT id FROM model_chains WHERE enabled=1 AND mtype=? ORDER BY id LIMIT 1", (mtype,))
        chain_id = d["id"] if d else None
    cands = []
    if chain_id:
        cands = rows(_SELECT + " JOIN model_chain_items ci ON ci.model_id=m.id WHERE ci.chain_id=? AND m.enabled=1 AND p.enabled=1 "
                     "ORDER BY ci.position", (chain_id,))
    if preferred_model_id:
        pref = rows(_SELECT + " WHERE m.id=? AND m.enabled=1 AND p.enabled=1", (preferred_model_id,))
        cands = pref + [m for m in cands if m["id"] != preferred_model_id]
    if not cands:
        cands = rows(_SELECT + " WHERE m.enabled=1 AND p.enabled=1 AND m.mtype=? ORDER BY m.priority,m.id", (mtype,))
    return cands, chain_id


def _cooling(m: dict) -> bool:
    return bool(m.get("cooldown_until") and m["cooldown_until"] > datetime.now().isoformat(timespec="seconds"))


def _is_quota(e: Exception) -> tuple[bool, int]:
    """¿Fallo temporal por cuota o límite de velocidad? Devuelve (sí/no, segundos de espera)."""
    default = int(get_settings().get("cascade_cooldown_s") or 300)
    if isinstance(e, httpx.HTTPStatusError):
        body = e.response.text[:2000].lower()
        if e.response.status_code == 429 or "resource_exhausted" in body or "rate limit" in body or "quota" in body:
            try:
                return True, max(5, min(int(float(e.response.headers.get("retry-after", default))), 86400))
            except ValueError:
                return True, default
    return False, 0


def _mark(model_id: int, ok: bool, error: str = "", cooldown_s: int = 0) -> None:
    now = datetime.now()
    with connect() as c:
        if ok:
            c.execute("UPDATE models SET last_ok=?,fail_count=0,cooldown_until=NULL WHERE id=?",
                      (now.isoformat(timespec="seconds"), model_id))
        else:
            until = (now + timedelta(seconds=cooldown_s)).isoformat(timespec="seconds") if cooldown_s else None
            c.execute("UPDATE models SET last_fail=?,fail_count=fail_count+1,last_error=?,cooldown_until=? WHERE id=?",
                      (now.isoformat(timespec="seconds"), error[:400], until, model_id))


async def _call(m: dict, messages: list[dict], temperature: float, max_tokens: int, json_mode: bool = False) -> str:
    key = decrypt_secret(m["api_key"])
    kind = m.get("kind") or "openai-compatible"
    async with httpx.AsyncClient(timeout=180) as client:
        if kind == "gemini":
            system = "\n".join(x["content"] for x in messages if x["role"] == "system")
            contents = [{"role": "model" if x["role"] == "assistant" else "user", "parts": [{"text": x["content"]}]}
                        for x in messages if x["role"] != "system"]
            payload = {"contents": contents, "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens}}
            if json_mode:  # Gemini garantiza JSON válido con este tipo MIME
                payload["generationConfig"]["responseMimeType"] = "application/json"
            if system:
                payload["systemInstruction"] = {"parts": [{"text": system}]}
            r = await client.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m['model_key']}:generateContent",
                                  params={"key": key}, json=payload)
            r.raise_for_status()
            return "".join(x.get("text", "") for x in r.json()["candidates"][0]["content"]["parts"])
        if kind == "claude":
            system = "\n".join(x["content"] for x in messages if x["role"] == "system")
            msgs = _merge_roles([x for x in messages if x["role"] != "system"])
            payload = {"model": m["model_key"], "max_tokens": max_tokens, "messages": msgs, "temperature": temperature}
            if system:
                payload["system"] = system
            r = await client.post("https://api.anthropic.com/v1/messages",
                                  headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                                  json=payload)
            r.raise_for_status()
            return "".join(x.get("text", "") for x in r.json().get("content", []) if x.get("type") == "text")
        headers = {"Authorization": "Bearer " + key} if key else {}
        payload = {"model": m["model_key"], "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if json_mode:  # OpenAI, Ollama, LM Studio, DeepSeek, Groq, Mistral... aceptan json_object
            payload["response_format"] = {"type": "json_object"}
        r = await client.post(m["endpoint"].rstrip("/") + "/chat/completions", headers=headers, json=payload)
        if json_mode and r.status_code == 400:  # el servidor no admite response_format: se reintenta sin él
            payload.pop("response_format", None)
            r = await client.post(m["endpoint"].rstrip("/") + "/chat/completions", headers=headers, json=payload)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"] or ""


def _merge_roles(msgs: list[dict]) -> list[dict]:
    """Claude exige alternar user/assistant: fusiona mensajes consecutivos del mismo rol."""
    out: list[dict] = []
    for m in msgs:
        if out and out[-1]["role"] == m["role"]:
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n\n" + m["content"]}
        else:
            out.append({"role": m["role"], "content": m["content"]})
    if out and out[0]["role"] != "user":
        out.insert(0, {"role": "user", "content": "(contexto)"})
    return out


async def chat_cascade(messages, chain_id=None, preferred_model_id=None, temperature: float = 0.2, max_tokens: int = 4096,
                       json_mode: bool = False, mtype: str = "chat") -> dict:
    """Prueba los modelos de la cascada en orden.

    - Fallo por cuota/límite (429, RESOURCE_EXHAUSTED): el modelo «descansa» un tiempo
      (Retry-After o el ajuste cascade_cooldown_s) y conserva su puesto.
    - Cualquier otro fallo (clave mala, modelo retirado, servidor apagado): pasa al final
      de su cascada, para que el siguiente sea el primero en la próxima petición.
    - Si todos están descansando, se prueban igualmente (mejor intentarlo que no responder).
    """
    cands, cid = _candidates(chain_id, preferred_model_id, mtype)
    if not cands:
        raise RuntimeError("No hay modelos disponibles. Ve a IA › Proveedores, añade una clave y elige modelos para la cascada.")
    ready = [m for m in cands if not _cooling(m)]
    order = ready + [m for m in cands if _cooling(m)] if ready else cands
    errors = []
    for m in order:
        try:
            answer = await _call(m, messages, temperature, max_tokens, json_mode)
            _mark(m["id"], True)
            return {"answer": answer, "model": m["model_key"], "provider": m["provider"], "model_id": m["id"],
                    "tried": len(errors) + 1, "fallback_errors": errors}
        except Exception as e:
            detail = str(e) or e.__class__.__name__
            if isinstance(e, httpx.HTTPStatusError):
                detail = f"HTTP {e.response.status_code}: {e.response.text[:200]}"
            quota, wait = _is_quota(e)
            _mark(m["id"], False, detail, wait if quota else 0)
            if not quota and cid:
                demote(cid, m["id"])
            errors.append({"model": m["model_key"], "provider": m["provider"], "error": detail[:300],
                           "action": f"en pausa {wait}s (cuota)" if quota else "movido al final de la cascada"})
    raise RuntimeError("Falló toda la cascada: " + "; ".join(f"{e['provider']}/{e['model']}: {e['error']}" for e in errors))


def extract_json(text: str):
    """Extrae el primer objeto JSON de una respuesta (con o sin ```json)."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    try:
        return json.loads(t)
    except Exception:
        pass
    start = t.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(t)):
            ch = t[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(t[start:i + 1])
                    except Exception:
                        break
        start = t.find("{", start + 1)
    return None


# Nombres que la persona puede escribir sin modelo («gemini», «claude»…) → prefijo de Freefall.
FREEFALL_VENDORS = {"gemini": "gemini", "google": "gemini", "anthropic": "anthropic", "claude": "anthropic",
                    "openai": "openai", "openrouter": "openrouter", "ollama": "ollama", "lmstudio": "lmstudio"}


def _freefall_spec(m: dict) -> tuple[str, dict] | None:
    """Spec «proveedor:modelo» de Freefall para un modelo de Nexus (None si Freefall no lo admite)."""
    env: dict[str, str] = {}
    kind, key = m.get("kind"), decrypt_secret(m["api_key"])
    ep = (m.get("endpoint") or "").lower()
    if kind == "claude":
        env["ANTHROPIC_API_KEY"] = key
        return f"anthropic:{m['model_key']}", env
    if kind == "gemini":
        env["GEMINI_API_KEY"] = key
        return f"gemini:{m['model_key']}", env
    if "openrouter" in ep:
        env["OPENROUTER_API_KEY"] = key
        return f"openrouter:{m['model_key']}", env
    if "api.openai.com" in ep:
        env["OPENAI_API_KEY"] = key
        return f"openai:{m['model_key']}", env
    if kind == "ollama" or ":11434" in ep:
        env["FREEFALL_OLLAMA_BASE_URL"] = m["endpoint"]
        return f"ollama:{m['model_key']}", env
    if kind == "lmstudio" or ":1234" in ep:
        return f"lmstudio:{m['model_key']}", env
    return None


def _freefall_candidates() -> list[dict]:
    """Modelos de chat en el orden de la cascada; primero los que ven imágenes y no están en pausa.
    Freefall necesita VER la pantalla, así que un modelo con visión siempre va delante."""
    cands = _candidates()[0]
    seen = {m["id"] for m in cands}
    cands += [m for m in rows(_SELECT + " WHERE m.enabled=1 AND p.enabled=1 AND m.mtype='chat' ORDER BY m.priority,m.id")
              if m["id"] not in seen]

    def rank(m):
        caps = m.get("capabilities") or "[]"
        return (_cooling(m), "vision" not in str(caps))
    return sorted(cands, key=rank)   # sorted es estable: dentro de cada grupo se respeta la cascada


def provider_for_freefall(vendor: str = "") -> tuple[str, dict]:
    """Primer modelo válido para Freefall (opcionalmente solo de un proveedor) + variables de entorno."""
    for m in _freefall_candidates():
        r = _freefall_spec(m)
        if r and (not vendor or r[0].split(":", 1)[0] == vendor):
            return r
    return "", {}


def resolve_freefall_spec(spec: str = "") -> tuple[str, dict]:
    """Convierte lo que haya en Ajustes o en la petición en un spec completo «proveedor:modelo».

    Error real de la 1.0: en Ajustes ponía «gemini» y Freefall exige «gemini:<modelo>»
    («provider spec 'gemini' needs a model»). Ahora un nombre de proveedor solo se completa
    con su mejor modelo de la cascada; si ya trae modelo, se respeta tal cual."""
    spec = (spec or "").strip()
    if not spec:
        return provider_for_freefall()
    if ":" in spec:
        return spec, {}
    vendor = FREEFALL_VENDORS.get(spec.lower())
    if not vendor:
        raise ValueError(f"«{spec}» no es un proveedor que Freefall conozca. Usa proveedor:modelo "
                         "(p. ej. gemini:gemini-2.5-flash) o deja el campo vacío para usar tu cascada.")
    full, env = provider_for_freefall(vendor)
    if not full:
        raise ValueError(f"Has elegido «{spec}» para Freefall, pero no hay ningún modelo de chat de ese proveedor activo. "
                         "Añade su clave en IA › proveedores y claves, o deja vacío «Modelo de Freefall» en Ajustes.")
    return full, env


def keys_env() -> dict:
    """Todas las claves conocidas como variables de entorno para el motor Freefall."""
    env = {}
    for p in rows("SELECT * FROM providers WHERE enabled=1"):
        key = decrypt_secret(p["api_key"])
        if not key:
            continue
        ep = p["endpoint"].lower()
        if p["kind"] == "claude":
            env["ANTHROPIC_API_KEY"] = key
        elif p["kind"] == "gemini":
            env["GEMINI_API_KEY"] = key
        elif "openrouter" in ep:
            env["OPENROUTER_API_KEY"] = key
        elif "deepseek" in ep:
            env["DEEPSEEK_API_KEY"] = key
        elif "api.openai.com" in ep:
            env["OPENAI_API_KEY"] = key
        elif re.search(r"https?://", ep):
            env.setdefault("OPENAI_COMPATIBLE_API_KEY", key)
    return env


# ── Generación de imágenes con la cascada de imagen (v1.2) ──────────────────
async def _image_call(m: dict, prompt: str) -> bytes:
    import base64
    key = decrypt_secret(m["api_key"])
    async with httpx.AsyncClient(timeout=240) as client:
        if m.get("kind") == "gemini":
            if m["model_key"].startswith("imagen"):
                r = await client.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m['model_key']}:predict",
                                      params={"key": key}, json={"instances": [{"prompt": prompt}], "parameters": {"sampleCount": 1}})
                r.raise_for_status()
                return base64.b64decode(r.json()["predictions"][0]["bytesBase64Encoded"])
            r = await client.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m['model_key']}:generateContent",
                                  params={"key": key}, json={"contents": [{"parts": [{"text": prompt}]}],
                                                             "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}})
            r.raise_for_status()
            for part in r.json()["candidates"][0]["content"]["parts"]:
                if part.get("inlineData", {}).get("data"):
                    return base64.b64decode(part["inlineData"]["data"])
            raise RuntimeError("El modelo no devolvió ninguna imagen.")
        headers = {"Authorization": "Bearer " + key} if key else {}
        r = await client.post(m["endpoint"].rstrip("/") + "/images/generations", headers=headers,
                              json={"model": m["model_key"], "prompt": prompt, "n": 1, "size": "1024x1024"})
        r.raise_for_status()
        item = r.json()["data"][0]
        if item.get("b64_json"):
            return base64.b64decode(item["b64_json"])
        img = await client.get(item["url"])
        img.raise_for_status()
        return img.content


async def generate_image(prompt: str, name: str = "") -> dict:
    """Genera una imagen probando la cascada de imagen con las mismas reglas de fallo/cuota que el chat."""
    from .config import WORKSPACE
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("Describe la imagen.")
    cands, cid = _candidates(None, None, "image")
    if not cands:
        raise RuntimeError("No hay modelos de imagen en la cascada. Elige alguno en IA › Cascadas › Imagen.")
    ready = [m for m in cands if not _cooling(m)] or cands
    errors = []
    for m in ready:
        try:
            data = await _image_call(m, prompt)
            _mark(m["id"], True)
            out = WORKSPACE / "generados"
            out.mkdir(parents=True, exist_ok=True)
            safe = re.sub(r"[^\w.-]+", "_", name or prompt[:40]).strip("_") or "imagen"
            path = out / f"{safe}-{datetime.now():%Y%m%d-%H%M%S}.png"
            path.write_bytes(data)
            return {"path": str(path), "model": m["model_key"], "provider": m["provider"], "bytes": len(data)}
        except Exception as e:
            quota, wait = _is_quota(e)
            _mark(m["id"], False, str(e)[:300], wait if quota else 0)
            if not quota and cid:
                demote(cid, m["id"])
            errors.append(f"{m['provider']}/{m['model_key']}: {str(e)[:160]}")
    raise RuntimeError("Falló toda la cascada de imagen: " + "; ".join(errors))
