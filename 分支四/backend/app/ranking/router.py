"""排行榜路由：GET /api/v1/ranking 与 WS /api/v1/ws/ranking。

分支五合入时，把 build_router(...) 挂到主应用即可，不要复制路由函数。
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect

from .auth import AuthError, current_user, decode_token
from .config import RankingConfig
from .service import RankingService
from .ws import RankingHub, ws_frame

logger = logging.getLogger("ranking.router")


def build_router(service: RankingService, hub: RankingHub, config: RankingConfig) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["ranking"])

    @router.get("/ranking")
    async def get_ranking(
        limit: int = Query(default=config.default_limit, ge=1, le=config.max_limit),
        _user: dict = Depends(current_user),
    ) -> dict:
        data = await service.snapshot(limit)
        return {"code": 0, "message": "ok", "data": data}

    @router.get("/ranking/_stats", include_in_schema=False)
    async def ranking_stats(_user: dict = Depends(current_user)) -> dict:
        """本地压测与排障用，上线可删。"""
        return {
            "code": 0,
            "message": "ok",
            "data": {
                **hub.stats(),
                "refreshes": service.refresh_count,
                "lastRefreshCostMs": round(service.last_refresh_cost_ms, 3),
            },
        }

    @router.websocket("/ws/ranking")
    async def ws_ranking(websocket: WebSocket, token: str = Query(default="")) -> None:
        try:
            payload = decode_token(token)
        except AuthError:
            await websocket.accept()
            await websocket.close(code=1008)
            return

        await websocket.accept()
        hub.add(websocket, nickname=str(payload.get("nickname", "")))
        logger.info("排行榜连接建立，当前 %d 条", hub.size)

        try:
            # 握手先补一版当前榜单，前端不用等下一次推送
            snapshot = await service.snapshot(config.default_limit)
            await hub.send_text(websocket, ws_frame("ranking", snapshot))

            heartbeat = config.heartbeat_seconds
            while True:
                try:
                    # 客户端不发言也要能收到心跳；用超时驱动心跳，省一个定时任务
                    await asyncio.wait_for(websocket.receive_text(), timeout=heartbeat)
                except asyncio.TimeoutError:
                    await hub.send_text(websocket, ws_frame("heartbeat", {}))
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001 - 单连接异常不影响其他人
            logger.debug("排行榜连接异常关闭", exc_info=True)
        finally:
            hub.remove(websocket)
            logger.info("排行榜连接关闭，当前 %d 条", hub.size)

    return router
