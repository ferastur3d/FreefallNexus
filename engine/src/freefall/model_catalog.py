"""Carga dinámica de modelos (list_models), clasificación por función
(chat, voz, imagen, vídeo), almacenamiento persistente y registro de fallos
temporales/permanentes por modelo.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from . import catalog
from .audio.local_speech import MODELS as LOCAL_STT_MODELS, problem as stt_problem
from .config import Config
from .discovery import discover_local

CAPABILITIES = ("chat", "voice", "image", "video")
SAVED_CATALOG_FILE = "models-catalog.json"
HEALTH_FILE = "model-health.json"

_TEMP_PAT = re.compile(
    r"(?:429|502|503|504|529|rate[\s_-]?limit|quota|resource_exhausted|too many requests|"
    r"overloaded|try again|timeout|timed out|connecterror|connection|temporar)",
    re.I,
)
_PERM_PAT = re.compile(
    r"(?:401|403|404|400|invalid[\s_-]?api[\s_-]?key|unauthenticated|permission_denied|"
    r"not[\s_-]?found|does not exist|unsupported|falta api key|no .* api key)",
    re.I,
)


@dataclass(frozen=True)
class ModelInfo:
    spec: str
    model_id: str
    display_name: str
    vendor: str
    chat: bool = False
    voice: bool = False
    image: bool = False
    video: bool = False
    live: bool = False
    input_per_1m: float | None = None
    output_per_1m: float | None = None

    @property
    def all_in_one(self) -> bool:
        return self.chat and self.voice and (self.image or self.video)

    def supports(self, kind: str) -> bool:
        if kind not in CAPABILITIES:
            return True
        return bool(getattr(self, kind, False))

    def badges(self) -> str:
        tags = []
        if self.chat:
            tags.append("Chat")
        if self.voice:
            tags.append("Voz")
        if self.image:
            tags.append("Imagen")
        if self.video:
            tags.append("Vídeo")
        if self.live:
            tags.append("Live")
        return " · ".join(tags) or "Otro"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        for delay in (0.001, 0.005, 0.02, 0.05):
            try:
                os.replace(tmp, path)
                return
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32):
                    raise
                time.sleep(delay)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# ------------------------------------------------------------ salud y fallos por modelo
def classify_failure(reason: str) -> tuple[bool, int]:
    """Devuelve (es_temporal, segundos_de_enfriamiento)."""
    txt = (reason or "").strip()
    if _PERM_PAT.search(txt):
        return False, 0
    if _TEMP_PAT.search(txt):
        # Cuota o límite de peticiones -> 5 min base; red/timeout -> 90s base
        if re.search(r"quota|resource_exhausted|429|rate[\s_-]?limit", txt, re.I):
            return True, 300
        return True, 90
    return True, 60


class ModelHealthStore:
    """Persiste si cada modelo funcionó o falló (temporal por cuota/red o permanente)."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> "ModelHealthStore":
        return cls(Path(data_dir).expanduser() / HEALTH_FILE)

    def _read(self) -> dict[str, dict[str, Any]]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            models = raw.get("models") if isinstance(raw, dict) else None
            return dict(models) if isinstance(models, dict) else {}
        except (FileNotFoundError, OSError, ValueError):
            return {}

    def _write(self, models: dict[str, dict[str, Any]]) -> None:
        _atomic_write_json(self.path, {"version": 1, "models": models})

    def all(self) -> dict[str, dict[str, Any]]:
        return self._read()

    def get(self, spec: str) -> dict[str, Any] | None:
        return self._read().get(spec)

    def should_skip(self, spec: str, now: float | None = None) -> tuple[bool, str]:
        """True si el modelo tiene fallo permanente o está en enfriamiento temporal."""
        entry = self.get(spec)
        if not entry or entry.get("status") == "ok":
            return False, ""
        t = time.time() if now is None else now
        if entry.get("temporary") is False:
            return True, f"fallo permanente: {entry.get('reason', '')[:90]}"
        until = float(entry.get("cooldown_until") or 0.0)
        if until > t:
            left = int(until - t)
            return True, f"enfriamiento temporal ({left}s): {entry.get('reason', '')[:80]}"
        return False, ""

    def mark_ok(self, spec: str) -> None:
        data = self._read()
        data[spec] = {
            "status": "ok",
            "temporary": False,
            "reason": "",
            "fail_count": 0,
            "last_ok_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "cooldown_until": 0.0,
        }
        self._write(data)

    def mark_failed(self, spec: str, reason: str) -> dict[str, Any]:
        data = self._read()
        prev = data.get(spec) or {}
        count = int(prev.get("fail_count") or 0) + 1
        temporary, base_cd = classify_failure(reason)
        cooldown = 0.0
        if temporary:
            cooldown = time.time() + min(1800, base_cd * (2 ** min(count - 1, 3)))
        entry = {
            "status": "temp_error" if temporary else "perm_error",
            "temporary": temporary,
            "reason": " ".join(str(reason).split())[:240],
            "fail_count": count,
            "last_failed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "cooldown_until": cooldown,
        }
        data[spec] = entry
        self._write(data)
        return entry

    def clear(self, spec: str | None = None) -> None:
        if spec is None:
            self._write({})
            return
        data = self._read()
        if spec in data:
            del data[spec]
            self._write(data)

    def clear_vendor(self, vendor: str) -> None:
        data = self._read()
        kept = {k: v for k, v in data.items() if not k.startswith(f"{vendor}:") and not k.startswith(f"{vendor}-")}
        self._write(kept)


# ------------------------------------------------------------ almacén persistente
class SavedModelsStore:
    """Guarda en ~/.freefall/models-catalog.json los modelos cargados de cada IA."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> "SavedModelsStore":
        return cls(Path(data_dir).expanduser() / SAVED_CATALOG_FILE)

    def _read_raw(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("vendors"), dict):
                return raw
        except (FileNotFoundError, OSError, ValueError):
            pass
        return {"version": 1, "updated_at": "", "vendors": {}}

    def save_vendor(self, vendor: str, models: list[ModelInfo]) -> None:
        data = self._read_raw()
        data["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        data["vendors"][vendor] = [asdict(m) for m in models]
        _atomic_write_json(self.path, data)

    def updated_at(self) -> str:
        return str(self._read_raw().get("updated_at") or "")

    def load_all(self) -> list[ModelInfo]:
        raw = self._read_raw()
        seen: set[str] = set()
        out: list[ModelInfo] = []

        for spec in LOCAL_STT_MODELS:
            ready = stt_problem(spec) is None
            label = f"{spec} (En tu PC · {'Listo' if ready else 'No descargado'})"
            out.append(
                ModelInfo(
                    spec=spec,
                    model_id=spec,
                    display_name=label,
                    vendor="local-stt",
                    voice=True,
                    input_per_1m=0.0,
                    output_per_1m=0.0,
                )
            )
            seen.add(spec)

        for rows in (raw.get("vendors") or {}).values():
            if not isinstance(rows, list):
                continue
            for r in rows:
                if not isinstance(r, dict) or not r.get("spec"):
                    continue
                spec = str(r["spec"])
                if spec in seen:
                    continue
                seen.add(spec)
                out.append(
                    ModelInfo(
                        spec=spec,
                        model_id=str(r.get("model_id") or spec),
                        display_name=str(r.get("display_name") or spec),
                        vendor=str(r.get("vendor") or ""),
                        chat=bool(r.get("chat")),
                        voice=bool(r.get("voice")),
                        image=bool(r.get("image")),
                        video=bool(r.get("video")),
                        live=bool(r.get("live")),
                        input_per_1m=r.get("input_per_1m"),
                        output_per_1m=r.get("output_per_1m"),
                    )
                )
        return out


# ------------------------------------------------------------ consultas list_models
async def _fetch_gemini(cfg: Config) -> list[ModelInfo]:
    key = cfg.api_key("gemini")
    if not key:
        raise ValueError("Falta GEMINI_API_KEY")
    base = cfg.base_url("gemini").rstrip("/")
    models: list[ModelInfo] = []
    page_token = ""
    async with httpx.AsyncClient(timeout=15.0) as c:
        for _ in range(5):
            params: dict[str, Any] = {"pageSize": 100}
            if page_token:
                params["pageToken"] = page_token
            r = await c.get(f"{base}/models", headers={"x-goog-api-key": key}, params=params)
            if r.status_code >= 400:
                raise ValueError(f"Gemini HTTP {r.status_code}")
            data = r.json()
            for row in data.get("models") or []:
                raw_name = str(row.get("name") or "")
                mid = raw_name.removeprefix("models/")
                if not mid:
                    continue
                low = mid.lower()
                methods = set(row.get("supportedGenerationMethods") or [])
                if "embedContent" in methods and "generateContent" not in methods:
                    continue
                if "aqa" in low or "embedding" in low:
                    continue

                is_live = "bidiGenerateContent" in methods or "live" in low
                is_imagen = "imagen" in low or "predict" in methods
                is_veo = "veo" in low or "predictLongRunning" in methods
                is_tts = "tts" in low
                gen = "generateContent" in methods

                chat = gen and not is_tts and not is_imagen and not is_veo
                voice = is_live or is_tts or (gen and not is_imagen and not is_veo)
                image = is_imagen or (gen and not is_tts and not is_veo)
                video = is_veo or (gen and not is_tts and not is_imagen)

                models.append(
                    ModelInfo(
                        spec=f"gemini-live:{mid}" if is_live else f"gemini:{mid}",
                        model_id=mid,
                        display_name=str(row.get("displayName") or mid),
                        vendor="gemini",
                        chat=chat,
                        voice=voice,
                        image=image,
                        video=video,
                        live=is_live,
                    )
                )
            page_token = data.get("nextPageToken") or ""
            if not page_token:
                break
    return sorted(models, key=lambda m: (not m.all_in_one, not m.chat, m.model_id))


async def _fetch_openai(cfg: Config) -> list[ModelInfo]:
    key = cfg.api_key("openai")
    if not key:
        raise ValueError("Falta OPENAI_API_KEY")
    base = cfg.base_url("openai").rstrip("/")
    async with httpx.AsyncClient(timeout=15.0) as c:
        r = await c.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"})
        if r.status_code >= 400:
            raise ValueError(f"OpenAI HTTP {r.status_code}")
        rows = r.json().get("data") or []
    out: list[ModelInfo] = []
    for row in rows:
        mid = str(row.get("id") or "")
        if not mid:
            continue
        low = mid.lower()
        if any(x in low for x in ("embedding", "moderation", "babbage", "davinci")):
            continue
        is_voice = any(x in low for x in ("whisper", "transcribe", "realtime", "tts", "audio"))
        is_image = any(x in low for x in ("dall-e", "gpt-image"))
        is_video = "sora" in low
        is_chat = not is_voice and not is_image and not is_video and any(
            x in low for x in ("gpt-", "o1", "o3", "o4", "chatgpt", "luna")
        )
        if not (is_voice or is_image or is_video or is_chat):
            continue
        spec = f"openai-realtime:{mid}" if "realtime" in low else f"openai:{mid}"
        out.append(
            ModelInfo(
                spec=spec,
                model_id=mid,
                display_name=mid,
                vendor="openai",
                chat=is_chat,
                voice=is_voice,
                image=is_image or is_chat,
                video=is_video,
                live="realtime" in low,
            )
        )
    return sorted(out, key=lambda m: (not m.chat, m.model_id))


async def _fetch_anthropic(cfg: Config) -> list[ModelInfo]:
    key = cfg.api_key("anthropic")
    if not key:
        raise ValueError("Falta ANTHROPIC_API_KEY")
    base = cfg.base_url("anthropic").rstrip("/")
    async with httpx.AsyncClient(timeout=15.0) as c:
        r = await c.get(f"{base}/models", headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        if r.status_code >= 400:
            raise ValueError(f"Anthropic HTTP {r.status_code}")
        rows = r.json().get("data") or []
    return [
        ModelInfo(
            spec=f"anthropic:{row['id']}",
            model_id=str(row["id"]),
            display_name=str(row.get("display_name") or row["id"]),
            vendor="anthropic",
            chat=True,
            image=True,
        )
        for row in rows
        if row.get("id")
    ]


async def _fetch_deepseek(cfg: Config) -> list[ModelInfo]:
    key = cfg.api_key("deepseek")
    if not key:
        raise ValueError("Falta DEEPSEEK_API_KEY")
    base = cfg.base_url("deepseek").rstrip("/")
    async with httpx.AsyncClient(timeout=15.0) as c:
        r = await c.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"})
        if r.status_code >= 400:
            raise ValueError(f"DeepSeek HTTP {r.status_code}")
        rows = r.json().get("data") or []
    out = [
        ModelInfo(
            spec=f"deepseek:{row['id']}",
            model_id=str(row["id"]),
            display_name=str(row["id"]),
            vendor="deepseek",
            chat=True,
            image="flash" in str(row["id"]).lower() or "vl" in str(row["id"]).lower(),
        )
        for row in rows
        if row.get("id")
    ]
    out.append(ModelInfo(spec="deepseek:asr", model_id="asr", display_name="DeepSeek ASR (Voz)", vendor="deepseek", voice=True))
    return out


async def fetch_provider_models(vendor: str, cfg: Config, *, save: bool = True) -> tuple[list[ModelInfo], str | None]:
    try:
        if vendor == "gemini":
            models = await _fetch_gemini(cfg)
        elif vendor == "openai":
            models = await _fetch_openai(cfg)
        elif vendor == "anthropic":
            models = await _fetch_anthropic(cfg)
        elif vendor == "deepseek":
            models = await _fetch_deepseek(cfg)
        elif vendor in ("openrouter", "vercel"):
            cat = await asyncio.to_thread(catalog.load, vendor, cfg, refresh=True)
            models = [
                ModelInfo(
                    spec=f"{vendor}:{m.id}",
                    model_id=m.id,
                    display_name=m.name,
                    vendor=vendor,
                    chat=m.vision or m.tools,
                    image=m.vision,
                    input_per_1m=m.input_per_1m,
                    output_per_1m=m.output_per_1m,
                )
                for m in cat.models
                if m.vision or m.tools
            ]
        else:
            return [], f"Proveedor sin listado automático: {vendor}"
    except Exception as exc:
        return [], str(exc)

    if save:
        SavedModelsStore.in_data_dir(cfg.data_dir).save_vendor(vendor, models)
    return models, None


async def refresh_all_models(cfg: Config) -> tuple[list[ModelInfo], dict[str, str]]:
    store = SavedModelsStore.in_data_dir(cfg.data_dir)
    errors: dict[str, str] = {}

    rep = await discover_local(cfg)
    local_infos = [
        ModelInfo(
            spec=m.spec,
            model_id=m.model_id,
            display_name=f"[{m.server_name}] {m.model_id}",
            vendor=m.vendor,
            chat=(m.role == "planner"),
            voice=(m.role == "stt"),
            image=(m.vision is True),
            input_per_1m=0.0,
            output_per_1m=0.0,
        )
        for m in rep.models
    ]
    store.save_vendor("local", local_infos)

    active_cloud = [v for v in ("gemini", "openai", "anthropic", "deepseek", "openrouter", "vercel") if cfg.api_key(v)]
    if active_cloud:
        res = await asyncio.gather(*(fetch_provider_models(v, cfg, save=True) for v in active_cloud))
        for v, (_mods, err) in zip(active_cloud, res):
            if err:
                errors[v] = err

    return store.load_all(), errors