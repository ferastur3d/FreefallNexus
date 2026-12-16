"""Navegador interno controlado por Playwright (Microsoft Edge) para webs y formularios."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import Config

_DOM_SCRIPT = """
() => {
  const sel = 'input, textarea, select, button, a[href], [role="button"], [contenteditable="true"]';
  const els = [];
  let idx = 1;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    if (r.width < 4 || r.height < 4 || st.visibility === 'hidden' || st.display === 'none') continue;
    if (r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) continue;
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const labelEl = el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null;
    const name = (
      el.getAttribute('aria-label') ||
      (labelEl ? labelEl.innerText : '') ||
      el.getAttribute('placeholder') ||
      el.innerText ||
      el.getAttribute('name') ||
      el.id ||
      ''
    ).trim().replace(/\\s+/g, ' ').slice(0, 80);
    const val = (tag === 'input' || tag === 'textarea' || tag === 'select')
      ? (type === 'password' ? '***' : String(el.value || '').slice(0, 60))
      : '';
    el.setAttribute('data-ff-id', String(idx));
    els.push({
      n: idx,
      tag,
      type,
      role: el.getAttribute('role') || tag,
      name,
      value: val,
      x: Math.round(r.left + r.width / 2),
      y: Math.round(r.top + r.height / 2),
      w: Math.round(r.width),
      h: Math.round(r.height),
    });
    idx++;
    if (els.length >= 80) break;
  }
  return els;
}
"""


class InternalBrowser:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._pw = None
        self._ctx = None
        self.page = None
        self.width = 1280
        self.height = 800

    @property
    def active(self) -> bool:
        return self.page is not None and not self.page.is_closed()

    async def start(self, initial_url: str = "https://www.google.com") -> None:
        if self.active:
            return
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        profile = Path(self.cfg.data_dir).expanduser() / "browser-profile"
        profile.mkdir(parents=True, exist_ok=True)
        try:
            self._ctx = await self._pw.chromium.launch_persistent_context(
                user_data_dir=str(profile),
                channel="msedge",
                headless=True,
                viewport={"width": self.width, "height": self.height},
            )
        except Exception:
            self._ctx = await self._pw.chromium.launch_persistent_context(
                user_data_dir=str(profile),
                headless=True,
                viewport={"width": self.width, "height": self.height},
            )
        self.page = self._ctx.pages[0] if self._ctx.pages else await self._ctx.new_page()
        await self.goto(initial_url)

    @staticmethod
    def normalize_url(url: str) -> str:
        u = url.strip()
        if not u:
            raise ValueError("URL vacía")
        if "://" not in u:
            u = "https://" + u
        scheme = u.split(":", 1)[0].lower()
        if scheme not in ("http", "https"):
            raise ValueError("Solo se permiten URLs http:// o https://")
        return u

    async def goto(self, url: str) -> str:
        if not self.active:
            await self.start(url)
            return self.page.url
        target = self.normalize_url(url)
        await self.page.goto(target, wait_until="domcontentloaded", timeout=20000)
        return self.page.url

    async def back(self) -> None:
        if self.active:
            await self.page.go_back(wait_until="domcontentloaded", timeout=10000)

    async def forward(self) -> None:
        if self.active:
            await self.page.go_forward(wait_until="domcontentloaded", timeout=10000)

    async def reload(self) -> None:
        if self.active:
            await self.page.reload(wait_until="domcontentloaded", timeout=15000)

    async def snapshot(self) -> tuple[bytes, int, int, str, str]:
        if not self.active:
            await self.start()
        jpeg = await self.page.screenshot(type="jpeg", quality=75)
        title = ""
        try:
            title = await self.page.title()
        except Exception:
            pass
        return jpeg, self.width, self.height, self.page.url, title

    async def dom_elements(self) -> list[dict[str, Any]]:
        if not self.active:
            return []
        try:
            return await self.page.evaluate(_DOM_SCRIPT)
        except Exception:
            return []

    async def click_xy(self, x: int, y: int, button: str = "left", count: int = 1) -> None:
        if not self.active:
            await self.start()
        await self.page.mouse.click(x, y, button=button, click_count=count)

    async def scroll_xy(self, x: int, y: int, dx: int, dy: int) -> None:
        if not self.active:
            await self.start()
        await self.page.mouse.move(x, y)
        await self.page.mouse.wheel(dx, dy)

    async def type_text(self, text: str) -> None:
        if not self.active:
            await self.start()
        await self.page.keyboard.type(text, delay=12)

    async def press_combo(self, keys: list[str]) -> None:
        if not self.active:
            await self.start()
        pw_map = {
            "return": "Enter",
            "escape": "Escape",
            "tab": "Tab",
            "space": " ",
            "delete": "Backspace",
            "forwarddelete": "Delete",
            "cmd": "Meta",
            "control": "Control",
            "option": "Alt",
            "shift": "Shift",
            "up": "ArrowUp",
            "down": "ArrowDown",
            "left": "ArrowLeft",
            "right": "ArrowRight",
        }
        mapped = [pw_map.get(k, k) for k in keys]
        await self.page.keyboard.press("+".join(mapped))

    async def click_el(self, n: int) -> None:
        loc = self.page.locator(f'[data-ff-id="{n}"]').first
        await loc.click(timeout=5000)

    async def fill_el(self, n: int, text: str) -> None:
        loc = self.page.locator(f'[data-ff-id="{n}"]').first
        tag = await loc.evaluate("el => el.tagName.toLowerCase()")
        if tag == "select":
            await loc.select_option(label=text)
        else:
            await loc.fill(text)

    async def close(self) -> None:
        if self._ctx is not None:
            try:
                await self._ctx.close()
            except Exception:
                pass
            self._ctx = None
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass
            self._pw = None
        self.page = None