"""Puente con el motor Freefall (agente de visión y voz que maneja el PC).

Freefall se incluye completo en ``engine/`` (licencia MIT) y se instala en el
mismo entorno virtual que Nexus (``pip install -e engine``): sus versiones fijadas
son compatibles con las de Nexus, así que no hace falta un segundo entorno.

Por qué un subproceso y no importarlo: Freefall instala ganchos de teclado
(Esc dos veces = parar), captura pantalla y mueve el ratón. Aislarlo en su propio
proceso permite pararlo de golpe (terminate) sin tumbar el servidor web, y su
salida se guarda línea a línea en ``freefall_runs.log`` para auditar qué hizo.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from .config import ENGINE_DIR, get_settings
from .db import connect, one
from .models import keys_env, resolve_freefall_spec

_PROCS: dict[int, subprocess.Popen] = {}
_LOCK = threading.Lock()


def python_exe() -> str:
    custom = get_settings().get("freefall_python")
    if custom and Path(custom).is_file():
        return custom
    return sys.executable


def _env(extra: dict | None = None) -> dict:
    env = {**os.environ, **keys_env(), **(extra or {})}
    src = str(ENGINE_DIR / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _base_cmd() -> list[str]:
    # -P: no añade el directorio actual a sys.path (freefall tiene un módulo types.py
    # que colisionaría con la librería estándar si se ejecuta desde su carpeta).
    return [python_exe(), "-P", "-m", "freefall"]


def status() -> dict:
    installed, version, detail = False, "", ""
    try:
        out = subprocess.run(_base_cmd() + ["--version"], capture_output=True, text=True, timeout=25, env=_env(),
                             cwd=str(ENGINE_DIR), creationflags=_flags())
        installed = out.returncode == 0
        version = (out.stdout or out.stderr).strip()[:80]
        if not installed:
            detail = (out.stderr or out.stdout)[-400:]
    except Exception as e:
        detail = str(e)[:300]
    s = get_settings()
    try:
        spec, _ = resolve_freefall_spec(s.get("freefall_provider") or "")
    except ValueError as e:
        spec, detail = "", (detail + "\n" if detail else "") + str(e)
    running = [rid for rid, p in _PROCS.items() if p.poll() is None]
    return {"engine_dir": str(ENGINE_DIR), "engine_present": (ENGINE_DIR / "src" / "freefall").is_dir(),
            "installed": installed, "version": version, "detail": detail, "python": python_exe(),
            "provider": spec, "decider": s.get("freefall_decider") or "local",
            "running": running}


def _flags() -> int:
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0  # type: ignore[attr-defined]


def doctor() -> dict:
    out = subprocess.run(_base_cmd() + ["doctor"], capture_output=True, text=True, timeout=90, env=_env(),
                         cwd=str(ENGINE_DIR), creationflags=_flags(), encoding="utf-8", errors="replace")
    return {"exit_code": out.returncode, "output": (out.stdout + out.stderr)[-15000:]}


def start_run(task: str, live: bool = False, provider: str = "", max_turns: int | None = None) -> dict:
    """Lanza ``freefall run``. live=False → simulación (planifica y muestra, no toca nada)."""
    task = (task or "").strip()
    if len(task) < 3:
        raise ValueError("Describe la tarea para Freefall.")
    s = get_settings()
    provider, env_extra = resolve_freefall_spec(provider or s.get("freefall_provider") or "")
    if not provider:
        raise ValueError("No hay un modelo con visión configurado. Añade un proveedor (Claude, Gemini, OpenAI, OpenRouter u Ollama) "
                         "o indica el modelo de Freefall en Ajustes.")
    turns = int(max_turns or s.get("freefall_max_turns") or 10)
    cmd = _base_cmd() + ["run", "--text", task, "--provider", provider, "--decider", s.get("freefall_decider") or "local",
                         "--max-turns", str(turns)]
    if live:
        # La confirmación ya se dio en Nexus (registro de acciones); --yes-live evita
        # que Freefall espere a que se teclee "live" en una consola que no existe.
        cmd += ["--live", "--yes-live"]
    with connect() as c:
        rid = c.execute("INSERT INTO freefall_runs(task,provider,mode,status,log) VALUES(?,?,?,?,?)",
                        (task, provider, "real" if live else "simulacion", "ejecutando",
                         f"$ freefall run --provider {provider} {'--live' if live else '(simulación)'}\n")).lastrowid
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=_env(env_extra), cwd=str(ENGINE_DIR),
                            creationflags=_flags(), stdin=subprocess.DEVNULL)
    with _LOCK:
        _PROCS[rid] = proc
    with connect() as c:
        c.execute("UPDATE freefall_runs SET pid=? WHERE id=?", (proc.pid, rid))
    threading.Thread(target=_pump, args=(rid, proc), daemon=True).start()
    return {"run_id": rid, "pid": proc.pid, "provider": provider, "mode": "real" if live else "simulacion"}


def _pump(rid: int, proc: subprocess.Popen) -> None:
    buf: list[str] = []
    assert proc.stdout is not None
    for raw in iter(proc.stdout.readline, b""):
        buf.append(raw.decode("utf-8", errors="replace"))
        if len(buf) >= 2:  # se vuelca casi en directo para verlo en la ficha
            _append(rid, "".join(buf))
            buf.clear()
    if buf:
        _append(rid, "".join(buf))
    code = proc.wait()
    with connect() as c:
        c.execute("UPDATE freefall_runs SET status=CASE WHEN status='detenido' THEN status WHEN ?=0 THEN 'completado' ELSE 'error' END, "
                  "exit_code=?, finished_at=? WHERE id=?", (code, code, datetime.now().isoformat(timespec="seconds"), rid))
    with _LOCK:
        _PROCS.pop(rid, None)


def _append(rid: int, text: str) -> None:
    with connect() as c:
        c.execute("UPDATE freefall_runs SET log=substr(log || ?, -200000) WHERE id=?", (text, rid))


def stop_run(rid: int) -> dict:
    with _LOCK:
        proc = _PROCS.get(rid)
    if not proc or proc.poll() is not None:
        r = one("SELECT status FROM freefall_runs WHERE id=?", (rid,))
        if r and r["status"] == "ejecutando":
            with connect() as c:
                c.execute("UPDATE freefall_runs SET status='detenido' WHERE id=?", (rid,))
        return {"stopped": False, "message": "La ejecución ya no está activa."}
    with connect() as c:
        c.execute("UPDATE freefall_runs SET status='detenido' WHERE id=?", (rid,))
    proc.terminate()
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()
    _append(rid, "\n■ Detenido desde Freefall Nexus.\n")
    return {"stopped": True}


def open_desktop_app() -> dict:
    """Abre la app visual original de Freefall (Tkinter)."""
    p = subprocess.Popen(_base_cmd() + ["desktop"], env=_env(), cwd=str(ENGINE_DIR))
    return {"pid": p.pid}


def mark_orphans() -> None:
    """Al arrancar, las ejecuciones que quedaron 'ejecutando' (servidor cerrado) se marcan como interrumpidas."""
    with connect() as c:
        c.execute("UPDATE freefall_runs SET status='interrumpido' WHERE status='ejecutando'")
