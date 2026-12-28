"""WebSocket connection manager with channels, heartbeat support, and origin checks."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from ..config import settings

logger = logging.getLogger("groktrade.ws")

ALLOWED_CHANNELS = {"market", "agents", "signals", "portfolio", "system"}


class ConnectionManager:
    def __init__(self) -> None:
        # channel -> set of websockets
        self._channels: dict[str, set[WebSocket]] = {c: set() for c in ALLOWED_CHANNELS}
        self._all: set[WebSocket] = set()

    def _origin_allowed(self, websocket: WebSocket) -> bool:
        origin = websocket.headers.get("origin") or websocket.headers.get("Origin")
        if not origin:
            # Non-browser clients (scripts, health probes) may omit Origin
            return True
        allowed = settings.allowed_origins
        if "*" in allowed:
            return True
        return origin in allowed

    async def connect(self, websocket: WebSocket, channel: str = "market") -> bool:
        if channel not in ALLOWED_CHANNELS:
            await websocket.close(code=4001, reason=f"Unknown channel: {channel}")
            return False
        if not self._origin_allowed(websocket):
            logger.warning("Rejected WebSocket from origin %s", websocket.headers.get("origin"))
            await websocket.close(code=1008, reason="Origin not allowed")
            return False
        await websocket.accept()
        self._channels[channel].add(websocket)
        self._all.add(websocket)
        logger.info("WS connected channel=%s total=%s", channel, len(self._all))
        return True

    def disconnect(self, websocket: WebSocket) -> None:
        self._all.discard(websocket)
        for ch in self._channels.values():
            ch.discard(websocket)

    async def broadcast(self, payload: dict[str, Any], channel: str = "market") -> None:
        if channel not in self._channels:
            return
        message = json.dumps(payload, default=str)
        stale: list[WebSocket] = []
        for connection in list(self._channels[channel]):
            try:
                if connection.client_state == WebSocketState.CONNECTED:
                    await connection.send_text(message)
                else:
                    stale.append(connection)
            except Exception:
                stale.append(connection)
        for connection in stale:
            self.disconnect(connection)

    async def broadcast_all(self, payload: dict[str, Any]) -> None:
        for channel in ALLOWED_CHANNELS:
            await self.broadcast(payload, channel=channel)

    @property
    def connection_count(self) -> int:
        return len(self._all)


manager = ConnectionManager()


async def websocket_loop(websocket: WebSocket, channel: str = "market") -> None:
    """Receive loop with simple ping/pong handling."""
    try:
        while True:
            data = await websocket.receive_text()
            if data.strip().lower() in ("ping", "{\"type\":\"ping\"}"):
                await websocket.send_text(json.dumps({"type": "pong"}))
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)
