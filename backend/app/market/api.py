"""行情回放模块的 HTTP / WebSocket 路由。

分支一原来是独立 FastAPI 应用；合并时把路由抽成工厂函数，
由统一入口 `backend/main.py` 挂载，和交易、排行榜共用一个进程。
"""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Header, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from .service import DATA_SOURCE, MarketService

CST = timezone(timedelta(hours=8))


class APIError(Exception):
    def __init__(self, code: str, message: str, status: int = 422, data: Any = None):
        self.code = code
        self.message = message
        self.status = status
        self.data = data


def ok(data: Any) -> dict:
    return {"code": 0, "message": "ok", "data": data}


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


class WSManager:
    def __init__(self) -> None:
        self._clients: dict[WebSocket, set[str] | None] = {}

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients[ws] = None

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.pop(ws, None)

    def subscribe(self, ws: WebSocket, symbols: list[str]) -> None:
        if ws in self._clients:
            self._clients[ws] = {s for s in symbols if s}

    async def broadcast(self, payload: dict) -> None:
        dead = []
        for ws, wanted in list(self._clients.items()):
            message = payload
            if wanted is not None:
                data = payload.get("data", {})
                quotes = [q for q in data.get("quotes", []) if q["symbol"] in wanted]
                message = {**payload, "data": {**data, "quotes": quotes}}
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


def event_list_item(event) -> dict:
    return {
        "id": event.id,
        "title": event.title,
        "date": event.day.isoformat(),
        "era": event.era,
        "category": event.category,
        "region": event.region,
        "direction": event.direction,
        "dataQuality": event.data_quality,
        "enabled": event.enabled,
    }


def tick_payload(service: MarketService) -> dict:
    snap = service.engine.snapshot()
    event = service.engine.event
    if event is None:
        return {"type": "tick", "ts": now_iso(), "data": {"status": snap.status}}
    idx = snap.minute_index
    return {
        "type": "tick",
        "ts": now_iso(),
        "data": {
            "status": snap.status,
            "eventId": event.id,
            "progress": round(snap.progress, 6),
            "minuteIndex": idx,
            "simDate": snap.sim_date,
            "simTime": snap.sim_time,
            "quotes": service.quotes(event, event.symbols, idx)["items"],
            "bars": service.current_minute_bars(event, idx),
            "benchmark": service.benchmark(event, idx),
        },
    }


async def market_ticker(service: MarketService, ws_manager: WSManager) -> None:
    """每秒推进一次，向 /ws/market 广播。"""
    last_status = service.engine.status
    while True:
        await asyncio.sleep(1.0)
        snap = service.engine.snapshot()
        if snap.status == "RUNNING":
            await ws_manager.broadcast(tick_payload(service))
        if snap.status == "FINISHED" and last_status == "RUNNING":
            await ws_manager.broadcast(
                {"type": "round_end", "ts": now_iso(), "data": snap.as_dict()}
            )
        last_status = snap.status


def require_admin(authorization: str | None) -> None:
    expected = os.getenv("MARKET_EVENT_ADMIN_TOKEN")
    if not expected:
        return
    if authorization != f"Bearer {expected}":
        raise APIError("FORBIDDEN", "无权限访问", 403)


class StartBody(BaseModel):
    eventId: str
    roundSeconds: int = Field(300, ge=10, le=3600)
    speed: float = Field(1.0, ge=0.25, le=16)


class SpeedBody(BaseModel):
    speed: float = Field(..., ge=0.25, le=16)


class SeekBody(BaseModel):
    progress: float = Field(..., ge=0, le=1)


def make_market_router(service: MarketService, ws_manager: WSManager) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["行情回放"])

    def resolve_event(event_id: str | None):
        if event_id:
            event = service.events.get(event_id)
            if event is None:
                raise APIError("NOT_FOUND", "事件不存在", 404)
            return event
        event = service.engine.event
        if event is None:
            # 比赛还没开始时，用第一个历史事件的开盘价兜底，
            # 让选手页和图表在赛前也有东西可看。
            events = sorted(service.events.values(), key=lambda e: e.day)
            if not events:
                raise APIError("NO_ACTIVE_EVENT", "还没有可用的历史事件数据", 404)
            return events[0]
        return event

    def resolve_minute_index(event) -> int | None:
        snap = service.engine.snapshot()
        if snap.event_id == event.id:
            return snap.minute_index
        return None

    @router.get("/health")
    def health() -> dict:
        return ok(
            {
                "status": "ok",
                "events": len(service.events),
                "symbols": len(service.symbol_meta),
                "replay": service.engine.snapshot().as_dict(),
            }
        )

    @router.get("/meta/dataset")
    def meta_dataset() -> dict:
        return ok(
            {
                "provider": service.dataset.get("source", DATA_SOURCE),
                "adjust": "不复权",
                "fetchedAt": service.dataset.get("fetchedAt"),
                "events": len(service.events),
                "symbols": len(service.symbol_meta),
                "note": service.dataset.get("note", "分钟走势由日线 OHLC 确定性还原"),
            }
        )

    @router.get("/events")
    def list_events(
        era: str | None = None,
        category: str | None = None,
        enabled: bool | None = None,
        page: int = Query(1, ge=1),
        pageSize: int = Query(20, ge=1, le=100),
    ) -> dict:
        items = list(service.events.values())
        if era:
            items = [e for e in items if e.era == era]
        if category:
            items = [e for e in items if e.category == category]
        if enabled is not None:
            items = [e for e in items if e.enabled == enabled]
        items.sort(key=lambda e: e.day)
        total = len(items)
        start = (page - 1) * pageSize
        return ok(
            {
                "items": [event_list_item(e) for e in items[start : start + pageSize]],
                "page": page,
                "pageSize": pageSize,
                "total": total,
            }
        )

    @router.get("/events/{event_id}")
    def get_event(event_id: str) -> dict:
        event = service.events.get(event_id)
        if event is None:
            raise APIError("NOT_FOUND", "事件不存在", 404)
        return ok(
            {
                "id": event.id,
                "title": event.title,
                "date": event.day.isoformat(),
                "era": event.era,
                "category": event.category,
                "region": event.region,
                "summary": event.summary,
                "direction": event.direction,
                "sectors": event.sectors,
                "timeline": event.timeline,
                "news": event.news,
                "symbols": event.symbols,
                "symbolDetails": [
                    {
                        "symbol": code,
                        "name": service.symbol_meta[code].name,
                        "sector": service.symbol_meta[code].sector,
                    }
                    for code in event.symbols
                ],
                "dataQuality": event.data_quality,
                "dataSource": DATA_SOURCE,
                "benchmark": event.benchmark,
                "window": {
                    "start": event.window_start.isoformat(),
                    "end": event.window_end.isoformat(),
                },
                "tradingDays": [d.isoformat() for d in event.days],
                "enabled": event.enabled,
            }
        )

    @router.get("/market/symbols")
    def market_symbols(eventId: str | None = None) -> dict:
        event = resolve_event(eventId)
        idx = resolve_minute_index(event)
        if idx is None:
            idx = 0
        return ok(service.symbols_payload(event, idx))

    @router.get("/market/quotes")
    def market_quotes(symbols: str = "", eventId: str | None = None) -> dict:
        event = resolve_event(eventId)
        idx = resolve_minute_index(event)
        if idx is None:
            idx = 0
        codes = [s.strip() for s in symbols.split(",") if s.strip()]
        if not codes:
            codes = list(event.symbols)
        try:
            return ok(service.quotes(event, codes, idx))
        except KeyError as exc:
            raise APIError(
                "SYMBOL_NOT_TRADABLE", f"标的不在当前事件股票池：{exc}", 422
            ) from exc

    @router.get("/market/kline")
    def market_kline(
        symbol: str,
        period: str = "1m",
        limit: int = Query(240, ge=1, le=2000),
        eventId: str | None = None,
    ) -> dict:
        event = resolve_event(eventId)
        idx = resolve_minute_index(event)
        try:
            return ok(service.kline(event, symbol, period, limit, idx))
        except KeyError as exc:
            raise APIError("SYMBOL_NOT_TRADABLE", f"标的不在当前事件股票池：{exc}", 422) from exc
        except ValueError as exc:
            raise APIError("INVALID_PERIOD", str(exc), 422) from exc

    @router.get("/market/replay")
    def market_replay() -> dict:
        snap = service.engine.snapshot()
        event = service.engine.event
        data = snap.as_dict()
        data["serverNow"] = now_iso()
        if event is not None:
            data["event"] = event_list_item(event)
            data["benchmark"] = service.benchmark(event, snap.minute_index)
            data["syntheticIntraday"] = True
        return ok(data)

    @router.post("/admin/replay/start")
    async def replay_start(
        body: StartBody, authorization: str | None = Header(default=None)
    ) -> dict:
        require_admin(authorization)
        event = service.events.get(body.eventId)
        if event is None:
            raise APIError("NOT_FOUND", "事件不存在", 404)
        try:
            snap = service.engine.start(event, body.roundSeconds, body.speed)
        except ValueError as exc:
            raise APIError("CONFIG_INVALID", str(exc), 422) from exc
        await ws_manager.broadcast(
            {"type": "round_start", "ts": now_iso(), "data": {**snap.as_dict(), "event": event_list_item(event)}}
        )
        return ok(snap.as_dict())

    @router.post("/admin/replay/pause")
    async def replay_pause(authorization: str | None = Header(default=None)) -> dict:
        require_admin(authorization)
        snap = service.engine.pause()
        await ws_manager.broadcast({"type": "game_state", "ts": now_iso(), "data": snap.as_dict()})
        return ok(snap.as_dict())

    @router.post("/admin/replay/resume")
    async def replay_resume(authorization: str | None = Header(default=None)) -> dict:
        require_admin(authorization)
        snap = service.engine.resume()
        await ws_manager.broadcast({"type": "game_state", "ts": now_iso(), "data": snap.as_dict()})
        return ok(snap.as_dict())

    @router.post("/admin/replay/skip")
    async def replay_skip(authorization: str | None = Header(default=None)) -> dict:
        require_admin(authorization)
        snap = service.engine.skip()
        await ws_manager.broadcast({"type": "round_end", "ts": now_iso(), "data": snap.as_dict()})
        return ok(snap.as_dict())

    @router.post("/admin/replay/reset")
    async def replay_reset(authorization: str | None = Header(default=None)) -> dict:
        require_admin(authorization)
        snap = service.engine.reset()
        await ws_manager.broadcast({"type": "game_state", "ts": now_iso(), "data": snap.as_dict()})
        return ok(snap.as_dict())

    @router.put("/admin/replay/speed")
    async def replay_speed(
        body: SpeedBody, authorization: str | None = Header(default=None)
    ) -> dict:
        require_admin(authorization)
        try:
            snap = service.engine.set_speed(body.speed)
        except ValueError as exc:
            raise APIError("CONFIG_INVALID", str(exc), 422) from exc
        await ws_manager.broadcast({"type": "game_state", "ts": now_iso(), "data": snap.as_dict()})
        return ok(snap.as_dict())

    @router.put("/admin/replay/seek")
    async def replay_seek(
        body: SeekBody, authorization: str | None = Header(default=None)
    ) -> dict:
        require_admin(authorization)
        try:
            snap = service.engine.seek(body.progress)
        except ValueError as exc:
            raise APIError("CONFIG_INVALID", str(exc), 422) from exc
        await ws_manager.broadcast({"type": "game_state", "ts": now_iso(), "data": snap.as_dict()})
        return ok(snap.as_dict())

    @router.websocket("/ws/market")
    async def ws_market(ws: WebSocket) -> None:
        await ws_manager.connect(ws)
        try:
            snap = service.engine.snapshot()
            await ws.send_json({"type": "game_state", "ts": now_iso(), "data": snap.as_dict()})
            if service.engine.event is not None:
                await ws.send_json(tick_payload(service))
            while True:
                message = await ws.receive_json()
                if message.get("type") == "subscribe":
                    symbols = message.get("data", {}).get("symbols", [])
                    ws_manager.subscribe(ws, symbols)
                    await ws.send_json(
                        {"type": "subscribed", "ts": now_iso(), "data": {"symbols": symbols}}
                    )
        except WebSocketDisconnect:
            ws_manager.disconnect(ws)
        except Exception:  # noqa: BLE001
            ws_manager.disconnect(ws)

    @router.websocket("/ws/game")
    async def ws_game(ws: WebSocket) -> None:
        await ws_manager.connect(ws)
        try:
            snap = service.engine.snapshot()
            await ws.send_json({"type": "game_state", "ts": now_iso(), "data": snap.as_dict()})
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            ws_manager.disconnect(ws)
        except Exception:  # noqa: BLE001
            ws_manager.disconnect(ws)

    return router
