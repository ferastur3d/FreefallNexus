"""Pruebas de humo de la API de Freefall Nexus.

Ejecutar:  python -m pytest -q
Usan una carpeta de datos temporal (NEXUS_DATA_DIR) y un proyecto de ejemplo
creado al vuelo, así que no tocan tus datos reales ni tu PC.
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path

import pytest

DATA = tempfile.mkdtemp(prefix="nexus-test-")
os.environ["NEXUS_DATA_DIR"] = DATA

from fastapi.testclient import TestClient  # noqa: E402

from nexus import agents, copilot, pccontrol  # noqa: E402
from nexus.app import app  # noqa: E402


@pytest.fixture(scope="module")
def sample(tmp_path_factory) -> Path:
    """Carpeta tipo htdocs con 3 subproyectos, uno con un binario (.pspimage)."""
    root = tmp_path_factory.mktemp("htdocs")
    (root / "webapp").mkdir()
    (root / "webapp" / "index.php").write_text('<?php\n$id=$_GET["id"];\neval($_POST["x"]);\ninclude "lib.php";\n')
    (root / "webapp" / "lib.php").write_text("<?php function f(){return 1;}\n")
    (root / "scripts").mkdir()
    (root / "scripts" / "main.py").write_text("import helper\nprint(helper.h())\n")
    (root / "scripts" / "helper.py").write_text("def h():\n    return 1\n")
    (root / "img").mkdir()
    (root / "img" / "logo.pspimage").write_bytes(os.urandom(2048))
    return root


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://127.0.0.1:8790", headers={"X-Nexus": "1"}) as c:
        yield c


def _pid(client, name):
    return next(p["id"] for p in client.get("/api/projects").json() if p["name"] == name)


def test_inspect_suggests_split(client, sample):
    r = client.post("/api/projects/inspect", json={"path": str(sample)}).json()
    assert r["suggest_split"] is True
    assert {s["name"] for s in r["subfolders"]} == {"webapp", "scripts", "img"}


def test_split_creates_one_project_per_subfolder(client, sample):
    subs = [str(sample / n) for n in ("webapp", "scripts", "img")]
    r = client.post("/api/projects", json={"path": str(sample), "mode": "split", "subfolders": subs, "read_only": False}).json()
    assert r["count"] == 3
    names = {p["name"] for p in client.get("/api/projects").json()}
    assert {"webapp", "scripts", "img"} <= names


def test_binary_file_does_not_break_explorer(client):
    pid = _pid(client, "img")
    tree = client.get(f"/api/projects/{pid}/tree").json()
    assert tree["entries"][0]["name"] == "logo.pspimage"
    f = client.get(f"/api/projects/{pid}/file", params={"path": "logo.pspimage"}).json()
    assert f["kind"] == "binary" and f["content"] is None


def test_audit_creates_findings_and_tasks(client):
    pid = _pid(client, "webapp")
    r = client.post(f"/api/projects/{pid}/audit").json()
    assert r["counts"]["critical"] >= 1 and r["tasks_created"] >= 1
    task = next(t for t in client.get("/api/tasks").json() if t["source"] == "auditoria")
    # Completar la tarea resuelve el hallazgo que la originó
    client.put(f"/api/tasks/{task['id']}", json={**task, "status": "completada"})
    assert client.get(f"/api/findings/{task['finding_id']}").json()["status"] == "resuelto"


def test_ide_save_backup_restore_and_deps(client):
    pid = _pid(client, "webapp")
    assert client.post(f"/api/ide/{pid}/save", json={"path": "lib.php", "content": "<?php // v2\n"}).status_code == 200
    ch = client.get(f"/api/projects/{pid}/changelog").json()
    assert ch and ch[0]["backup_path"]
    client.post(f"/api/changelog/{ch[0]['id']}/restore")
    assert "return 1" in client.get(f"/api/projects/{pid}/file", params={"path": "lib.php"}).json()["content"]
    assert client.get(f"/api/ide/{pid}/deps", params={"path": "index.php"}).json()["deps"] == ["lib.php"]


def test_ide_agent_creates_ghosts(client, monkeypatch):
    async def fake(*a, **k):
        return {"provider": "prueba", "model": "m", "answer": 'Arreglo.\n<<<PATCH:index.php>>><<<SEARCH>>>\neval($_POST["x"]);\n'
                "<<<REPLACE>>>\n// sin eval\n<<</PATCH>>>"}
    monkeypatch.setattr(agents, "chat_cascade", fake)
    pid = _pid(client, "webapp")
    r = client.post(f"/api/ide/{pid}/agent", json={"scope": "archivo_deps", "file": "index.php", "prompt": "arregla"}).json()
    assert r["patches"] == ["index.php"] and set(r["files_included"]) == {"index.php", "lib.php"}
    gid = client.get(f"/api/projects/{pid}/ghosts").json()[0]["id"]
    assert "sin eval" in client.get(f"/api/ghosts/{gid}").json()["diff"]


def test_package_install_and_uninstall(client):
    slug = "operador-pc"
    before = len(client.get("/api/agents").json())
    r = client.post(f"/api/packages/{slug}/install").json()
    assert r["agents_created"] == 2
    assert next(p for p in client.get("/api/packages").json() if p["slug"] == slug)["installed"]
    pv = client.get(f"/api/packages/{slug}/uninstall-preview").json()
    assert len(pv["delete_agents"]) == 2
    client.post(f"/api/packages/{slug}/uninstall")
    assert len(client.get("/api/agents").json()) == before
    assert not next(p for p in client.get("/api/packages").json() if p["slug"] == slug)["installed"]


def test_copilot_high_risk_needs_approval(client):
    r = client.post("/api/copilot/chat", json={"message": "/cmd echo hola"}).json()
    assert r["pending"] and r["pending"][0]["risk"] == "alto" and not r["executed"]
    # Sin confirmación explícita, la API rechaza ejecutar desde la interfaz
    assert client.post("/api/actions/run", json={"tool": "run_command", "args": {"command": "echo x"}}).status_code == 400
    done = client.post(f"/api/actions/{r['pending'][0]['id']}/approve").json()
    assert done["status"] == "hecho" and "hola" in json.loads(done["result"])["stdout"]


def test_copilot_agentic_loop(monkeypatch):
    calls = []

    async def fake(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            return {"provider": "p", "model": "m", "answer": json.dumps({"reply": "Miro", "actions": [{"tool": "list_tasks", "args": {}}], "done": False})}
        return {"provider": "p", "model": "m", "answer": json.dumps({"reply": "Abro notepad", "actions": [{"tool": "launch_app", "args": {"app": "notepad"}}], "done": True})}
    monkeypatch.setattr(copilot, "chat_cascade", fake)
    r = asyncio.run(copilot.chat("tareas y abre notepad"))
    assert [x["tool"] for x in r["executed"]] == ["list_tasks"]          # lectura: automática
    assert [x["tool"] for x in r["pending"]] == ["launch_app"]           # riesgo alto: espera aprobación


def test_chat_without_models_does_not_fail(client):
    r = client.post("/api/copilot/chat", json={"message": "hola"})
    assert r.status_code == 200 and "/cmd" in r.json()["reply"]


@pytest.mark.parametrize("cmd", ["format c:", "Remove-Item -Recurse -Force C:\\Windows", "rd /s /q C:\\Program Files", "diskpart"])
def test_destructive_commands_blocked(cmd):
    with pytest.raises(pccontrol.Blocked):
        pccontrol.check_command(cmd)


def test_project_unregister_keeps_files(client, sample):
    pid = _pid(client, "img")
    client.delete(f"/api/projects/{pid}")
    assert (sample / "img" / "logo.pspimage").exists()
