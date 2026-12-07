"""WebSocket 连接管理与广播。

几十到上百条连接，用最简单的"并发 fan-out + 单条发送超时"就够：
- 不允许慢客户端拖住其他人：`wait_for` 超时直接踢
- 发送失败立刻摘除，广播列表用快照，遍历时不加锁
- 每条消息只序列化一次
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime

from fastapi import WebSocket

logger = logging.getLogger("ranking.ws")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def ws_frame(type_: str, data: dict, ts: str | None = None) -> str:
    """契约（docs/api.md 11）统一消息结构：{type, ts, data}。"""
    return json.dumps(
        {"type": type_, "ts": ts or now_iso(), "data": data},
        ensure_ascii=False,
        separators=(",", ":"),
    )


class RankingHub:
    def __init__(self, send_timeout_seconds: float = 2.0) -> None:
        self._connections: dict[WebSocket, str] = {}
        self._send_timeout = send_timeout_seconds
        self.broadcast_count = 0
        self.dropped_count = 0

    def add(self, websocket: WebSocket, nickname: str = "") -> None:
        self._connections[websocket] = nickname

    def remove(self, websocket: WebSocket) -> None:
        self._connections.pop(websocket, None)

    @property
    def size(self) -> int:
        return len(self._connections)

    async def send_text(self, websocket: WebSocket, text: str) -> None:
        await asyncio.wait_for(websocket.send_text(text), timeout=self._send_timeout)

    async def _safe_send(self, websocket: WebSocket, text: str) -> None:
        try:
            await self.send_text(websocket, text)
        except Exception:  # noqa: BLE001 - 断开、超时、协议错误都在这里处理
            self.dropped_count += 1
            self.remove(websocket)
            try:
                await websocket.close(code=1011)
            except Exception:  # noqa: BLE001
                pass

    async def broadcast(self, text: str) -> int:
        if not self._connections:
            return 0
        targets = list(self._connections.keys())
        await asyncio.gather(*(self._safe_send(ws, text) for ws in targets))
        self.broadcast_count += 1
        return len(targets)

    async def close_all(self, code: int = 1001) -> None:
        targets = list(self._connections.keys())
        self._connections.clear()
        for ws in targets:
            try:
                await ws.close(code=code)
            except Exception:  # noqa: BLE001
                pass

    def stats(self) -> dict:
        return {
            "connections": self.size,
            "broadcasts": self.broadcast_count,
            "dropped": self.dropped_count,
        }
