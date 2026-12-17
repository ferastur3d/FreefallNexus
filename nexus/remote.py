"""Ratón, teclado y pantalla reales en Windows (SendInput). Monitor principal."""
from __future__ import annotations

import ctypes
import io
import platform
import time

IS_WIN = platform.system() == "Windows"
if IS_WIN:
    from ctypes import wintypes as W
    u32 = ctypes.windll.user32
    try:  # sin esto, con la pantalla al 125/150 % los clics caen desplazados
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        u32.SetProcessDPIAware()

    class MI(ctypes.Structure):
        _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("data", W.DWORD), ("flags", W.DWORD),
                    ("time", W.DWORD), ("extra", ctypes.c_size_t)]

    class KI(ctypes.Structure):
        _fields_ = [("vk", W.WORD), ("scan", W.WORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", ctypes.c_size_t)]

    class UNION(ctypes.Union):
        _fields_ = [("mi", MI), ("ki", KI)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", W.DWORD), ("u", UNION)]

VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 13, "tab": 9, "esc": 27, "escape": 27,
      "space": 32, "backspace": 8, "delete": 46, "up": 38, "down": 40, "left": 37, "right": 39,
      "home": 36, "end": 35, "pgup": 33, "pgdn": 34, **{f"f{i}": 111 + i for i in range(1, 13)}}
BUTTONS = {"left": (2, 4), "right": (8, 16), "middle": (32, 64)}


def _need_windows():
    if not IS_WIN:
        raise RuntimeError("El control remoto solo funciona en Windows.")


def _send(item):
    if u32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT)) != 1:
        raise RuntimeError("Windows rechazó la entrada (pantalla bloqueada o ventana de administrador).")


def _mouse(flags, x=0, y=0, data=0):
    _send(INPUT(0, UNION(mi=MI(x, y, data & 0xFFFFFFFF, flags, 0, 0))))


def _key(vk=0, scan=0, flags=0):
    _send(INPUT(1, UNION(ki=KI(vk, scan, flags, 0, 0))))


def move(x: float, y: float):
    """x, y entre 0 y 1 sobre el monitor principal."""
    if not (0 <= x <= 1 and 0 <= y <= 1):
        raise ValueError("Coordenadas fuera de pantalla.")
    _mouse(0x8001, round(x * 65535), round(y * 65535))


def click(x: float, y: float, button: str = "left"):
    _need_windows()
    down, up = BUTTONS[button]
    move(x, y)
    _mouse(down)
    _mouse(up)


def drag(x: float, y: float, x2: float, y2: float):
    _need_windows()
    move(x, y)
    _mouse(2)
    try:
        for i in range(1, 11):
            move(x + (x2 - x) * i / 10, y + (y2 - y) * i / 10)
            time.sleep(0.015)
    finally:
        _mouse(4)


def scroll(x: float, y: float, steps: int):
    _need_windows()
    move(x, y)
    _mouse(0x0800, data=max(-10, min(10, steps)) * 120)


def type_text(text: str):
    """Escribe cualquier carácter (á, ñ, €, @, emojis) sin depender del teclado."""
    _need_windows()
    if len(text) > 4000:
        raise ValueError("Texto demasiado largo.")
    for ch in text.replace("\r\n", "\n"):
        if ch in "\n\t":
            hotkey(["enter" if ch == "\n" else "tab"])
            continue
        raw = ch.encode("utf-16-le")
        for i in range(0, len(raw), 2):
            unit = int.from_bytes(raw[i:i + 2], "little")
            _key(scan=unit, flags=4)
            _key(scan=unit, flags=6)
        time.sleep(0.005)


def hotkey(keys: list[str]):
    _need_windows()
    codes = []
    for k in (str(k).lower() for k in keys[:4]):
        if k in VK:
            codes.append(VK[k])
        elif len(k) == 1 and k.isascii() and k.isalnum():
            codes.append(ord(k.upper()))
        else:
            raise ValueError(f"Tecla no permitida: {k}")
    ext = {33, 34, 35, 36, 37, 38, 39, 40, 46, 0x5B}
    try:
        for c in codes:
            _key(vk=c, flags=1 if c in ext else 0)
    finally:
        for c in reversed(codes):
            _key(vk=c, flags=3 if c in ext else 2)


def frame(max_width: int = 1600) -> bytes:
    _need_windows()
    import mss
    from PIL import Image
    with mss.mss() as s:
        shot = s.grab(s.monitors[1])
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    img.thumbnail((max_width, max_width))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=60)
    return out.getvalue()


def handle(d: dict) -> dict:
    kind = d.get("kind")
    if kind == "click":
        click(float(d["x"]), float(d["y"]), d.get("button", "left"))
    elif kind == "drag":
        drag(*(float(d[k]) for k in ("x", "y", "x2", "y2")))
    elif kind == "scroll":
        scroll(float(d["x"]), float(d["y"]), int(d["steps"]))
    elif kind == "text":
        type_text(str(d.get("text", "")))
    elif kind == "keys":
        hotkey(list(d.get("keys") or []))
    else:
        raise ValueError("Orden desconocida.")
    return {"ok": True}
