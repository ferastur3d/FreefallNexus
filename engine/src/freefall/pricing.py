"""Resolución de tarifas por modelo y rol (local, personalizada, catálogo, integrada)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .catalog import CATALOG_VENDORS, cache_path
from .config import Config, _is_loopback, split_spec
from .live.base import DECISIONS_PER_M_INPUT, PRICES, STT_PER_MIN

LOCAL_VENDORS = frozenset(
    {
        "ollama",
        "lmstudio",
        "vllm",
        "whisper-local",
        "parakeet",
        "canary",
        "whisper",
        "local",
        "heuristic",
        "none",
        "fake",
        "nemotron",
    }
)
PLAN_VENDORS = frozenset({"chatgpt", "codex"})


@dataclass(frozen=True)
class PriceRate:
    input_per_1m: float | None = None
    output_per_1m: float | None = None
    audio_per_min: float | None = None
    source: str = "unknown"  # local | plan | custom | catalog | builtin | unknown

    @property
    def known(self) -> bool:
        return self.source != "unknown" and (
            self.input_per_1m is not None or self.audio_per_min is not None
        )


def is_local_spec(spec: str, cfg: Config | None = None) -> bool:
    vendor, _ = split_spec(spec)
    if vendor in LOCAL_VENDORS:
        return True
    if vendor == "openai-compatible" and cfg is not None:
        url = cfg.base_url_unchecked(vendor)
        if url:
            from urllib.parse import urlsplit

            return _is_loopback(urlsplit(url).hostname)
    return False


def _custom_rate(spec: str, cfg: Config) -> PriceRate | None:
    pricing = getattr(cfg, "pricing", None) or {}
    vendor, model = split_spec(spec)
    row = pricing.get(spec) or pricing.get(model) or pricing.get(f"{vendor}:*")
    if not isinstance(row, dict):
        return None
    inp = row.get("input_per_1m")
    out = row.get("output_per_1m")
    aud = row.get("audio_per_min")
    if inp is None and out is None and aud is None:
        return None
    return PriceRate(
        input_per_1m=float(inp) if inp is not None else None,
        output_per_1m=float(out) if out is not None else (float(inp) if inp is not None else None),
        audio_per_min=float(aud) if aud is not None else None,
        source="custom",
    )


def _catalog_rate(spec: str, cfg: Config) -> PriceRate | None:
    vendor, model = split_spec(spec)
    if vendor not in CATALOG_VENDORS or not model:
        return None
    path = cache_path(cfg, vendor)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for row in data.get("models") or ():
        if isinstance(row, dict) and row.get("id") == model:
            inp = row.get("input_per_1m")
            out = row.get("output_per_1m")
            if isinstance(inp, (int, float)) and isinstance(out, (int, float)):
                return PriceRate(float(inp), float(out), None, "catalog")
    return None


def _builtin_rate(spec: str) -> PriceRate | None:
    vendor, model = split_spec(spec)
    bare = model.rsplit("/", 1)[-1]
    if model in PRICES or bare in PRICES:
        p = PRICES.get(model) or PRICES[bare]
        inp = p.get("in_image") or p.get("in_text")
        out = p.get("out_text")
        return PriceRate(float(inp), float(out), None, "builtin")
    if model in STT_PER_MIN:
        return PriceRate(None, None, float(STT_PER_MIN[model]), "builtin")
    if vendor in {"openai", "openai-decisions", "decisions"} and model == "gpt-6-luna":
        return PriceRate(DECISIONS_PER_M_INPUT, 0.0, None, "builtin")
    return None


def resolve_price(spec: str, cfg: Config) -> PriceRate:
    """Devuelve la tarifa aplicable a `spec` según prioridad."""
    if custom := _custom_rate(spec, cfg):
        return custom
    if is_local_spec(spec, cfg):
        return PriceRate(0.0, 0.0, 0.0, "local")
    vendor, _ = split_spec(spec)
    if vendor in PLAN_VENDORS:
        return PriceRate(0.0, 0.0, 0.0, "plan")
    if cat := _catalog_rate(spec, cfg):
        return cat
    if built := _builtin_rate(spec):
        return built
    return PriceRate(None, None, None, "unknown")


def compute_cost(
    rate: PriceRate,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    audio_seconds: float = 0.0,
) -> float | None:
    """Coste en USD o None si el modelo no tiene tarifa definida."""
    if not rate.known:
        return None
    if rate.source in ("local", "plan"):
        return 0.0
    total = 0.0
    if audio_seconds > 0 and rate.audio_per_min is not None:
        total += (audio_seconds / 60.0) * rate.audio_per_min
    if rate.input_per_1m is not None:
        total += (max(0, input_tokens) / 1_000_000.0) * rate.input_per_1m
        total += (max(0, output_tokens) / 1_000_000.0) * (rate.output_per_1m or 0.0)
    return round(total, 8)