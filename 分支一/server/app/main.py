"""财富盲盒 · 分支一后端：历史事件池 + 行情回放。

启动：
    uvicorn app.main:app --port 8000
接口文档：
    http://127.0.0.1:8000/docs
"""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import FastAPI, Header, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .service import DATA_SOURCE, MarketService

CST = timezone(timedelta(hours=8))
service = MarketService()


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


# ---------------- WebSocket ----------------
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

    async def broadcast(self, payload: dict, symbols: list[str] | None = None) -> None:
        dead = []
        for ws, wanted in list(self._clients.items()):
            message = payload
            if symbols is not None and wanted is not None:
                filtered = [q for q in payload.get("data", {}).get("quotes", []) if q["symbol"] in wanted]
                message = {**payload, "data": {**payload["data"], "quotes": filtered}}
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001 - 断线就清理，不影响其他人
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


ws_manager = WSManager()


def tick_payload() -> dict:
    engine = service.engine
    snap = engine.snapshot()
    event = engine.event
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


async def ticker() -> None:
    """每秒推进一次，向 /ws/market 广播。"""
    last_status = service.engine.status
    while True:
        await asyncio.sleep(1.0)
        snap = service.engine.snapshot()
        if snap.status == "RUNNING":
            await ws_manager.broadcast(tick_payload())
        if snap.status == "FINISHED" and last_status == "RUNNING":
            await ws_manager.broadcast(
                {
                    "type": "round_end",
                    "ts": now_iso(),
                    "data": snap.as_dict(),
                }
            )
        last_status = snap.status


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ticker = asyncio.create_task(ticker())
    try:
        yield
    finally:
        app.state.ticker.cancel()


app = FastAPI(
    title="财富盲盒 · 历史事件与行情回放",
    description="分支一（feat/market-event）后端。数据为真实历史日线，盘中分钟为确定性还原。",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 社团内网演示；上线时改成实际域名
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(APIError)
async def api_error_handler(request: Request, exc: APIError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={"code": exc.code, "message": exc.message, "data": exc.data},
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"code": "VALIDATION_ERROR", "message": "参数不合法", "data": exc.errors()},
    )


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"code": "INTERNAL_ERROR", "message": "服务异常", "data": None},
    )


# ---------------- 认证（可选） ----------------
def require_admin(authorization: str | None) -> None:
    """分支五接入统一登录前，用环境变量做一道可选闸门。

    不设置 MARKET_EVENT_ADMIN_TOKEN 时默认放行（本地联调）；
    设置后，管理接口必须带 Bearer <token>。
    """
    expected = os.getenv("MARKET_EVENT_ADMIN_TOKEN")
    if not expected:
        return
    if authorization != f"Bearer {expected}":
        raise APIError("FORBIDDEN", "无权限访问", 403)


# ---------------- 元信息 ----------------
@app.get("/api/v1/health")
def health() -> dict:
    return ok(
        {
            "status": "ok",
            "events": len(service.events),
            "symbols": len(service.symbol_meta),
            "replay": service.engine.snapshot().as_dict(),
        }
    )


@app.get("/api/v1/meta/dataset")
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


# ---------------- 事件 ----------------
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


@app.get("/api/v1/events")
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


@app.get("/api/v1/events/{event_id}")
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


# ---------------- 行情 ----------------
def resolve_event(event_id: str | None, fallback_active: bool = True):
    if event_id:
        event = service.events.get(event_id)
        if event is None:
            raise APIError("NOT_FOUND", "事件不存在", 404)
        return event
    if fallback_active:
        event = service.engine.event
        if event is None:
            raise APIError("NO_ACTIVE_EVENT", "当前没有正在回放的事件", 404)
        return event
    raise APIError("NO_ACTIVE_EVENT", "当前没有正在回放的事件", 404)


def resolve_minute_index(event) -> int | None:
    snap = service.engine.snapshot()
    if snap.event_id == event.id:
        return snap.minute_index
    return None


@app.get("/api/v1/market/symbols")
def market_symbols(eventId: str | None = None) -> dict:
    event = resolve_event(eventId)
    idx = resolve_minute_index(event)
    if idx is None:
        idx = 0
    return ok(service.symbols_payload(event, idx))


@app.get("/api/v1/market/quotes")
def market_quotes(symbols: str, eventId: str | None = None) -> dict:
    event = resolve_event(eventId)
    idx = resolve_minute_index(event)
    if idx is None:
        idx = 0
    codes = [s.strip() for s in symbols.split(",") if s.strip()]
    if not codes:
        raise APIError("SYMBOL_NOT_TRADABLE", "symbols 不能为空", 422)
    try:
        return ok(service.quotes(event, codes, idx))
    except KeyError as exc:
        raise APIError(
            "SYMBOL_NOT_TRADABLE", f"标的不在当前事件股票池：{exc}", 422
        ) from exc


@app.get("/api/v1/market/kline")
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


@app.get("/api/v1/market/replay")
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


# ---------------- 回放控制（管理员） ----------------
class StartBody(BaseModel):
    eventId: str
    roundSeconds: int = Field(300, ge=10, le=3600)
    speed: float = Field(1.0, ge=0.25, le=16)


class SpeedBody(BaseModel):
    speed: float = Field(..., ge=0.25, le=16)


class SeekBody(BaseModel):
    progress: float = Field(..., ge=0, le=1)


async def _broadcast_state(kind: str, snap, event=None) -> None:
    data = snap.as_dict()
    if event is not None:
        data["event"] = event_list_item(event)
    await ws_manager.broadcast({"type": kind, "ts": now_iso(), "data": data})


@app.post("/api/v1/admin/replay/start")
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
    await _broadcast_state("round_start", snap, event)
    return ok(snap.as_dict())


@app.post("/api/v1/admin/replay/pause")
async def replay_pause(authorization: str | None = Header(default=None)) -> dict:
    require_admin(authorization)
    snap = service.engine.pause()
    await _broadcast_state("game_state", snap, service.engine.event)
    return ok(snap.as_dict())


@app.post("/api/v1/admin/replay/resume")
async def replay_resume(authorization: str | None = Header(default=None)) -> dict:
    require_admin(authorization)
    snap = service.engine.resume()
    await _broadcast_state("game_state", snap, service.engine.event)
    return ok(snap.as_dict())


@app.post("/api/v1/admin/replay/skip")
async def replay_skip(authorization: str | None = Header(default=None)) -> dict:
    require_admin(authorization)
    snap = service.engine.skip()
    await _broadcast_state("round_end", snap, service.engine.event)
    return ok(snap.as_dict())


@app.post("/api/v1/admin/replay/reset")
async def replay_reset(authorization: str | None = Header(default=None)) -> dict:
    require_admin(authorization)
    snap = service.engine.reset()
    await _broadcast_state("game_state", snap)
    return ok(snap.as_dict())


@app.put("/api/v1/admin/replay/speed")
async def replay_speed(
    body: SpeedBody, authorization: str | None = Header(default=None)
) -> dict:
    require_admin(authorization)
    try:
        snap = service.engine.set_speed(body.speed)
    except ValueError as exc:
        raise APIError("CONFIG_INVALID", str(exc), 422) from exc
    await _broadcast_state("game_state", snap, service.engine.event)
    return ok(snap.as_dict())


@app.put("/api/v1/admin/replay/seek")
async def replay_seek(
    body: SeekBody, authorization: str | None = Header(default=None)
) -> dict:
    require_admin(authorization)
    try:
        snap = service.engine.seek(body.progress)
    except ValueError as exc:
        raise APIError("CONFIG_INVALID", str(exc), 422) from exc
    await _broadcast_state("game_state", snap, service.engine.event)
    return ok(snap.as_dict())


# ---------------- WebSocket ----------------
@app.websocket("/api/v1/ws/market")
async def ws_market(ws: WebSocket) -> None:
    await ws_manager.connect(ws)
    try:
        snap = service.engine.snapshot()
        await ws.send_json(
            {
                "type": "game_state",
                "ts": now_iso(),
                "data": snap.as_dict(),
            }
        )
        if service.engine.event is not None:
            await ws.send_json(tick_payload())
        while True:
            message = await ws.receive_json()
            if message.get("type") == "subscribe":
                ws_manager.subscribe(ws, message.get("data", {}).get("symbols", []))
                await ws.send_json(
                    {
                        "type": "subscribed",
                        "ts": now_iso(),
                        "data": {"symbols": message.get("data", {}).get("symbols", [])},
                    }
                )
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)
    except Exception:  # noqa: BLE001 - 非 JSON 消息等，直接断开
        ws_manager.disconnect(ws)


@app.websocket("/api/v1/ws/game")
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