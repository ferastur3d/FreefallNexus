"""Topes de gasto por modelo, por proveedor o globales antes de cada llamada a IA."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .config import Config, split_spec
from .pricing import resolve_price
from .usage import UsageStore

WINDOWS = ("session", "daily", "monthly", "total")
POLICIES = ("stop", "fallback_local", "ask")


class BudgetExceeded(RuntimeError):
    """El gasto o consumo alcanzó el tope definido por el usuario."""

    def __init__(self, message: str, *, status: "BudgetStatus"):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class BudgetRule:
    scope: str  # "global" | "model:<spec>" | "vendor:<vendor>"
    limit_usd: float = 0.0
    token_limit: int = 0
    window: str = "monthly"
    warn_at: float = 0.8
    on_exceed: str = "stop"


@dataclass(frozen=True)
class BudgetStatus:
    ok: bool
    warn: bool
    exceeded: bool
    scope: str
    model: str
    window: str
    policy: str
    spent_usd: float = 0.0
    limit_usd: float = 0.0
    tokens_used: int = 0
    token_limit: int = 0
    reason: str = ""


def _rule_for_model(spec: str, cfg: Config) -> BudgetRule | None:
    limits = getattr(cfg, "limits", None) or {}
    vendor, model = split_spec(spec)
    for key, scope in ((spec, f"model:{spec}"), (model, f"model:{spec}"), (f"{vendor}:*", f"vendor:{vendor}")):
        raw = limits.get(key)
        if isinstance(raw, dict):
            return BudgetRule(
                scope=scope,
                limit_usd=float(raw.get("limit_usd") or 0.0),
                token_limit=int(raw.get("token_limit") or 0),
                window=str(raw.get("window") or cfg.budget_window),
                warn_at=float(raw.get("warn_at") if raw.get("warn_at") is not None else cfg.budget_warn_at),
                on_exceed=str(raw.get("on_exceed") or cfg.budget_on_exceed),
            )
    return None


def _global_rule(cfg: Config) -> BudgetRule | None:
    usd = float(getattr(cfg, "global_limit_usd", 0.0) or 0.0)
    tok = int(getattr(cfg, "global_token_limit", 0) or 0)
    if usd <= 0 and tok <= 0:
        return None
    return BudgetRule(
        scope="global",
        limit_usd=usd,
        token_limit=tok,
        window=str(getattr(cfg, "budget_window", "monthly")),
        warn_at=float(getattr(cfg, "budget_warn_at", 0.8)),
        on_exceed=str(getattr(cfg, "budget_on_exceed", "stop")),
    )


class BudgetGuard:
    def __init__(
        self,
        store: UsageStore,
        cfg: Config,
        *,
        on_warn: Callable[[BudgetStatus], None] | None = None,
        confirm: Callable[[BudgetStatus], Awaitable[bool]] | None = None,
    ):
        self.store = store
        self.cfg = cfg
        self.on_warn = on_warn
        self.confirm = confirm
        self._warned: set[tuple[str, str]] = set()
        self._approved_overrides: set[str] = set()

    def _eval_rule(self, rule: BudgetRule, spec: str, session_id: str) -> BudgetStatus:
        rate = resolve_price(spec, self.cfg)
        is_free = rate.source in ("local", "plan")

        if rule.scope == "global":
            stats = self.store.totals(window=rule.window, session_id=session_id)
        elif rule.scope.startswith("vendor:"):
            stats = self.store.totals(window=rule.window, session_id=session_id, vendor_prefix=rule.scope.split(":", 1)[1])
        else:
            stats = self.store.totals(window=rule.window, session_id=session_id, model=spec)

        spent = float(stats["cost_usd"])
        tokens = int(stats["total_tokens"])

        # Modelos gratuitos ($0.00) no se bloquean por topes de dinero en USD,
        # pero sí respetan un tope explícito de tokens si el usuario lo definió.
        usd_exceeded = rule.limit_usd > 0 and not is_free and spent >= rule.limit_usd
        tok_exceeded = rule.token_limit > 0 and tokens >= rule.token_limit
        exceeded = usd_exceeded or tok_exceeded

        usd_warn = rule.limit_usd > 0 and not is_free and spent >= rule.limit_usd * rule.warn_at
        tok_warn = rule.token_limit > 0 and tokens >= rule.token_limit * rule.warn_at
        warn = not exceeded and (usd_warn or tok_warn)

        reason = ""
        if usd_exceeded:
            reason = f"Tope de gasto ({rule.window}) alcanzado en {rule.scope}: ${spent:.4f} / ${rule.limit_usd:.2f}"
        elif tok_exceeded:
            reason = f"Tope de tokens ({rule.window}) alcanzado en {rule.scope}: {tokens:,} / {rule.token_limit:,}"
        elif usd_warn:
            reason = f"Aviso de gasto ({rule.window}) en {rule.scope}: ${spent:.4f} / ${rule.limit_usd:.2f}"
        elif tok_warn:
            reason = f"Aviso de tokens ({rule.window}) en {rule.scope}: {tokens:,} / {rule.token_limit:,}"

        return BudgetStatus(
            ok=not exceeded,
            warn=warn,
            exceeded=exceeded,
            scope=rule.scope,
            model=spec,
            window=rule.window,
            policy=rule.on_exceed,
            spent_usd=spent,
            limit_usd=rule.limit_usd,
            tokens_used=tokens,
            token_limit=rule.token_limit,
            reason=reason,
        )

    def check(self, spec: str, session_id: str = "") -> BudgetStatus:
        rules = [r for r in (_rule_for_model(spec, self.cfg), _global_rule(self.cfg)) if r is not None]
        if not rules:
            return BudgetStatus(True, False, False, "none", spec, self.cfg.budget_window, "stop")

        statuses = [self._eval_rule(r, spec, session_id) for r in rules]
        for st in statuses:
            if st.exceeded and st.scope not in self._approved_overrides:
                return st
        for st in statuses:
            if st.warn:
                return st
        return statuses[0]

    async def enforce(self, spec: str, session_id: str = "") -> BudgetStatus:
        st = self.check(spec, session_id)
        if st.warn:
            key = (st.scope, st.window)
            if key not in self._warned:
                self._warned.add(key)
                if self.on_warn:
                    self.on_warn(st)
        if st.exceeded:
            if st.policy == "ask" and self.confirm is not None:
                approved = await self.confirm(st)
                if approved:
                    self._approved_overrides.add(st.scope)
                    return BudgetStatus(True, False, False, st.scope, spec, st.window, st.policy)
            raise BudgetExceeded(st.reason, status=st)
        return st

    def summary_rows(self, session_id: str = "") -> list[dict[str, Any]]:
        """Estado actual de todos los topes configurados (para CLI y UI)."""
        rows: list[dict[str, Any]] = []
        if g := _global_rule(self.cfg):
            st = self._eval_rule(g, "global", session_id)
            rows.append(
                {
                    "scope": "Global (todas las IAs)",
                    "window": st.window,
                    "spent_usd": st.spent_usd,
                    "limit_usd": st.limit_usd,
                    "tokens_used": st.tokens_used,
                    "token_limit": st.token_limit,
                    "exceeded": st.exceeded,
                }
            )
        for key, raw in (getattr(self.cfg, "limits", None) or {}).items():
            if not isinstance(raw, dict):
                continue
            rule = BudgetRule(
                scope=f"vendor:{key[:-2]}" if key.endswith(":*") else f"model:{key}",
                limit_usd=float(raw.get("limit_usd") or 0.0),
                token_limit=int(raw.get("token_limit") or 0),
                window=str(raw.get("window") or self.cfg.budget_window),
                warn_at=float(raw.get("warn_at") if raw.get("warn_at") is not None else self.cfg.budget_warn_at),
                on_exceed=str(raw.get("on_exceed") or self.cfg.budget_on_exceed),
            )
            st = self._eval_rule(rule, key, session_id)
            rows.append(
                {
                    "scope": key,
                    "window": st.window,
                    "spent_usd": st.spent_usd,
                    "limit_usd": st.limit_usd,
                    "tokens_used": st.tokens_used,
                    "token_limit": st.token_limit,
                    "exceeded": st.exceeded,
                }
            )
        return rows


async def terminal_budget_confirm(status: BudgetStatus) -> bool:
    prompt = f"\n[budget] {status.reason}. ¿Continuar igualmente esta sesión? [y/N] "
    try:
        async with asyncio.timeout(60):
            ans = await asyncio.to_thread(input, prompt)
    except Exception:
        return False
    return ans.strip().lower() in {"y", "yes", "s", "si", "sí"}