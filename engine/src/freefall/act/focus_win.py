"""Lectura ligera del elemento con foco en Windows (UI Automation)."""

from __future__ import annotations

import sys


def focused_element_win() -> dict | None:
    """Devuelve {role, title} del control enfocado en Windows, o None."""
    if sys.platform != "win32":
        return None
    try:
        import uiautomation as auto
    except ImportError:
        return None
    try:
        with auto.UIAutomationInitializerInThread():
            ctrl = auto.GetFocusedControl()
            if not ctrl:
                return None
            ctype = str(ctrl.ControlTypeName or "")
            role = {
                "EditControl": "AXTextField",
                "DocumentControl": "AXTextArea",
                "ComboBoxControl": "AXComboBox",
                "ButtonControl": "AXButton",
                "CheckBoxControl": "AXCheckBox",
                "RadioButtonControl": "AXRadioButton",
                "MenuItemControl": "AXMenuItem",
                "HyperlinkControl": "AXLink",
                "ListItemControl": "AXRow",
            }.get(ctype, ctype or "AXUnknown")
            title = (ctrl.Name or "").strip()
            out = {"role": role}
            if title:
                out["title"] = title[:120]
            return out
    except Exception:
        return None