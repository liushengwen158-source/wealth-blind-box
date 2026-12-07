"""排行榜计算与推送调度。

三个关键设计：
1. 计算节流：不管分支二每秒抛上来多少次 account_update，排行榜最多每
   push_interval_ms 重算一次，几十人规模一次重算 ~1ms，CPU 压力可忽略。
2. 内容去重：榜单内容没变就不广播（version 用 items 的哈希），
   避免"数字没动但每秒推一遍"的无效流量。
3. 全部下发前序列化一次：广播的是同一个字符串，100 条连接只编码一遍。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime

from .config import RankingConfig
from .models import rank_accounts
from .store import RankingStore
from .ws import RankingHub, ws_frame

logger = logging.getLogger("ranking.service")


def now_iso() -> str:
    """ISO 8601 带毫秒和时区偏移，例如 2026-12-01T19:30:00.123+08:00。

    一定要带毫秒：秒级精度会让"端到端延迟"看起来凭空多出 0~1 秒。
    """
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


class RankingService:
    def __init__(self, store: RankingStore, config: RankingConfig) -> None:
        self._store = store
        self._config = config
        self._lock = asyncio.Lock()
        self._payload: dict | None = None
        self._version: str = ""
        self._refreshed_at: float = 0.0
        self._wake = asyncio.Event()
        # 压测/排障用
        self.last_refresh_cost_ms: float = 0.0
        self.refresh_count: int = 0

    # ---- 对分支二的钩子：成交、行情、回合结算后调用，立刻推一版 ----
    def notify(self) -> None:
        self._wake.set()

    # ---- 核心：重算一次榜单 ----
    async def refresh(self) -> tuple[dict, str]:
        async with self._lock:
            started = time.perf_counter()
            rows = await self._store.fetch_snapshot()
            items = [item.to_api() for item in rank_accounts(rows)][: self._config.max_limit]
            version = hashlib.sha1(
                json.dumps(items, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            ).hexdigest()[:12]
            payload = {"items": items, "updatedAt": now_iso()}
            self._payload = payload
            self._version = version
            self._refreshed_at = time.monotonic()
            self.last_refresh_cost_ms = (time.perf_counter() - started) * 1000
            self.refresh_count += 1
            return payload, version

    async def snapshot(self, limit: int) -> dict:
        limit = max(1, min(int(limit), self._config.max_limit))
        stale_ms = (time.monotonic() - self._refreshed_at) * 1000
        if self._payload is None or stale_ms >= self._config.push_interval_ms:
            await self.refresh()
        assert self._payload is not None
        return {"items": self._payload["items"][:limit], "updatedAt": self._payload["updatedAt"]}

    def current_payload(self) -> dict | None:
        return self._payload

    # ---- 推送循环：随应用生命周期启动 ----
    async def run_pusher(self, hub: RankingHub, stop_event: asyncio.Event) -> None:
        interval = self._config.push_interval_ms / 1000
        last_version: str | None = None
        last_push_at = 0.0
        logger.info("排行榜推送循环启动，间隔 %.0fms", self._config.push_interval_ms)

        while not stop_event.is_set():
            # 有 notify 就提前醒；醒早了也要等够一个间隔，避免按 tick 打爆推送
            timeout = max(0.01, interval - (time.monotonic() - last_push_at))
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()

            if stop_event.is_set():
                break

            remaining = interval - (time.monotonic() - last_push_at)
            if remaining > 0:
                await asyncio.sleep(remaining)

            # 没人在看榜单就不用算，连接建立时握手消息会补一版
            if hub.size == 0:
                last_version = None
                last_push_at = time.monotonic()
                continue

            try:
                payload, version = await self.refresh()
            except Exception:  # noqa: BLE001 - 单次失败不能把推送循环带崩
                logger.exception("排行榜刷新失败，跳过本次推送")
                await asyncio.sleep(0.5)
                continue

            last_push_at = time.monotonic()
            if version == last_version:
                continue
            last_version = version
            await hub.broadcast(ws_frame("ranking", payload, payload["updatedAt"]))

        logger.info("排行榜推送循环退出")
