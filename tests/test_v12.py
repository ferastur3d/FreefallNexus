"""Pruebas de las novedades de la versión 1.2."""
from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("NEXUS_DATA_DIR", tempfile.mkdtemp(prefix="nexus-test-"))

from fastapi.testclient import TestClient  # noqa: E402

from nexus import ai_catalog, models  # noqa: E402
from nexus.app import app  # noqa: E402
from nexus.config import get_settings, save_settings  # noqa: E402
from nexus.db import connect, one  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://127.0.0.1:8790", headers={"X-Nexus": "1"}) as c:
        yield c


# ── Proyectos: nombre + carpeta opcional ───────────────────────────────────
def test_new_project_without_folder_creates_one(client, tmp_path):
    save_settings({**get_settings(), "projects_base": str(tmp_path / "base")})
    r = client.post("/api/projects", json={"mode": "new", "name": "App: nueva*", "read_only": False})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["folder_created"] is True
    assert Path(d["project"]["path"]).is_dir()
    assert Path(d["project"]["path"]).name == "App_ nueva_"
    assert d["project"]["name"] == "App: nueva*"


def test_new_project_with_missing_folder_creates_it(client, tmp_path):
    target = tmp_path / "otra" / "carpeta"
    info = client.post("/api/projects/inspect", json={"path": str(target)}).json()
    assert info["exists"] is False
    d = client.post("/api/projects", json={"mode": "new", "name": "Otra", "path": str(target)}).json()
    assert target.is_dir() and d["folder_created"] is True and d["project"]["name"] == "Otra"


def test_new_project_with_existing_folder_is_associated(client, tmp_path):
    (tmp_path / "ya").mkdir()
    (tmp_path / "ya" / "a.py").write_text("print(1)\n")
    d = client.post("/api/projects", json={"mode": "new", "name": "", "path": str(tmp_path / "ya")}).json()
    assert d["folder_created"] is False and d["project"]["name"] == "ya" and d["scan"]["files"] == 1


def test_new_project_needs_name_or_folder(client):
    assert client.post("/api/projects", json={"mode": "new", "name": " "}).status_code == 400


# ── Carpetas del sistema ───────────────────────────────────────────────────
def test_system_folder_creates_projects_from_content(client, tmp_path):
    root = tmp_path / "htdocs"
    for n in ("web1", "web2"):
        (root / n).mkdir(parents=True)
        (root / n / "index.php").write_text("<?php echo 1;")
    f = client.post("/api/folders", json={"path": str(root), "label": "Servidor local"}).json()
    assert f["label"] == "Servidor local" and len(f["inspect"]["subfolders"]) == 2
    r = client.post(f"/api/folders/{f['id']}/projects", json={"all": True}).json()
    assert r["count"] == 2
    f2 = client.get(f"/api/folders/{f['id']}").json()
    assert {p["name"] for p in f2["projects"]} == {"web1", "web2"}
    assert client.get("/api/folders").json()[0]["project_count"] >= 2
    # Quitar la carpeta de la lista no borra proyectos
    client.delete(f"/api/folders/{f['id']}")
    assert one("SELECT COUNT(*) n FROM projects WHERE name IN ('web1','web2')")["n"] == 2


# ── IA: clasificación, claves y cascadas ───────────────────────────────────
@pytest.mark.parametrize("key,methods,mtype", [
    ("gemini-2.5-flash", ["generateContent"], "chat"),
    ("gemini-2.5-flash-image", ["generateContent"], "image"),
    ("imagen-4.0-generate-001", ["predict"], "image"),
    ("veo-3.0-generate-001", ["predictLongRunning"], "video"),
    ("gemini-2.5-flash-preview-tts", ["generateContent"], "audio"),
    ("text-embedding-004", ["embedContent"], "embedding"),
    ("gpt-image-1", None, "image"),
    ("whisper-1", None, "audio"),
    ("sora-2", None, "video"),
    ("claude-sonnet-5-5", None, "chat"),
])
def test_classify_models(key, methods, mtype):
    assert ai_catalog.classify(key, methods) == mtype


def test_api_key_is_never_returned(client, monkeypatch):
    async def fake_discover(pid):
        return [{"model_key": "x", "mtype": "chat"}]
    monkeypatch.setattr("nexus.app.discover_provider", fake_discover)
    r = client.post("/api/ai/providers/openai/key", json={"api_key": "sk-secreta-123456789"})
    assert r.status_code == 200 and r.json()["ok"]
    cat = client.get("/api/ai/catalog").text
    assert "sk-secreta" not in cat
    st = next(p for p in client.get("/api/ai/catalog").json()["providers"] if p["key"] == "openai")
    assert st["key_active"] is True
    assert client.delete("/api/ai/providers/openai/key").status_code == 200
    st = next(p for p in client.get("/api/ai/catalog").json()["providers"] if p["key"] == "openai")
    assert st["key_active"] is False


def _add_models(n: int, mtype: str = "chat") -> list[int]:
    p = ai_catalog.ensure_provider("ollama")
    ids = []
    with connect() as c:
        for i in range(n):
            c.execute("INSERT OR IGNORE INTO models(provider_id,model_key,display_name,mtype) VALUES(?,?,?,?)",
                      (p["id"], f"test-{mtype}-{i}", f"Test {i}", mtype))
            ids.append(c.execute("SELECT id FROM models WHERE provider_id=? AND model_key=?", (p["id"], f"test-{mtype}-{i}")).fetchone()["id"])
    return ids


def test_cascade_pick_and_reorder(client):
    a, b, c = _add_models(3, "image")
    for mid in (b, a):
        client.post("/api/ai/cascades/image/add", json={"model_id": mid})
    casc = client.get("/api/ai/cascades").json()["image"]
    assert [m["id"] for m in casc["items"]] == [b, a]
    assert c in [m["id"] for m in casc["available"]] and a not in [m["id"] for m in casc["available"]]
    casc = client.post("/api/ai/cascades/image/order", json={"model_ids": [a, b]}).json()
    assert [m["id"] for m in casc["items"]] == [a, b]
    casc = client.post("/api/ai/cascades/image/remove", json={"model_id": a}).json()
    assert [m["id"] for m in casc["items"]] == [b]


def _http_error(status: int, headers=None) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://x")
    return httpx.HTTPStatusError("x", request=req, response=httpx.Response(status, headers=headers or {}, text="error", request=req))


def test_cascade_failure_moves_to_end_and_quota_pauses(monkeypatch):
    cid = ai_catalog.chain_for("audio")
    m1, m2, m3 = _add_models(3, "audio")
    for mid in (m1, m2, m3):
        ai_catalog.cascade_add("audio", mid)
    calls = []

    async def fake_call(m, messages, temperature, max_tokens, json_mode=False):
        calls.append(m["id"])
        if m["id"] == m1:
            raise _http_error(401)  # clave mala: al final
        if m["id"] == m2:
            raise _http_error(429, {"retry-after": "60"})  # cuota: pausa, conserva su puesto
        return "ok"

    monkeypatch.setattr(models, "_call", fake_call)
    res = asyncio.run(models.chat_cascade([{"role": "user", "content": "hola"}], mtype="audio"))
    assert res["model_id"] == m3 and calls == [m1, m2, m3]
    assert ai_catalog.chain_ids(cid) == [m2, m3, m1]
    assert one("SELECT cooldown_until FROM models WHERE id=?", (m2,))["cooldown_until"]
    # Segunda vuelta: m2 está en pausa, así que se prueba primero m3.
    calls.clear()
    asyncio.run(models.chat_cascade([{"role": "user", "content": "hola"}], mtype="audio"))
    assert calls[0] == m3


# ── Copiloto: formato nuevo, reanudación tras aprobar y resultados ─────────
import json  # noqa: E402

from nexus import copilot  # noqa: E402


def _fake_model(script):
    """Devuelve, en orden, las respuestas JSON del guion (repite la última)."""
    calls = []

    async def fake(*a, **k):
        calls.append(k)
        i = min(len(calls) - 1, len(script) - 1)
        ans = script[i] if isinstance(script[i], str) else json.dumps(script[i])
        return {"provider": "p", "model": "m", "answer": ans, "model_id": None}
    return fake, calls


def test_new_format_maps_files_records_and_agents_to_actions(monkeypatch, tmp_path):
    fake, calls = _fake_model([{
        "html": "<p>Te preparo <b>todo</b></p><script>alert(1)</script>",
        "plan": ["crear archivo", "crear tarea"],
        "files": [{"path": str(tmp_path / "hola.txt"), "content": "hola", "op": "create", "why": "demo"}],
        "records": [{"table": "tasks", "op": "insert", "values": {"title": "Revisar copias"}}],
        "agent_tasks": [{"project_id": 1, "task": "auditar"}],
        "done": True}])
    monkeypatch.setattr(copilot, "chat_cascade", fake)
    r = asyncio.run(copilot.chat("prepara cosas", session_id="t-format"))
    assert "<script>" not in r["html"] and "<b>todo</b>" in r["html"]
    assert r["plan"] == ["crear archivo", "crear tarea"]
    assert calls[0]["json_mode"] is True
    tools = sorted([x["tool"] for x in r["pending"]] + [x["tool"] for x in r["executed"]])
    assert tools == ["agent_task", "db_insert", "write_file"]
    assert {x["tool"] for x in r["pending"]} >= {"write_file"}  # escribir archivos siempre pide aprobación


def test_invalid_json_is_repaired_once(monkeypatch):
    fake, calls = _fake_model(["Claro, aquí tienes: nada de JSON", {"html": "<p>ok</p>", "done": True}])
    monkeypatch.setattr(copilot, "chat_cascade", fake)
    r = asyncio.run(copilot.chat("hola", session_id="t-repair"))
    assert len(calls) == 2 and r["html"] == "<p>ok</p>"


def test_approval_resumes_the_agent_and_records_result(client, monkeypatch, tmp_path):
    target = tmp_path / "informe.txt"
    fake, calls = _fake_model([
        {"html": "<p>Creo el archivo</p>", "files": [{"path": str(target), "content": "datos", "op": "create"}], "done": True},
        {"html": "<p>Archivo creado. Terminado.</p>", "done": True}])
    monkeypatch.setattr(copilot, "chat_cascade", fake)
    r = client.post("/api/copilot/chat", json={"message": "crea el informe", "session_id": "t-resume"}).json()
    aid = r["pending"][0]["id"]
    done = client.post(f"/api/actions/{aid}/approve", json={}).json()
    assert done["status"] == "hecho" and target.read_text() == "datos"
    assert "Terminado" in done["followup"]["html"]          # el copiloto siguió solo tras aprobar
    res = client.get("/api/results").json()
    assert any(x["kind"] == "archivo" and x["title"] == str(target) for x in res)


def test_pc_chat_uses_pc_prompt(monkeypatch):
    fake, calls = _fake_model([{"html": "<p>ok</p>", "done": True}])
    monkeypatch.setattr(copilot, "chat_cascade", fake)
    captured = {}

    async def spy(msgs, *a, **k):
        captured["system"] = msgs[0]["content"]
        return await fake(msgs, *a, **k)
    monkeypatch.setattr(copilot, "chat_cascade", spy)
    asyncio.run(copilot.chat("abre el bloc de notas", session_id="pc"))
    assert "CONTROL DEL PC" in captured["system"]


# ── Invitaciones ───────────────────────────────────────────────────────────
def test_invitation_link_creates_user_with_role_and_access(client, tmp_path):
    from nexus.app import _inv_hash  # noqa: F401
    if one("SELECT id FROM users LIMIT 1"):
        pytest.skip("Ya hay usuarios en la BD de pruebas")
    (tmp_path / "pinv").mkdir()
    pid = client.post("/api/projects", json={"mode": "new", "name": "Invitado", "path": str(tmp_path / "pinv")}).json()["project"]["id"]
    admin = client.post("/api/team/bootstrap", json={"username": "admin1", "password": "Clave-segura-1"}).json()
    H = {"Authorization": "Bearer " + admin["token"]}
    try:
        inv = client.post("/api/team/invitations", json={"role": "developer", "permission": "write", "project_ids": [pid], "days": 3}, headers=H).json()
        tok = inv["token"]
        info = client.get(f"/api/invite/{tok}").json()
        assert info["role"] == "developer" and info["projects"] == ["Invitado"]
        r = client.post(f"/api/invite/{tok}/accept", json={"username": "nuevo", "password": "Clave-segura-9"})
        assert r.status_code == 200, r.text
        D = {"Authorization": "Bearer " + r.json()["token"]}
        assert [p["id"] for p in client.get("/api/projects", headers=D).json()] == [pid]
        # Un solo uso: la segunda vez falla.
        assert client.post(f"/api/invite/{tok}/accept", json={"username": "otro", "password": "Clave-segura-9"}).status_code == 410
        # El token no se guarda en claro.
        assert not one("SELECT 1 FROM invitations WHERE token_hash=?", (tok,))
        # Una invitación anulada deja de valer.
        inv2 = client.post("/api/team/invitations", json={"role": "viewer"}, headers=H).json()
        client.delete(f"/api/team/invitations/{inv2['id']}", headers=H)
        assert client.get(f"/api/invite/{inv2['token']}").status_code == 404
    finally:
        with connect() as c:
            for t in ("project_members", "folder_members", "user_tokens", "invitations", "users"):
                c.execute(f"DELETE FROM {t}")
        save_settings({**get_settings(), "team_mode": False})


# ── Idiomas ─────────────────────────────────────────────────────────────────
def test_builtin_languages_and_english_dictionary(client):
    d = client.get("/api/i18n").json()
    codes = {x["code"] for x in d["languages"]}
    assert {"es", "en"} <= codes
    en = client.get("/api/i18n/en").json()
    assert en["strings"]["Nuevo proyecto"] == "New project"
    assert en["strings"]["● ACTIVADA"] == "● ACTIVATED"
    assert en["dt"]["search"] == "Search:"
    assert client.get("/api/i18n/../../etc").status_code in (400, 404)


def test_language_must_be_installed_to_be_chosen(client):
    assert client.post("/api/settings", json={"language": "xx"}).status_code == 400
    assert client.post("/api/settings", json={"language": "en"}).status_code == 200
    assert get_settings()["language"] == "en"
    client.post("/api/settings", json={"language": "es"})


def test_package_installs_and_uninstalls_a_language(client):
    pack = {"slug": "idioma-fr", "name": "Français", "agents": [], "skills": [],
            "languages": [{"code": "fr", "name": "Français", "strings": {"Nuevo proyecto": "Nouveau projet"}}]}
    r = client.post("/api/packages/import", json={"package": pack, "install": True})
    assert r.status_code == 200, r.text
    assert client.get("/api/i18n/fr").json()["strings"]["Nuevo proyecto"] == "Nouveau projet"
    assert "fr" in {x["code"] for x in client.get("/api/i18n").json()["languages"]}
    pv = client.get("/api/packages/idioma-fr/uninstall-preview").json()
    assert pv["delete_languages"] == ["fr"]
    client.post("/api/packages/idioma-fr/uninstall")
    assert client.get("/api/i18n/fr").status_code == 404


def test_package_cannot_replace_builtin_language(client):
    bad = {"slug": "idioma-malo", "name": "x", "agents": [], "skills": [],
           "languages": [{"code": "en", "name": "Hack", "strings": {}}]}
    assert client.post("/api/packages/import", json={"package": bad, "install": True}).status_code == 400


def test_copilot_prompt_follows_language(monkeypatch):
    from nexus import copilot
    save_settings({**get_settings(), "language": "en"})
    try:
        assert "English" in copilot._system_prompt(None, "main")
    finally:
        save_settings({**get_settings(), "language": "es"})


# ── 1.2.1 · Freefall con «gemini» sin modelo y botón «Analizar error» ──────
def _gemini_models():
    pid = ai_catalog.ensure_provider("gemini")["id"]
    from nexus.config import encrypt_secret
    with connect() as c:
        c.execute("UPDATE providers SET api_key=?, enabled=1 WHERE id=?", (encrypt_secret("AIzaTEST1234567890"), pid))
        for k, caps in (("text-embedding-005", "[]"), ("gemini-2.5-flash", '["vision"]')):
            c.execute("INSERT OR IGNORE INTO models(provider_id,model_key,display_name,mtype,enabled,capabilities) VALUES(?,?,?,?,1,?)",
                      (pid, k, k, "embedding" if "embedding" in k else "chat", caps))


def test_bare_vendor_is_completed_with_a_model(client):
    _gemini_models()
    spec, env = models.resolve_freefall_spec("gemini")
    assert spec == "gemini:gemini-2.5-flash"
    assert env["GEMINI_API_KEY"] == "AIzaTEST1234567890"
    assert models.resolve_freefall_spec("gemini:otro-modelo")[0] == "gemini:otro-modelo"
    with pytest.raises(ValueError):
        models.resolve_freefall_spec("inventado")


def test_local_hint_recognises_the_reported_error():
    from nexus import diagnose
    h = diagnose.local_hints("ValueError: provider spec 'gemini' needs a model, e.g. gemini:<model>")
    assert h and "gemini" in h[0]["cause"]


def test_diagnose_endpoint_without_ai_returns_hints_and_records_result(client, monkeypatch):
    from nexus import diagnose

    async def boom(*a, **k):
        raise RuntimeError("sin modelos")
    monkeypatch.setattr(diagnose, "chat_cascade", boom)
    with connect() as c:
        rid = c.execute("INSERT INTO freefall_runs(task,provider,mode,status,log) VALUES(?,?,?,?,?)",
                        ("ordena E:", "gemini", "simulacion", "error",
                         "key=AIzaSECRETSECRET123\nValueError: provider spec 'gemini' needs a model")).lastrowid
    r = client.post(f"/api/freefall/runs/{rid}/diagnose")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["hints"] and d["ai"] is None and "sin modelos" in d["ai_error"]
    assert one("SELECT 1 FROM results WHERE ref=?", (f"freefall:{rid}",))


def test_diagnose_sends_redacted_log_to_ai(client, monkeypatch):
    from nexus import diagnose
    seen = {}

    async def fake(msgs, *a, **k):
        seen["text"] = msgs[-1]["content"]
        return {"answer": '{"html":"<p onclick=x()>Falta el modelo</p><script>alert(1)</script>","cause":"falta modelo","steps":["poner modelo"],"retry":true}',
                "provider": "Google Gemini", "model": "gemini-2.5-flash"}
    monkeypatch.setattr(diagnose, "chat_cascade", fake)
    with connect() as c:
        rid = c.execute("INSERT INTO freefall_runs(task,provider,mode,status,log) VALUES(?,?,?,?,?)",
                        ("x", "gemini", "simulacion", "error", "token=AIzaSECRETSECRET123 boom")).lastrowid
    d = client.post(f"/api/freefall/runs/{rid}/diagnose").json()
    assert "AIzaSECRETSECRET123" not in seen["text"]
    assert "<script" not in d["ai"]["html"] and "onclick" not in d["ai"]["html"]
    assert d["ai"]["cause"] == "falta modelo"
