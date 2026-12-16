"""Catálogo de proveedores de IA, claves y cascadas por tipo de resultado (v1.2).

Inspirado en el panel «Claves» de DevonMux:
  - Los proveedores conocidos ya traen su endpoint: solo se pide la clave.
  - Con clave guardada se muestra «ACTIVADA» y la clave NUNCA vuelve al navegador.
    Editar muestra el campo vacío; borrar pide confirmación; hay un botón a la web
    del proveedor para conseguir la clave.
  - Los servidores locales (Ollama, LM Studio...) no necesitan clave pero sí su endpoint.
  - Cualquier otro servicio compatible con OpenAI se añade «a medida» (zona Proveedores).

Cascadas por tipo: chat, imagen, vídeo, sonido, 3D y embeddings. Cada modelo
detectado se clasifica por su nombre (se puede corregir a mano) y la persona
elige el orden pinchando modelos en la lista de disponibles.
"""
from __future__ import annotations

import json

from .config import encrypt_secret
from .db import MODEL_TYPES, connect, one, rows

# clave: (nombre, tipo de API, endpoint, web para pedir la clave, es_local, nota)
CATALOG: dict[str, dict] = {
    "gemini": {"name": "Google Gemini", "kind": "gemini", "endpoint": "https://generativelanguage.googleapis.com/v1beta",
               "key_url": "https://aistudio.google.com/api-keys", "local": False,
               "note": "Chat, visión, imagen (Imagen / Flash Image), vídeo (Veo) y voz."},
    "openai": {"name": "OpenAI", "kind": "openai-compatible", "endpoint": "https://api.openai.com/v1",
               "key_url": "https://platform.openai.com/api-keys", "local": False,
               "note": "Chat, visión, imagen (GPT Image), voz (TTS / transcripción) y vídeo (Sora)."},
    "claude": {"name": "Anthropic Claude", "kind": "claude", "endpoint": "https://api.anthropic.com/v1",
               "key_url": "https://console.anthropic.com/settings/keys", "local": False,
               "note": "Chat y visión. Muy bueno para trabajo agéntico y código."},
    "openrouter": {"name": "OpenRouter", "kind": "openai-compatible", "endpoint": "https://openrouter.ai/api/v1",
                   "key_url": "https://openrouter.ai/settings/keys", "local": False,
                   "note": "Cientos de modelos de muchos proveedores con una sola clave."},
    "deepseek": {"name": "DeepSeek", "kind": "openai-compatible", "endpoint": "https://api.deepseek.com/v1",
                 "key_url": "https://platform.deepseek.com/api_keys", "local": False, "note": "Chat y razonamiento económicos."},
    "mistral": {"name": "Mistral AI", "kind": "openai-compatible", "endpoint": "https://api.mistral.ai/v1",
                "key_url": "https://console.mistral.ai/api-keys", "local": False, "note": "Chat, código y embeddings (UE)."},
    "groq": {"name": "Groq", "kind": "openai-compatible", "endpoint": "https://api.groq.com/openai/v1",
             "key_url": "https://console.groq.com/keys", "local": False, "note": "Modelos abiertos a gran velocidad; voz Whisper."},
    "xai": {"name": "xAI Grok", "kind": "openai-compatible", "endpoint": "https://api.x.ai/v1",
            "key_url": "https://console.x.ai", "local": False, "note": "Chat, visión e imagen."},
    "ollama": {"name": "Ollama (local)", "kind": "ollama", "endpoint": "http://127.0.0.1:11434/v1",
               "key_url": "https://ollama.com/", "local": True, "note": "Modelos en tu PC, sin Internet ni coste."},
    "lmstudio": {"name": "LM Studio (local)", "kind": "lmstudio", "endpoint": "http://127.0.0.1:1234/v1",
                 "key_url": "https://lmstudio.ai/", "local": True, "note": "Servidor local compatible con OpenAI."},
    "llamacpp": {"name": "llama.cpp (local)", "kind": "openai-compatible", "endpoint": "http://127.0.0.1:8080/v1",
                 "key_url": "https://github.com/ggml-org/llama.cpp", "local": True, "note": "Servidor local ligero."},
    "jan": {"name": "Jan (local)", "kind": "openai-compatible", "endpoint": "http://127.0.0.1:1337/v1",
            "key_url": "https://jan.ai/", "local": True, "note": "App de escritorio con servidor local."},
    "vllm": {"name": "vLLM (local)", "kind": "openai-compatible", "endpoint": "http://127.0.0.1:8000/v1",
             "key_url": "https://docs.vllm.ai/", "local": True, "note": "Servidor local de alto rendimiento (GPU)."},
}

# Palabras del identificador del modelo → tipo. El orden importa: lo más específico primero.
_TYPE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("embedding", ("embed", "rerank")),
    ("3d", ("3d", "mesh", "trellis", "shap-e", "hunyuan3d")),
    ("video", ("veo", "sora", "video", "kling", "runway", "wan2", "hailuo")),
    ("audio", ("tts", "whisper", "transcribe", "speech", "audio", "native-audio", "lyria", "music", "realtime", "voice")),
    ("image", ("imagen", "dall-e", "dalle", "gpt-image", "flux", "stable-diffusion", "sdxl", "-image", "image-generation",
               "nano-banana", "grok-2-image", "seedream", "recraft")),
]


def classify(model_key: str, methods: list[str] | None = None) -> str:
    """Tipo de resultado de un modelo a partir de su nombre (y de los métodos que anuncia Gemini)."""
    low = model_key.lower()
    if methods and "predictLongRunning" in methods:
        return "video"
    for mtype, words in _TYPE_RULES:
        if any(w in low for w in words):
            return mtype
    if methods and "predict" in methods and "generateContent" not in methods:
        return "image"
    return "chat"


def capabilities_for(mtype: str, model_key: str) -> list[str]:
    """Compatibilidad con el campo antiguo `capabilities` (lo usan agentes y Freefall)."""
    low = model_key.lower()
    caps = [mtype] if mtype != "chat" else ["chat"]
    if mtype == "chat" and any(x in low for x in ["vision", "vl", "gpt-4o", "gpt-4.1", "gpt-5", "gpt-6", "claude", "gemini",
                                                  "llava", "pixtral", "grok", "qwen2.5-vl", "qwen3-vl", "gemma3"]):
        caps.append("vision")
    if mtype in ("image", "video", "audio", "3d"):
        caps.append("media")
    return caps


# ── Proveedores del catálogo ────────────────────────────────────────────────
def provider_row(ckey: str) -> dict | None:
    return one("SELECT * FROM providers WHERE catalog_key=?", (ckey,))


def ensure_provider(ckey: str) -> dict:
    """Crea (o reutiliza) la fila del proveedor del catálogo. Adopta filas antiguas por endpoint."""
    if ckey not in CATALOG:
        raise ValueError("Proveedor desconocido.")
    p = provider_row(ckey)
    if p:
        return p
    spec = CATALOG[ckey]
    with connect() as c:
        old = c.execute("SELECT id FROM providers WHERE endpoint=? AND (catalog_key IS NULL OR catalog_key='')",
                        (spec["endpoint"],)).fetchone()
        if old:
            c.execute("UPDATE providers SET catalog_key=?,key_url=?,kind=?,name=? WHERE id=?",
                      (ckey, spec["key_url"], spec["kind"], spec["name"], old["id"]))
        else:
            c.execute("INSERT INTO providers(name,endpoint,kind,is_local,catalog_key,key_url) VALUES(?,?,?,?,?,?)",
                      (spec["name"], spec["endpoint"], spec["kind"], int(spec["local"]), ckey, spec["key_url"]))
    return provider_row(ckey)  # type: ignore[return-value]


def catalog_status() -> list[dict]:
    """Lo que ve la pantalla de IA: catálogo + estado (la clave nunca sale, solo si está ACTIVADA)."""
    out = []
    for ckey, spec in CATALOG.items():
        p = provider_row(ckey)
        counts = {}
        if p:
            for r in rows("SELECT mtype, COUNT(*) n FROM models WHERE provider_id=? GROUP BY mtype", (p["id"],)):
                counts[r["mtype"] or "chat"] = r["n"]
        out.append({"key": ckey, **spec, "provider_id": p["id"] if p else None,
                    "endpoint": (p["endpoint"] if p else spec["endpoint"]),
                    "key_active": bool(p and p["api_key"]), "enabled": bool(p and p["enabled"]),
                    "configured": bool(p and (p["api_key"] or spec["local"])), "models": counts,
                    "total_models": sum(counts.values())})
    custom = rows("SELECT id,name,endpoint,kind,is_local,enabled,api_key!='' key_active FROM providers "
                  "WHERE catalog_key IS NULL OR catalog_key='' ORDER BY name")
    for c in custom:
        c["key_active"] = bool(c["key_active"])
        c["total_models"] = one("SELECT COUNT(*) n FROM models WHERE provider_id=?", (c["id"],))["n"]
    return out + [{"key": f"custom-{c['id']}", "custom": True, **c} for c in custom]


def set_key(ckey: str, api_key: str, endpoint: str | None = None) -> dict:
    api_key = (api_key or "").strip()
    p = ensure_provider(ckey)
    with connect() as c:
        if api_key:
            c.execute("UPDATE providers SET api_key=?,enabled=1 WHERE id=?", (encrypt_secret(api_key), p["id"]))
        if endpoint and CATALOG[ckey]["local"]:
            c.execute("UPDATE providers SET endpoint=? WHERE id=?", (endpoint.strip().rstrip("/"), p["id"]))
    return provider_row(ckey)  # type: ignore[return-value]


def delete_key(ckey: str) -> dict:
    p = ensure_provider(ckey)
    with connect() as c:
        c.execute("UPDATE providers SET api_key='' WHERE id=?", (p["id"],))
        if not CATALOG[ckey]["local"]:
            # Sin clave sus modelos no funcionan: se sacan de las cascadas pero se conservan en el catálogo.
            c.execute("UPDATE models SET enabled=0 WHERE provider_id=?", (p["id"],))
    return {"ok": True}


# ── Cascadas por tipo ───────────────────────────────────────────────────────
def chain_for(mtype: str) -> int:
    if mtype not in MODEL_TYPES:
        raise ValueError("Tipo de modelo desconocido.")
    r = one("SELECT id FROM model_chains WHERE mtype=? ORDER BY id LIMIT 1", (mtype,))
    if r:
        return r["id"]
    with connect() as c:
        return c.execute("INSERT INTO model_chains(name,purpose,mtype) VALUES(?,?,?)",
                         (f"Cascada de {MODEL_TYPES[mtype].lower()}", mtype, mtype)).lastrowid


_MODEL_COLS = ("m.id,m.model_key,m.display_name,m.mtype,m.enabled,m.cooldown_until,m.fail_count,m.last_error,m.last_ok,"
               "p.name provider,p.is_local,p.api_key!='' has_key")


def cascades() -> dict:
    out = {}
    for mtype, label in MODEL_TYPES.items():
        cid = chain_for(mtype)
        items = rows(f"SELECT {_MODEL_COLS},ci.position FROM model_chain_items ci JOIN models m ON m.id=ci.model_id "
                     "JOIN providers p ON p.id=m.provider_id WHERE ci.chain_id=? ORDER BY ci.position", (cid,))
        avail = rows(f"SELECT {_MODEL_COLS} FROM models m JOIN providers p ON p.id=m.provider_id WHERE m.mtype=? "
                     "AND m.id NOT IN (SELECT model_id FROM model_chain_items WHERE chain_id=?) ORDER BY p.name,m.model_key",
                     (mtype, cid))
        out[mtype] = {"label": label, "chain_id": cid, "items": items, "available": avail}
    return out


def _write_order(c, chain_id: int, model_ids: list[int]) -> None:
    # Posiciones únicas: primero se apartan a negativos para no chocar con UNIQUE(chain_id,position).
    c.execute("UPDATE model_chain_items SET position=-position-1 WHERE chain_id=?", (chain_id,))
    keep = set(model_ids)
    for r in c.execute("SELECT model_id FROM model_chain_items WHERE chain_id=?", (chain_id,)).fetchall():
        if r["model_id"] not in keep:
            c.execute("DELETE FROM model_chain_items WHERE chain_id=? AND model_id=?", (chain_id, r["model_id"]))
    for pos, mid in enumerate(model_ids):
        if c.execute("SELECT 1 FROM model_chain_items WHERE chain_id=? AND model_id=?", (chain_id, mid)).fetchone():
            c.execute("UPDATE model_chain_items SET position=? WHERE chain_id=? AND model_id=?", (pos, chain_id, mid))
        else:
            c.execute("INSERT INTO model_chain_items(chain_id,model_id,position) VALUES(?,?,?)", (chain_id, mid, pos))


def chain_ids(chain_id: int) -> list[int]:
    return [r["model_id"] for r in rows("SELECT model_id FROM model_chain_items WHERE chain_id=? ORDER BY position", (chain_id,))]


def cascade_add(mtype: str, model_id: int) -> dict:
    cid = chain_for(mtype)
    ids = chain_ids(cid)
    if model_id not in ids:
        with connect() as c:
            c.execute("UPDATE models SET enabled=1 WHERE id=?", (model_id,))
            _write_order(c, cid, ids + [int(model_id)])
    return cascades()[mtype]


def cascade_remove(mtype: str, model_id: int) -> dict:
    cid = chain_for(mtype)
    with connect() as c:
        _write_order(c, cid, [i for i in chain_ids(cid) if i != int(model_id)])
    return cascades()[mtype]


def cascade_order(mtype: str, model_ids: list[int]) -> dict:
    cid = chain_for(mtype)
    current = set(chain_ids(cid))
    ids = [int(i) for i in model_ids if int(i) in current]
    ids += [i for i in chain_ids(cid) if i not in ids]  # lo que no venga en la lista se queda al final
    with connect() as c:
        _write_order(c, cid, ids)
    return cascades()[mtype]


def set_model_type(model_id: int, mtype: str) -> dict:
    if mtype not in MODEL_TYPES:
        raise ValueError("Tipo de modelo desconocido.")
    m = one("SELECT * FROM models WHERE id=?", (model_id,))
    if not m:
        raise ValueError("Modelo no encontrado.")
    with connect() as c:
        c.execute("UPDATE models SET mtype=?,capabilities=? WHERE id=?",
                  (mtype, json.dumps(capabilities_for(mtype, m["model_key"])), model_id))
        # Si estaba en la cascada de otro tipo, sale de ella.
        c.execute("DELETE FROM model_chain_items WHERE model_id=? AND chain_id IN (SELECT id FROM model_chains WHERE mtype!=?)",
                  (model_id, mtype))
    return one("SELECT * FROM models WHERE id=?", (model_id,))  # type: ignore[return-value]


def demote(chain_id: int, model_id: int) -> None:
    """Un modelo que falla (no por cuota) pasa al final de su cascada."""
    ids = chain_ids(chain_id)
    if model_id in ids and ids[-1] != model_id:
        with connect() as c:
            _write_order(c, chain_id, [i for i in ids if i != model_id] + [model_id])
