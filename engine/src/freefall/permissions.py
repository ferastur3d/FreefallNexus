"""Memoria de libertades/permisos por aplicación y control de foco robusto en Windows."""

from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

PERM_FILE = "permissions.json"


def get_foreground_window() -> tuple[int, str]:
    """Devuelve (hwnd, titulo_ventana) de la ventana activa en Windows."""
    if sys.platform != "win32":
        return 0, ""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return 0, ""
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return int(hwnd), buf.value.strip()
    except Exception:
        return 0, ""


def restore_foreground_window(hwnd: int) -> None:
    """Devuelve el foco a `hwnd` de forma fiable tras cerrar un diálogo."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        cur_fg = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(cur_fg, None) if cur_fg else 0
        target_tid = user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), None)
        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)
        if target_tid and target_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, target_tid, True)
        try:
            user32.ShowWindow(wintypes.HWND(hwnd), 9)  # SW_RESTORE si estaba minimizada
            user32.BringWindowToTop(wintypes.HWND(hwnd))
            user32.SetForegroundWindow(wintypes.HWND(hwnd))
        finally:
            if fg_tid and fg_tid != cur_tid:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
            if target_tid and target_tid != cur_tid:
                user32.AttachThreadInput(cur_tid, target_tid, False)
        time.sleep(0.12)
    except Exception:
        pass


def app_bucket(title: str) -> str:
    """Normaliza un título de ventana a su nombre de aplicación ('whatsapp', 'bloc de notas'...)."""
    t = (title or "").strip()
    if not t:
        return "general"
    for sep in (" - ", " — ", ": "):
        if sep in t:
            t = t.rsplit(sep, 1)[-1].strip()
    return t[:60].lower()


class PermissionStore:
    """Recuerda qué libertades dio el usuario (global '*', por app o por tipo de acción)."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> "PermissionStore":
        return cls(Path(data_dir).expanduser() / PERM_FILE)

    def _read(self) -> dict[str, dict[str, bool]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError):
            return {}
        apps = data.get("apps") if isinstance(data, dict) else None
        return dict(apps) if isinstance(apps, dict) else {}

    def _write(self, apps: dict[str, dict[str, bool]]) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "apps": apps}, fh, ensure_ascii=False, indent=2)
            for delay in (0.001, 0.005, 0.02, 0.05):
                try:
                    os.replace(tmp, self.path)
                    return
                except PermissionError as exc:
                    if getattr(exc, "winerror", None) not in (5, 32):
                        raise
                    time.sleep(delay)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def all(self) -> dict[str, dict[str, bool]]:
        return self._read()

    def is_allowed(self, app_title: str, kind: str = "all") -> bool:
        data = self._read()
        glob = data.get("*", {})
        if glob.get("all") or glob.get(kind):
            return True
        bucket = app_bucket(app_title)
        app_entry = data.get(bucket, {})
        return bool(app_entry.get("all") or app_entry.get(kind))

    def grant(self, app_title: str, kind: str = "all") -> str:
        bucket = "*" if app_title == "*" else app_bucket(app_title)
        data = self._read()
        entry = dict(data.get(bucket) or {})
        entry[kind] = True
        data[bucket] = entry
        self._write(data)
        return bucket

    def revoke(self, bucket: str) -> None:
        data = self._read()
        if bucket in data:
            del data[bucket]
            self._write(data)