"""Libro contable SQLite de tokens, audio y costes reales por modelo y rol."""

from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import Config, split_spec
from .pricing import compute_cost, resolve_price

FILE_NAME = "usage.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  session_id TEXT NOT NULL DEFAULT '',
  task_id INTEGER,
  role TEXT NOT NULL,
  vendor TEXT NOT NULL,
  model TEXT NOT NULL,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  cached_tokens INTEGER NOT NULL DEFAULT 0,
  audio_seconds REAL NOT NULL DEFAULT 0.0,
  cost_usd REAL,
  pricing_source TEXT NOT NULL DEFAULT 'unknown'
);
CREATE INDEX IF NOT EXISTS idx_usage_ts ON usage(ts);
CREATE INDEX IF NOT EXISTS idx_usage_model ON usage(model, ts);
CREATE INDEX IF NOT EXISTS idx_usage_session ON usage(session_id);
"""


def window_since(window: str, now: float | None = None) -> float:
    """Timestamp epoch desde el inicio de la ventana (daily | monthly | total | all)."""
    w = (window or "all").strip().lower()
    if w in ("total", "all", "session"):
        return 0.0
    dt = datetime.fromtimestamp(time.time() if now is None else now)
    if w == "daily":
        return dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    if w == "monthly":
        return dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
    raise ValueError(f"ventana desconocida {window!r} (usa: session, daily, monthly, total)")


@dataclass(frozen=True)
class UsageRecord:
    id: int
    ts: float
    session_id: str
    task_id: int | None
    role: str
    vendor: str
    model: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    audio_seconds: float
    cost_usd: float | None
    pricing_source: str


class UsageStore:
    def __init__(self, path: str | Path = ":memory:", cfg: Config | None = None):
        self.cfg = cfg or Config()
        self.path = str(path)
        self._lock = threading.Lock()
        if self.path != ":memory:":
            p = Path(self.path).expanduser()
            p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.path = str(p)
        self.db = sqlite3.connect(self.path, timeout=5.0, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self._lock:
            if self.path != ":memory:":
                self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)

    @classmethod
    def in_data_dir(cls, cfg: Config) -> "UsageStore":
        return cls(Path(cfg.data_dir).expanduser() / FILE_NAME, cfg=cfg)

    def close(self) -> None:
        with self._lock:
            self.db.close()

    def record(
        self,
        *,
        role: str,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cached_tokens: int = 0,
        audio_seconds: float = 0.0,
        session_id: str = "",
        task_id: int | None = None,
        ts: float | None = None,
    ) -> UsageRecord:
        vendor, _ = split_spec(model)
        rate = resolve_price(model, self.cfg)
        cost = compute_cost(
            rate,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            audio_seconds=audio_seconds,
        )
        now = time.time() if ts is None else ts
        with self._lock:
            cur = self.db.execute(
                """
                INSERT INTO usage
                  (ts, session_id, task_id, role, vendor, model,
                   input_tokens, output_tokens, cached_tokens, audio_seconds,
                   cost_usd, pricing_source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    session_id,
                    task_id,
                    role,
                    vendor,
                    model,
                    max(0, int(input_tokens)),
                    max(0, int(output_tokens)),
                    max(0, int(cached_tokens)),
                    max(0.0, float(audio_seconds)),
                    cost,
                    rate.source,
                ),
            )
            self.db.commit()
            row_id = int(cur.lastrowid)
        return UsageRecord(
            row_id,
            now,
            session_id,
            task_id,
            role,
            vendor,
            model,
            max(0, int(input_tokens)),
            max(0, int(output_tokens)),
            max(0, int(cached_tokens)),
            max(0.0, float(audio_seconds)),
            cost,
            rate.source,
        )

    def _where(self, window: str, session_id: str = "", model: str | None = None, vendor_prefix: str | None = None):
        clauses = ["1=1"]
        params: list[Any] = []
        if window == "session":
            clauses.append("session_id = ?")
            params.append(session_id)
        else:
            since = window_since(window)
            if since > 0:
                clauses.append("ts >= ?")
                params.append(since)
        if model is not None:
            clauses.append("model = ?")
            params.append(model)
        if vendor_prefix is not None:
            clauses.append("vendor = ?")
            params.append(vendor_prefix)
        return " AND ".join(clauses), params

    def totals(
        self,
        *,
        window: str = "all",
        session_id: str = "",
        model: str | None = None,
        vendor_prefix: str | None = None,
    ) -> dict[str, Any]:
        where, params = self._where(window, session_id, model, vendor_prefix)
        sql = f"""
            SELECT
              COUNT(*) AS calls,
              COALESCE(SUM(input_tokens), 0) AS input_tokens,
              COALESCE(SUM(output_tokens), 0) AS output_tokens,
              COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
              COALESCE(SUM(audio_seconds), 0.0) AS audio_seconds,
              COALESCE(SUM(cost_usd), 0.0) AS cost_usd,
              COALESCE(SUM(CASE WHEN cost_usd IS NULL THEN 1 ELSE 0 END), 0) AS unpriced_calls,
              COALESCE(SUM(CASE WHEN cost_usd IS NULL THEN input_tokens + output_tokens ELSE 0 END), 0) AS unpriced_tokens
            FROM usage
            WHERE {where}
        """
        with self._lock:
            r = self.db.execute(sql, params).fetchone()
        return {
            "calls": int(r["calls"]),
            "input_tokens": int(r["input_tokens"]),
            "output_tokens": int(r["output_tokens"]),
            "total_tokens": int(r["input_tokens"]) + int(r["output_tokens"]),
            "cached_tokens": int(r["cached_tokens"]),
            "audio_seconds": round(float(r["audio_seconds"]), 2),
            "cost_usd": round(float(r["cost_usd"]), 6),
            "unpriced_calls": int(r["unpriced_calls"]),
            "unpriced_tokens": int(r["unpriced_tokens"]),
        }

    def by_model(self, *, window: str = "all", session_id: str = "") -> list[dict[str, Any]]:
        where, params = self._where(window, session_id)
        sql = f"""
            SELECT
              model,
              vendor,
              COUNT(*) AS calls,
              COALESCE(SUM(input_tokens), 0) AS input_tokens,
              COALESCE(SUM(output_tokens), 0) AS output_tokens,
              COALESCE(SUM(audio_seconds), 0.0) AS audio_seconds,
              SUM(cost_usd) AS sum_cost,
              COALESCE(SUM(CASE WHEN cost_usd IS NULL THEN 1 ELSE 0 END), 0) AS unpriced_calls,
              MAX(pricing_source) AS pricing_source
            FROM usage
            WHERE {where}
            GROUP BY model, vendor
            ORDER BY COALESCE(SUM(cost_usd), 0.0) DESC, (SUM(input_tokens) + SUM(output_tokens)) DESC
        """
        with self._lock:
            rows = self.db.execute(sql, params).fetchall()
        out = []
        for r in rows:
            known_cost = None if r["sum_cost"] is None else round(float(r["sum_cost"]), 6)
            out.append(
                {
                    "model": r["model"],
                    "vendor": r["vendor"],
                    "calls": int(r["calls"]),
                    "input_tokens": int(r["input_tokens"]),
                    "output_tokens": int(r["output_tokens"]),
                    "total_tokens": int(r["input_tokens"]) + int(r["output_tokens"]),
                    "audio_seconds": round(float(r["audio_seconds"]), 2),
                    "cost_usd": known_cost,
                    "partial_unpriced": int(r["unpriced_calls"]) > 0,
                    "pricing_source": r["pricing_source"],
                }
            )
        return out

    def entries(self, *, window: str = "all", session_id: str = "", limit: int = 5000) -> list[dict[str, Any]]:
        where, params = self._where(window, session_id)
        sql = f"""
            SELECT id, ts, session_id, task_id, role, vendor, model,
                   input_tokens, output_tokens, cached_tokens, audio_seconds,
                   cost_usd, pricing_source
            FROM usage
            WHERE {where}
            ORDER BY id DESC
            LIMIT ?
        """
        with self._lock:
            rows = self.db.execute(sql, [*params, limit]).fetchall()
        return [dict(r) for r in rows]