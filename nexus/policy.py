"""Qué se hace sin preguntar y qué requiere supervisión."""
from __future__ import annotations

import platform
import re

from . import ui

# Herramientas de uso normal: se ejecutan solas salvo que is_delicate() diga otra cosa.
FLUID = {"launch_app", "open_path", "open_url", "write_file", "run_command", "activate_window", "click_control",
         "set_control_text", "type_text", "hotkey", "click", "freefall_task"}
SHELLS = {"cmd", "powershell", "pwsh", "wt", "bash", "wsl", "regedit", "reg", "mshta", "wscript", "cscript",
          "rundll32", "msiexec", "diskpart", "format", "shutdown", "schtasks", "sc", "net", "netsh"}
SCRIPTS = (".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".reg", ".scr", ".lnk", ".hta")
SAFE_COMMAND = re.compile(r"(get-(childitem|date|process|service|computerinfo|volume)|dir|ipconfig|systeminfo|whoami|hostname|tasklist)"
                          r"(\s[^;&|<>`$(){}\r\n]*)?", re.I)
DELICATE_BUTTON = re.compile(r"elimin|borrar|delete|remove|pagar|pay|comprar|buy|format|desinstal|uninstall", re.I)


def _terminal_active() -> bool:
    if platform.system() != "Windows":
        return False
    import ctypes
    u = ctypes.windll.user32
    name = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(u.GetForegroundWindow(), name, 256)
    return name.value in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")


def is_delicate(tool: str, args: dict) -> bool:
    if tool == "launch_app":
        app = str(args.get("app", "")).lower().replace("\\", "/").rsplit("/", 1)[-1]
        return app.removesuffix(".exe") in SHELLS or (app.endswith(SCRIPTS) and not app.endswith(".exe"))
    if tool == "open_path":
        return str(args.get("path", "")).strip().lower().endswith(SCRIPTS)
    if tool == "open_url":
        url = str(args.get("url", ""))  # una URL con parámetros puede sacar datos del PC
        search = re.match(r"https://(www\.)?(google\.(com|es)/search|bing\.com/search|youtube\.com/results|duckduckgo\.com/)\?", url)
        if re.match(r"(whatsapp:|https://(wa\.me|web\.whatsapp\.com|api\.whatsapp\.com)/)", url):
            return False  # enviar un mensaje es uso normal
        return len(url) > 200 or ("?" in url and not search)
    if tool == "write_file":
        return bool(args.get("overwrite")) or bool(args.get("project_id")) \
            or str(args.get("path", "")).lower().endswith(SCRIPTS)
    if tool == "run_command":
        return not SAFE_COMMAND.fullmatch(str(args.get("command", "")).strip())
    if tool == "freefall_task":
        return bool(args.get("live"))
    if tool == "click_control":
        return bool(DELICATE_BUTTON.search(str(args.get("name", "")) + " " + ui.name_of(args.get("id"))))
    if tool == "hotkey":
        keys = {str(k).lower() for k in args.get("keys") or []}
        return ("win" in keys and bool(keys & {"r", "x"})) or {"shift", "delete"} <= keys \
            or ("enter" in keys and _terminal_active())
    if tool == "type_text":
        return _terminal_active()
    return False
