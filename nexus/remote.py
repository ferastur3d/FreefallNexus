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


def _set_clipboard(text: str | None) -> str | None:
    """Pone texto en el portapapeles y devuelve el texto que había (o None)."""
    k32 = ctypes.windll.kernel32
    # En 64 bits hay que declarar los tipos o los punteros se truncan.
    k32.GlobalAlloc.restype = k32.GlobalLock.restype = u32.GetClipboardData.restype = ctypes.c_void_p
    k32.GlobalAlloc.argtypes = [W.UINT, ctypes.c_size_t]
    k32.GlobalLock.argtypes = k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u32.SetClipboardData.argtypes = [W.UINT, ctypes.c_void_p]
    for _ in range(20):  # otro programa puede tenerlo abierto un instante
        if u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("El portapapeles está ocupado por otro programa.")
    try:
        old = None
        h = u32.GetClipboardData(13)  # CF_UNICODETEXT
        if h:
            p = k32.GlobalLock(h)
            old = ctypes.wstring_at(p)
            k32.GlobalUnlock(h)
        if text is not None:
            buf = ctypes.create_unicode_buffer(text)
            size = ctypes.sizeof(buf)
            h = k32.GlobalAlloc(2, size)  # GMEM_MOVEABLE
            ctypes.memmove(k32.GlobalLock(h), buf, size)
            k32.GlobalUnlock(h)
            u32.EmptyClipboard()
            if not u32.SetClipboardData(13, h):
                raise RuntimeError("No se pudo copiar el texto al portapapeles.")
        return old
    finally:
        u32.CloseClipboard()


def type_text(text: str):
    """Un carácter se teclea; un texto se pega de una vez (teclearlo lo corrompía en el Bloc de notas)."""
    _need_windows()
    if len(text) > 4000:
        raise ValueError("Texto demasiado largo.")
    if text in ("\n", "\t"):
        return hotkey(["enter" if text == "\n" else "tab"])
    if len(text) == 1:
        raw = text.encode("utf-16-le")
        for i in range(0, len(raw), 2):
            unit = int.from_bytes(raw[i:i + 2], "little")
            _key(scan=unit, flags=4)
            _key(scan=unit, flags=6)
        return
    old = _set_clipboard(text.replace("\r\n", "\n").replace("\n", "\r\n"))
    hotkey(["ctrl", "v"])
    time.sleep(0.6)  # la aplicación lee el portapapeles después de la pulsación
    if old is not None:
        _set_clipboard(old)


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
