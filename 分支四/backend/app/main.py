"""排行榜模块的独立演示服务。

作用：分支五的骨架还没交付时，你也能本地跑起来、直接验收、直接压测。
它做了三件事：
1. 建 SQLite 库 + 造 60 个模拟选手（初始 100 万元）；
2. 每 250ms 随机波动一次资产、随机加交易次数（模拟分支二在写库）；
3. 启动排行榜推送循环，前端连上就能看到榜单实时跳动。

真实集成时不要用这个文件：分支五的主应用里只保留
`RankingStore / RankingService / RankingHub / build_router` 四样东西。

    python -m uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
import sqlite3
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .ranking import (
    RankingConfig,
    RankingHub,
    RankingService,
    RankingStore,
    build_router,
    encode_token,
)
from .ranking.errors import install_error_handlers
from .ranking.schema import SCHEMA_SQL
from .ranking.service import now_iso

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s | %(message)s")
logger = logging.getLogger("ranking.demo")

DEMO_PLAYERS = int(os.getenv("DEMO_PLAYERS", "60"))
INITIAL_CASH = 100_000_000  # 分，即 100 万元
_rng = random.Random(20261201)


class DemoLoginRequest(BaseModel):
    nickname: str = "观众"


# ---------------------------------------------------------------- 造数据 / 模拟写入
def _connect_rw(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3000")
    return conn


def seed_demo_data(db_path: str, players: int = DEMO_PLAYERS) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = _connect_rw(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        existing = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if existing:
            return
        ts = now_iso()
        for index in range(1, players + 1):
            cursor = conn.execute(
                "INSERT INTO users(student_no, nickname, role, status) VALUES (?, ?, 'PLAYER', 'ACTIVE')",
                (f"2026{index:04d}", f"选手{index:02d}"),
            )
            user_id = cursor.lastrowid
            conn.execute(
                """
                INSERT INTO accounts
                    (user_id, initial_cash, cash, frozen_cash, market_value,
                     total_assets, round_start_equity, trades_count, updated_at)
                VALUES (?, ?, ?, 0, 0, ?, ?, 0, ?)
                """,
                (user_id, INITIAL_CASH, INITIAL_CASH, INITIAL_CASH, INITIAL_CASH, ts),
            )
            conn.execute(
                "INSERT INTO equity_points(user_id, ts, total_assets) VALUES (?, ?, ?)",
                (user_id, ts, INITIAL_CASH),
            )
        conn.commit()
        logger.info("已生成 %d 名演示选手", players)
    finally:
        conn.close()


def simulate_tick(db_path: str, write_point: bool, new_round: bool = False) -> None:
    """一次模拟写入：资产随机波动 + 偶发成交，模仿分支二更新 accounts。"""
    conn = _connect_rw(db_path)
    try:
        rows = conn.execute("SELECT user_id, total_assets, trades_count FROM accounts").fetchall()
        ts = now_iso()
        account_updates = []
        points = []
        for user_id, total_assets, trades_count in rows:
            drift = _rng.randint(-1_400_000, 1_400_000)
            new_total = max(1_000_000, int(total_assets) + drift)
            new_trades = int(trades_count) + (1 if _rng.random() < 0.04 else 0)
            account_updates.append((new_total, new_trades, ts, user_id))
            if write_point:
                points.append((user_id, ts, new_total))
        conn.executemany(
            "UPDATE accounts SET total_assets = ?, trades_count = ?, updated_at = ? WHERE user_id = ?",
            account_updates,
        )
        # 每 10 秒模拟一次"新回合"：本回合起点重置为当前权益，
        # 这样"累计收益率"和"本回合收益率"两个字段才有区别
        if new_round:
            conn.execute("UPDATE accounts SET round_start_equity = total_assets")
        if points:
            conn.executemany(
                "INSERT INTO equity_points(user_id, ts, total_assets) VALUES (?, ?, ?)", points
            )
        conn.commit()
    finally:
        conn.close()


async def _simulator_loop(db_path: str, service: RankingService, stop_event: asyncio.Event) -> None:
    tick = 0
    while not stop_event.is_set():
        try:
            await asyncio.sleep(0.25)
            tick += 1
            # 每 1 秒打一个资产点，够算回撤，也不会把库写胖
            await asyncio.to_thread(simulate_tick, db_path, tick % 4 == 0, tick % 40 == 0)
            service.notify()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("模拟写入失败")


# ---------------------------------------------------------------- 应用工厂
def create_app(db_path: str | None = None, *, simulate: bool = True) -> FastAPI:
    config = RankingConfig.from_env()
    if db_path:
        config = replace(config, db_path=db_path)

    store = RankingStore(config.db_path)
    service = RankingService(store, config)
    hub = RankingHub(send_timeout_seconds=config.send_timeout_seconds)

    stop_event = asyncio.Event()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await asyncio.to_thread(seed_demo_data, config.db_path)
        tasks = [asyncio.create_task(service.run_pusher(hub, stop_event), name="ranking-pusher")]
        if simulate:
            tasks.append(
                asyncio.create_task(_simulator_loop(config.db_path, service, stop_event), name="demo-simulator")
            )
        app.state.ranking_service = service
        app.state.ranking_hub = hub
        logger.info("演示服务就绪：db=%s，模拟写入=%s", config.db_path, simulate)
        try:
            yield
        finally:
            stop_event.set()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await hub.close_all()

    app = FastAPI(title="财富盲盒 · 实时排行榜（分支四）", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_error_handlers(app)
    app.include_router(build_router(service, hub, config))

    # ---- 演示用登录：真实环境由分支二实现，这里只为了拿到 token 连 WS ----
    @app.post("/api/v1/auth/login", tags=["demo"])
    async def demo_login(body: DemoLoginRequest) -> dict:
        def _ensure_user() -> dict:
            conn = _connect_rw(config.db_path)
            try:
                row = conn.execute(
                    "SELECT id, student_no, nickname FROM users WHERE nickname = ? LIMIT 1",
                    (body.nickname,),
                ).fetchone()
                if row:
                    return {"id": row[0], "studentNo": row[1], "nickname": row[2], "role": "PLAYER"}
                cursor = conn.execute(
                    "INSERT INTO users(student_no, nickname, role, status) VALUES (?, ?, 'PLAYER', 'ACTIVE')",
                    (f"G{abs(hash(body.nickname)) % 10**8:08d}", body.nickname),
                )
                uid = cursor.lastrowid
                conn.execute(
                    """
                    INSERT INTO accounts
                        (user_id, initial_cash, cash, total_assets, round_start_equity, trades_count)
                    VALUES (?, ?, ?, ?, ?, 0)
                    """,
                    (uid, INITIAL_CASH, INITIAL_CASH, INITIAL_CASH, INITIAL_CASH),
                )
                conn.commit()
                return {"id": uid, "studentNo": f"G{uid:08d}", "nickname": body.nickname, "role": "PLAYER"}
            finally:
                conn.close()

        user = await asyncio.to_thread(_ensure_user)
        token = encode_token({"sub": user["id"], "nickname": user["nickname"], "role": "PLAYER"})
        return {"code": 0, "message": "ok", "data": {"token": token, "user": user}}

    @app.get("/api/v1/auth/me", tags=["demo"])
    async def demo_me() -> dict:
        return {"code": 0, "message": "ok", "data": {"role": "PLAYER"}}

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict:
        return {"ok": True, "connections": hub.size}

    return app


app = create_app()
