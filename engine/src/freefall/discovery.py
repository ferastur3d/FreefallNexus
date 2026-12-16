"""Radar de IAs locales y registro de permiso en primera conexión."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from .config import Config, _is_loopback, save_user_config, split_spec

TRUST_FILE = "trusted-local.json"
PROBE_TIMEOUT = httpx.Timeout(0.6, connect=0.35)

# Patrones para detectar modelos VLM cuando el servidor no expone metadatos explícitos.
_VISION_HINT = re.compile(
    r"(?:vl|vision|llava|minicpm[-_]?v|internvl|pixtral|moondream|cogvlm|"
    r"qwen2\.?5[-_]?vl|qwen3[-_]?vl|gemma[-_]?3|llama[-_]?3\.2.*vision)",
    re.I,
)
_STT_HINT = re.compile(r"whisper|parakeet|canary|asr", re.I)
_DECIDER_HINT = re.compile(r"nemotron|decision", re.I)


@dataclass
class DiscoveredModel:
    vendor: str            # ollama | lmstudio | vllm | openai-compatible | whisper-local | nemotron
    model_id: str          # ej. qwen3-vl:8b
    spec: str              # ej. ollama:qwen3-vl:8b
    base_url: str          # ej. http://localhost:11434/v1
    server_name: str       # ej. Ollama, LM Studio, llama.cpp
    role: str = "planner"  # planner | stt | decider
    vision: bool | None = None
    loaded: bool = False
    trusted: bool = False
    size_gb: float | None = None


@dataclass
class DiscoveryReport:
    models: list[DiscoveredModel] = field(default_factory=list)
    servers_up: list[tuple[str, str, int]] = field(default_factory=list)  # (server_name, base_url, n_models)

    def planners(self) -> list[DiscoveredModel]:
        items = [m for m in self.models if m.role == "planner"]
        return sorted(
            items,
            key=lambda m: (
                m.vision is not True,
                not m.loaded,
                not m.trusted,
                {"ollama": 0, "lmstudio": 1, "vllm": 2}.get(m.vendor, 3),
                m.spec,
            ),
        )

    def stt_models(self) -> list[DiscoveredModel]:
        return [m for m in self.models if m.role == "stt"]


# ------------------------------------------------------------ almacén de permisos
class TrustedLocalStore:
    """Guarda qué endpoints/modelos locales aprobó el usuario (nunca sin permiso)."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> "TrustedLocalStore":
        return cls(Path(data_dir).expanduser() / TRUST_FILE)

    def _read(self) -> dict[str, dict[str, Any]]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            return {}
        approved = raw.get("approved") if isinstance(raw, dict) else None
        return dict(approved) if isinstance(approved, dict) else {}

    def _write(self, approved: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "approved": approved}, fh, ensure_ascii=False, indent=2)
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

    @staticmethod
    def _norm_url(url: str) -> str:
        return (url or "").strip().rstrip("/").lower()

    def all(self) -> dict[str, dict[str, Any]]:
        return self._read()

    def is_trusted(self, spec: str, base_url: str) -> bool:
        entry = self._read().get(spec)
        if not isinstance(entry, dict):
            return False
        return self._norm_url(entry.get("base_url", "")) == self._norm_url(base_url)

    def approve(self, spec: str, base_url: str, role: str = "planner") -> None:
        vendor, model = split_spec(spec)
        data = self._read()
        data[spec] = {
            "vendor": vendor,
            "model_id": model,
            "base_url": base_url.rstrip("/"),
            "role": role,
            "approved_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }
        self._write(data)

    def revoke(self, spec: str) -> bool:
        data = self._read()
        if spec not in data:
            return False
        del data[spec]
        self._write(data)
        return True


# ------------------------------------------------------------ radar de servidores
def _is_safe_loopback(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and _is_loopback(parts.hostname)


def _origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


async def _probe_ollama(c: httpx.AsyncClient, base_url: str, trust: TrustedLocalStore) -> tuple[str, list[DiscoveredModel]]:
    root = _origin(base_url)
    r = await c.get(f"{root}/api/tags")
    if r.status_code != 200:
        return "", []
    tags = r.json().get("models")
    if not isinstance(tags, list):
        return "", []

    loaded: set[str] = set()
    try:
        ps = await c.get(f"{root}/api/ps")
        if ps.status_code == 200:
            loaded = {m.get("name", "") for m in ps.json().get("models", []) if isinstance(m, dict)}
    except Exception:
        pass

    async def inspect_one(entry: dict[str, Any]) -> DiscoveredModel | None:
        name = entry.get("name") or entry.get("model")
        if not isinstance(name, str) or not name:
            return None
        spec = f"ollama:{name}"
        details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
        families = [str(f).lower() for f in (details.get("families") or [])]
        vision: bool | None = None
        if any(f in ("clip", "mllama", "qwen2vl", "qwen3vl") or "vision" in f for f in families):
            vision = True
        try:
            show = await c.post(f"{root}/api/show", json={"name": name})
            if show.status_code == 200:
                caps = show.json().get("capabilities")
                if isinstance(caps, list):
                    vision = "vision" in caps
        except Exception:
            pass
        if vision is None and _VISION_HINT.search(name):
            vision = True
        size_raw = entry.get("size")
        size_gb = round(size_raw / (1024**3), 1) if isinstance(size_raw, (int, float)) and size_raw > 0 else None
        return DiscoveredModel(
            vendor="ollama",
            model_id=name,
            spec=spec,
            base_url=f"{root}/v1",
            server_name="Ollama",
            role="planner",
            vision=vision,
            loaded=name in loaded,
            trusted=trust.is_trusted(spec, f"{root}/v1"),
            size_gb=size_gb,
        )

    items = await asyncio.gather(*(inspect_one(e) for e in tags[:20] if isinstance(e, dict)))
    models = [m for m in items if m is not None]
    return "Ollama", models


async def _probe_lmstudio(c: httpx.AsyncClient, base_url: str, trust: TrustedLocalStore) -> tuple[str, list[DiscoveredModel]]:
    root = _origin(base_url)
    # LM Studio expone /api/v0/models con tipo ("vlm"|"llm") y estado ("loaded").
    try:
        r0 = await c.get(f"{root}/api/v0/models")
        if r0.status_code == 200 and isinstance(r0.json().get("data"), list):
            models = []
            for row in r0.json()["data"]:
                if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                    continue
                mid = row["id"]
                mtype = str(row.get("type") or "").lower()
                if mtype == "embeddings":
                    continue
                spec = f"lmstudio:{mid}"
                models.append(
                    DiscoveredModel(
                        vendor="lmstudio",
                        model_id=mid,
                        spec=spec,
                        base_url=base_url,
                        server_name="LM Studio",
                        role="planner",
                        vision=True if mtype == "vlm" else (False if mtype == "llm" else bool(_VISION_HINT.search(mid))),
                        loaded=str(row.get("state") or "").lower() == "loaded",
                        trusted=trust.is_trusted(spec, base_url),
                    )
                )
            return "LM Studio", models
    except Exception:
        pass
    return await _probe_openai_compat(c, "lmstudio", "LM Studio", base_url, trust)


async def _probe_openai_compat(
    c: httpx.AsyncClient, vendor: str, label: str, base_url: str, trust: TrustedLocalStore
) -> tuple[str, list[DiscoveredModel]]:
    r = await c.get(f"{base_url}/models")
    if r.status_code != 200:
        return "", []
    payload = r.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return "", []
    models: list[DiscoveredModel] = []
    for row in data:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        mid = row["id"]
        role = "decider" if _DECIDER_HINT.search(mid) else "planner"
        spec = f"nemotron:{mid}" if role == "decider" else f"{vendor}:{mid}"
        vision = True if _VISION_HINT.search(mid) else None
        if isinstance(row.get("capabilities"), dict) and isinstance(row["capabilities"].get("vision"), bool):
            vision = row["capabilities"]["vision"]
        models.append(
            DiscoveredModel(
                vendor="nemotron" if role == "decider" else vendor,
                model_id=mid,
                spec=spec,
                base_url=base_url,
                server_name=label,
                role=role,
                vision=vision,
                loaded=True,
                trusted=trust.is_trusted(spec, base_url),
            )
        )
    return label, models


async def _probe_whisper_local(c: httpx.AsyncClient, base_url: str, trust: TrustedLocalStore) -> tuple[str, list[DiscoveredModel]]:
    root = _origin(base_url)
    ok = False
    model_id = "whisper-1"
    for url in (f"{base_url}/models", root):
        try:
            r = await c.get(url)
            if r.status_code < 400:
                ok = True
                if url.endswith("/models"):
                    data = r.json().get("data") if "json" in r.headers.get("content-type", "") else None
                    if isinstance(data, list) and data and isinstance(data[0], dict) and data[0].get("id"):
                        model_id = str(data[0]["id"])
                break
        except Exception:
            continue
    if not ok:
        return "", []
    spec = f"whisper-local:{model_id}"
    return "Whisper Local", [
        DiscoveredModel(
            vendor="whisper-local",
            model_id=model_id,
            spec=spec,
            base_url=base_url,
            server_name="Whisper Local",
            role="stt",
            vision=False,
            loaded=True,
            trusted=trust.is_trusted(spec, base_url),
        )
    ]


async def discover_local(cfg: Config) -> DiscoveryReport:
    """Escanea servidores de IA locales en loopback en paralelo (<0,6 s)."""
    trust = TrustedLocalStore.in_data_dir(cfg.data_dir)
    targets: list[tuple[str, str, str]] = [
        ("ollama", "Ollama", cfg.base_url_unchecked("ollama") or "http://localhost:11434/v1"),
        ("lmstudio", "LM Studio", cfg.base_url_unchecked("lmstudio") or "http://localhost:1234/v1"),
        ("vllm", "vLLM", cfg.base_url_unchecked("vllm") or "http://localhost:8000/v1"),
        ("openai-compatible", "llama.cpp", "http://127.0.0.1:8080/v1"),
        ("openai-compatible", "Jan", "http://127.0.0.1:1337/v1"),
        ("whisper-local", "Whisper Local", cfg.base_url_unchecked("whisper-local") or "http://127.0.0.1:8178/v1"),
    ]
    compat_url = cfg.base_url_unchecked("openai-compatible")
    if compat_url:
        targets.append(("openai-compatible", "Local OpenAI-compat", compat_url))

    seen_endpoints: set[tuple[str, int]] = set()
    unique: list[tuple[str, str, str]] = []
    for vendor, label, url in targets:
        if not url or not _is_safe_loopback(url):
            continue
        p = urlsplit(url)
        port = p.port or (443 if p.scheme == "https" else 80)
        key = (vendor if vendor == "whisper-local" else "llm", port)
        if key in seen_endpoints:
            continue
        seen_endpoints.add(key)
        unique.append((vendor, label, url.rstrip("/")))

    report = DiscoveryReport()
    async with httpx.AsyncClient(timeout=PROBE_TIMEOUT, trust_env=False, follow_redirects=False) as c:
        async def probe_one(vendor: str, label: str, url: str):
            try:
                if vendor == "ollama":
                    return label, url, await _probe_ollama(c, url, trust)
                if vendor == "lmstudio":
                    return label, url, await _probe_lmstudio(c, url, trust)
                if vendor == "whisper-local":
                    return label, url, await _probe_whisper_local(c, url, trust)
                return label, url, await _probe_openai_compat(c, vendor, label, url, trust)
            except Exception:
                return label, url, ("", [])

        results = await asyncio.gather(*(probe_one(v, l, u) for v, l, u in unique))
        for _label, url, (srv_name, models) in results:
            if srv_name:
                report.servers_up.append((srv_name, url, len(models)))
                report.models.extend(models)
    return report


def discover_local_sync(cfg: Config) -> DiscoveryReport:
    return asyncio.run(discover_local(cfg))


# ------------------------------------------------ flujo permiso + guardar defecto
def _ask_yes_no(prompt: str, *, default_yes: bool = False) -> bool:
    hint = "[S/n]" if default_yes else "[s/N]"
    try:
        ans = input(f"{prompt} {hint} ").strip().lower()
    except EOFError:
        return False
    if not ans:
        return default_yes
    return ans in ("s", "si", "sí", "y", "yes")


def _apply_and_save_default(cfg: Config, m: DiscoveredModel) -> None:
    if m.role == "stt":
        cfg.stt = m.spec
        updates: dict[str, Any] = {"stt": m.spec, "base_urls": {m.vendor: m.base_url}}
    elif m.role == "decider":
        cfg.decider = m.spec
        updates = {"decider": m.spec, "base_urls": {m.vendor: m.base_url}}
    else:
        cfg.provider = m.spec
        updates = {"provider": m.spec, "base_urls": {m.vendor: m.base_url}}
    cfg.base_urls[m.vendor] = m.base_url
    save_user_config(updates)


def run_setup_wizard(cfg: Config, *, auto_if_single: bool = False) -> bool:
    """Escanea IAs locales, pide permiso la 1ª vez y guarda el modelo por defecto."""
    print("Buscando IAs locales en este equipo...")
    report = discover_local_sync(cfg)
    planners = report.planners()
    stts = report.stt_models()

    if not planners and not stts:
        print("No se detectó ninguna IA local activa (Ollama, LM Studio, vLLM, llama.cpp, Whisper).")
        print("Inicia por ejemplo Ollama (`ollama serve`) o LM Studio y vuelve a ejecutar `freefall setup`.")
        return False

    trust = TrustedLocalStore.in_data_dir(cfg.data_dir)
    chosen: DiscoveredModel | None = None

    if planners:
        print("\nModelos locales detectados:")
        for i, m in enumerate(planners, 1):
            vis = "Visión: Sí" if m.vision is True else ("Solo texto" if m.vision is False else "Visión: sin confirmar")
            mem = " · en VRAM" if m.loaded else ""
            sz = f" · {m.size_gb} GB" if m.size_gb else ""
            perm = " · AUTORIZADO" if m.trusted else " · NUEVO (requiere permiso)"
            print(f"  {i}. [{m.server_name}] {m.model_id}  ({vis}{mem}{sz}{perm})")
            print(f"     URL: {m.base_url}")

        if len(planners) == 1 and auto_if_single:
            chosen = planners[0]
        else:
            raw = input(f"\nElige el número del modelo a usar por defecto [1-{len(planners)}, Enter=1, 0=cancelar]: ").strip()
            if raw == "0":
                return False
            idx = 0 if not raw else (int(raw) - 1 if raw.isdigit() and 1 <= int(raw) <= len(planners) else -1)
            if idx < 0:
                print("Selección no válida.")
                return False
            chosen = planners[idx]

        if chosen.vision is False:
            print(f"\nAviso: '{chosen.model_id}' parece solo de texto; Freefall necesita un modelo con visión para ver la pantalla.")
            if not _ask_yes_no("¿Continuar con él de todas formas?", default_yes=False):
                return False

        if not chosen.trusted:
            print(f"\nPermiso de primera conexión:")
            print(f"  Freefall enviará capturas de pantalla locales a {chosen.server_name} ({chosen.base_url}) usando '{chosen.model_id}'.")
            print("  Coste: $0.00 (local, nada sale de tu equipo).")
            if not _ask_yes_no(f"¿Autorizas conectar a '{chosen.spec}' y guardarlo como modelo por defecto?", default_yes=True):
                print("Cancelado; no se guardó ni se envió nada.")
                return False
            trust.approve(chosen.spec, chosen.base_url, chosen.role)

        _apply_and_save_default(cfg, chosen)
        print(f"Listo: '{chosen.spec}' autorizado y guardado por defecto en ~/.config/freefall/config.toml.")

    if stts:
        s = stts[0]
        if not s.trusted and _ask_yes_no(
            f"\nDetectado {s.server_name} en {s.base_url}. ¿Autorizarlo para voz local y usarlo por defecto?",
            default_yes=True,
        ):
            trust.approve(s.spec, s.base_url, "stt")
            _apply_and_save_default(cfg, s)
            print(f"Voz local '{s.spec}' guardada por defecto.")

    return chosen is not None


def ensure_local_ready(cfg: Config, *, interactive: bool = True) -> None:
    """Garantiza permiso la 1ª vez antes de enviar pantalla a una IA local.

    Si el usuario usa una IA local sin aprobar todavía:
      - En terminal interactiva, pide permiso la 1ª vez y ofrece guardarla por defecto.
      - Sin terminal, falla cerrado indicando `freefall local approve` o `freefall setup`.
    Si el usuario no tiene ninguna clave cloud ni proveedor local configurado aún,
    ofrece las IAs locales encontradas en la máquina.
    """
    from .cli import _key_vendor
    from .pricing import is_local_spec

    vendor, _ = split_spec(cfg.provider)
    trust = TrustedLocalStore.in_data_dir(cfg.data_dir)

    # Caso 1: el proveedor seleccionado es un servidor local HTTP (Ollama, LM Studio, vLLM, openai-compatible local)
    if vendor in ("ollama", "lmstudio", "vllm", "openai-compatible") and is_local_spec(cfg.provider, cfg):
        base_url = cfg.base_url_unchecked(vendor)
        if trust.is_trusted(cfg.provider, base_url):
            return
        if not interactive or not sys.stdin.isatty():
            raise RuntimeError(
                f"La IA local '{cfg.provider}' ({base_url}) aún no tiene tu permiso. "
                f"Ejecuta `freefall local approve {cfg.provider}` o `freefall setup`."
            )
        print(f"\nPrimera conexión con IA local: {cfg.provider}")
        print(f"  Endpoint: {base_url} (coste $0.00, en tu equipo)")
        if not _ask_yes_no("¿Autorizas a Freefall a conectarse y enviarle capturas de pantalla?", default_yes=True):
            raise RuntimeError("Conexión local rechazada por el usuario.")
        trust.approve(cfg.provider, base_url, "planner")
        if _ask_yes_no(f"¿Guardar '{cfg.provider}' como modelo por defecto para próximas veces?", default_yes=True):
            _apply_and_save_default(cfg, DiscoveredModel(vendor, split_spec(cfg.provider)[1], cfg.provider, base_url, vendor))
        return

    # Caso 2: proveedor por defecto cloud sin clave API -> ofrecer IAs locales en marcha
    kv = _key_vendor(cfg.provider)
    if kv is not None and cfg.api_key(kv) is None and interactive and sys.stdin.isatty():
        report = discover_local_sync(cfg)
        if report.planners():
            print(f"\nNo hay clave configurada para {cfg.provider}, pero hay IAs locales activas:")
            if _ask_yes_no("¿Quieres elegir una IA local ahora y usarla por defecto?", default_yes=True):
                run_setup_wizard(cfg, auto_if_single=False)