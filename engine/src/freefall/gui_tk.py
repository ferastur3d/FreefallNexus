"""Interfaz de escritorio Freefall (CustomTkinter):
- Indicador animado "IA : pensando..." + desplegable de proceso interno.
- Filas clicables completas + botón "+ Agregar todos" en listas, catálogo y asistente.
- Registro persistente de fallos por modelo (temporal por cuota/red vs permanente).
- Listas de ejecución por función: Chat, Audio/Voz, Imagen, Vídeo + listas personalizadas.
- API keys seguras (ACTIVADA sin mostrar clave ni asteriscos, Editar/Borrar) y memoria de libertades.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from io import BytesIO
from pathlib import Path
from typing import Any

import customtkinter as ctk
from PIL import Image, ImageTk

from . import __version__, instant
from .act.backend import make_input_backend
from .act.executor import ExecResult, Executor
from .act.focus_win import focused_element_win
from .app_notes import AppNotes
from .audio.local_speech import problem as stt_problem
from .audio.stt import make_stt
from .audio.utterance import clean_transcript, heard_speech
from .brain import Brain, BrainConfig
from .brain.loop import RunResult
from .browser import InternalBrowser
from .budget import BudgetGuard
from .capture.backends import make_backend
from .capture.capturer import Capturer
from .capture.displays import cursor_position, list_displays, pick_display
from .capture.gate import ChangeGate
from .capture.ring import FrameRing
from .clock import ActionTiming, SessionClock
from .commands import Command, parse_line
from .config import Config, load_config, save_user_config, split_spec
from .decide import get_decider
from .discovery import DiscoveredModel, TrustedLocalStore, discover_local
from .export import build_report, export_csv, export_html, export_json
from .model_catalog import (
    ModelHealthStore,
    ModelInfo,
    SavedModelsStore,
    fetch_provider_models,
    refresh_all_models,
)
from .permissions import PermissionStore, app_bucket, get_foreground_window, restore_foreground_window
from .pricing import is_local_spec, resolve_price
from .providers import get_provider
from .providers._http import aclose_all
from .providers.base import Message
from .safety import KillSwitch, SafetyGate, Verdict
from .safety.gate import has_line_break, is_focus_key
from .tasks import TaskStore
from .types import Frame
from .usage import UsageStore

CLOUD_PROVIDERS = [
    ("gemini", "Google Gemini", "GEMINI_API_KEY", "gemini:gemini-3.1-flash-lite", "https://aistudio.google.com/apikey", 0.25, 1.50),
    ("openrouter", "OpenRouter", "OPENROUTER_API_KEY", "openrouter:google/gemini-3.1-flash-lite", "https://openrouter.ai/keys", 0.25, 1.50),
    ("openai", "OpenAI", "OPENAI_API_KEY", "openai:gpt-6-luna", "https://platform.openai.com/api-keys", 0.10, 0.50),
    ("anthropic", "Anthropic (Claude)", "ANTHROPIC_API_KEY", "anthropic:claude-haiku-5-5", "https://console.anthropic.com/settings/keys", 1.00, 5.00),
    ("deepseek", "DeepSeek", "DEEPSEEK_API_KEY", "deepseek:deepseek-flash", "https://platform.deepseek.com/api_keys", 0.14, 0.28),
    ("vercel", "Vercel AI Gateway", "AI_GATEWAY_API_KEY", "vercel:google/gemini-3.1-flash-lite", "https://vercel.com/ai-gateway", 0.25, 1.50),
]


def keys_env_path(cfg: Config) -> Path:
    return Path(cfg.data_dir).expanduser() / "keys.env"


def load_saved_keys(cfg: Config) -> None:
    p = keys_env_path(cfg)
    if not p.is_file():
        return
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip()
            if k and v and k not in os.environ:
                os.environ[k] = v
    except OSError:
        pass


def save_api_key(cfg: Config, env_name: str, value: str) -> None:
    p = keys_env_path(cfg)
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    current: dict[str, str] = {}
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, _, v = line.partition("=")
                current[k.strip()] = v.strip()
    val = value.strip()
    if val:
        current[env_name] = val
        os.environ[env_name] = val
    else:
        current.pop(env_name, None)
        os.environ.pop(env_name, None)
    lines = [f"{k}={v}" for k, v in sorted(current.items())]
    p.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def onboarded_flag(cfg: Config) -> Path:
    return Path(cfg.data_dir).expanduser() / "onboarded.json"


def _bind_row_click(row: ctk.CTkFrame, callback, *labels: ctk.CTkLabel) -> None:
    """Hace que toda la fila (tarjeta y textos) sea clicable como un enlace."""
    for w in (row, getattr(row, "_canvas", None), *labels, *(getattr(l, "_label", None) for l in labels)):
        if w is not None:
            try:
                w.configure(cursor="hand2")
                w.bind("<Button-1>", lambda _e, cb=callback: cb())
            except Exception:
                pass


class DesktopBrain(Brain):
    def __init__(self, *args, perm_store: PermissionStore | None = None, safety_level: str = "fluid", note_task_id: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._win_focus: dict | None = None
        if note_task_id is not None:
            self.note_task_id = note_task_id
        self.perm_store = perm_store
        self.safety_level = safety_level
        self._confirm_count = 0
        self._max_confirms_per_task = 3

    def client_focus(self) -> dict | None:
        return self._win_focus

    async def _finalize(self, cmd: Command, assessed: Verdict) -> Verdict:
        if assessed.action == "confirm":
            if self.safety_level == "auto":
                return await super()._finalize(cmd, Verdict("allow", "modo autónomo"))

            _, win_title = await asyncio.to_thread(get_foreground_window)

            # 1. Libertad recordada ("Permitir siempre" global o para esta aplicación)
            if self.perm_store and self.perm_store.is_allowed(win_title, "all"):
                return await super()._finalize(cmd, Verdict("allow", f"permitido siempre en {app_bucket(win_title)}"))

            # 2. En modo Fluido, no interrumpir por clic/scroll/abrir/escribir normal solo porque
            #    la frase de la tarea mencione palabras como "manda" o "envía".
            if self.safety_level == "fluid":
                if cmd.verb in ("click", "double", "drag", "scroll", "open", "move") and assessed.reason.startswith("risk "):
                    if not self.gate.floor(cmd):
                        return await super()._finalize(cmd, Verdict("allow", "fluido: navegación/clic"))
                if cmd.verb in ("type", "el_type") and not has_line_break(cmd.args.get("text", "")):
                    if assessed.reason == "the focused element is unknown" or assessed.reason.startswith("risk "):
                        return await super()._finalize(cmd, Verdict("allow", "fluido: escritura simple"))

            # 3. Intentar identificar el foco real en Windows si seguía desconocido
            if assessed.reason == "the focused element is unknown":
                el = await asyncio.to_thread(focused_element_win) if sys.platform == "win32" else None
                if el is not None:
                    self._win_focus = el
                    if el.get("role") in ("AXTextField", "AXSearchField", "AXTextArea", "AXComboBox"):
                        if not self.gate.floor(cmd, "", [el]):
                            context = f"Task: {self.task}\nRecent: {'; '.join(self.confirmed[-4:])}"
                            assessed = await self.gate.assess(cmd, self.ring.newest(), context, targets=[el])

                if assessed.action == "confirm" and assessed.reason == "the focused element is unknown" and self.perm_store:
                    if cmd.verb in ("type", "el_type") and not has_line_break(cmd.args.get("text", "")):
                        if self.perm_store.is_allowed(win_title, "type"):
                            return await super()._finalize(cmd, Verdict("allow", f"permitido en {app_bucket(win_title)}"))
                    elif is_focus_key(cmd) and self.perm_store.is_allowed(win_title, "enter"):
                        return await super()._finalize(cmd, Verdict("allow", f"permitido en {app_bucket(win_title)}"))

        if assessed.action == "confirm" and self.gate.live:
            self._confirm_count += 1
            if self._confirm_count > self._max_confirms_per_task:
                return Verdict("deny", "demasiadas confirmaciones seguidas en la misma tarea")

        return await super()._finalize(cmd, assessed)


class BrowserExecutor:
    def __init__(self, browser: InternalBrowser, clock: SessionClock, killswitch: KillSwitch):
        self.browser = browser
        self.clock = clock
        self.killswitch = killswitch
        from .act.events import HeldState

        self.held = HeldState()

    async def execute(self, cmd: Command, frame: Frame | None) -> ExecResult:
        res = ExecResult(cmd)
        v, a = cmd.verb, cmd.args
        try:
            if v == "open":
                await self.browser.goto(a["text"])
            elif v in ("click", "double"):
                cnt = 2 if v == "double" else a.get("count", 1)
                await self.browser.click_xy(a["x"], a["y"], button=a.get("button", "left"), count=cnt)
            elif v == "scroll":
                await self.browser.scroll_xy(a["x"], a["y"], a["dx"], a["dy"])
            elif v == "type":
                await self.browser.type_text(a["text"])
            elif v == "press":
                await self.browser.press_combo(a["keys"])
            elif v in ("el_press", "el_focus"):
                await self.browser.click_el(a["el"])
            elif v == "el_type":
                await self.browser.fill_el(a["el"], a["text"])
            elif v == "wait":
                await asyncio.sleep(a["ms"] / 1000.0)
            res.posted_t = self.clock.now()
            res.injected = True
        except Exception as exc:
            res.error = str(exc)[:200]
        return res

    def release_all(self):
        return []


class FreefallDesktopApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        self.title(f"Freefall {__version__} — Asistente IA Visual")
        self.geometry("1240x800")
        self.minsize(980, 660)

        self.cfg = load_config()
        load_saved_keys(self.cfg)
        self.clock = SessionClock()
        self.session_id = "tk_" + secrets.token_hex(6)
        self.usage_store = UsageStore.in_data_dir(self.cfg)
        self.perm_store = PermissionStore.in_data_dir(self.cfg.data_dir)
        # Cerrar tareas viejas que quedaran 'active' de sesiones anteriores cerradas de golpe
        _old_tasks = TaskStore(Path(self.cfg.data_dir) / "tasks.sqlite")
        try:
            for _t in _old_tasks.list(status="active"):
                _old_tasks.done(_t.id)
        finally:
            _old_tasks.close()
        self.catalog_store = SavedModelsStore.in_data_dir(self.cfg.data_dir)
        self.health_store = ModelHealthStore.in_data_dir(self.cfg.data_dir)
        self.saved_models: list[ModelInfo] = self.catalog_store.load_all()
        self.ring = FrameRing(self.cfg.ring_size)
        self.capturer: Capturer | None = None
        self.browser = InternalBrowser(self.cfg)
        self.discovered_local: list[DiscoveredModel] = []

        self.busy = False
        self._thinking_start: float | None = None
        self._thinking_model: str = ""
        self._thinking_dots = 0
        self._internal_visible = False
        self._internal_count = 0
        self._ai_subtab = "lists"
        self._cat_filter = "all"

        self.killswitch: KillSwitch | None = None
        self.current_task: asyncio.Task | None = None
        self._mic_stream = None
        self._mic_buf = bytearray()
        self._mic_recording = False
        self._mini_mode = False
        self._preview_photo = None
        self._browser_photo = None

        self._loop = asyncio.new_event_loop()
        self._loop_thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._loop_thread.start()

        self._build_layout()
        self._start_capturer()
        self._refresh_usage_ui()
        self._poll_previews()

        if not onboarded_flag(self.cfg).is_file():
            self.after(300, self.open_onboarding)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _run_coro(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    # ------------------------------------------------------- Listas de ejecución
    def _chain_for(self, kind: str) -> list[str]:
        if kind == "chat":
            c = list(self.cfg.provider_chain or [])
            if not c:
                c = [self.cfg.provider]
            elif self.cfg.provider and self.cfg.provider not in c:
                c.insert(0, self.cfg.provider)
            return [x for x in c if x]
        if kind == "voice":
            c = list(self.cfg.voice_chain or [])
            if not c and self.cfg.stt:
                c = [self.cfg.stt]
            return [x for x in c if x]
        if kind == "image":
            c = list(self.cfg.image_chain or [])
            if not c and self.cfg.image_model:
                c = [self.cfg.image_model]
            return [x for x in c if x]
        if kind == "video":
            c = list(self.cfg.video_chain or [])
            if not c and self.cfg.video_model:
                c = [self.cfg.video_model]
            return [x for x in c if x]
        return [x for x in (self.cfg.custom_chains or {}).get(kind, []) if x]

    def _save_chain_for(self, kind: str, items: list[str]) -> None:
        clean = list(dict.fromkeys(x.strip() for x in items if x.strip()))
        if kind == "chat":
            updates: dict[str, Any] = {"provider_chain": clean}
            if clean:
                updates["provider"] = clean[0]
            save_user_config(updates)
        elif kind == "voice":
            updates = {"voice_chain": clean}
            if clean:
                if "live" in clean[0] or "realtime" in clean[0]:
                    updates["live_provider"] = clean[0]
                else:
                    updates["stt"] = clean[0]
            save_user_config(updates)
        elif kind == "image":
            save_user_config({"image_chain": clean, "image_model": clean[0] if clean else ""})
        elif kind == "video":
            save_user_config({"video_chain": clean, "video_model": clean[0] if clean else ""})
        else:
            custom = dict(self.cfg.custom_chains or {})
            custom[kind] = clean
            save_user_config({"custom_chains": custom})
        self.cfg = load_config()
        self.model_badge.configure(text=f"1ª IA: {self.cfg.provider}")
        self._refresh_chat_list_selector()

    def _all_list_keys(self) -> list[tuple[str, str]]:
        base = [
            ("chat", "💬 Chat y Control"),
            ("voice", "🎙️ Audio / Voz"),
            ("image", "🖼️ Imagen"),
            ("video", "🎬 Vídeo"),
        ]
        for cname in (self.cfg.custom_chains or {}):
            base.append((cname, f"⚡ {cname}"))
        return base

    def _health_badge(self, spec: str) -> str:
        st = self.health_store.get(spec)
        if not st:
            return ""
        if st.get("status") == "ok":
            return " [✓ OK]"
        if st.get("temporary"):
            left = max(0, int(float(st.get("cooldown_until") or 0) - time.time()))
            return f" [⏳ Cuota/Red {left}s]" if left > 0 else " [⏳ Fallo temporal previo]"
        return f" [⛔ Fallo: {str(st.get('reason') or '')[:28]}]"

    # ------------------------------------------------------- Layout principal
    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = ctk.CTkFrame(self, width=230, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_rowconfigure(7, weight=1)

        ctk.CTkLabel(self.sidebar, text="Freefall", font=ctk.CTkFont(size=22, weight="bold")).grid(
            row=0, column=0, padx=20, pady=(20, 4), sticky="w"
        )
        self.model_badge = ctk.CTkLabel(
            self.sidebar, text=f"1ª IA: {self.cfg.provider}", text_color="#60a5fa", wraplength=190, justify="left"
        )
        self.model_badge.grid(row=1, column=0, padx=20, pady=(0, 16), sticky="w")

        self.nav_btns: dict[str, ctk.CTkButton] = {}
        for idx, (key, label) in enumerate(
            [
                ("chat", "💬 Chat y Resultados"),
                ("browser", "🌐 Navegador Web IA"),
                ("settings", "🤖 IAs y Configuración"),
                ("costs", "📊 Consumo y Topes"),
                ("utils", "🛠️ Libertades y Control"),
            ],
            start=2,
        ):
            b = ctk.CTkButton(
                self.sidebar,
                text=label,
                anchor="w",
                fg_color="transparent",
                hover_color="#1e293b",
                command=lambda k=key: self.show_view(k),
            )
            b.grid(row=idx, column=0, padx=12, pady=4, sticky="ew")
            self.nav_btns[key] = b

        self.mini_btn = ctk.CTkButton(
            self.sidebar, text="🗗 Modo Mini Flotante", fg_color="#1e293b", command=self.toggle_mini_mode
        )
        self.mini_btn.grid(row=8, column=0, padx=14, pady=5, sticky="ew")

        self.wizard_btn = ctk.CTkButton(
            self.sidebar, text="🧭 Asistente Inicial", fg_color="#1e293b", command=self.open_onboarding
        )
        self.wizard_btn.grid(row=9, column=0, padx=14, pady=5, sticky="ew")

        self.stop_btn = ctk.CTkButton(
            self.sidebar, text="⛔ PARAR (Esc ×2)", fg_color="#dc2626", hover_color="#b91c1c", command=self.stop_all
        )
        self.stop_btn.grid(row=10, column=0, padx=14, pady=(6, 18), sticky="ew")

        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.grid(row=0, column=1, sticky="nsew", padx=16, pady=16)
        self.container.grid_rowconfigure(0, weight=1)
        self.container.grid_columnconfigure(0, weight=1)

        self.views: dict[str, ctk.CTkFrame] = {}
        self._build_chat_view()
        self._build_browser_view()
        self._build_settings_view()
        self._build_costs_view()
        self._build_utils_view()
        self.show_view("chat")

    def show_view(self, name: str) -> None:
        for k, f in self.views.items():
            if k == name:
                f.grid(row=0, column=0, sticky="nsew")
                self.nav_btns[k].configure(fg_color="#1d4ed8")
            else:
                f.grid_forget()
                self.nav_btns[k].configure(fg_color="transparent")
        if name == "costs":
            self._refresh_usage_ui()
        elif name == "settings":
            self.refresh_ais_panel()
        elif name == "utils":
            self._refresh_utils_view()

    # ------------------------------------------------------- Vista 1: Chat + Desplegable interno
    def _build_chat_view(self) -> None:
        f = ctk.CTkFrame(self.container, fg_color="transparent")
        f.grid_columnconfigure(0, weight=3)
        f.grid_columnconfigure(1, weight=2)
        f.grid_rowconfigure(0, weight=1)
        self.views["chat"] = f

        left = ctk.CTkFrame(f)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)

        top = ctk.CTkFrame(left, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        ctk.CTkLabel(top, text="Chat y Resultados", font=ctk.CTkFont(size=17, weight="bold")).pack(side="left")
        self.chat_list_menu = ctk.CTkOptionMenu(top, values=["chat"], width=170)
        self.chat_list_menu.pack(side="right", padx=(8, 0))
        ctk.CTkLabel(top, text="Lista:", text_color="#94a3b8").pack(side="right")
        self.status_lbl = ctk.CTkLabel(top, text="● Listo", text_color="#10b981")
        self.status_lbl.pack(side="right", padx=12)

        self.chat_box = ctk.CTkTextbox(left, wrap="word", font=ctk.CTkFont(size=13))
        self.chat_box.grid(row=1, column=0, sticky="nsew", padx=14, pady=6)
        self.chat_box.tag_config("thinking", foreground="#94a3b8")
        self.chat_box.tag_config("user", foreground="#60a5fa")
        self.chat_box.tag_config("err", foreground="#f87171")
        self.chat_box.configure(state="disabled")
        self._chat_append("IA", "Hola. Pídeme lo que necesites o pulsa Hablar. Si una IA falla o se queda sin cuota, pasaré a la siguiente.")

        self.internal_toggle_btn = ctk.CTkButton(
            left,
            text="▶ Ver proceso interno (0 eventos)",
            anchor="w",
            height=28,
            fg_color="#0f172a",
            hover_color="#1e293b",
            font=ctk.CTkFont(size=12),
            command=self._toggle_internal_log,
        )
        self.internal_toggle_btn.grid(row=2, column=0, sticky="ew", padx=14, pady=(2, 4))

        self.internal_box = ctk.CTkTextbox(left, height=130, font=ctk.CTkFont(family="Consolas", size=11), fg_color="#020617")
        self.internal_box.configure(state="disabled")

        mode_row = ctk.CTkFrame(left, fg_color="transparent")
        mode_row.grid(row=4, column=0, sticky="ew", padx=14, pady=(4, 4))
        mode_row.grid_columnconfigure(0, weight=1)
        self.mode_var = ctk.StringVar(value="dry-run")
        ctk.CTkSegmentedButton(
            mode_row,
            values=["dry-run (Ensayo)", "drive (Control directo)", "browser (Navegador interno)"],
            command=self._on_mode_change,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.safety_menu = ctk.CTkOptionMenu(
            mode_row,
            values=["Fluido (pocos avisos)", "Estricto", "Autónomo (sin avisos)"],
            width=185,
            command=self._on_safety_change,
        )
        self.safety_menu.set(
            {"fluid": "Fluido (pocos avisos)", "strict": "Estricto", "auto": "Autónomo (sin avisos)"}.get(
                self.cfg.safety_level, "Fluido (pocos avisos)"
            )
        )
        self.safety_menu.grid(row=0, column=1)

        inp_row = ctk.CTkFrame(left, fg_color="transparent")
        inp_row.grid(row=5, column=0, sticky="ew", padx=14, pady=(6, 14))
        inp_row.grid_columnconfigure(0, weight=1)
        self.prompt_entry = ctk.CTkEntry(inp_row, placeholder_text="Escribe tu orden aquí...")
        self.prompt_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.prompt_entry.bind("<Return>", lambda _e: self.send_prompt())
        self.send_btn = ctk.CTkButton(inp_row, text="Enviar", width=90, command=self.send_prompt)
        self.send_btn.grid(row=0, column=1, padx=(0, 6))
        self.mic_btn = ctk.CTkButton(inp_row, text="🎙️ Hablar", width=100, fg_color="#334155", command=self.toggle_mic)
        self.mic_btn.grid(row=0, column=2)

        right = ctk.CTkFrame(f)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(right, text="Vista de pantalla (en vivo)", font=ctk.CTkFont(size=15, weight="bold")).grid(
            row=0, column=0, padx=14, pady=(12, 6), sticky="w"
        )
        self.screen_label = tk.Label(right, bg="#020617", text="Capturando...", fg="#64748b")
        self.screen_label.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        self._refresh_chat_list_selector()

    def _refresh_chat_list_selector(self) -> None:
        keys = [k for k, _ in self._all_list_keys() if k != "voice"]
        cur = self.chat_list_menu.get()
        self.chat_list_menu.configure(values=keys)
        if cur not in keys:
            self.chat_list_menu.set("chat")

    def _toggle_internal_log(self) -> None:
        self._internal_visible = not self._internal_visible
        if self._internal_visible:
            self.internal_box.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 6))
            self.internal_toggle_btn.configure(text=f"▼ Ocultar proceso interno ({self._internal_count} eventos)")
        else:
            self.internal_box.grid_forget()
            self.internal_toggle_btn.configure(text=f"▶ Ver proceso interno ({self._internal_count} eventos)")

    def _internal_log(self, msg: str) -> None:
        line = f"[{self.clock.now():6.1f}s] {msg}\n"

        def _do():
            self._internal_count += 1
            self.internal_box.configure(state="normal")
            self.internal_box.insert("end", line)
            self.internal_box.see("end")
            self.internal_box.configure(state="disabled")
            prefix = "▼ Ocultar proceso interno" if self._internal_visible else "▶ Ver proceso interno"
            self.internal_toggle_btn.configure(text=f"{prefix} ({self._internal_count} eventos)")

        self.after(0, _do)

    def _chat_append(self, who: str, text: str, tag: str | None = None) -> None:
        def _do():
            self.chat_box.configure(state="normal")
            self.chat_box.insert("end", f"{who} : {text}\n\n", tag)
            self.chat_box.see("end")
            self.chat_box.configure(state="disabled")

        self.after(0, _do)

    def _set_thinking_line(self, active: bool, model: str = "") -> None:
        def _do():
            self.chat_box.configure(state="normal")
            ranges = self.chat_box.tag_ranges("thinking")
            if ranges:
                self.chat_box.delete(ranges[0], ranges[1])
            if active:
                dots = "." * ((self._thinking_dots % 3) + 1)
                elapsed = int(time.monotonic() - (self._thinking_start or time.monotonic()))
                txt = f"IA : pensando{dots} ({elapsed}s · {model})\n\n"
                self.chat_box.insert("end", txt, "thinking")
                self.chat_box.see("end")
            self.chat_box.configure(state="disabled")

        self.after(0, _do)

    def _tick_thinking(self) -> None:
        if not self.busy:
            return
        self._thinking_dots += 1
        self._set_thinking_line(True, self._thinking_model)
        self.after(550, self._tick_thinking)

    def _on_mode_change(self, val: str) -> None:
        self.mode_var.set(val.split(" ", 1)[0])

    def _on_safety_change(self, val: str) -> None:
        level = "auto" if val.startswith("Autónomo") else ("strict" if val.startswith("Estricto") else "fluid")
        save_user_config({"safety_level": level})
        self.cfg = load_config()

    # ------------------------------------------------------- Vista 2: Navegador Web IA
    def _build_browser_view(self) -> None:
        f = ctk.CTkFrame(self.container, fg_color="transparent")
        f.grid_rowconfigure(1, weight=1)
        f.grid_columnconfigure(0, weight=3)
        f.grid_columnconfigure(1, weight=1)
        self.views["browser"] = f

        bar = ctk.CTkFrame(f)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        bar.grid_columnconfigure(3, weight=1)
        ctk.CTkButton(bar, text="◀", width=36, command=lambda: self._run_coro(self.browser.back())).grid(row=0, column=0, padx=4, pady=8)
        ctk.CTkButton(bar, text="▶", width=36, command=lambda: self._run_coro(self.browser.forward())).grid(row=0, column=1, padx=4, pady=8)
        ctk.CTkButton(bar, text="↻", width=36, command=lambda: self._run_coro(self.browser.reload())).grid(row=0, column=2, padx=4, pady=8)
        self.url_entry = ctk.CTkEntry(bar, placeholder_text="https://...")
        self.url_entry.insert(0, "https://www.google.com")
        self.url_entry.grid(row=0, column=3, sticky="ew", padx=8, pady=8)
        self.url_entry.bind("<Return>", lambda _e: self.browser_go())
        ctk.CTkButton(bar, text="Ir", width=64, command=self.browser_go).grid(row=0, column=4, padx=(0, 8), pady=8)
        ctk.CTkButton(bar, text="Usar con IA", fg_color="#10b981", text_color="#052e16", command=self.ask_ai_about_browser).grid(
            row=0, column=5, padx=(0, 8), pady=8
        )

        web_wrap = ctk.CTkFrame(f)
        web_wrap.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        web_wrap.grid_rowconfigure(0, weight=1)
        web_wrap.grid_columnconfigure(0, weight=1)
        self.browser_canvas = tk.Label(web_wrap, bg="#020617", fg="#94a3b8", text="Pulsa 'Ir' para abrir el navegador interno (Microsoft Edge).")
        self.browser_canvas.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        self.browser_canvas.bind("<Button-1>", self._on_browser_click)

        dom_wrap = ctk.CTkFrame(f)
        dom_wrap.grid(row=1, column=1, sticky="nsew")
        dom_wrap.grid_rowconfigure(1, weight=1)
        dom_wrap.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(dom_wrap, text="Formularios y controles", font=ctk.CTkFont(size=14, weight="bold")).grid(
            row=0, column=0, padx=10, pady=(10, 4), sticky="w"
        )
        self.dom_box = ctk.CTkTextbox(dom_wrap, font=ctk.CTkFont(size=12))
        self.dom_box.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))

    def browser_go(self) -> None:
        url = self.url_entry.get().strip()
        if not url:
            return

        async def _go():
            try:
                final_url = await self.browser.goto(url)
                self.after(0, lambda: (self.url_entry.delete(0, "end"), self.url_entry.insert(0, final_url)))
                await self._refresh_browser_frame()
            except Exception as exc:
                self._chat_append("Navegador", f"Error abriendo URL: {exc}", "err")

        self._run_coro(_go())

    def _on_browser_click(self, event) -> None:
        if not self.browser.active:
            self.browser_go()
            return
        w = max(1, self.browser_canvas.winfo_width())
        h = max(1, self.browser_canvas.winfo_height())
        bx = int(event.x * self.browser.width / w)
        by = int(event.y * self.browser.height / h)

        async def _clk():
            await self.browser.click_xy(bx, by)
            await asyncio.sleep(0.2)
            await self._refresh_browser_frame()

        self._run_coro(_clk())

    def ask_ai_about_browser(self) -> None:
        self.mode_var.set("browser")
        self.show_view("chat")
        self.prompt_entry.focus()

    # ------------------------------------------------------- Vista 3: Configuración de IA
    def _build_settings_view(self) -> None:
        f = ctk.CTkFrame(self.container, fg_color="transparent")
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(2, weight=1)
        self.views["settings"] = f

        head = ctk.CTkFrame(f)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(head, text="Configuración de la IA", font=ctk.CTkFont(size=17, weight="bold")).pack(
            side="left", padx=14, pady=12
        )
        self.catalog_status_lbl = ctk.CTkLabel(head, text="", text_color="#94a3b8", font=ctk.CTkFont(size=12))
        self.catalog_status_lbl.pack(side="left", padx=8)
        self.reload_models_btn = ctk.CTkButton(
            head, text="🔄 Recargar todos los modelos", fg_color="#10b981", text_color="#052e16", command=self.reload_all_models_ui
        )
        self.reload_models_btn.pack(side="right", padx=12, pady=10)

        subnav = ctk.CTkFrame(f, fg_color="transparent")
        subnav.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkSegmentedButton(
            subnav,
            values=["1. Listas de ejecución (Chat/Voz/Img/Vid)", "2. API Keys y Tarifas", "3. Modelos guardados"],
            command=self._on_ai_subtab,
        ).pack(fill="x")

        self.settings_scroll = ctk.CTkScrollableFrame(f)
        self.settings_scroll.grid(row=2, column=0, sticky="nsew")

    def _on_ai_subtab(self, val: str) -> None:
        if val.startswith("1."):
            self._ai_subtab = "lists"
        elif val.startswith("2."):
            self._ai_subtab = "keys"
        else:
            self._ai_subtab = "catalog"
        self._render_ai_subtab()

    def reload_all_models_ui(self) -> None:
        self.reload_models_btn.configure(state="disabled", text="Cargando modelos...")

        async def _do():
            mods, errs = await refresh_all_models(load_config())
            self.saved_models = mods

            def _done():
                self.reload_models_btn.configure(state="normal", text="🔄 Recargar todos los modelos")
                self._update_catalog_status()
                self._render_ai_subtab()
                if errs:
                    self._internal_log("Errores al recargar modelos: " + ", ".join(f"{k}: {v}" for k, v in errs.items()))

            self.after(0, _done)

        self._run_coro(_do())

    def _update_catalog_status(self) -> None:
        n = len(self.saved_models)
        ts = self.catalog_store.updated_at()
        txt = f"{n} modelos guardados" + (f" ({ts})" if ts else " (pulsa Recargar para traer de tus APIs)")
        self.catalog_status_lbl.configure(text=txt)

    def refresh_ais_panel(self) -> None:
        self.cfg = load_config()
        load_saved_keys(self.cfg)
        self.saved_models = self.catalog_store.load_all()
        self._update_catalog_status()
        self._render_ai_subtab()

    def _render_ai_subtab(self) -> None:
        for w in self.settings_scroll.winfo_children():
            w.destroy()

        if self._ai_subtab == "lists":
            self._render_execution_lists()
        elif self._ai_subtab == "keys":
            self._render_keys_and_pricing()
        else:
            self._render_saved_catalog()

    def _render_execution_lists(self) -> None:
        opts = ctk.CTkFrame(self.settings_scroll)
        opts.pack(fill="x", padx=6, pady=6)
        self.auto_promote_var = tk.BooleanVar(value=self.cfg.auto_promote_provider)
        ctk.CTkCheckBox(
            opts,
            text="Si un modelo falla y otro funciona en cascada, pasarlo al 1er puesto automáticamente",
            variable=self.auto_promote_var,
            command=lambda: save_user_config({"auto_promote_provider": bool(self.auto_promote_var.get())}),
        ).pack(anchor="w", padx=12, pady=(10, 6))

        spd = ctk.CTkFrame(opts, fg_color="transparent")
        spd.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkLabel(spd, text="Velocidad:").pack(side="left", padx=(0, 8))
        ctk.CTkButton(spd, text="Modo Rápido (960px)", width=145, fg_color="#334155", command=lambda: save_user_config({"max_edge": 960, "reasoning_effort": "none"})).pack(side="left", padx=4)
        ctk.CTkButton(spd, text="Alta Nitidez (1280px)", width=145, fg_color="#334155", command=lambda: save_user_config({"max_edge": 1280, "reasoning_effort": ""})).pack(side="left", padx=4)
        ctk.CTkButton(
            spd,
            text="🧹 Limpiar fallos de modelos",
            width=185,
            fg_color="#334155",
            command=lambda: (self.health_store.clear(), self._render_ai_subtab()),
        ).pack(side="right", padx=4)

        all_specs = [m.spec for m in self.saved_models]

        for kind, title in self._all_list_keys():
            card = ctk.CTkFrame(self.settings_scroll)
            card.pack(fill="x", padx=6, pady=6)

            hdr = ctk.CTkFrame(card, fg_color="transparent")
            hdr.pack(fill="x", padx=12, pady=(10, 4))
            ctk.CTkLabel(hdr, text=title, font=ctk.CTkFont(size=15, weight="bold")).pack(side="left")
            if kind not in ("chat", "voice", "image", "video"):
                ctk.CTkButton(
                    hdr,
                    text="Eliminar lista",
                    width=105,
                    fg_color="#7f1d1d",
                    command=lambda k=kind: self._delete_custom_list(k),
                ).pack(side="right")

            chain = self._chain_for(kind)
            if not chain:
                ctk.CTkLabel(card, text="  (Lista vacía — agrega modelos abajo)", text_color="#94a3b8").pack(anchor="w", padx=12)
            for idx, spec in enumerate(chain):
                row = ctk.CTkFrame(card, fg_color="#0f172a")
                row.pack(fill="x", padx=12, pady=2)
                badge = self._health_badge(spec)
                color = "#f87171" if "⛔" in badge else ("#fbbf24" if "⏳" in badge else "#f1f5f9")
                ctk.CTkLabel(
                    row,
                    text=f"#{idx + 1}  {spec}{badge}",
                    text_color=color,
                    font=ctk.CTkFont(weight="bold" if idx == 0 else "normal"),
                ).pack(side="left", padx=10, pady=6)
                ctk.CTkButton(row, text="✕", width=30, fg_color="#7f1d1d", command=lambda k=kind, i=idx: self._list_remove_at(k, i)).pack(
                    side="right", padx=4, pady=4
                )
                if idx < len(chain) - 1:
                    ctk.CTkButton(row, text="▼", width=30, fg_color="#334155", command=lambda k=kind, i=idx: self._list_move(k, i, 1)).pack(
                        side="right", padx=2, pady=4
                    )
                if idx > 0:
                    ctk.CTkButton(row, text="▲", width=30, fg_color="#334155", command=lambda k=kind, i=idx: self._list_move(k, i, -1)).pack(
                        side="right", padx=2, pady=4
                    )

            add_row = ctk.CTkFrame(card, fg_color="transparent")
            add_row.pack(fill="x", padx=12, pady=(6, 10))
            filtered = [m.spec for m in self.saved_models if m.supports(kind)] or all_specs
            show_all_var = tk.BooleanVar(value=False)
            picker = ctk.CTkOptionMenu(add_row, values=filtered or ["(Pulsa Recargar modelos arriba)"], width=320)
            picker.pack(side="left", padx=(0, 8))

            def _toggle_all(v=show_all_var, p=picker, f_list=filtered):
                vals = (all_specs if v.get() else f_list) or ["(Sin modelos guardados)"]
                p.configure(values=vals)
                p.set(vals[0])

            ctk.CTkCheckBox(add_row, text="Ver todos", variable=show_all_var, width=90, command=_toggle_all).pack(side="left", padx=4)
            ctk.CTkButton(
                add_row,
                text="+ Agregar todos",
                width=125,
                fg_color="#334155",
                command=lambda k=kind, v=show_all_var, f_list=filtered: self._list_add_many(k, all_specs if v.get() else f_list),
            ).pack(side="right", padx=(6, 0))
            ctk.CTkButton(
                add_row,
                text="+ Agregar a lista",
                width=125,
                command=lambda k=kind, p=picker: self._list_add(k, p.get()),
            ).pack(side="right")

        new_card = ctk.CTkFrame(self.settings_scroll)
        new_card.pack(fill="x", padx=6, pady=8)
        ctk.CTkLabel(new_card, text="Agregar nueva lista de ejecución personalizada", font=ctk.CTkFont(weight="bold")).pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        nrow = ctk.CTkFrame(new_card, fg_color="transparent")
        nrow.pack(fill="x", padx=12, pady=(0, 10))
        new_name = ctk.CTkEntry(nrow, placeholder_text="Nombre (ej: codigo, documentos, analisis...)")
        new_name.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(nrow, text="+ Crear lista", width=120, command=lambda: self._create_custom_list(new_name.get())).pack(side="right")

    def _list_add(self, kind: str, spec: str) -> None:
        if not spec or spec.startswith("("):
            return
        chain = self._chain_for(kind)
        if spec not in chain:
            chain.append(spec)
            self._save_chain_for(kind, chain)
            self._render_ai_subtab()

    def _list_add_many(self, kind: str, specs: list[str]) -> None:
        valid = [s for s in specs if s and not s.startswith("(")]
        if not valid:
            return
        chain = self._chain_for(kind)
        merged = list(dict.fromkeys([*chain, *valid]))
        self._save_chain_for(kind, merged)
        self._render_ai_subtab()

    def _list_move(self, kind: str, idx: int, delta: int) -> None:
        chain = self._chain_for(kind)
        j = idx + delta
        if 0 <= j < len(chain):
            chain[idx], chain[j] = chain[j], chain[idx]
            self._save_chain_for(kind, chain)
            self._render_ai_subtab()

    def _list_remove_at(self, kind: str, idx: int) -> None:
        chain = self._chain_for(kind)
        if 0 <= idx < len(chain):
            chain.pop(idx)
            self._save_chain_for(kind, chain)
            self._render_ai_subtab()

    def _create_custom_list(self, name: str) -> None:
        clean = "".join(ch for ch in name.strip().lower() if ch.isalnum() or ch in ("_", "-"))
        if not clean or clean in ("chat", "voice", "image", "video"):
            return
        custom = dict(self.cfg.custom_chains or {})
        custom.setdefault(clean, [])
        save_user_config({"custom_chains": custom})
        self.cfg = load_config()
        self._refresh_chat_list_selector()
        self._render_ai_subtab()

    def _delete_custom_list(self, kind: str) -> None:
        custom = dict(self.cfg.custom_chains or {})
        custom.pop(kind, None)
        save_user_config({"custom_chains": custom})
        self.cfg = load_config()
        self._refresh_chat_list_selector()
        self._render_ai_subtab()

    def _render_keys_and_pricing(self) -> None:
        for vendor, title, env_name, default_spec, url, def_in, def_out in CLOUD_PROVIDERS:
            card = ctk.CTkFrame(self.settings_scroll)
            card.pack(fill="x", padx=6, pady=5)
            has_key = bool(self.cfg.api_key(vendor))

            top = ctk.CTkFrame(card, fg_color="transparent")
            top.pack(fill="x", padx=12, pady=(10, 4))
            ctk.CTkLabel(top, text=f"{title}", font=ctk.CTkFont(size=14, weight="bold"), width=165, anchor="w").pack(side="left")

            if has_key:
                ctk.CTkLabel(top, text="● ACTIVADA", text_color="#10b981", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=8)
                ctk.CTkButton(
                    top,
                    text="Borrar",
                    width=75,
                    fg_color="#7f1d1d",
                    hover_color="#991b1b",
                    command=lambda v=vendor, t=title, e=env_name: self._delete_key_confirm(v, t, e),
                ).pack(side="right", padx=3)
                ctk.CTkButton(
                    top,
                    text="Editar clave",
                    width=95,
                    fg_color="#334155",
                    command=lambda v=vendor, t=title, e=env_name, ds=default_spec, di=def_in, do=def_out: self._edit_key_dialog(v, t, e, ds, di, do),
                ).pack(side="right", padx=3)
                ctk.CTkButton(
                    top,
                    text="🔄 Recargar modelos",
                    width=145,
                    command=lambda v=vendor, t=title: self._reload_single_vendor(v, t),
                ).pack(side="right", padx=3)
            else:
                ctk.CTkLabel(top, text="Sin clave", text_color="#94a3b8").pack(side="left", padx=8)
                ctk.CTkButton(top, text="Solicitar Key ↗", width=115, fg_color="#334155", command=lambda u=url: webbrowser.open(u)).pack(
                    side="right", padx=4
                )

                bot = ctk.CTkFrame(card, fg_color="transparent")
                bot.pack(fill="x", padx=12, pady=(2, 10))
                key_inp = ctk.CTkEntry(bot, placeholder_text=f"Introduce nueva {env_name}...", show="*", width=250)
                key_inp.pack(side="left", padx=(0, 8))
                in_p = ctk.CTkEntry(bot, width=80)
                in_p.insert(0, str(def_in))
                in_p.pack(side="left", padx=3)
                ctk.CTkLabel(bot, text="$/1M in ·", text_color="#94a3b8", font=ctk.CTkFont(size=11)).pack(side="left")
                out_p = ctk.CTkEntry(bot, width=80)
                out_p.insert(0, str(def_out))
                out_p.pack(side="left", padx=3)
                ctk.CTkLabel(bot, text="$/1M out", text_color="#94a3b8", font=ctk.CTkFont(size=11)).pack(side="left")
                ctk.CTkButton(
                    bot,
                    text="Guardar y cargar modelos",
                    width=170,
                    command=lambda v=vendor, t=title, e=env_name, ki=key_inp, ds=default_spec, ip=in_p, op=out_p: self._save_key_and_load_models(v, t, e, ki.get(), ds, ip.get(), op.get()),
                ).pack(side="right", padx=4)

    def _reload_single_vendor(self, vendor: str, title: str) -> None:
        self.health_store.clear_vendor(vendor)

        async def _do():
            mods, err = await fetch_provider_models(vendor, load_config(), save=True)
            self.saved_models = self.catalog_store.load_all()

            def _done():
                self._update_catalog_status()
                if err:
                    self._chat_append("Modelos", f"Error cargando {title}: {err}", "err")
                else:
                    self._chat_append("Modelos", f"{title}: {len(mods)} modelos guardados en el sistema.")
                    self.open_guided_model_picker(vendor, title)

            self.after(0, _done)

        self._run_coro(_do())

    def _render_saved_catalog(self) -> None:
        list_keys = [k for k, _ in self._all_list_keys()]
        shown = [m for m in self.saved_models if self._cat_filter == "all" or m.supports(self._cat_filter)]

        bar = ctk.CTkFrame(self.settings_scroll, fg_color="transparent")
        bar.pack(fill="x", padx=6, pady=(4, 8))
        for k, lbl in [("all", "Todos"), ("chat", "Chat"), ("voice", "Voz"), ("image", "Imagen"), ("video", "Vídeo")]:
            ctk.CTkButton(
                bar,
                text=lbl,
                width=75,
                fg_color="#1d4ed8" if self._cat_filter == k else "#334155",
                command=lambda f=k: (setattr(self, "_cat_filter", f), self._render_ai_subtab()),
            ).pack(side="left", padx=3)

        dest_all = ctk.CTkOptionMenu(bar, values=list_keys, width=105)
        dest_all.set(self._cat_filter if self._cat_filter in list_keys else "chat")
        dest_all.pack(side="right", padx=4)
        ctk.CTkButton(
            bar,
            text=f"+ Agregar todos ({len(shown)})",
            width=155,
            fg_color="#10b981",
            text_color="#052e16",
            command=lambda: (
                self._list_add_many(dest_all.get(), [m.spec for m in shown]),
                self._chat_append("Configuración", f"{len(shown)} modelos añadidos a la lista '{dest_all.get()}'."),
            ),
        ).pack(side="right", padx=4)

        if not shown:
            ctk.CTkLabel(self.settings_scroll, text="No hay modelos guardados en esta categoría. Pulsa 'Recargar todos los modelos'.", text_color="#94a3b8").pack(
                anchor="w", padx=12, pady=12
            )
            return

        for m in shown[:150]:
            card = ctk.CTkFrame(self.settings_scroll)
            card.pack(fill="x", padx=6, pady=3)
            badge = self._health_badge(m.spec)
            txt = f"{m.spec}  [{m.badges()}]" + ("  ★ Multimodal" if m.all_in_one else "") + badge
            lbl = ctk.CTkLabel(card, text=txt, anchor="w")
            lbl.pack(side="left", padx=10, pady=8, fill="x", expand=True)

            dest = ctk.CTkOptionMenu(card, values=list_keys, width=95)
            dest.set(self._cat_filter if self._cat_filter in list_keys else ("chat" if m.chat else ("voice" if m.voice else ("image" if m.image else "video"))))

            def _add_row(spec=m.spec, d=dest):
                self._list_add(d.get(), spec)
                self._chat_append("Configuración", f"{spec} añadido a lista '{d.get()}'.")

            # Toda la fila es clicable igual que el botón de la derecha.
            _bind_row_click(card, _add_row, lbl)

            ctk.CTkButton(card, text="Probar", width=65, fg_color="#334155", command=lambda s=m.spec: self._ping_ui(s)).pack(
                side="right", padx=4, pady=6
            )
            dest.pack(side="right", padx=4, pady=6)
            ctk.CTkButton(card, text="+ A lista", width=85, command=_add_row).pack(side="right", padx=4, pady=6)

    def _save_key_and_load_models(
        self, vendor: str, title: str, env_name: str, key_val: str, spec: str, in_str: str, out_str: str
    ) -> None:
        if not key_val.strip():
            return
        save_api_key(self.cfg, env_name, key_val)
        self.health_store.clear_vendor(vendor)
        try:
            save_user_config({"pricing": {spec: {"input_per_1m": float(in_str or 0), "output_per_1m": float(out_str or 0)}}})
        except ValueError:
            pass
        self.refresh_ais_panel()
        self.open_guided_model_picker(vendor, title)

    def _edit_key_dialog(self, vendor: str, title: str, env_name: str, spec: str, def_in: float, def_out: float) -> None:
        dlg = ctk.CTkToplevel(self)
        dlg.title(f"Nueva API Key — {title}")
        dlg.geometry("460x260")
        dlg.attributes("-topmost", True)
        dlg.grab_set()
        ctk.CTkLabel(dlg, text=f"Introduce una nueva clave para {title} (nunca se muestra la anterior):", wraplength=420).pack(
            anchor="w", padx=16, pady=(14, 6)
        )
        new_k = ctk.CTkEntry(dlg, placeholder_text=f"Nueva {env_name}...", show="*")
        new_k.pack(fill="x", padx=16, pady=6)
        pr_row = ctk.CTkFrame(dlg, fg_color="transparent")
        pr_row.pack(fill="x", padx=16, pady=6)
        ip = ctk.CTkEntry(pr_row, width=140, placeholder_text="Entrada $/1M")
        ip.insert(0, str(def_in))
        ip.pack(side="left", padx=(0, 8))
        op = ctk.CTkEntry(pr_row, width=140, placeholder_text="Salida $/1M")
        op.insert(0, str(def_out))
        op.pack(side="left")

        def _ok():
            if new_k.get().strip():
                dlg.destroy()
                self._save_key_and_load_models(vendor, title, env_name, new_k.get(), spec, ip.get(), op.get())
            else:
                dlg.destroy()

        ctk.CTkButton(dlg, text="Guardar nueva clave y cargar modelos", command=_ok).pack(fill="x", padx=16, pady=14)

    def _delete_key_confirm(self, vendor: str, title: str, env_name: str) -> None:
        dlg = ctk.CTkToplevel(self)
        dlg.title("Confirmar borrado")
        dlg.geometry("400x170")
        dlg.attributes("-topmost", True)
        dlg.grab_set()
        ctk.CTkLabel(dlg, text=f"¿Seguro que quieres borrar la API key de {title}?", font=ctk.CTkFont(weight="bold")).pack(
            padx=16, pady=(18, 8)
        )
        ctk.CTkLabel(dlg, text="Solo podrás usar sus modelos tras introducir otra clave.", text_color="#94a3b8").pack(padx=16)
        row = ctk.CTkFrame(dlg, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=18)
        ctk.CTkButton(row, text="Cancelar", fg_color="#334155", command=dlg.destroy).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            row,
            text="Sí, borrar",
            fg_color="#dc2626",
            command=lambda: (save_api_key(self.cfg, env_name, ""), self.health_store.clear_vendor(vendor), dlg.destroy(), self.refresh_ais_panel()),
        ).pack(side="right")

    # ------------------------------------------------------- Selector Guiado Paso a Paso (fila clicable + Agregar todos)
    def open_guided_model_picker(self, vendor: str, title: str) -> None:
        win = ctk.CTkToplevel(self)
        win.title(f"Configurar modelos de {title}")
        win.geometry("780x640")
        win.attributes("-topmost", True)
        win.grab_set()

        header = ctk.CTkLabel(win, text=f"Consultando modelos disponibles de {title}...", font=ctk.CTkFont(size=17, weight="bold"))
        header.pack(anchor="w", padx=18, pady=(16, 4))
        desc = ctk.CTkLabel(win, text="Cargando lista actualizada y guardándola en el sistema...", text_color="#cbd5e1", wraplength=730, justify="left")
        desc.pack(anchor="w", padx=18, pady=(0, 8))

        top_actions = ctk.CTkFrame(win, fg_color="transparent")
        top_actions.pack(fill="x", padx=18, pady=(0, 6))

        body = ctk.CTkScrollableFrame(win)
        body.pack(fill="both", expand=True, padx=18, pady=6)

        footer = ctk.CTkFrame(win, fg_color="transparent")
        footer.pack(fill="x", padx=18, pady=12)

        state: dict[str, Any] = {
            "models": [],
            "step": 0,
            "chat": [],
            "voice": [],
            "image": [],
            "video": [],
        }
        steps = [
            ("chat", "Paso 1 de 4 — Chat y Control de pantalla (Cascada)",
             "Primero vamos a configurar el chat. Haz clic en cualquier fila (o en el botón) para seleccionar por orden los modelos de la cascada:"),
            ("voice", "Paso 2 de 4 — Voz / Audio (Cascada)",
             "Ahora selecciona en orden los modelos para Voz / Audio (si un modelo multimodal anterior hace todas las funciones, puedes elegirlo aquí también):"),
            ("image", "Paso 3 de 4 — Imagen (Cascada)",
             "Ahora selecciona en orden los modelos para Imagen (puedes usar el mismo modelo multimodal que elegiste para chat):"),
            ("video", "Paso 4 de 4 — Vídeo (Cascada)",
             "Por último, selecciona en orden los modelos para Vídeo (puedes usar el mismo modelo multimodal si soporta todas las funciones):"),
        ]

        def render_step() -> None:
            for w in top_actions.winfo_children():
                w.destroy()
            for w in body.winfo_children():
                w.destroy()
            for w in footer.winfo_children():
                w.destroy()

            cap, stitle, sdesc = steps[state["step"]]
            header.configure(text=stitle)
            desc.configure(text=sdesc)
            models: list[ModelInfo] = [m for m in state["models"] if m.supports(cap)]

            if cap == "voice" and stt_problem("parakeet:v3") is None:
                models = [
                    ModelInfo("parakeet:v3", "parakeet:v3", "Parakeet v3 (En este PC, $0.00)", "local-stt", voice=True)
                ] + models

            def _add_all_step():
                for m in models:
                    if m.spec not in state[cap]:
                        state[cap].append(m.spec)
                render_step()

            def _clear_step():
                state[cap].clear()
                render_step()

            ctk.CTkButton(
                top_actions,
                text=f"+ Agregar todos ({len(models)})",
                fg_color="#10b981",
                text_color="#052e16",
                command=_add_all_step,
            ).pack(side="left")
            if state[cap]:
                ctk.CTkButton(top_actions, text="Quitar selección", fg_color="#334155", command=_clear_step).pack(
                    side="left", padx=8
                )

            if not models:
                ctk.CTkLabel(body, text="No se encontraron modelos específicos para esta categoría.").pack(anchor="w", pady=8)

            for m in models:
                chosen_list = state[cap]
                selected = m.spec in chosen_list
                row = ctk.CTkFrame(body, fg_color="#132a24" if selected else None)
                row.pack(fill="x", pady=3)
                pos_txt = f"#{chosen_list.index(m.spec) + 1} " if selected else ""
                lbl_txt = f"{pos_txt}{m.display_name}  ({m.model_id})  [{m.badges()}]" + (" ★ Sirve para todo" if m.all_in_one else "")
                lbl = ctk.CTkLabel(row, text=lbl_txt, anchor="w")
                lbl.pack(side="left", padx=10, pady=8, fill="x", expand=True)

                def _toggle(spec=m.spec, target=chosen_list):
                    if spec in target:
                        target.remove(spec)
                    else:
                        target.append(spec)
                    render_step()

                # Toda la fila es clicable igual que el botón de la derecha.
                _bind_row_click(row, _toggle, lbl)

                ctk.CTkButton(
                    row,
                    text="Quitar" if selected else "Añadir en orden",
                    width=125,
                    fg_color="#10b981" if selected else "#1d4ed8",
                    text_color="#052e16" if selected else "#ffffff",
                    command=_toggle,
                ).pack(side="right", padx=8, pady=6)

            if state["step"] > 0:
                ctk.CTkButton(
                    footer,
                    text="← Atrás",
                    fg_color="#334155",
                    command=lambda: (state.__setitem__("step", state["step"] - 1), render_step()),
                ).pack(side="left")

            if state["step"] < len(steps) - 1:
                ctk.CTkButton(
                    footer,
                    text="Siguiente paso →",
                    command=lambda: (state.__setitem__("step", state["step"] + 1), render_step()),
                ).pack(side="right")
            else:
                def _apply_all():
                    for k in ("chat", "voice", "image", "video"):
                        if state[k]:
                            existing = [x for x in self._chain_for(k) if x not in state[k]]
                            self._save_chain_for(k, state[k] + existing)
                    self.refresh_ais_panel()
                    win.destroy()

                ctk.CTkButton(footer, text="Guardar listas y terminar ✓", fg_color="#10b981", text_color="#052e16", command=_apply_all).pack(
                    side="right"
                )

        async def _load():
            models, err = await fetch_provider_models(vendor, load_config(), save=True)
            self.saved_models = self.catalog_store.load_all()

            def _ready():
                if err:
                    header.configure(text=f"No se pudieron listar los modelos de {title}")
                    desc.configure(text=f"Error: {err}. Verifica tu API key o conexión.")
                    return
                state["models"] = models
                self._update_catalog_status()
                render_step()

            self.after(0, _ready)

        self._run_coro(_load())

    def _ping_ui(self, spec: str) -> None:
        async def _do():
            t0 = time.perf_counter()
            try:
                p = get_provider(spec, self.cfg)
                txt = ""
                async for ch in p.stream([Message("user", "Reply with ok")], max_tokens=15):
                    txt += ch
                ms = (time.perf_counter() - t0) * 1000
                self.health_store.mark_ok(spec)
                self._chat_append("Ping", f"{spec} respondió en {ms:.0f} ms ({txt.strip()[:30]!r})")
            except Exception as exc:
                info = self.health_store.mark_failed(spec, str(exc))
                kind = "TEMPORAL (cuota/red)" if info["temporary"] else "PERMANENTE"
                self._chat_append("Ping", f"{spec} falló [{kind}]: {exc}", "err")
            self.after(0, self.refresh_ais_panel)

        self._run_coro(_do())

    # ------------------------------------------------------- Vista 4: Consumo, Topes y Exportar
    def _build_costs_view(self) -> None:
        f = ctk.CTkFrame(self.container, fg_color="transparent")
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(1, weight=1)
        self.views["costs"] = f

        top = ctk.CTkFrame(f)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.cost_summary_lbl = ctk.CTkLabel(top, text="Cargando...", font=ctk.CTkFont(size=15, weight="bold"))
        self.cost_summary_lbl.pack(side="left", padx=14, pady=12)
        for fmt in ("html", "csv", "json"):
            ctk.CTkButton(top, text=f"Exportar {fmt.upper()}", width=110, command=lambda x=fmt: self._export(x)).pack(
                side="right", padx=6, pady=10
            )

        body = ctk.CTkFrame(f, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(body)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(left, text="Uso y Coste Real por IA", font=ctk.CTkFont(size=15, weight="bold")).grid(
            row=0, column=0, padx=12, pady=10, sticky="w"
        )
        self.usage_box = ctk.CTkTextbox(left, font=ctk.CTkFont(family="Consolas", size=12))
        self.usage_box.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))

        right = ctk.CTkFrame(body)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        ctk.CTkLabel(right, text="Definir Tope de Gasto (Global o por IA)", font=ctk.CTkFont(size=15, weight="bold")).pack(
            anchor="w", padx=14, pady=(12, 6)
        )
        self.lim_scope = ctk.CTkEntry(right, placeholder_text="global (o modelo exacto, ej. openai:gpt-6-luna)")
        self.lim_scope.pack(fill="x", padx=14, pady=4)
        self.lim_usd = ctk.CTkEntry(right, placeholder_text="Tope USD (ej. 5.00; 0 = sin tope)")
        self.lim_usd.pack(fill="x", padx=14, pady=4)
        self.lim_tok = ctk.CTkEntry(right, placeholder_text="Tope tokens opcional")
        self.lim_tok.pack(fill="x", padx=14, pady=4)
        self.lim_win = ctk.CTkOptionMenu(right, values=["daily", "monthly", "session", "total"])
        self.lim_win.set("monthly")
        self.lim_win.pack(fill="x", padx=14, pady=4)
        self.lim_pol = ctk.CTkOptionMenu(right, values=["stop", "ask"])
        self.lim_pol.pack(fill="x", padx=14, pady=4)
        ctk.CTkButton(right, text="Guardar Tope", command=self._save_budget).pack(fill="x", padx=14, pady=(8, 12))

    def _refresh_usage_ui(self) -> None:
        self.cfg = load_config()
        self.usage_store.cfg = self.cfg
        rep = build_report(self.usage_store, self.cfg, window="monthly")
        s = rep["summary"]
        self.cost_summary_lbl.configure(
            text=f"Mes actual: ${s['cost_usd']:.4f} USD  ·  {s['total_tokens']:,} tokens  ·  {s['calls']} llamadas"
        )
        lines = []
        for m in rep["by_model"]:
            c = "Tarifa no definida" if m["cost_usd"] is None else f"${m['cost_usd']:.4f}"
            lines.append(f"{m['model']:<36} {m['total_tokens']:>9,} tok  | {c} ({m['pricing_source']})")
        if rep["budgets"]:
            lines.append("\n--- TOPES ACTIVOS ---")
            for b in rep["budgets"]:
                lim = f"${b['limit_usd']:.2f}" if b["limit_usd"] > 0 else f"{b['token_limit']:,} tok"
                val = f"${b['spent_usd']:.4f}" if b["limit_usd"] > 0 else f"{b['tokens_used']:,} tok"
                lines.append(f"{b['scope']:<28} ({b['window']}) {val} / {lim}")
        self.usage_box.configure(state="normal")
        self.usage_box.delete("1.0", "end")
        self.usage_box.insert("1.0", "\n".join(lines) or "Sin consumo registrado este mes todavía.")
        self.usage_box.configure(state="disabled")

    def _save_budget(self) -> None:
        scope = self.lim_scope.get().strip() or "global"
        usd = float(self.lim_usd.get() or 0.0)
        tok = int(self.lim_tok.get() or 0)
        win = self.lim_win.get()
        pol = self.lim_pol.get()
        if scope.lower() == "global":
            save_user_config({"global_limit_usd": usd, "global_token_limit": tok, "budget_window": win, "budget_on_exceed": pol})
        else:
            save_user_config({"limits": {scope: {"limit_usd": usd, "token_limit": tok, "window": win, "on_exceed": pol}}})
        self._refresh_usage_ui()

    def _export(self, fmt: str) -> None:
        from tkinter import filedialog

        path = filedialog.asksaveasfilename(defaultextension=f".{fmt}", initialfile=f"freefall-reporte.{fmt}")
        if not path:
            return
        fn = {"csv": export_csv, "json": export_json, "html": export_html}[fmt]
        out = fn(self.usage_store, path, self.cfg, window="all")
        self._chat_append("Exportación", f"Reporte guardado en: {out}")
        if fmt == "html":
            webbrowser.open(Path(out).as_uri())

    # ------------------------------------------------------- Vista 5: Libertades recordadas y Utilidades
    def _build_utils_view(self) -> None:
        f = ctk.CTkFrame(self.container, fg_color="transparent")
        f.grid_columnconfigure(0, weight=1)
        f.grid_columnconfigure(1, weight=1)
        f.grid_rowconfigure(1, weight=1)
        self.views["utils"] = f

        mon = ctk.CTkFrame(f)
        mon.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(mon, text="Monitor capturado:", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=12, pady=10)
        self.disp_menu = ctk.CTkOptionMenu(mon, values=["0: Bajo el cursor (automático)"], command=self._change_display)
        self.disp_menu.pack(side="left", padx=8, pady=10)
        ctk.CTkButton(mon, text="📂 Carpeta de datos", fg_color="#334155", command=self._open_data_dir).pack(
            side="right", padx=12, pady=10
        )

        perms = ctk.CTkFrame(f)
        perms.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        perms.grid_rowconfigure(1, weight=1)
        perms.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(perms, text="Libertades recordadas por App (clic para revocar)", font=ctk.CTkFont(size=15, weight="bold")).grid(
            row=0, column=0, padx=12, pady=10, sticky="w"
        )
        self.perms_scroll = ctk.CTkScrollableFrame(perms)
        self.perms_scroll.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))

        notes = ctk.CTkFrame(f)
        notes.grid(row=1, column=1, sticky="nsew", padx=(8, 0))
        ctk.CTkLabel(notes, text="Notas por Aplicación", font=ctk.CTkFont(size=15, weight="bold")).pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        self.note_app = ctk.CTkEntry(notes, placeholder_text="App (ej: WhatsApp, Notepad)")
        self.note_app.pack(fill="x", padx=12, pady=4)
        self.note_text = ctk.CTkEntry(notes, placeholder_text="Instrucción fija para esa app...")
        self.note_text.pack(fill="x", padx=12, pady=4)
        ctk.CTkButton(notes, text="Añadir nota", command=self._add_app_note).pack(fill="x", padx=12, pady=6)
        self.notes_box = ctk.CTkTextbox(notes, font=ctk.CTkFont(size=12), height=140)
        self.notes_box.pack(fill="both", expand=True, padx=12, pady=(4, 12))

    def _refresh_utils_view(self) -> None:
        try:
            opts = ["0: Bajo el cursor (automático)"] + [
                f"{i}: Monitor {d.display_id} ({int(d.width_pt)}x{int(d.height_pt)})"
                for i, d in enumerate(list_displays(), 1)
            ]
            self.disp_menu.configure(values=opts)
            self.disp_menu.set(opts[self.cfg.display] if 0 <= self.cfg.display < len(opts) else opts[0])
        except Exception:
            pass

        for w in self.perms_scroll.winfo_children():
            w.destroy()
        all_perms = self.perm_store.all()
        if not all_perms:
            ctk.CTkLabel(self.perms_scroll, text="Todavía no hay libertades guardadas.", text_color="#94a3b8").pack(anchor="w", pady=6)
        for bucket, flags in all_perms.items():
            acts = ", ".join(k for k, v in flags.items() if v)
            ctk.CTkButton(
                self.perms_scroll,
                text=f"🔓 {bucket}: [{acts}]  —  (clic para revocar)",
                anchor="w",
                fg_color="#1e293b",
                command=lambda b=bucket: (self.perm_store.revoke(b), self._refresh_utils_view()),
            ).pack(fill="x", pady=3)

        store = AppNotes.in_data_dir(self.cfg.data_dir)
        lines = []
        try:
            for app, items in store.all().items():
                lines.append(f"{app}:")
                lines.extend(f"  - {x}" for x in items)
        except Exception:
            pass
        self.notes_box.configure(state="normal")
        self.notes_box.delete("1.0", "end")
        self.notes_box.insert("1.0", "\n".join(lines) or "Sin notas por app todavía.")
        self.notes_box.configure(state="disabled")

    def _change_display(self, val: str) -> None:
        idx = int(val.split(":", 1)[0])
        save_user_config({"display": idx})
        self.cfg = load_config()
        if self.capturer is not None:
            self.capturer.stop()
            self.capturer = None
        self._start_capturer()

    def _add_app_note(self) -> None:
        app, txt = self.note_app.get().strip(), self.note_text.get().strip()
        if not app or not txt:
            return
        AppNotes.in_data_dir(self.cfg.data_dir).add(app, txt)
        self.note_text.delete(0, "end")
        self._refresh_utils_view()

    def _open_data_dir(self) -> None:
        p = Path(self.cfg.data_dir).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(p))
        else:
            subprocess.Popen(["open", str(p)])

    # ------------------------------------------------------- Onboarding 1ª vez
    def open_onboarding(self) -> None:
        win = ctk.CTkToplevel(self)
        win.title("Bienvenido a Freefall — Configuración Inicial")
        win.geometry("820x680")
        win.attributes("-topmost", True)
        win.grab_set()

        scroll = ctk.CTkScrollableFrame(win)
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(scroll, text="Bienvenido a Freefall", font=ctk.CTkFont(size=22, weight="bold")).pack(anchor="w")
        ctk.CTkLabel(
            scroll,
            text=(
                "Freefall es tu asistente visual de escritorio: ve tu pantalla o usa su propio navegador interno.\n"
                "• Al guardar o recargar modelos se guardan en tu equipo para elegirlos siempre por función.\n"
                "• En Control Directo, pulsa Esc ×2 en cualquier momento para parar todo."
            ),
            justify="left",
            text_color="#cbd5e1",
        ).pack(anchor="w", pady=(6, 12))

        env_box = ctk.CTkFrame(scroll)
        env_box.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(env_box, text="1. Comprobación del entorno", font=ctk.CTkFont(size=15, weight="bold")).pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        env_lbl = ctk.CTkLabel(env_box, text="Analizando equipo...", justify="left")
        env_lbl.pack(anchor="w", padx=12, pady=(0, 10))

        ia_box = ctk.CTkFrame(scroll)
        ia_box.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            ia_box,
            text="2. Marca qué IAs quieres usar, sus tarifas ($ / 1M tokens) y su API Key si hace falta",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).pack(anchor="w", padx=12, pady=(10, 6))

        local_checks: list[tuple[DiscoveredModel, tk.BooleanVar]] = []
        local_wrap = ctk.CTkFrame(ia_box, fg_color="transparent")
        local_wrap.pack(fill="x", padx=12)

        cloud_rows: list[tuple[str, str, str, str, str, tk.BooleanVar, Any, Any, Any]] = []
        for vendor, title, env_name, default_spec, url, def_in, def_out in CLOUD_PROVIDERS:
            has_key = bool(self.cfg.api_key(vendor))
            row = ctk.CTkFrame(ia_box)
            row.pack(fill="x", padx=12, pady=4)
            var = tk.BooleanVar(value=has_key)
            ctk.CTkCheckBox(row, text=title, variable=var, width=165).pack(side="left", padx=8, pady=8)

            if has_key:
                ctk.CTkLabel(row, text="● ACTIVADA", text_color="#10b981", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=8)
                key_ent = None
            else:
                key_ent = ctk.CTkEntry(row, placeholder_text=f"{env_name}", show="*", width=185)
                key_ent.pack(side="left", padx=4)

            in_e = ctk.CTkEntry(row, width=68)
            in_e.insert(0, str(def_in))
            in_e.pack(side="left", padx=3)
            ctk.CTkLabel(row, text="in", font=ctk.CTkFont(size=11), text_color="#94a3b8").pack(side="left")
            out_e = ctk.CTkEntry(row, width=68)
            out_e.insert(0, str(def_out))
            out_e.pack(side="left", padx=3)
            ctk.CTkLabel(row, text="out $/1M", font=ctk.CTkFont(size=11), text_color="#94a3b8").pack(side="left", padx=(0, 6))
            ctk.CTkButton(row, text="Solicitar Key ↗", width=115, fg_color="#334155", command=lambda u=url: webbrowser.open(u)).pack(
                side="right", padx=6
            )
            cloud_rows.append((vendor, env_name, default_spec, title, url, var, key_ent, in_e, out_e))

        async def _check():
            cap_ok = self.capturer is not None
            mic_ok = False
            try:
                import sounddevice  # noqa: F401

                mic_ok = True
            except Exception:
                pass
            stt_issue = stt_problem("parakeet:v3")
            rep = await discover_local(self.cfg)
            planners = rep.planners()

            def _fill():
                env_lbl.configure(
                    text="\n".join(
                        [
                            f"• Captura de pantalla: {'OK' if cap_ok else 'Error'}",
                            f"• Micrófono: {'OK' if mic_ok else 'No disponible'}",
                            f"• Voz local (parakeet:v3): {'Lista ($0.00)' if stt_issue is None else stt_issue}",
                            f"• IAs locales detectadas: {len(planners)}",
                        ]
                    )
                )
                for m in planners:
                    v = tk.BooleanVar(value=True)
                    vis = "Visión" if m.vision else "Solo texto"
                    ctk.CTkCheckBox(local_wrap, text=f"[LOCAL $0.00] {m.spec} ({vis}) en {m.base_url}", variable=v).pack(
                        anchor="w", pady=3
                    )
                    local_checks.append((m, v))

            self.after(0, _fill)

        self._run_coro(_check())

        def _finish():
            trust = TrustedLocalStore.in_data_dir(self.cfg.data_dir)
            chain: list[str] = []
            base_updates: dict[str, str] = {}
            pricing_updates: dict[str, dict[str, float]] = {}
            pick_vendor: tuple[str, str] | None = None

            for m, var in local_checks:
                if var.get():
                    trust.approve(m.spec, m.base_url, m.role)
                    base_updates[m.vendor] = m.base_url
                    chain.append(m.spec)

            for vendor, env_name, default_spec, title, _u, var, key_ent, in_e, out_e in cloud_rows:
                if key_ent is not None and key_ent.get().strip():
                    save_api_key(self.cfg, env_name, key_ent.get().strip())
                if var.get() and self.cfg.api_key(vendor):
                    chain.append(default_spec)
                    if pick_vendor is None:
                        pick_vendor = (vendor, title)
                try:
                    pricing_updates[default_spec] = {
                        "input_per_1m": float(in_e.get() or 0),
                        "output_per_1m": float(out_e.get() or 0),
                    }
                except ValueError:
                    pass

            updates: dict[str, Any] = {}
            if chain:
                updates["provider"] = chain[0]
                updates["provider_chain"] = chain
            if base_updates:
                updates["base_urls"] = base_updates
            if pricing_updates:
                updates["pricing"] = pricing_updates
            if stt_problem("parakeet:v3") is None:
                updates["stt"] = "parakeet:v3"
            if updates:
                save_user_config(updates)
            onboarded_flag(self.cfg).write_text(json.dumps({"ok": True}), encoding="utf-8")
            self.cfg = load_config()
            self.model_badge.configure(text=f"1ª IA: {self.cfg.provider}")
            win.destroy()
            self.reload_all_models_ui()
            if pick_vendor is not None:
                self.open_guided_model_picker(*pick_vendor)

        ctk.CTkButton(scroll, text="Guardar y Cargar Modelos", height=42, font=ctk.CTkFont(size=15, weight="bold"), command=_finish).pack(
            fill="x", pady=12
        )

    # ------------------------------------------------------- Confirmación Topmost + Restaurar Foco + Libertad
    def _ask_confirm_topmost(self, cmd: Command | None, title: str, cmd_text: str, reason: str) -> asyncio.Future:
        fut = self._loop.create_future()

        def _show():
            prev_hwnd, prev_title = get_foreground_window()
            bucket = app_bucket(prev_title)

            dlg = ctk.CTkToplevel(self)
            dlg.title(title)
            dlg.geometry("610x265")
            dlg.attributes("-topmost", True)
            dlg.lift()
            dlg.focus_force()
            dlg.grab_set()
            ctk.CTkLabel(dlg, text=title, font=ctk.CTkFont(size=16, weight="bold"), text_color="#f59e0b").pack(
                anchor="w", padx=18, pady=(14, 6)
            )
            if cmd_text:
                ctk.CTkLabel(dlg, text=cmd_text, font=ctk.CTkFont(family="Consolas", size=13), wraplength=560).pack(
                    anchor="w", padx=18, pady=4
                )
            ctk.CTkLabel(dlg, text=f"Ventana: {prev_title or 'desconocida'}\nMotivo: {reason}", text_color="#94a3b8", wraplength=560, justify="left").pack(
                anchor="w", padx=18, pady=4
            )
            row = ctk.CTkFrame(dlg, fg_color="transparent")
            row.pack(fill="x", padx=18, pady=16)

            def _ans(ok: bool, scope: str = "once"):
                if ok and scope == "app":
                    self.perm_store.grant(prev_title or "*", "all")
                    self._internal_log(f"Libertad guardada: permitir siempre en '{bucket}'.")
                elif ok and scope == "global":
                    self.perm_store.grant("*", "all")
                    self._internal_log("Libertad guardada: permitir siempre en todas las aplicaciones.")
                dlg.destroy()
                if ok and prev_hwnd:
                    restore_foreground_window(prev_hwnd)
                if not fut.done():
                    self._loop.call_soon_threadsafe(fut.set_result, ok)

            dlg.protocol("WM_DELETE_WINDOW", lambda: _ans(False))
            ctk.CTkButton(row, text="Cancelar", width=85, fg_color="#334155", command=lambda: _ans(False)).pack(side="right", padx=(6, 0))
            ctk.CTkButton(row, text="Solo esta vez", width=110, fg_color="#475569", command=lambda: _ans(True, "once")).pack(
                side="right", padx=4
            )
            ctk.CTkButton(
                row,
                text=f"Siempre en {bucket[:16]}",
                width=160,
                fg_color="#10b981",
                text_color="#052e16",
                command=lambda: _ans(True, "app"),
            ).pack(side="right", padx=4)
            ctk.CTkButton(
                row,
                text="Permitir siempre",
                width=140,
                fg_color="#2563eb",
                command=lambda: _ans(True, "global"),
            ).pack(side="right", padx=4)

        self.after(0, _show)
        return fut

    def send_prompt(self) -> None:
        text = self.prompt_entry.get().strip()
        if not text or self.busy:
            return
        self.prompt_entry.delete(0, "end")
        mode = self.mode_var.get()
        list_kind = self.chat_list_menu.get()
        chain = self._chain_for(list_kind) or self._chain_for("chat")
        self._chat_append("Tú", f"[{mode} · {list_kind}] {text}", "user")
        self.busy = True
        self._thinking_start = time.monotonic()
        self._thinking_model = chain[0]
        self._set_thinking_line(True, self._thinking_model)
        self.after(550, self._tick_thinking)
        self.send_btn.configure(state="disabled")
        self.status_lbl.configure(text="● Trabajando...", text_color="#f59e0b")
        self.current_task = self._run_coro(self._execute_task(text, mode, list_kind, chain))

    async def _execute_task(self, text: str, mode: str, list_kind: str, chain: list[str]) -> None:
        cfg = load_config()
        load_saved_keys(cfg)
        self.cfg = cfg
        tasks = TaskStore(Path(cfg.data_dir) / "tasks.sqlite", session=self.session_id)
        req = tasks.add(text, activate=True)
        minimized_for_drive = False
        if mode == "drive" and not self._mini_mode:
            minimized_for_drive = True
            self.after(0, self.iconify)
            await asyncio.sleep(0.25)

        try:
            from .cli import _vendor_has_key, watch_user_input

            decider_spec = cfg.decider if _vendor_has_key(cfg, cfg.decider) else "local"
            decider = get_decider(decider_spec, cfg)
            budget_guard = BudgetGuard(
                self.usage_store,
                cfg,
                on_warn=lambda st: self._internal_log(f"AVISO TOPE: {st.reason}"),
                confirm=lambda st: self._ask_confirm_topmost(None, "Tope alcanzado", "", st.reason),
            )

            intent = instant.match(text) if mode != "browser" else None
            if intent is not None:
                ks = KillSwitch()
                self.killswitch = ks
                live = mode == "drive"
                executor = Executor(make_input_backend(live), self.clock, ks, live=live)
                gate = SafetyGate(decider, threshold=cfg.risk_threshold, mode=cfg.risk_check, live=live, confirmations=cfg.confirmations)
                brain = DesktopBrain(
                    provider=get_provider(chain[0], cfg),
                    decider=decider,
                    ring=self.ring,
                    executor=executor,
                    gate=gate,
                    clock=self.clock,
                    tasks=tasks,
                    killswitch=ks,
                    printer=self._internal_log,
                    cursor=cursor_position,
                    perm_store=self.perm_store,
                    safety_level=cfg.safety_level,
                    note_task_id=req.id,
                    usage_store=self.usage_store,
                    budget_guard=budget_guard,
                    session_id=self.session_id,
                )
                first = await self.ring.wait_first(timeout=5.0)
                brain.task = text
                lines = instant.plan(intent, first.width, first.height, brain._cursor_px(first))
                for idx, line in enumerate(lines, 1):
                    cmd = parse_line(line, width=first.width, height=first.height)
                    if isinstance(cmd, Command):
                        t = self.clock.now()
                        await brain._dispatch(cmd, ActionTiming(0, idx, cmd.raw, first.t, t, t, t, t), first)
                self._set_thinking_line(False)
                self._chat_append("IA", f"Listo al instante ({intent.kind}).")
                return

            # Si hay modelos sanos, saltar primero los que tienen fallo permanente o están en enfriamiento temporal.
            ready_specs = [s for s in chain if not self.health_store.should_skip(s)[0]]
            run_order = ready_specs if ready_specs else list(chain)
            for s in chain:
                skip, why = self.health_store.should_skip(s)
                if skip and s in run_order and ready_specs:
                    pass
                elif skip and ready_specs:
                    self._internal_log(f"Saltando {s} ({why}).")

            last_res: RunResult | None = None
            for idx, spec in enumerate(run_order):
                self._thinking_model = spec
                self._internal_log(f"Cascada '{list_kind}' [{idx + 1}/{len(run_order)}]: intentando con {spec}")
                if not _vendor_has_key(cfg, spec):
                    self.health_store.mark_failed(spec, "falta API key")
                    self._internal_log(f"Saltando {spec}: falta API key (permanente).")
                    continue
                if is_local_spec(spec, cfg):
                    v, _ = split_spec(spec)
                    if v in ("ollama", "lmstudio", "vllm", "openai-compatible"):
                        if not TrustedLocalStore.in_data_dir(cfg.data_dir).is_trusted(spec, cfg.base_url_unchecked(v)):
                            self._internal_log(f"Saltando {spec}: pendiente de autorización.")
                            continue

                ks = KillSwitch()
                self.killswitch = ks
                monitor = None
                try:
                    provider = get_provider(spec, cfg)
                    gate = SafetyGate(
                        decider,
                        threshold=cfg.risk_threshold,
                        timeout_s=cfg.risk_timeout_s,
                        mode=cfg.risk_check,
                        confirm=lambda c, v: self._ask_confirm_topmost(c, "Confirmar acción", c.raw, v.reason),
                        live=(mode != "dry-run"),
                        confirmations=cfg.confirmations,
                        fast_path=cfg.risk_fast_path,
                    )
                    if mode == "browser":
                        if not self.browser.active:
                            await self.browser.start()
                        ring = FrameRing(4)
                        jpeg, bw, bh, url, _ = await self.browser.snapshot()
                        ring.push(Frame(jpeg, bw, bh, self.clock.now(), changed=True, meta={"url": url}))
                        executor = BrowserExecutor(self.browser, self.clock, ks)
                        brain = DesktopBrain(
                            provider=provider,
                            decider=decider,
                            ring=ring,
                            executor=executor,
                            gate=gate,
                            clock=self.clock,
                            tasks=tasks,
                            killswitch=ks,
                            printer=self._internal_log,
                            perm_store=self.perm_store,
                    safety_level=cfg.safety_level,
                    note_task_id=req.id,
                            usage_store=self.usage_store,
                            budget_guard=budget_guard,
                            session_id=self.session_id,
                            config=BrainConfig(max_turns=cfg.turns_for("drive"), dry_run=False, coordinate_space=cfg.coordinate_space),
                        )
                        dom = await self.browser.dom_elements()
                        if dom:
                            brain.hints.append(
                                "Browser DOM elements: "
                                + "; ".join(f"#{e['n']} {e['tag']} {e['name']!r} @{e['x']},{e['y']}" for e in dom[:40])
                            )
                        res = await brain.run(text)
                        await self._refresh_browser_frame()
                    else:
                        live = mode == "drive"
                        executor = Executor(make_input_backend(live), self.clock, ks, live=live)
                        brain = DesktopBrain(
                            provider=provider,
                            decider=decider,
                            ring=self.ring,
                            executor=executor,
                            gate=gate,
                            clock=self.clock,
                            tasks=tasks,
                            killswitch=ks,
                            printer=self._internal_log,
                            cursor=cursor_position,
                            perm_store=self.perm_store,
                    safety_level=cfg.safety_level,
                    note_task_id=req.id,
                            usage_store=self.usage_store,
                            budget_guard=budget_guard,
                            session_id=self.session_id,
                            config=BrainConfig(
                                max_turns=cfg.turns_for(mode),
                                max_seconds=cfg.max_seconds,
                                max_tokens=cfg.max_tokens,
                                dry_run=not live,
                                coordinate_space=cfg.coordinate_space,
                            ),
                        )
                        if live:
                            from .act.interrupt import UserInputMonitor

                            await asyncio.sleep(0.35)
                            monitor = UserInputMonitor(
                                ks,
                                on_user_input=watch_user_input(brain, executor, self._loop),
                                on_kill=lambda: self._internal_log("KILL SWITCH: Esc ×2 pulsado"),
                            ).start()
                            brain.user_idle = monitor.idle_for

                        res = await brain.run(text)

                    last_res = res
                    if res.status in ("done", "asked"):
                        self.health_store.mark_ok(spec)
                        if spec != chain[0] and cfg.auto_promote_provider:
                            new_chain = [spec] + [x for x in chain if x != spec]
                            self._save_chain_for(list_kind, new_chain)
                            self._internal_log(f"Cascada '{list_kind}': '{spec}' funcionó y pasó al puesto #1.")
                        self._set_thinking_line(False)
                        reply = brain.said[-1] if brain.said else (res.summary or "Hecho.")
                        if mode == "dry-run":
                            reply = f"[SIMULACIÓN — no se tocó nada] {reply}"
                        self._chat_append(f"IA ({spec})", reply)
                        return
                    if res.status == "stopped":
                        self._set_thinking_line(False)
                        self._chat_append("IA", f"Detenido ({res.summary or 'usuario'}).", "err")
                        return

                    err_txt = res.error or res.summary or res.status
                    info = self.health_store.mark_failed(spec, err_txt)
                    kind_lbl = "TEMPORAL (cuota/red)" if info["temporary"] else "PERMANENTE"
                    self._internal_log(f"Fallo {kind_lbl} en {spec}: {err_txt}")
                except Exception as exc:
                    info = self.health_store.mark_failed(spec, str(exc))
                    kind_lbl = "TEMPORAL (cuota/red)" if info["temporary"] else "PERMANENTE"
                    self._internal_log(f"Fallo {kind_lbl} en {spec}: {exc}")
                finally:
                    if monitor is not None:
                        monitor.stop()

            self._set_thinking_line(False)
            err_msg = last_res.error if last_res else f"Ninguna IA de la lista '{list_kind}' pudo completar la petición."
            self._chat_append("IA", f"No se pudo completar: {err_msg}", "err")
        finally:
            tasks.done(req.id)
            tasks.close()
            if minimized_for_drive:
                self.after(0, self.deiconify)
            self.killswitch = None
            self.busy = False
            await aclose_all()
            self.after(
                0,
                lambda: (
                    self._set_thinking_line(False),
                    self.send_btn.configure(state="normal"),
                    self.status_lbl.configure(text="● Listo", text_color="#10b981"),
                    self._refresh_usage_ui(),
                ),
            )

    def stop_all(self) -> None:
        if self.killswitch is not None:
            self.killswitch.trigger("Detenido por el usuario")
        if self.current_task is not None and not self.current_task.done():
            self._loop.call_soon_threadsafe(self.current_task.cancel)

    def toggle_mic(self) -> None:
        if not self._mic_recording:
            import sounddevice as sd

            self._mic_buf.clear()
            self._mic_stream = sd.RawInputStream(
                samplerate=16000,
                channels=1,
                dtype="int16",
                blocksize=480,
                callback=lambda indata, *_: self._mic_buf.extend(bytes(indata)),
            )
            self._mic_stream.start()
            self._mic_recording = True
            self.mic_btn.configure(text="⏹️ Enviar voz", fg_color="#10b981", text_color="#052e16")
        else:
            self._mic_recording = False
            if self._mic_stream is not None:
                self._mic_stream.stop()
                self._mic_stream.close()
                self._mic_stream = None
            pcm = bytes(self._mic_buf)
            self._mic_buf.clear()
            self.mic_btn.configure(text="🎙️ Hablar", fg_color="#334155", text_color="#f1f5f9")
            if heard_speech(pcm, 16000):
                async def _tr():
                    vchain = self._chain_for("voice") or [self.cfg.stt]
                    for vspec in vchain:
                        skip, why = self.health_store.should_skip(vspec)
                        if skip:
                            self._internal_log(f"Saltando STT {vspec} ({why}).")
                            continue
                        try:
                            text = clean_transcript(await make_stt(vspec, self.cfg).transcribe(pcm, 16000))
                            self.health_store.mark_ok(vspec)
                            self.usage_store.record(
                                role="stt", model=vspec, audio_seconds=len(pcm) / 32000, session_id=self.session_id
                            )
                            if text:
                                self.after(
                                    0,
                                    lambda t=text: (
                                        self.prompt_entry.delete(0, "end"),
                                        self.prompt_entry.insert(0, t),
                                        self.send_prompt(),
                                    ),
                                )
                                return
                        except Exception as exc:
                            info = self.health_store.mark_failed(vspec, str(exc))
                            kind_lbl = "TEMPORAL" if info["temporary"] else "PERMANENTE"
                            self._internal_log(f"Fallo STT [{kind_lbl}] {vspec}: {exc}")

                self._run_coro(_tr())

    def toggle_mini_mode(self) -> None:
        self._mini_mode = not self._mini_mode
        if self._mini_mode:
            self.sidebar.grid_remove()
            self.geometry("640x230")
            self.attributes("-topmost", True)
        else:
            self.sidebar.grid()
            self.geometry("1240x800")
            self.attributes("-topmost", False)

    # ------------------------------------------------------- Captura y vistas previas
    def _start_capturer(self) -> None:
        try:
            display = pick_display(self.cfg.display)
            backend = make_backend("auto", self.cfg.exclude_bundle_ids)
            self.capturer = Capturer(
                backend,
                display,
                self.clock,
                self.ring,
                fps=self.cfg.fps,
                max_edge=self.cfg.max_edge,
                jpeg_quality=self.cfg.jpeg_quality,
                gate=ChangeGate(self.cfg.change_threshold, self.cfg.heartbeat_s),
            ).start()
        except Exception as exc:
            self._internal_log(f"Captura no disponible: {exc}")

    async def _refresh_browser_frame(self) -> None:
        if not self.browser.active:
            return
        jpeg, _, _, _, _ = await self.browser.snapshot()
        dom = await self.browser.dom_elements()

        def _draw():
            im = Image.open(BytesIO(jpeg))
            im.thumbnail((720, 480))
            self._browser_photo = ImageTk.PhotoImage(im)
            self.browser_canvas.configure(image=self._browser_photo, text="")
            self.dom_box.delete("1.0", "end")
            self.dom_box.insert("1.0", "\n".join(f"#{e['n']} [{e['tag']}] {e['name']}" for e in dom) or "Sin formularios visibles")

        self.after(0, _draw)

    def _poll_previews(self) -> None:
        f = self.ring.newest()
        if f is not None and not self._mini_mode:
            try:
                im = Image.open(BytesIO(f.jpeg))
                im.thumbnail((420, 260))
                self._preview_photo = ImageTk.PhotoImage(im)
                self.screen_label.configure(image=self._preview_photo, text="")
            except Exception:
                pass
        self.after(800, self._poll_previews)

    def _on_close(self) -> None:
        self.stop_all()
        if self.capturer is not None:
            self.capturer.stop()
        try:
            self._run_coro(self.browser.close()).result(timeout=2)
        except Exception:
            pass
        self.usage_store.close()
        self._loop.call_soon_threadsafe(self._loop.stop)
        self.destroy()


def run_desktop() -> None:
    app = FreefallDesktopApp()
    app.mainloop()