"""Control del PC: sistema (comandos, procesos, archivos) y escritorio (UI Automation).

Principio: este módulo SOLO ejecuta. Quién decide si una acción necesita
confirmación es ``copilot.py`` (registro ``actions``). Aun así aquí hay una lista
de bloqueo de comandos destructivos que no se ejecutan nunca, ni confirmados:
formatear discos, borrar el arranque, vaciar el registro, etc. Para eso, la
persona debe usar Windows directamente.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from . import remote, ui
from .config import CAPTURES, WORKSPACE, get_settings

IS_WIN = platform.system() == "Windows"

BLOCKED_COMMANDS = [
    r"(?<![-\w])format(\.com)?\s+[a-z]:", r"\bformat-volume\b", r"\bdiskpart\b", r"\bbcdedit\b", r"\bcipher\s+/w", r"\bvssadmin\s+delete",
    r"\bwbadmin\s+delete", r"\bremove-item\b[^|]*-recurse[^|]*\b[a-z]:\\\s*(['\"]|$|\s)", r"\brd\s+/s\s+/q\s+[a-z]:\\\s*$",
    r"\bdel\s+/[fsq].*\s+[a-z]:\\\*", r"\breg\s+delete\s+hk(lm|cr)", r"\bclear-disk\b", r"\binitialize-disk\b",
    r"\bset-mppreference\b.*disable", r"\bnetsh\s+advfirewall\s+set\s+\w+\s+state\s+off", r"\brm\s+-rf\s+/(\s|$)",
    r"\bmkfs\.",
    # Borrado recursivo de carpetas del sistema (aunque se confirme).
    r"\b(remove-item|rm|rmdir|rd|del|erase|ri)\b[^|;]*[a-z]:\\(windows|program files|programdata|users\\?\s*($|['\"]))",
    r"\b(remove-item|rm|rmdir|rd|del|erase|ri)\b[^|;]*\$env:(windir|systemroot|programfiles)",
    r"\bdd\s+if=.*of=/dev/", r"invoke-expression.*downloadstring", r"\biex\b.*\(new-object\s+net\.webclient",
    # Descargar y ejecutar, o ejecutar código ofuscado: imposible de revisar antes de confirmar.
    r"\s-(e|ec|enc|encodedcommand)\s+[a-z0-9+/=]{8,}",
    r"\b(iwr|irm|invoke-webrequest|invoke-restmethod|curl|wget)\b[^|]*\|\s*(iex|invoke-expression|sh|bash|cmd|powershell|pwsh|python)\b",
    r"\biex\s*\(\s*(iwr|irm|invoke-webrequest|invoke-restmethod)\b",
    r"\bmshta\s+https?:", r"\bregsvr32\b.*\/i:https?:", r"\bcertutil\b.*-urlcache",
]


class Blocked(RuntimeError):
    pass


def check_command(cmd: str) -> None:
    low = cmd.lower()
    for pat in BLOCKED_COMMANDS:
        if re.search(pat, low):
            raise Blocked("Comando bloqueado por seguridad (destructivo o de descarga y ejecución remota). "
                          "Si de verdad lo necesitas, hazlo tú directamente en Windows.")


def run_command(command: str, shell: str | None = None, cwd: str | None = None, timeout: int | None = None) -> dict:
    """Ejecuta un comando y devuelve stdout/stderr/código. Sin ventana, con tiempo límite."""
    command = (command or "").strip()
    if not command:
        raise ValueError("Comando vacío.")
    check_command(command)
    s = get_settings()
    shell = (shell or s.get("shell") or "powershell").lower()
    timeout = int(timeout or s.get("command_timeout") or 120)
    workdir = cwd if cwd and Path(cwd).is_dir() else str(WORKSPACE)
    if IS_WIN:
        if shell in ("powershell", "ps", "pwsh"):
            exe = shutil.which("pwsh") or "powershell"
            argv = [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + command]
        else:
            argv = ["cmd", "/d", "/s", "/c", command]
        flags = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
    else:
        argv = ["/bin/sh", "-c", command]
        flags = 0
    t0 = time.time()
    try:
        proc = subprocess.run(argv, capture_output=True, cwd=workdir, timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "stdout": "", "stderr": f"Tiempo agotado ({timeout}s).", "seconds": timeout}
    out = proc.stdout.decode("utf-8", errors="replace")
    err = proc.stderr.decode("utf-8", errors="replace")
    return {"exit_code": proc.returncode, "stdout": out[-20000:], "stderr": err[-8000:], "seconds": round(time.time() - t0, 2),
            "cwd": workdir}


def open_target(target: str) -> dict:
    """Abre una URL, un archivo o una carpeta con su aplicación predeterminada."""
    target = (target or "").strip()
    if re.match(r"^https?://", target, re.I):
        webbrowser.open(target)
        return {"opened": target, "kind": "url"}
    if IS_WIN and target.lower().startswith("whatsapp:"):
        os.startfile(target)  # abre la app de WhatsApp en el chat indicado
        time.sleep(3)
        return {"opened": target, "kind": "app"}
    p = Path(os.path.expandvars(os.path.expanduser(target)))
    if not p.exists():
        raise ValueError("No existe esa ruta.")
    if IS_WIN:
        os.startfile(str(p))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])
    return {"opened": str(p), "kind": "path"}


def launch_app(app: str, args: str = "") -> dict:
    app = (app or "").strip()
    if not app:
        raise ValueError("Indica la aplicación.")
    check_command(app + " " + args)
    if IS_WIN:
        # Start-Process resuelve nombres como notepad, calc, code, excel o rutas .exe/.lnk.
        cmd = f"Start-Process -FilePath '{app.replace(chr(39), chr(39) * 2)}' -ErrorAction Stop"
        if args:
            cmd += f" -ArgumentList '{args.replace(chr(39), chr(39) * 2)}'"
        res = run_command(cmd, "powershell", timeout=20)
        if res.get("exit_code") != 0:
            raise RuntimeError(f"No se pudo abrir «{app}»: {res.get('stderr', '')[:400]}")
        time.sleep(1.5)  # deja que la ventana aparezca antes de escribir en ella
        return res
    exe = shutil.which(app) or app
    subprocess.Popen([exe] + (args.split() if args else []))
    return {"launched": exe}


def write_any_file(path: str, content: str, overwrite: bool = False) -> dict:
    p = Path(os.path.expandvars(os.path.expanduser(path)))
    if not p.is_absolute():
        p = WORKSPACE / p
    p = p.resolve()
    if p.exists() and p.is_dir():
        raise ValueError("La ruta es una carpeta.")
    backup = ""
    if p.exists():
        if not overwrite:
            raise ValueError("El archivo ya existe. Confirma sobrescribirlo (overwrite=true).")
        from .config import BACKUPS
        (BACKUPS / "sistema").mkdir(parents=True, exist_ok=True)
        backup = str(BACKUPS / "sistema" / f"{p.name}.{time.strftime('%Y%m%d-%H%M%S')}.bak")
        shutil.copy2(p, backup)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, "utf-8")
    return {"path": str(p), "bytes": len(content.encode()), "backup": backup}


def read_any_file(path: str, limit: int = 60000) -> dict:
    p = Path(os.path.expandvars(os.path.expanduser(path)))
    if not p.is_absolute():
        p = WORKSPACE / p
    from .config import DATA
    from .security import is_sensitive, is_text_file, redact
    real = p.resolve()
    if is_sensitive(real) or is_sensitive(p):
        raise ValueError("Archivo sensible: no se lee desde el copiloto.")
    # La carpeta de datos de Nexus (BD, ajustes, copias, capturas) nunca se lee desde el chat.
    data = Path(DATA).resolve()
    if real == data or data in real.parents:
        raise ValueError("Los datos internos de Nexus no se leen desde el copiloto.")
    if not real.is_file():
        raise ValueError("No existe ese archivo.")
    if not is_text_file(real):
        return {"path": str(real), "binary": True, "size": real.stat().st_size}
    # Lo leído puede acabar en un proveedor de IA externo: se ocultan claves y contraseñas.
    return {"path": str(real), "content": redact(real.read_text("utf-8", errors="replace")[:limit])}


def list_any_dir(path: str, limit: int = 300) -> dict:
    p = Path(os.path.expandvars(os.path.expanduser(path or str(Path.home()))))
    if not p.is_dir():
        raise ValueError("No es una carpeta.")
    out = []
    for ch in sorted(p.iterdir(), key=lambda x: x.name.lower())[:limit]:
        try:
            out.append({"name": ch.name, "dir": ch.is_dir(), "size": 0 if ch.is_dir() else ch.stat().st_size})
        except OSError:
            out.append({"name": ch.name, "error": "sin acceso"})
    return {"path": str(p), "entries": out}


def system_info() -> dict:
    info = {"os": platform.platform(), "machine": platform.machine(), "python": sys.version.split()[0],
            "user": os.environ.get("USERNAME") or os.environ.get("USER", ""), "home": str(Path.home()),
            "workspace": str(WORKSPACE)}
    try:
        import psutil
        vm = psutil.virtual_memory()
        info.update({"cpu_percent": psutil.cpu_percent(interval=0.3), "cpus": psutil.cpu_count(),
                     "ram_total_gb": round(vm.total / 2**30, 1), "ram_used_percent": vm.percent,
                     "disks": [{"device": d.device, "mount": d.mountpoint,
                                "free_gb": round(psutil.disk_usage(d.mountpoint).free / 2**30, 1),
                                "total_gb": round(psutil.disk_usage(d.mountpoint).total / 2**30, 1)}
                               for d in psutil.disk_partitions(all=False) if _usable(d.mountpoint)],
                     "boot_time": psutil.boot_time()})
    except Exception as e:
        info["psutil"] = f"no disponible: {e}"
    return info


def _usable(mount: str) -> bool:
    try:
        import psutil
        psutil.disk_usage(mount)
        return True
    except Exception:
        return False


def processes(limit: int = 60, query: str = "") -> list[dict]:
    try:
        import psutil
    except ImportError:
        return []
    out = []
    for p in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent", "username"]):
        try:
            name = p.info["name"] or ""
            if query and query.lower() not in name.lower():
                continue
            out.append({"pid": p.info["pid"], "name": name, "mem_mb": round((p.info["memory_info"].rss if p.info["memory_info"] else 0) / 2**20, 1),
                        "user": p.info.get("username") or ""})
        except Exception:
            continue
    return sorted(out, key=lambda x: -x["mem_mb"])[:limit]


def kill_process(pid: int) -> dict:
    import psutil
    if pid in (0, 4) or pid == os.getpid():
        raise ValueError("Proceso protegido.")
    p = psutil.Process(pid)
    name = p.name()
    if name.lower() in {"csrss.exe", "wininit.exe", "winlogon.exe", "lsass.exe", "services.exe", "smss.exe", "system"}:
        raise ValueError("Proceso crítico de Windows: no se cierra desde aquí.")
    p.terminate()
    return {"pid": pid, "name": name, "terminated": True}


# ── Escritorio (pantalla, ventanas, UI Automation) ─────────────────────────
def desktop_status() -> dict:
    if not IS_WIN:
        return {"supported": False, "message": "El control de escritorio está disponible en Windows."}
    try:
        import pyautogui
        title = ""
        try:
            import pygetwindow
            w = pygetwindow.getActiveWindow()
            title = w.title if w else ""
        except Exception:
            pass
        return {"supported": True, "backend": "PyAutoGUI + UIA", "screen": list(pyautogui.size()), "active_window": title}
    except Exception as e:
        return {"supported": False, "message": "Instala requirements-windows.txt para el control de escritorio: " + str(e)[:160]}


def screenshot() -> dict:
    path = CAPTURES / f"pantalla-{time.strftime('%Y%m%d-%H%M%S')}.png"
    try:
        import mss
        import mss.tools
        with mss.mss() as s:
            shot = s.grab(s.monitors[0])
            mss.tools.to_png(shot.rgb, shot.size, output=str(path))
    except Exception:
        import pyautogui
        pyautogui.screenshot().save(path)
    # Conserva solo las 30 últimas capturas.
    caps = sorted(CAPTURES.glob("pantalla-*.png"))
    for old in caps[:-30]:
        old.unlink(missing_ok=True)
    return {"file": path.name, "url": f"/api/pc/captures/{path.name}"}


def windows() -> list[dict]:
    if not IS_WIN:
        return []
    try:
        from pywinauto import Desktop
        out = []
        for w in Desktop(backend="uia").windows():
            try:
                t = w.window_text().strip()
                if t and w.is_visible():
                    out.append({"title": t, "handle": int(w.handle)})
            except Exception:
                pass
        return out[:100]
    except Exception:
        return []


def _find_window(title: str):
    from pywinauto import Desktop
    t = (title or "").lower().strip()
    for w in Desktop(backend="uia").windows():
        try:
            if w.is_visible() and t and t in w.window_text().lower():
                return w
        except Exception:
            continue
    return None


def inspect_window(title: str | None = None, limit: int = 150) -> dict:
    if not IS_WIN:
        raise RuntimeError("La inspección UIA requiere Windows.")
    if title:
        return ui.inspect(title)
    from pywinauto import Desktop
    target = _find_window(title) if title else None
    if target is None:
        for w in Desktop(backend="uia").windows():
            try:
                if w.is_visible() and (not title or w.has_focus()):
                    target = w
                    break
            except Exception:
                pass
    if target is None:
        return {"window": "", "controls": []}
    out = []
    for i, c in enumerate(target.descendants()):
        if i >= min(limit, 300):
            break
        try:
            info = c.element_info
            name = (info.name or "").strip()
            typ = info.control_type or ""
            if name or typ in ("Button", "Edit", "ComboBox", "MenuItem", "TabItem", "CheckBox", "RadioButton"):
                out.append({"name": name[:180], "type": typ, "enabled": bool(c.is_enabled()), "visible": bool(c.is_visible())})
        except Exception:
            pass
    return {"window": target.window_text(), "controls": out}


ALLOWED_KEYS = {"ctrl", "alt", "shift", "win", "enter", "tab", "esc", "escape", "space", "backspace", "delete", "up", "down",
                "left", "right", "home", "end", "pgup", "pgdn", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10",
                "f11", "f12"} | set("abcdefghijklmnopqrstuvwxyz0123456789")


def desktop_action(action: str, payload: dict) -> dict:
    if not IS_WIN:
        raise RuntimeError("El control de escritorio solo está habilitado en Windows.")
    import pyautogui
    pyautogui.FAILSAFE = True  # mover el ratón a una esquina aborta
    args = (str(payload.get("title", "")),)
    if action == "click_control":
        return ui.click(*args, str(payload.get("name", "")), payload.get("id"))
    if action == "set_control_text":
        return ui.set_text(*args, str(payload.get("text", "")), str(payload.get("name", "")), payload.get("id"))
    if action == "activate_window":
        w = _find_window(str(payload.get("title", "")))
        if not w:
            raise ValueError("No se encontró esa ventana visible.")
        w.set_focus()
        return {"ok": True, "window": w.window_text()}
    if action in ("click_control", "set_control_text"):
        w = _find_window(str(payload.get("title", "")))
        if not w:
            raise ValueError("No se encontró esa ventana visible.")
        name = str(payload.get("name", "")).strip().lower()
        matches = [c for c in w.descendants() if (c.element_info.name or "").strip().lower() == name and c.is_visible() and c.is_enabled()]
        if not matches:
            raise ValueError("No se encontró un control visible y habilitado con ese nombre exacto.")
        if action == "click_control":
            matches[0].click_input()
        else:
            text = str(payload.get("text", ""))
            if len(text) > 4000:
                raise ValueError("Texto demasiado largo.")
            matches[0].set_edit_text(text)
        return {"ok": True, "window": w.window_text(), "control": payload.get("name")}
    if action == "click":
        x, y = int(payload.get("x", -1)), int(payload.get("y", -1))
        w, h = pyautogui.size()
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError("Coordenadas fuera de pantalla.")
        pyautogui.click(x, y)
        return {"ok": True, "x": x, "y": y}
    if action == "type":
        text = str(payload.get("text", ""))
        if len(text) > 4000:
            raise ValueError("Texto demasiado largo.")
        remote.type_text(text)  # pyautogui se saltaba á, ñ, €…
        return {"ok": True, "characters": len(text)}
    if action == "hotkey":
        keys = [str(k).lower() for k in payload.get("keys", [])]
        if not keys or len(keys) > 4 or any(k not in ALLOWED_KEYS for k in keys):
            raise ValueError("Combinación de teclas no permitida.")
        pyautogui.hotkey(*keys)
        return {"ok": True, "keys": keys}
    raise ValueError("Acción de escritorio no permitida.")
