"""Server-side Supabase client. Never import this into frontend code."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from ..config import settings
from ..core.exceptions import DatabaseError

logger = logging.getLogger("groktrade.database")

_client = None
_last_health: dict[str, Any] = {"status": "unconfigured", "checked_at": None, "error": None}


def get_supabase():
    """Return a cached Supabase client or None if not configured."""
    global _client
    if not settings.supabase_configured:
        return None
    if _client is None:
        try:
            from supabase import create_client

            _client = create_client(settings.supabase_url, settings.supabase_service_role_key)
            logger.info("Supabase client initialised")
        except Exception as exc:
            logger.exception("Failed to create Supabase client")
            raise DatabaseError(str(exc)) from exc
    return _client


async def db_health() -> dict[str, Any]:
    """Lightweight connectivity check."""
    global _last_health
    now = datetime.now(timezone.utc).isoformat()
    if not settings.supabase_configured:
        _last_health = {"status": "unconfigured", "checked_at": now, "error": None}
        return _last_health
    try:
        client = get_supabase()
        if client is None:
            _last_health = {"status": "unconfigured", "checked_at": now, "error": None}
            return _last_health
        # Minimal read to verify connectivity
        client.table("market_snapshots").select("id").limit(1).execute()
        _last_health = {"status": "healthy", "checked_at": now, "error": None}
    except Exception as exc:
        logger.warning("Database health check failed: %s", exc)
        _last_health = {"status": "unavailable", "checked_at": now, "error": str(exc)}
    return _last_health


async def persist_market_snapshot(assets: list[dict[str, Any]], collected_at: str | None = None) -> int:
    """Insert a batch of market snapshot rows. Returns number of rows attempted."""
    if not settings.supabase_configured or not assets:
        return 0
    client = get_supabase()
    if client is None:
        return 0

    ts = collected_at or datetime.now(timezone.utc).isoformat()
    rows = []
    for a in assets:
        rows.append({
            "provider": "coingecko",
            "coin_id": a.get("id") or "",
            "symbol": a.get("symbol") or "",
            "name": a.get("name") or "",
            "rank": a.get("rank"),
            "price_usd": a.get("price_usd"),
            "market_cap_usd": a.get("market_cap_usd"),
            "volume_24h_usd": a.get("volume_24h_usd"),
            "change_24h_pct": a.get("change_24h_pct"),
            "provider_updated_at": a.get("provider_updated_at"),
            "collected_at": ts,
        })

    try:
        # Batch insert; service role bypasses RLS
        client.table("market_snapshots").insert(rows).execute()
        logger.info("Persisted %s market snapshot rows", len(rows))
        return len(rows)
    except Exception as exc:
        logger.exception("Failed to persist market snapshots")
        # Non-fatal: market feed continues even if DB write fails
        return 0
