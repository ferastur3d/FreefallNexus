"""Manejo de aplicaciones como un usuario: ver controles (UI Automation), clic real y escritura."""
from __future__ import annotations

import time

from . import remote

USEFUL = {"Button", "Edit", "ComboBox", "MenuItem", "TabItem", "CheckBox", "RadioButton", "ListItem",
          "Hyperlink", "Document", "Text", "DataItem", "TreeItem"}
_LAST: dict[int, object] = {}  # id -> control de la última inspección


def _window(title: str):
    from pywinauto import Desktop
    t = (title or "").lower().strip()
    for _ in range(16):  # espera hasta 8 s a que la ventana aparezca
        for w in Desktop(backend="uia").windows():
            try:
                if t and t in w.window_text().lower():
                    w.set_focus()  # la restaura y la pone delante
                    return w
            except Exception:
                continue
        time.sleep(0.5)
    raise ValueError(f"No encuentro la ventana «{title}».")


def _scan(w) -> list[tuple[str, str, object]]:
    found = []
    for c in w.descendants():
        try:
            info = c.element_info
            name, kind = (info.name or "").strip(), info.control_type or ""
            if kind in USEFUL and (name or kind in ("Edit", "Document", "ComboBox")) and c.is_visible():
                found.append((name[:100], kind, c))
        except Exception:
            continue
    return found


def inspect(title: str, limit: int = 150) -> dict:
    w = _window(title)
    found = _scan(w)
    if len(found) < 5:  # las apps web (WhatsApp) tardan en publicar sus controles
        time.sleep(2)
        found = _scan(w)
    # Primero campos y botones; los textos sueltos solo si queda sitio.
    found.sort(key=lambda f: f[1] == "Text")
    _LAST.clear()
    out = []
    for i, (name, kind, c) in enumerate(found[:limit]):
        _LAST[i] = c
        out.append({"id": i, "type": kind, "name": name, "enabled": bool(c.is_enabled())})
    return {"window": w.window_text(), "controls": out}


def name_of(i) -> str:
    try:
        return _LAST[int(i)].element_info.name or ""
    except Exception:
        return ""


def _control(title: str, name: str = "", id=None):
    w = _window(title)
    if id is not None and int(id) in _LAST:
        return _LAST[int(id)]
    wanted = (name or "").strip().lower()
    found = _scan(w)
    for exact in (True, False):
        for n, _, c in found:
            if wanted and (n.lower() == wanted if exact else wanted in n.lower()):
                return c
    raise ValueError(f"No encuentro el control «{name}». Vuelve a inspeccionar la ventana.")


def click(title: str, name: str = "", id=None) -> dict:
    c = _control(title, name, id)
    c.click_input()
    time.sleep(0.7)
    return {"ok": True, "clicked": c.element_info.name}


def set_text(title: str, text: str, name: str = "", id=None) -> dict:
    c = _control(title, name, id)
    c.click_input()  # clic real para que coja el foco
    time.sleep(0.3)
    remote.hotkey(["ctrl", "a"])
    if text:
        remote.type_text(text)
    else:
        remote.hotkey(["delete"])
    return {"ok": True, "control": c.element_info.name, "characters": len(text)}
