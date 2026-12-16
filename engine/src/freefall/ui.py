"""Interfaz web local de Freefall + API segura + registro de URI freefall://."""

from __future__ import annotations

import asyncio
import base64
import hmac
import json
import os
import secrets
import sys
import tempfile
import webbrowser
from contextlib import suppress
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import uvicorn
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from . import __version__, instant
from .act.backend import make_input_backend
from .act.executor import Executor
from .audio.stt import make_stt
from .audio.utterance import clean_transcript, heard_speech
from .brain import Brain, BrainConfig
from .brain.loop import RunResult
from .budget import BudgetExceeded, BudgetGuard, BudgetStatus
from .capture.backends import make_backend
from .capture.capturer import Capturer
from .capture.displays import cursor_position, pick_display
from .capture.gate import ChangeGate
from .capture.ring import FrameRing
from .clock import ActionTiming, SessionClock
from .commands import Command, parse_line
from .config import Config, load_config, save_user_config, split_spec
from .decide import get_decider
from .discovery import TrustedLocalStore, discover_local
from .export import build_report, export_csv, export_html, export_json
from .pricing import resolve_price
from .providers import get_provider
from .providers._http import aclose_all
from .safety import KillSwitch, SafetyGate, Verdict
from .tasks import TaskStore
from .usage import UsageStore

UI_HOST = "127.0.0.1"
UI_PORT = 8767


def _endpoint_file(cfg: Config) -> Path:
    return Path(cfg.data_dir).expanduser() / "ui-endpoint.json"


def register_windows_uri(python_exe: str | None = None) -> None:
    """Registra el protocolo freefall:// en HKCU (sin requerir Administrador)."""
    if sys.platform != "win32":
        raise RuntimeError("El registro de esquema freefall:// automático solo aplica a Windows.")
    import winreg

    exe = python_exe or sys.executable
    cmd = f'"{exe}" -P -m freefall ui --uri "%1"'
    base = r"Software\Classes\freefall"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:Freefall Protocol")
        winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + r"\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, cmd)


class UIController:
    """Estado compartido entre la Web UI y el motor local de Freefall."""

    def __init__(self, cfg_path: str | None = None):
        self.cfg_path = cfg_path
        self.cfg = load_config(cfg_path)
        self.clock = SessionClock()
        self.session_id = "ui_" + secrets.token_hex(6)
        self.usage_store = UsageStore.in_data_dir(self.cfg)
        self.logs: list[str] = []
        self.status: str = "Listo"
        self.busy: bool = False
        self.last_result: dict[str, Any] | None = None
        self.pending_confirm: dict[str, Any] | None = None
        self._confirm_future: asyncio.Future | None = None
        self.killswitch: KillSwitch | None = None
        self._task: asyncio.Task | None = None

        # Captura ligera bajo demanda / vista previa
        self.ring = FrameRing(self.cfg.ring_size)
        self._capturer: Capturer | None = None
        self._capture_error: str | None = None

        # Grabación de micrófono desde botón Hablar
        self._mic_stream = None
        self._mic_buf = bytearray()
        self._mic_rate = 16000
        self.recording_voice = False

    def log(self, msg: str) -> None:
        line = f"[{self.clock.now():6.1f}s] {msg}"
        self.logs.append(line)
        if len(self.logs) > 200:
            self.logs = self.logs[-200:]

    def reload_cfg(self) -> Config:
        self.cfg = load_config(self.cfg_path)
        self.usage_store.cfg = self.cfg
        return self.cfg

    def ensure_capturer(self) -> None:
        if self._capturer is not None:
            return
        try:
            display = pick_display(self.cfg.display)
            backend = make_backend("auto", self.cfg.exclude_bundle_ids)
            self._capturer = Capturer(
                backend,
                display,
                self.clock,
                self.ring,
                fps=self.cfg.fps,
                max_edge=self.cfg.max_edge,
                jpeg_quality=self.cfg.jpeg_quality,
                gate=ChangeGate(self.cfg.change_threshold, self.cfg.heartbeat_s),
            ).start()
            self._capture_error = None
        except Exception as exc:
            self._capture_error = str(exc)

    def snapshot_b64(self) -> dict[str, Any]:
        self.ensure_capturer()
        f = self.ring.newest()
        if f is None:
            return {"ok": False, "error": self._capture_error or "Esperando captura..."}
        return {
            "ok": True,
            "width": f.width,
            "height": f.height,
            "seq": f.seq,
            "jpeg": base64.b64encode(f.jpeg).decode("ascii"),
        }

    async def _ask_ui(self, label: str, reason: str, cmd_text: str = "") -> bool:
        loop = asyncio.get_running_loop()
        cid = secrets.token_hex(8)
        fut = loop.create_future()
        self._confirm_future = fut
        self.pending_confirm = {
            "id": cid,
            "title": label,
            "command": cmd_text,
            "reason": reason,
        }
        self.status = "Esperando tu permiso"
        self.log(f"Confirmación solicitada: {cmd_text or label} ({reason})")
        try:
            async with asyncio.timeout(60):
                return bool(await fut)
        except TimeoutError:
            return False
        finally:
            self.pending_confirm = None
            self._confirm_future = None

    def resolve_confirm(self, cid: str, approved: bool) -> bool:
        if not self.pending_confirm or self.pending_confirm["id"] != cid:
            return False
        if self._confirm_future and not self._confirm_future.done():
            self._confirm_future.set_result(approved)
        return True

    def stop_all(self) -> None:
        if self.killswitch is not None:
            self.killswitch.trigger("Detenido desde la interfaz")
        if self._confirm_future and not self._confirm_future.done():
            self._confirm_future.set_result(False)
        if self._task and not self._task.done():
            self._task.cancel()
        self.status = "Detenido"
        self.log("Ejecución detenida por el usuario.")

    async def start_task(self, text: str, *, mode: str = "dry-run") -> dict[str, Any]:
        if self.busy:
            raise ValueError("Ya hay una tarea en marcha. Pulsa Parar primero.")
        text = text.strip()
        if not text:
            raise ValueError("Escribe o dicta una orden primero.")
        if mode not in ("dry-run", "drive"):
            raise ValueError("Modo no válido (usa dry-run o drive).")

        cfg = self.reload_cfg()
        # Verificar permiso previo si el proveedor es un servidor local
        vendor, _ = split_spec(cfg.provider)
        if vendor in ("ollama", "lmstudio", "vllm", "openai-compatible"):
            base_url = cfg.base_url_unchecked(vendor)
            trust = TrustedLocalStore.in_data_dir(cfg.data_dir)
            if not trust.is_trusted(cfg.provider, base_url):
                raise ValueError(
                    f"La IA local '{cfg.provider}' aún no tiene permiso. Autorízala en la pestaña 'IAs Locales'."
                )

        self.busy = True
        self.last_result = None
        self.status = "Trabajando..."
        self._task = asyncio.create_task(self._run_job(text, live=(mode == "drive")))
        return {"started": True, "mode": mode, "task": text}

    async def _run_job(self, text: str, *, live: bool) -> None:
        cfg = self.cfg
        self.ensure_capturer()
        ks = KillSwitch()
        self.killswitch = ks
        monitor = None
        tasks = TaskStore(Path(cfg.data_dir) / "tasks.sqlite", session=self.session_id)
        try:
            provider = get_provider(cfg.provider, cfg)
            decider_spec = cfg.decider
            from .cli import _vendor_has_key

            if not _vendor_has_key(cfg, decider_spec):
                decider_spec = "local"
            decider = get_decider(decider_spec, cfg)

            budget_guard = BudgetGuard(
                self.usage_store,
                cfg,
                on_warn=lambda st: self.log(f"AVISO TOPE: {st.reason}"),
                confirm=lambda st: self._ask_ui("Tope de gasto alcanzado", st.reason),
            )
            exec_backend = make_input_backend(live)
            executor = Executor(exec_backend, self.clock, ks, live=live)

            async def ui_confirm(cmd: Command, verdict: Verdict) -> bool:
                return await self._ask_ui("Confirmar acción delicada", verdict.reason, cmd.raw)

            gate = SafetyGate(
                decider,
                threshold=cfg.risk_threshold,
                timeout_s=cfg.risk_timeout_s,
                mode=cfg.risk_check,
                confirm=ui_confirm,
                live=live,
                confirmations=cfg.confirmations,
                fast_path=cfg.risk_fast_path,
            )

            brain = Brain(
                provider=provider,
                decider=decider,
                ring=self.ring,
                executor=executor,
                gate=gate,
                clock=self.clock,
                tasks=tasks,
                killswitch=ks,
                printer=self.log,
                cursor=cursor_position,
                ax_chain=None if sys.platform == "win32" else __import__("freefall.act.ax", fromlist=["element_chain"]).element_chain,
                usage_store=self.usage_store,
                budget_guard=budget_guard,
                session_id=self.session_id,
                config=BrainConfig(
                    max_turns=cfg.turns_for("drive" if live else "dry-run"),
                    max_seconds=cfg.max_seconds,
                    max_tokens=cfg.max_tokens,
                    frames_per_turn=cfg.frames_per_turn,
                    app_response_timeout_s=cfg.app_response_timeout_s,
                    coordinate_space=cfg.coordinate_space,
                    language=cfg.stt_language,
                    dry_run=not live,
                    show_events=True,
                ),
            )

            if live:
                from .act.interrupt import UserInputMonitor
                from .cli import watch_user_input

                loop = asyncio.get_running_loop()
                monitor = UserInputMonitor(
                    ks,
                    on_user_input=watch_user_input(brain, executor, loop),
                    on_kill=lambda: loop.call_soon_threadsafe(self.log, "KILL SWITCH: Esc x2"),
                ).start()
                brain.user_idle = monitor.idle_for
                if monitor.error:
                    raise RuntimeError(f"No se pudo activar el hook de seguridad: {monitor.error}")

            req = tasks.add(text, activate=True)
            brain.note_task_id = req.id
            self.log(f"Iniciando ({'CONTROL REAL' if live else 'ENSAYO'}): {text}")

            intent = instant.match(text)
            if intent is not None:
                first = await self.ring.wait_first(timeout=5.0)
                if first is None:
                    res = RunResult("error", error="Sin captura de pantalla")
                else:
                    brain.task = text
                    lines = instant.plan(intent, first.width, first.height, brain._cursor_px(first))
                    for idx, line in enumerate(lines, 1):
                        cmd = parse_line(line, width=first.width, height=first.height)
                        if isinstance(cmd, Command):
                            t = self.clock.now()
                            await brain._dispatch(cmd, ActionTiming(0, idx, cmd.raw, first.t, t, t, t, t), first)
                    failed = any(m.extra.get("error") or m.extra.get("verdict") == "deny" for m in brain.timings)
                    res = RunResult(
                        "stopped" if failed else "done",
                        summary=f"instant: {intent.kind}",
                        turns=0,
                        commands=len(brain.timings),
                        timings=brain.timings,
                    )
            else:
                res = await brain.run(text)

            if res.status == "done":
                tasks.done(req.id)
            self.last_result = {
                "status": res.status,
                "summary": res.summary,
                "error": res.error,
                "turns": res.turns,
                "commands": res.commands,
                "said": brain.said[-3:],
            }
            self.log(f"Resultado: {res.status} — {res.summary or res.error or ''}")
        except asyncio.CancelledError:
            self.last_result = {"status": "stopped", "summary": "Cancelado por el usuario"}
            raise
        except Exception as exc:
            self.last_result = {"status": "error", "error": str(exc)}
            self.log(f"Error: {exc}")
        finally:
            if monitor is not None:
                monitor.stop()
            tasks.close()
            self.killswitch = None
            self.busy = False
            self.status = "Listo"
            await aclose_all()

    def start_mic(self) -> None:
        if self.recording_voice:
            return
        import sounddevice as sd

        self._mic_buf.clear()

        def cb(indata, frames, t, status):
            self._mic_buf.extend(bytes(indata))

        self._mic_stream = sd.RawInputStream(
            samplerate=self._mic_rate,
            channels=1,
            dtype="int16",
            blocksize=480,
            callback=cb,
        )
        self._mic_stream.start()
        self.recording_voice = True
        self.status = "Escuchando..."
        self.log("Micrófono abierto.")

    async def stop_mic_and_transcribe(self) -> str:
        if not self.recording_voice:
            return ""
        self.recording_voice = False
        stream, self._mic_stream = self._mic_stream, None
        if stream is not None:
            stream.stop()
            stream.close()
        pcm = bytes(self._mic_buf)
        self._mic_buf.clear()
        self.status = "Transcribiendo..."
        if not heard_speech(pcm, self._mic_rate):
            self.status = "Listo"
            return ""
        cfg = self.reload_cfg()
        guard = BudgetGuard(self.usage_store, cfg)
        await guard.enforce(cfg.stt, self.session_id)
        stt = make_stt(cfg.stt, cfg)
        text = clean_transcript(await stt.transcribe(pcm, self._mic_rate))
        self.usage_store.record(
            role="stt",
            model=cfg.stt,
            audio_seconds=len(pcm) / (2 * self._mic_rate),
            session_id=self.session_id,
        )
        self.status = "Listo"
        self.log(f"Voz transcrita ({cfg.stt}): {text!r}")
        return text

    def close(self) -> None:
        if self._mic_stream is not None:
            with suppress(Exception):
                self._mic_stream.stop()
                self._mic_stream.close()
        if self._capturer is not None:
            self._capturer.stop()
        self.usage_store.close()


# ------------------------------------------------------------------ HTML de la UI
def _render_html(token: str) -> str:
    # Un único HTML autocontenido (cero dependencias CDN; funciona offline).
    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Freefall — Asistente Visual</title>
<style>
  :root {{
    --bg: #0b0f19; --panel: #111827; --panel2: #161f33; --border: #23304c;
    --text: #f1f5f9; --muted: #94a3b8; --accent: #3b82f6; --accent-h: #2563eb;
    --green: #10b981; --red: #ef4444; --amber: #f59e0b;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: system-ui, -apple-system, Segoe UI, sans-serif; background: var(--bg); color: var(--text); }}
  header {{
    display: flex; align-items: center; justify-content: space-between;
    padding: 14px 24px; background: var(--panel); border-bottom: 1px solid var(--border);
  }}
  .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 18px; }}
  .dot {{ width: 10px; height: 10px; border-radius: 999px; background: var(--green); box-shadow: 0 0 10px var(--green); }}
  .dot.busy {{ background: var(--amber); box-shadow: 0 0 10px var(--amber); }}
  nav {{ display: flex; gap: 8px; }}
  nav button {{
    background: transparent; color: var(--muted); border: 1px solid transparent;
    padding: 8px 14px; border-radius: 10px; cursor: pointer; font-weight: 600; font-size: 14px;
  }}
  nav button.active {{ background: var(--panel2); color: var(--text); border-color: var(--border); }}
  main {{ max-width: 1120px; margin: 24px auto; padding: 0 20px; }}
  .tab {{ display: none; }}
  .tab.active {{ display: block; }}
  .grid {{ display: grid; grid-template-columns: 1.2fr 1fr; gap: 18px; }}
  @media (max-width: 860px) {{ .grid {{ grid-template-columns: 1fr; }} }}
  .card {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 16px; padding: 18px;
    margin-bottom: 16px;
  }}
  .card h2 {{ margin: 0 0 12px; font-size: 16px; font-weight: 700; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
  .prompt-box {{ display: flex; gap: 10px; margin-top: 10px; }}
  input[type=text], input[type=number], select {{
    width: 100%; background: var(--bg); color: var(--text); border: 1px solid var(--border);
    border-radius: 10px; padding: 11px 13px; font-size: 14px; outline: none;
  }}
  input:focus, select:focus {{ border-color: var(--accent); }}
  .btn {{
    border: 0; border-radius: 10px; padding: 10px 16px; font-weight: 600; font-size: 14px;
    cursor: pointer; background: var(--accent); color: #fff; white-space: nowrap;
  }}
  .btn:hover {{ background: var(--accent-h); }}
  .btn.sec {{ background: var(--panel2); border: 1px solid var(--border); color: var(--text); }}
  .btn.green {{ background: var(--green); color: #052e16; }}
  .btn.red {{ background: var(--red); color: #fff; }}
  .btn.amber {{ background: var(--amber); color: #1c1917; }}
  .btn:disabled {{ opacity: 0.5; cursor: not-allowed; }}
  .modes {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 12px; }}
  .mode-btn {{
    text-align: left; padding: 12px; border-radius: 12px; border: 1px solid var(--border);
    background: var(--panel2); color: var(--text); cursor: pointer;
  }}
  .mode-btn.selected {{ border-color: var(--accent); background: rgba(59,130,246,0.14); }}
  .mode-btn strong {{ display: block; font-size: 14px; margin-bottom: 2px; }}
  .preview {{ width: 100%; border-radius: 10px; border: 1px solid var(--border); background: #000; max-height: 360px; object-fit: contain; }}
  .log {{
    background: #060911; border: 1px solid var(--border); border-radius: 10px; padding: 10px;
    font-family: ui-monospace, Consolas, monospace; font-size: 12px; height: 200px; overflow-y: auto; white-space: pre-wrap;
  }}
  .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 16px; }}
  .stat-val {{ font-size: 26px; font-weight: 800; margin-top: 6px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th, td {{ padding: 10px 8px; border-bottom: 1px solid var(--border); text-align: left; }}
  th {{ color: var(--muted); font-weight: 600; font-size: 12px; text-transform: uppercase; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .badge {{ display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; background: var(--panel2); border: 1px solid var(--border); }}
  .badge.ok {{ color: var(--green); border-color: rgba(16,185,129,0.4); }}
  .badge.warn {{ color: var(--amber); border-color: rgba(245,158,11,0.4); }}
  .bar-wrap {{ height: 8px; background: var(--bg); border-radius: 999px; overflow: hidden; margin-top: 6px; }}
  .bar {{ height: 100%; background: var(--accent); }}
  .bar.danger {{ background: var(--red); }}
  .modal-bg {{
    position: fixed; inset: 0; background: rgba(0,0,0,0.72); display: none;
    align-items: center; justify-content: center; padding: 20px; z-index: 50;
  }}
  .modal-bg.open {{ display: flex; }}
  .modal {{ background: var(--panel); border: 1px solid var(--amber); border-radius: 16px; max-width: 460px; width: 100%; padding: 22px; }}
</style>
</head>
<body>
<header>
  <div class="brand">
    <span class="dot" id="statusDot"></span>
    <span>Freefall</span>
    <span class="badge" id="activeModelBadge">...</span>
  </div>
  <nav>
    <button class="active" onclick="showTab('control', this)">Control</button>
    <button onclick="showTab('ais', this)">IAs Locales</button>
    <button onclick="showTab('costs', this)">Consumo y Topes</button>
  </nav>
</header>

<main>
  <!-- TAB 1: CONTROL -->
  <section id="tab-control" class="tab active">
    <div class="grid">
      <div>
        <div class="card">
          <h2>¿Qué quieres que haga?</h2>
          <div class="muted">Escribe una orden o mantén pulsado Hablar. Los comandos simples corren al instante.</div>
          <div class="prompt-box">
            <input id="taskInput" type="text" placeholder="Ej: abre el bloc de notas y escribe hola, o dime qué botones ves..." onkeydown="if(event.key==='Enter') runTask()">
            <button class="btn" id="runBtn" onclick="runTask()">Ejecutar</button>
            <button class="btn sec" id="micBtn" onclick="toggleMic()">Hablar</button>
            <button class="btn red" onclick="stopAll()">PARAR</button>
          </div>
          <div class="modes">
            <button class="mode-btn selected" id="mode-dry-run" onclick="setMode('dry-run')">
              <strong>Ensayo seguro (Dry-run)</strong>
              <span class="muted">Mira la pantalla y dice qué haría sin tocar tu ratón ni teclado.</span>
            </button>
            <button class="mode-btn" id="mode-drive" onclick="setMode('drive')">
              <strong>Control directo (Live)</strong>
              <span class="muted">Mueve ratón y escribe por ti. Pulsa Esc 2 veces para parar.</span>
            </button>
          </div>
        </div>

        <div class="card">
          <h2>Actividad en vivo <span class="muted" id="statusText">Listo</span></h2>
          <div class="log" id="logBox"></div>
        </div>
      </div>

      <div>
        <div class="card">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
            <h2 style="margin:0;">Lo que ve la IA</h2>
            <button class="btn sec" style="padding:6px 10px; font-size:12px;" onclick="refreshScreen()">Actualizar</button>
          </div>
          <img id="screenImg" class="preview" alt="Vista previa de pantalla">
          <div class="muted" id="screenMeta" style="margin-top:8px;">Capturando...</div>
        </div>
      </div>
    </div>
  </section>

  <!-- TAB 2: IAS LOCALES -->
  <section id="tab-ais" class="tab">
    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap;">
        <div>
          <h2 style="margin:0;">Radar de IAs Locales</h2>
          <div class="muted">Detecta Ollama, LM Studio, vLLM, llama.cpp y Whisper en este equipo. La 1ª vez te pide permiso y luego la usa por defecto.</div>
        </div>
        <button class="btn" onclick="scanLocal()">Escanear ahora</button>
      </div>
      <div id="localList" style="margin-top:16px;">Escaneando...</div>
    </div>

    <div class="card">
      <h2>Voz local (Speech-to-Text)</h2>
      <div class="muted" style="margin-bottom:10px;">Actual: <strong id="currentStt">...</strong></div>
      <div style="display:flex; gap:10px; flex-wrap:wrap;">
        <button class="btn sec" onclick="setStt('parakeet:v3')">Usar Parakeet v3 (en dispositivo, gratis)</button>
        <button class="btn sec" onclick="setStt('whisper:small')">Usar Whisper Small (en dispositivo)</button>
      </div>
    </div>
  </section>

  <!-- TAB 3: CONSUMO Y TOPES -->
  <section id="tab-costs" class="tab">
    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; margin-bottom:16px;">
      <div style="display:flex; gap:8px; align-items:center;">
        <span class="muted">Ventana:</span>
        <select id="windowSel" style="width:auto;" onchange="loadUsage()">
          <option value="daily">Hoy</option>
          <option value="monthly" selected>Este mes</option>
          <option value="all">Todo el histórico</option>
        </select>
      </div>
      <div style="display:flex; gap:8px;">
        <button class="btn sec" onclick="downloadReport('csv')">Exportar CSV (Excel)</button>
        <button class="btn sec" onclick="downloadReport('json')">Exportar JSON</button>
        <button class="btn" onclick="downloadReport('html')">Exportar Informe HTML / PDF</button>
      </div>
    </div>

    <div class="stats">
      <div class="card"><div class="muted">Gasto real calculado</div><div class="stat-val" id="totCost">$0.0000</div><div class="muted" id="totUnpriced"></div></div>
      <div class="card"><div class="muted">Tokens consumidos</div><div class="stat-val" id="totTokens">0</div><div class="muted" id="totInOut">0 in · 0 out</div></div>
      <div class="card"><div class="muted">Llamadas totales</div><div class="stat-val" id="totCalls">0</div><div class="muted" id="totAudio">0.0 s audio</div></div>
    </div>

    <div class="card">
      <h2>Desglose por IA (Tokens, Coste y Topes)</h2>
      <table>
        <thead>
          <tr><th>Modelo</th><th class="num">Llamadas</th><th class="num">Entrada</th><th class="num">Salida</th><th class="num">Coste Real</th><th>Acción</th></tr>
        </thead>
        <tbody id="usageRows"></tbody>
      </table>
    </div>

    <div class="grid">
      <div class="card">
        <h2>Definir Tope de Gasto</h2>
        <div class="muted" style="margin-bottom:10px;">Pon un tope global (para todas las IAs) o para un modelo concreto (ej. <code>openai:gpt-6-luna</code>). 0 = sin límite.</div>
        <div style="display:grid; gap:10px;">
          <input id="limScope" type="text" placeholder="global (o nombre exacto del modelo, ej. openai:gpt-6-luna)">
          <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px;">
            <input id="limUsd" type="number" step="0.01" min="0" placeholder="Tope USD (ej. 5.00)">
            <input id="limTok" type="number" step="1000" min="0" placeholder="Tope tokens (opcional)">
          </div>
          <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px;">
            <select id="limWin"><option value="daily">Diario</option><option value="monthly" selected>Mensual</option><option value="session">Por sesión</option><option value="total">Total</option></select>
            <select id="limPol"><option value="stop">Parar al llegar</option><option value="ask">Pedir permiso</option></select>
          </div>
          <button class="btn" onclick="saveLimit()">Guardar tope</button>
        </div>
        <div id="budgetsList" style="margin-top:14px;"></div>
      </div>

      <div class="card">
        <h2>Definir Tarifa de un Modelo</h2>
        <div class="muted" style="margin-bottom:10px;">Si un modelo muestra "Tarifa no definida", define aquí cuánto cuesta por cada 1M de tokens (USD).</div>
        <div style="display:grid; gap:10px;">
          <input id="prModel" type="text" placeholder="Modelo (ej. openrouter:qwen/qwen2.5-vl-72b-instruct)">
          <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px;">
            <input id="prIn" type="number" step="0.01" min="0" placeholder="Entrada $/1M">
            <input id="prOut" type="number" step="0.01" min="0" placeholder="Salida $/1M">
          </div>
          <button class="btn sec" onclick="savePrice()">Guardar tarifa</button>
        </div>
      </div>
    </div>
  </section>
</main>

<!-- MODAL DE CONFIRMACIÓN -->
<div class="modal-bg" id="confirmModal">
  <div class="modal">
    <h2 id="cmTitle" style="margin-top:0; color:var(--amber);">Confirmar acción</h2>
    <p id="cmCmd" style="font-family:monospace; background:var(--bg); padding:10px; border-radius:8px;"></p>
    <p class="muted" id="cmReason"></p>
    <div style="display:flex; justify-content:flex-end; gap:10px; margin-top:16px;">
      <button class="btn sec" onclick="answerConfirm(false)">Cancelar</button>
      <button class="btn amber" onclick="answerConfirm(true)">Permitir</button>
    </div>
  </div>
</div>

<script>
const TOKEN = {json.dumps(token)};
if (location.search.includes('token=')) {{
  history.replaceState(null, '', location.pathname + location.hash);
}}
let currentMode = 'dry-run';
let micRecording = false;
let lastConfirmId = null;

async function api(path, opts = {{}}) {{
  const headers = Object.assign({{ 'X-Freefall-Token': TOKEN }}, opts.headers || {{}});
  if (opts.body && typeof opts.body === 'object') {{
    headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(opts.body);
  }}
  const res = await fetch(path, {{ ...opts, headers }});
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Error');
  return data;
}}

function showTab(name, btn) {{
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.querySelectorAll('nav button').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  if (btn) btn.classList.add('active');
  if (name === 'ais') scanLocal();
  if (name === 'costs') loadUsage();
}}

function setMode(m) {{
  currentMode = m;
  document.querySelectorAll('.mode-btn').forEach(b => b.classList.remove('selected'));
  document.getElementById('mode-' + m).classList.add('selected');
}}

async function runTask() {{
  const inp = document.getElementById('taskInput');
  const text = inp.value.trim();
  if (!text) return;
  try {{
    await api('/api/run', {{ method: 'POST', body: {{ text, mode: currentMode }} }});
    inp.value = '';
    pollState();
  }} catch (e) {{ alert(e.message); }}
}}

async function stopAll() {{
  await api('/api/stop', {{ method: 'POST' }});
  pollState();
}}

async function toggleMic() {{
  const btn = document.getElementById('micBtn');
  try {{
    if (!micRecording) {{
      await api('/api/mic/start', {{ method: 'POST' }});
      micRecording = true;
      btn.textContent = 'Enviar voz';
      btn.className = 'btn green';
    }} else {{
      btn.disabled = true;
      const r = await api('/api/mic/stop', {{ method: 'POST' }});
      micRecording = false;
      btn.textContent = 'Hablar';
      btn.className = 'btn sec';
      btn.disabled = false;
      if (r.text) {{
        document.getElementById('taskInput').value = r.text;
        await runTask();
      }}
    }}
  }} catch (e) {{
    micRecording = false;
    btn.textContent = 'Hablar';
    btn.className = 'btn sec';
    btn.disabled = false;
    alert(e.message);
  }}
}}

async function refreshScreen() {{
  try {{
    const s = await api('/api/screen');
    if (s.ok) {{
      document.getElementById('screenImg').src = 'data:image/jpeg;base64,' + s.jpeg;
      document.getElementById('screenMeta').textContent = `${{s.width}}x${{s.height}} px · frame #${{s.seq}}`;
    }} else {{
      document.getElementById('screenMeta').textContent = s.error;
    }}
  }} catch {{}}
}}

async function pollState() {{
  try {{
    const st = await api('/api/state');
    document.getElementById('activeModelBadge').textContent = st.provider;
    document.getElementById('currentStt').textContent = st.stt;
    document.getElementById('statusText').textContent = st.status;
    document.getElementById('statusDot').className = 'dot' + (st.busy ? ' busy' : '');
    document.getElementById('runBtn').disabled = st.busy;
    const box = document.getElementById('logBox');
    box.textContent = st.logs.join('\\n');
    box.scrollTop = box.scrollHeight;

    const modal = document.getElementById('confirmModal');
    if (st.pending_confirm) {{
      lastConfirmId = st.pending_confirm.id;
      document.getElementById('cmTitle').textContent = st.pending_confirm.title;
      document.getElementById('cmCmd').textContent = st.pending_confirm.command || '';
      document.getElementById('cmReason').textContent = st.pending_confirm.reason;
      modal.classList.add('open');
    }} else {{
      modal.classList.remove('open');
    }}
  }} catch {{}}
}}

async function answerConfirm(ok) {{
  if (!lastConfirmId) return;
  await api('/api/confirm', {{ method: 'POST', body: {{ id: lastConfirmId, approved: ok }} }});
  document.getElementById('confirmModal').classList.remove('open');
}}

async function scanLocal() {{
  const box = document.getElementById('localList');
  box.innerHTML = '<div class="muted">Escaneando puertos locales...</div>';
  try {{
    const d = await api('/api/local/scan');
    if (!d.models.length) {{
      box.innerHTML = '<div class="muted">No hay IAs locales activas (abre LM Studio u Ollama y vuelve a escanear).</div>';
      return;
    }}
    box.innerHTML = d.models.map(m => `
      <div style="display:flex; justify-content:space-between; align-items:center; padding:12px; border:1px solid var(--border); border-radius:12px; margin-bottom:10px; background:var(--panel2);">
        <div>
          <strong>${{m.spec}}</strong>
          <span class="badge ${{m.vision ? 'ok' : 'warn'}}">${{m.vision === true ? 'Visión' : (m.vision === false ? 'Solo texto' : 'Visión?')}}</span>
          ${{m.loaded ? '<span class="badge ok">En VRAM</span>' : ''}}
          ${{m.trusted ? '<span class="badge ok">Autorizado</span>' : '<span class="badge warn">Requiere permiso</span>'}}
          <div class="muted" style="margin-top:4px;">${{m.server_name}} · ${{m.base_url}} · Coste $0.00</div>
        </div>
        <button class="btn ${{m.active ? 'sec' : ''}}" onclick="approveLocal('${{m.spec}}', '${{m.base_url}}', '${{m.role}}', ${{m.trusted}})">
          ${{m.active ? 'En uso (por defecto)' : (m.trusted ? 'Usar por defecto' : 'Permitir y usar por defecto')}}
        </button>
      </div>
    `).join('');
  }} catch (e) {{ box.textContent = e.message; }}
}}

async function approveLocal(spec, baseUrl, role, trusted) {{
  if (!trusted && !confirm(`¿Autorizas a Freefall a enviar capturas de pantalla locales a ${{spec}} (${{baseUrl}})? Coste: $0.00.`)) return;
  await api('/api/local/approve', {{ method: 'POST', body: {{ spec, base_url: baseUrl, role, set_default: true }} }});
  await scanLocal();
  await pollState();
}}

async function setStt(spec) {{
  await api('/api/config/stt', {{ method: 'POST', body: {{ stt: spec }} }});
  pollState();
}}

async function loadUsage() {{
  const win = document.getElementById('windowSel').value;
  const r = await api('/api/usage?window=' + encodeURIComponent(win));
  const s = r.summary;
  document.getElementById('totCost').textContent = '$' + s.cost_usd.toFixed(4);
  document.getElementById('totUnpriced').textContent = s.unpriced_calls ? `+ ${{s.unpriced_tokens.toLocaleString()}} tok sin tarifa` : 'Todo tarifado';
  document.getElementById('totTokens').textContent = s.total_tokens.toLocaleString();
  document.getElementById('totInOut').textContent = `${{s.input_tokens.toLocaleString()}} in · ${{s.output_tokens.toLocaleString()}} out`;
  document.getElementById('totCalls').textContent = s.calls.toLocaleString();
  document.getElementById('totAudio').textContent = `${{s.audio_seconds.toFixed(1)}} s audio`;

  const tb = document.getElementById('usageRows');
  tb.innerHTML = r.by_model.map(m => `
    <tr>
      <td><strong>${{m.model}}</strong><br><span class="muted">${{m.pricing_source === 'local' ? 'Local ($0.00)' : m.pricing_source}}</span></td>
      <td class="num">${{m.calls}}</td>
      <td class="num">${{m.input_tokens.toLocaleString()}}</td>
      <td class="num">${{m.output_tokens.toLocaleString()}}</td>
      <td class="num"><strong>${{m.cost_usd === null ? 'Tarifa no definida' : '$' + m.cost_usd.toFixed(4)}}</strong></td>
      <td>
        <button class="btn sec" style="padding:5px 9px; font-size:12px;" onclick="prefillModel('${{m.model}}')">Tope / Tarifa</button>
      </td>
    </tr>
  `).join('') || '<tr><td colspan="6" class="muted">Sin registros en esta ventana todavía.</td></tr>';

  document.getElementById('budgetsList').innerHTML = r.budgets.map(b => {{
    const pct = b.limit_usd > 0 ? Math.min(100, Math.round(b.spent_usd * 100 / b.limit_usd))
      : Math.min(100, Math.round(b.tokens_used * 100 / Math.max(1, b.token_limit)));
    const txt = b.limit_usd > 0 ? `$${{b.spent_usd.toFixed(4)}} / $${{b.limit_usd.toFixed(2)}}` : `${{b.tokens_used.toLocaleString()}} / ${{b.token_limit.toLocaleString()}} tok`;
    return `<div style="margin-bottom:10px;"><div style="display:flex;justify-content:space-between;font-size:13px;"><strong>${{b.scope}} (${{b.window}})</strong><span>${{txt}}</span></div><div class="bar-wrap"><div class="bar ${{b.exceeded ? 'danger' : ''}}" style="width:${{pct}}%"></div></div></div>`;
  }}).join('');
}}

function prefillModel(m) {{
  document.getElementById('limScope').value = m;
  document.getElementById('prModel').value = m;
}}

async function saveLimit() {{
  const scope = document.getElementById('limScope').value.trim() || 'global';
  const limit_usd = parseFloat(document.getElementById('limUsd').value || '0');
  const token_limit = parseInt(document.getElementById('limTok').value || '0', 10);
  const window = document.getElementById('limWin').value;
  const on_exceed = document.getElementById('limPol').value;
  await api('/api/budget', {{ method: 'POST', body: {{ scope, limit_usd, token_limit, window, on_exceed }} }});
  loadUsage();
}}

async function savePrice() {{
  const model = document.getElementById('prModel').value.trim();
  const input_per_1m = parseFloat(document.getElementById('prIn').value || '0');
  const output_per_1m = parseFloat(document.getElementById('prOut').value || '0');
  if (!model) return;
  await api('/api/pricing', {{ method: 'POST', body: {{ model, input_per_1m, output_per_1m }} }});
  loadUsage();
}}

function downloadReport(fmt) {{
  const win = document.getElementById('windowSel').value;
  window.location = `/api/export?format=${{fmt}}&window=${{encodeURIComponent(win)}}&token=${{encodeURIComponent(TOKEN)}}`;
}}

setInterval(pollState, 900);
setInterval(refreshScreen, 2500);
pollState();
refreshScreen();
if (location.hash === '#costs') showTab('costs', document.querySelectorAll('nav button')[2]);
if (location.hash === '#ais') showTab('ais', document.querySelectorAll('nav button')[1]);
</script>
</body>
</html>"""


def build_ui_app(ctrl: UIController, token: str, port: int) -> Starlette:
    allowed_hosts = {f"{UI_HOST}:{port}", f"localhost:{port}", UI_HOST, "localhost"}

    def _authorized(request) -> bool:
        host = (request.headers.get("host") or "").lower()
        if host not in allowed_hosts:
            return False
        origin = request.headers.get("origin")
        if origin:
            p = urlsplit(origin)
            if p.hostname not in (UI_HOST, "localhost") or p.port != port:
                return False
        presented = request.headers.get("x-freefall-token") or request.query_params.get("token") or ""
        return hmac.compare_digest(presented, token)

    async def index(request):
        # Si entra sin token en loopback directo (ej. navegando a 127.0.0.1:8767), solo
        # sirve la página si el token coincide (se abre automáticamente con ?token=).
        if not _authorized(request):
            return HTMLResponse(
                "<h3>Acceso protegido</h3><p>Abre Freefall con <code>freefall ui</code> o desde tu acceso directo <code>freefall://</code>.</p>",
                status_code=403,
            )
        return HTMLResponse(_render_html(token))

    async def get_state(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        return JSONResponse(
            {
                "provider": ctrl.cfg.provider,
                "stt": ctrl.cfg.stt,
                "status": ctrl.status,
                "busy": ctrl.busy,
                "logs": ctrl.logs[-80:],
                "pending_confirm": ctrl.pending_confirm,
                "last_result": ctrl.last_result,
            }
        )

    async def get_screen(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        return JSONResponse(ctrl.snapshot_b64())

    async def post_run(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        body = await request.json()
        try:
            res = await ctrl.start_task(str(body.get("text") or ""), mode=str(body.get("mode") or "dry-run"))
            return JSONResponse(res)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def post_stop(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        ctrl.stop_all()
        return JSONResponse({"stopped": True})

    async def post_confirm(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        body = await request.json()
        ok = ctrl.resolve_confirm(str(body.get("id") or ""), bool(body.get("approved")))
        return JSONResponse({"ok": ok})

    async def post_mic_start(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        try:
            ctrl.start_mic()
            return JSONResponse({"recording": True})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def post_mic_stop(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        try:
            text = await ctrl.stop_mic_and_transcribe()
            return JSONResponse({"text": text})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def get_local_scan(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        rep = await discover_local(ctrl.reload_cfg())
        models = [
            {
                "spec": m.spec,
                "server_name": m.server_name,
                "base_url": m.base_url,
                "role": m.role,
                "vision": m.vision,
                "loaded": m.loaded,
                "trusted": m.trusted,
                "active": m.spec == ctrl.cfg.provider,
            }
            for m in rep.planners()
        ]
        return JSONResponse({"models": models})

    async def post_local_approve(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        body = await request.json()
        spec = str(body.get("spec") or "")
        base_url = str(body.get("base_url") or "")
        role = str(body.get("role") or "planner")
        if not spec or not base_url:
            return JSONResponse({"error": "spec y base_url requeridos"}, status_code=400)
        TrustedLocalStore.in_data_dir(ctrl.cfg.data_dir).approve(spec, base_url, role)
        if body.get("set_default"):
            vendor, _ = split_spec(spec)
            key = "stt" if role == "stt" else ("decider" if role == "decider" else "provider")
            save_user_config({key: spec, "base_urls": {vendor: base_url}})
            ctrl.reload_cfg()
        ctrl.log(f"IA local autorizada: {spec}")
        return JSONResponse({"ok": True})

    async def post_stt(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        body = await request.json()
        stt = str(body.get("stt") or "").strip()
        if not stt:
            return JSONResponse({"error": "stt vacío"}, status_code=400)
        save_user_config({"stt": stt})
        ctrl.reload_cfg()
        return JSONResponse({"ok": True, "stt": stt})

    async def get_usage(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        win = request.query_params.get("window", "monthly")
        return JSONResponse(build_report(ctrl.usage_store, ctrl.reload_cfg(), window=win))

    async def post_budget(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        body = await request.json()
        scope = str(body.get("scope") or "global").strip()
        limit_usd = float(body.get("limit_usd") or 0.0)
        token_limit = int(body.get("token_limit") or 0)
        win = str(body.get("window") or "monthly")
        pol = str(body.get("on_exceed") or "stop")
        if scope.lower() == "global":
            save_user_config(
                {
                    "global_limit_usd": limit_usd,
                    "global_token_limit": token_limit,
                    "budget_window": win,
                    "budget_on_exceed": pol,
                }
            )
        else:
            save_user_config(
                {
                    "limits": {
                        scope: {
                            "limit_usd": limit_usd,
                            "token_limit": token_limit,
                            "window": win,
                            "on_exceed": pol,
                        }
                    }
                }
            )
        ctrl.reload_cfg()
        return JSONResponse({"ok": True})

    async def post_pricing(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        body = await request.json()
        model = str(body.get("model") or "").strip()
        inp = float(body.get("input_per_1m") or 0.0)
        out = float(body.get("output_per_1m") or 0.0)
        save_user_config({"pricing": {model: {"input_per_1m": inp, "output_per_1m": out}}})
        ctrl.reload_cfg()
        return JSONResponse({"ok": True})

    async def get_export(request):
        if not _authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=403)
        fmt = request.query_params.get("format", "html")
        win = request.query_params.get("window", "all")
        if fmt not in ("csv", "json", "html"):
            return JSONResponse({"error": "formato no válido"}, status_code=400)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / f"freefall-reporte.{fmt}"
            fn = {"csv": export_csv, "json": export_json, "html": export_html}[fmt]
            fn(ctrl.usage_store, p, ctrl.reload_cfg(), window=win)
            data = p.read_bytes()
        mime = {"csv": "text/csv; charset=utf-8", "json": "application/json", "html": "text/html; charset=utf-8"}[fmt]
        return Response(
            data,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="freefall-reporte-{win}.{fmt}"'},
        )

    return Starlette(
        routes=[
            Route("/", index),
            Route("/api/state", get_state),
            Route("/api/screen", get_screen),
            Route("/api/run", post_run, methods=["POST"]),
            Route("/api/stop", post_stop, methods=["POST"]),
            Route("/api/confirm", post_confirm, methods=["POST"]),
            Route("/api/mic/start", post_mic_start, methods=["POST"]),
            Route("/api/mic/stop", post_mic_stop, methods=["POST"]),
            Route("/api/local/scan", get_local_scan),
            Route("/api/local/approve", post_local_approve, methods=["POST"]),
            Route("/api/config/stt", post_stt, methods=["POST"]),
            Route("/api/usage", get_usage),
            Route("/api/budget", post_budget, methods=["POST"]),
            Route("/api/pricing", post_pricing, methods=["POST"]),
            Route("/api/export", get_export),
        ]
    )


def _hash_for_uri(uri: str | None) -> str:
    if not uri:
        return ""
    part = uri.removeprefix("freefall://").strip("/").lower()
    if part in ("costs", "usage", "topes"):
        return "#costs"
    if part in ("ais", "local", "setup"):
        return "#ais"
    return ""


def launch_ui(cfg_path: str | None = None, *, port: int = UI_PORT, uri: str | None = None, open_browser: bool = True) -> None:
    cfg = load_config(cfg_path)
    ep = _endpoint_file(cfg)
    frag = _hash_for_uri(uri)
    # Si ya hay una UI escuchando, reutilizarla y abrir su pestaña directamente.
    if ep.is_file():
        try:
            info = json.loads(ep.read_text(encoding="utf-8"))
            import socket

            with socket.socket() as s:
                s.settimeout(0.3)
                if s.connect_ex((UI_HOST, int(info["port"]))) == 0:
                    url = f"http://{UI_HOST}:{info['port']}/?token={info['token']}{frag}"
                    if open_browser:
                        webbrowser.open(url)
                    print(f"Freefall UI ya está abierta en: http://{UI_HOST}:{info['port']}/")
                    return
        except Exception:
            pass

    token = secrets.token_urlsafe(24)
    ctrl = UIController(cfg_path)
    app = build_ui_app(ctrl, token, port)
    ep.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    ep.write_text(json.dumps({"port": port, "token": token}), encoding="utf-8")

    url = f"http://{UI_HOST}:{port}/?token={token}{frag}"
    print(f"Freefall {__version__} UI escuchando en http://{UI_HOST}:{port}/")
    if open_browser:
        webbrowser.open(url)
    try:
        uvicorn.run(app, host=UI_HOST, port=port, log_level="warning")
    finally:
        ep.unlink(missing_ok=True)
        ctrl.close()