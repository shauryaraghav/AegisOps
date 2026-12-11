import asyncio
import logging
from typing import Any, Dict, List

from fastapi import WebSocket

from models import utc_now_iso

logger = logging.getLogger("aegis.ws")


class WebSocketManager:
    def __init__(self) -> None:
        self._connections: List[WebSocket] = []
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.append(websocket)
        logger.info("WebSocket client connected. active=%d", len(self._connections))

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            if websocket in self._connections:
                self._connections.remove(websocket)
        logger.info("WebSocket client disconnected. active=%d", len(self._connections))

    async def broadcast(self, event_type: str, payload: Dict[str, Any]) -> None:
        message = {
            "type": event_type,
            "timestamp": utc_now_iso(),
            "payload": payload,
        }
        async with self._lock:
            targets = list(self._connections)

        stale: List[WebSocket] = []
        for connection in targets:
            try:
                await connection.send_json(message)
            except Exception as exc:
                logger.debug("Removing stale WebSocket connection: %s", exc)
                stale.append(connection)

        if stale:
            async with self._lock:
                for dead in stale:
                    if dead in self._connections:
                        self._connections.remove(dead)

    async def active_count(self) -> int:
        async with self._lock:
            return len(self._connections)
