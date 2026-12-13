# 第四步：回合引擎接上服务。到点自动强平、结算、钱带进下一轮。
# 运行：python -m uvicorn main:app --port 8000
# 打开 http://127.0.0.1:8000 ，点「开始比赛」，就能看到一回合自己跑完。

import asyncio
import csv
import io
import json
import random
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

import db
from trading_core import 默认费率, 算费用, 校验, 买入, 卖出, 规则拒绝
from round_engine import 回合引擎

# ---- 统一入口：把四个分支的后端合成一个 FastAPI 应用 ----
from app.database import Base, engine as sqlalchemy_engine
from app.main import migrate_schema, seed_data
from app.market.api import (
    APIError as 行情错误,
    WSManager,
    make_market_router,
    market_ticker,
)
from app.market.service import MarketService
from app.ranking import (
    RankingConfig,
    RankingHub,
    RankingService,
    RankingStore,
    build_router as build_ranking_router,
)
from app.ranking.errors import ApiError as 排行接口错误
from app.routers import auth as 管理端认证
from app.routers import config as 管理端配置
from app.routers import matches as 管理端比赛
from app.routers import news as 管理端新闻
from app.routers import users as 管理端用户
from app.security import create_token_for, decode_token as 解JWT

db.初始化()

# 行情回放：真实历史数据，供交易模块报价、前端图表和赛事回放共用
行情服务 = MarketService()
行情推送 = WSManager()
行情路由 = make_market_router(行情服务, 行情推送)

# 排行榜：只读同一个 SQLite，定时把榜单推给 /ws/ranking
榜单配置 = replace(RankingConfig.from_env(), db_path=str(db.数据库文件))
榜单存储 = RankingStore(榜单配置.db_path)
榜单服务 = RankingService(榜单存储, 榜单配置)
榜单推送 = RankingHub(send_timeout_seconds=榜单配置.send_timeout_seconds)


@asynccontextmanager
async def 生命周期(application: FastAPI):
    # 管理端用 SQLAlchemy 建 matches/news/app_config；交易/行情表由 db.初始化() 建好。
    Base.metadata.create_all(bind=sqlalchemy_engine)
    migrate_schema()
    seed_data()

    停止 = asyncio.Event()
    任务 = [
        asyncio.create_task(market_ticker(行情服务, 行情推送), name="market-ticker"),
        asyncio.create_task(榜单服务.run_pusher(榜单推送, 停止), name="ranking-pusher"),
    ]
    try:
        yield
    finally:
        停止.set()
        for t in 任务:
            t.cancel()
        await asyncio.gather(*任务, return_exceptions=True)


app = FastAPI(title="财富盲盒 · 统一后端", version="2.0.0", lifespan=生命周期)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 管理端（沿用原来的 /api/auth、/api/users 等路径，前端不用改）
app.include_router(管理端认证.router)
app.include_router(管理端用户.router)
app.include_router(管理端比赛.router)
app.include_router(管理端配置.router)
app.include_router(管理端新闻.router)
# 行情回放（/api/v1/events、/market/*、/ws/market）
app.include_router(行情路由)
# 公用排行榜（/api/v1/ranking、/ws/ranking）
app.include_router(build_ranking_router(榜单服务, 榜单推送, 榜单配置))

北京时间 = timezone(timedelta(hours=8))

# 现实世界的交易时间：每天 08:00–22:00 可以下单，其他时间休市（按北京时间算）
交易开始分钟 = 8 * 60
交易结束分钟 = 22 * 60


def _现实交易时段() -> tuple[bool, str]:
    """返回（现在能不能交易，当前北京时间 HH:MM）。"""
    现在 = datetime.now(北京时间)
    分钟 = 现在.hour * 60 + 现在.minute
    return 交易开始分钟 <= 分钟 < 交易结束分钟, 现在.strftime("%H:%M")

# 界面版本号：每次重启服务就换一个。页面会拿自己和它比对，
# 不一致就自动刷新——这样「你在看旧页面」这件事不会再发生。
构建 = datetime.now(北京时间).strftime("%m-%d %H:%M:%S")

# ---------------- 状态 ----------------
账本锁 = threading.Lock()          # 改钱、改持仓、推进回合，都要排队
行情锁 = threading.Lock()
引擎 = 回合引擎()
起始资产: dict[int, int] = {}      # 每个回合开始时，各选手的总资产快照
开赛时刻: str = ""                 # 开赛的真实时间，资产曲线第 0 个点的横轴
日志: list[str] = []

随机 = random.Random(20261107)     # 固定种子，方便复盘


# ---------------- 存档 / 读档：让比赛活过重启 ----------------
def _存比赛状态():
    """把「第几回合、还剩多久、各人本回合从多少本金起算」写进数据库。

    为什么要存：回合状态原来只在内存里，黑色窗口一关（或者程序崩一次），
    比赛就退回「未开始」，钱和订单还在库里，比赛却没了 —— 演示时被人问「怎么又变回没开始」
    就是这么来的。存下来之后重启能接着跑，停机那段时间按暂停算。
    """
    c = db.连接()
    try:
        c.execute(
            "INSERT OR REPLACE INTO game_state "
            "(id, status, round_index, total_rounds, round_ms, remain_ms,"
            " started_at, start_assets, round_events, logs, paused_by_market, match_id)"
            " VALUES (1,?,?,?,?,?,?,?,?,?,?,?)",
            (引擎.状态, 引擎.回合序号, 引擎.总回合数, 引擎.回合毫秒, 引擎.剩余毫秒(),
             开赛时刻, json.dumps(起始资产), json.dumps(回合事件id),
             json.dumps(日志[-50:], ensure_ascii=False), int(休市暂停), 当前比赛id))
        c.commit()
    finally:
        c.close()


def _载比赛状态():
    """启动时读一次存档。没有存档、或者存档坏了，就当没比过，服务照常起来。"""
    global 开赛时刻, 回合事件id, 休市暂停, 当前比赛id
    c = db.连接()
    try:
        行 = c.execute("SELECT * FROM game_state WHERE id = 1").fetchone()
    finally:
        c.close()
    if 行 is None:
        return False
    if not 引擎.恢复({"状态": 行["status"], "回合序号": 行["round_index"],
                    "总回合数": 行["total_rounds"], "回合毫秒": 行["round_ms"],
                    "剩余毫秒": 行["remain_ms"]}):
        return False
    try:
        起始资产.update({int(k): int(v) for k, v in json.loads(行["start_assets"]).items()})
        日志.extend(json.loads(行["logs"]))
    except (ValueError, TypeError):
        pass
    开赛时刻 = 行["started_at"]
    # 每个回合对应哪段历史必须原样恢复：重启后按时间顺序重挑会跟已结算的回合对不上，
    # 大厅显示的事件、历史行情里的事件就会串台。
    try:
        存的事件 = json.loads(行["round_events"] or "[]")
        if 存的事件:
            回合事件id = [str(x) for x in 存的事件]
    except (ValueError, TypeError, KeyError):
        pass
    try:
        # 因休市自动暂停的要记住，否则半夜重启后开盘不会自己恢复
        休市暂停 = 引擎.状态 == "PAUSED" and bool(行["paused_by_market"])
    except (KeyError, IndexError):
        休市暂停 = False
    try:
        # 比赛控制绑定的是哪场比赛也要恢复，否则重启后回合推进不会写回比赛进度
        当前比赛id = int(行["match_id"]) if 行["match_id"] else None
    except (KeyError, IndexError, TypeError, ValueError):
        当前比赛id = None
    if 引擎.状态 in ("RUNNING", "PAUSED"):
        日志.append(f"服务重启，已从存档恢复：第 {引擎.回合序号} 回合，剩余 "
                    f"{引擎.剩余毫秒() // 1000} 秒（停机时间按暂停算）")
        # 存档里没记事件 id 时，按回合顺序重新挑一遍，并把行情接回当前回合
        if not 回合事件id:
            回合事件id = [e.id for e in 事件列表()[: max(1, 引擎.总回合数)]]
        if 引擎.状态 == "RUNNING":
            _启动回放(引擎.回合序号, max(10, 引擎.剩余毫秒() // 1000))
        elif 休市暂停:
            # 休市期间重启：行情要停在存档那一刻的价位，而不是空白或从头开始
            _启动回放(引擎.回合序号, max(10, 引擎.剩余毫秒() // 1000))
            try:
                进度 = 1 - 引擎.剩余毫秒() / 引擎.回合毫秒
                行情服务.engine.seek(max(0.0, min(1.0, 进度)))
                行情服务.engine.pause()
                _同步行情()
            except (ValueError, ZeroDivisionError):
                pass
    return True

# ---------------- 行情：回放引擎驱动，交易读同一份快照 ----------------
# 行情表是交易模块的唯一报价来源。服务启动时先放两份兜底报价，
# 比赛开始后由 _同步行情() 用分支一的真实历史数据整体替换。
行情表: dict[str, dict] = {
    "600030": {"name": "中信证券", "last": 2450, "prevClose": 2450,
               "limitUp": 2695, "limitDown": 2205},
    "601688": {"name": "华泰证券", "last": 1830, "prevClose": 1830,
               "limitUp": 2013, "limitDown": 1647},
}

回合事件id: list[str] = []          # 每个回合用哪段真实历史，由管理员开赛时决定
当前比赛id: int | None = None       # 正在跑的是「比赛管理」里的哪一场；练习模式为空


def 事件列表():
    return sorted(行情服务.events.values(), key=lambda e: e.day)


def _同步行情(event=None, idx=None) -> None:
    """把回放引擎当前这一分钟的报价写进 行情表。

    没有正在回放的事件时保持兜底报价不动——交易单测正是靠这一点
    直接改 行情表 来构造涨跌停场景。
    """
    if event is None:
        event = 行情服务.engine.event
    if event is None:
        return
    if idx is None:
        idx = 行情服务.engine.minute_index
    try:
        symbols = 行情服务.symbols_payload(event, idx)["items"]
        quotes = {q["symbol"]: q for q in 行情服务.quotes(event, event.symbols, idx)["items"]}
    except Exception:  # noqa: BLE001 - 行情异常不能把交易线程带崩
        return
    新表 = {}
    for item in symbols:
        q = quotes.get(item["symbol"])
        if q is None:
            continue
        新表[item["symbol"]] = {
            "name": item["name"],
            "last": q["last"],
            "prevClose": q["prevClose"],
            "limitUp": item["limitUp"],
            "limitDown": item["limitDown"],
        }
    if 新表:
        with 行情锁:
            行情表.clear()
            行情表.update(新表)


def 当前事件() -> dict:
    """当前回合对应的历史事件（给前端、结算和导出用）。"""
    event = 行情服务.engine.event
    if event is None and 回合事件id:
        序号 = max(1, 引擎.回合序号)
        event = 行情服务.events.get(回合事件id[min(序号 - 1, len(回合事件id) - 1)])
    if event is None:
        所有 = 事件列表()
        event = 所有[0] if 所有 else None
    if event is None:
        return {"id": "", "title": "练习模式", "date": "", "category": "PRACTICE",
                "dataQuality": "DAILY", "summary": "", "direction": "FLAT"}
    return {
        "id": event.id,
        "title": event.title,
        "date": event.day.isoformat(),
        "category": event.category,
        "dataQuality": event.data_quality,
        "summary": event.summary,
        "direction": event.direction,
    }


def 回合事件(回合序号: int) -> dict:
    """某个回合用的历史事件（导出和成绩页要按回合对回事件）。"""
    所有 = 事件列表()
    event = None
    if 回合事件id:
        eid = 回合事件id[min(max(1, 回合序号) - 1, len(回合事件id) - 1)]
        event = 行情服务.events.get(eid)
    if event is None and 所有:
        event = 所有[(max(1, 回合序号) - 1) % len(所有)]
    if event is None:
        return {"id": "", "title": "练习模式", "date": "", "category": "PRACTICE",
                "direction": "FLAT", "dataQuality": "DAILY", "summary": ""}
    return {
        "id": event.id, "title": event.title, "date": event.day.isoformat(),
        "category": event.category, "direction": event.direction,
        "dataQuality": event.data_quality, "summary": event.summary,
    }


def _启动回放(回合序号: int, 秒: int) -> None:
    """让分支一的重放引擎和交易回合引擎同时开始同一段行情。"""
    if not 回合事件id:
        return
    eid = 回合事件id[min(max(1, 回合序号) - 1, len(回合事件id) - 1)]
    event = 行情服务.events.get(eid)
    if event is None:
        return
    try:
        行情服务.engine.start(event, max(10, min(int(秒), 43200)), 1.0)
        _同步行情()
    except Exception as e:  # noqa: BLE001
        日志.append(f"回放启动失败：{type(e).__name__}: {e}")


# ---------------- 统一返回结构 ----------------
def 成功(data):
    return {"code": 0, "message": "ok", "data": data}


@app.exception_handler(规则拒绝)
def 业务拒绝(_: Request, e: 规则拒绝):
    return JSONResponse(status_code=422,
                        content={"code": e.code, "message": e.message, "data": None})


@app.exception_handler(行情错误)
def 行情接口错误(_: Request, e: 行情错误):
    return JSONResponse(status_code=e.status,
                        content={"code": e.code, "message": e.message, "data": e.data})


@app.exception_handler(排行接口错误)
def 排行榜接口错误(_: Request, e: 排行接口错误):
    """排行榜模块自己抛的业务异常（如未登录 AUTH_REQUIRED），
    不接住就会被兜底处理器当成 500，前端拿不到 401 也就不会清掉失效 token。"""
    return JSONResponse(status_code=e.http_status,
                        content={"code": e.code, "message": e.message, "data": None})


@app.exception_handler(RequestValidationError)
async def 参数不对(_: Request, e: RequestValidationError):
    """字段缺失 / 类型不对时，FastAPI 默认回 {"detail":[...]}。
    前端按约定找 code，找不到就显示成「undefined [undefined]」——看着像后端崩了。
    这里统一成 {code,message}，并用中文点明是哪个字段错了。"""
    明细 = []
    for 错 in e.errors():
        字段 = ".".join(str(x) for x in 错["loc"] if x != "body") or "整体"
        明细.append(f"{字段}：{错['msg']}")
    return JSONResponse(status_code=422, content={
        "code": "BAD_REQUEST",
        "message": "请求参数不对 → " + "；".join(明细),
        "data": None})


@app.exception_handler(Exception)
async def 服务器出错(_: Request, e: Exception):
    """兜底：没预料到的异常也按 {code,message} 回，页面永远不会再出现 undefined。"""
    return JSONResponse(status_code=500, content={
        "code": "INTERNAL_ERROR",
        "message": f"服务端出错（{type(e).__name__}）：{e}",
        "data": None})


def 认人(authorization: str | None = Header(None)) -> sqlite3.Row:
    """统一 JWT 认证：管理端和选手端签发的 token 都能用。

    参数名必须是英文（HTTP 头名只能是 latin-1）。兼容旧 demo 的纯数字 token，
    方便还没改前端的老页面继续调试。
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "未登录")
    token = authorization.split(" ", 1)[1].strip()
    try:
        if token.isdigit():
            用户id = int(token)
        else:
            用户id = int(解JWT(token).get("sub", 0))
    except Exception:  # noqa: BLE001
        raise HTTPException(401, "登录凭证无效")
    c = db.连接()
    用户 = c.execute("SELECT * FROM users WHERE id = ?", (用户id,)).fetchone()
    c.close()
    if 用户 is None:
        raise HTTPException(401, "用户不存在")
    return 用户


def 取持仓(c: sqlite3.Connection, user_id: int, symbol: str) -> dict:
    行 = c.execute("SELECT * FROM positions WHERE user_id = ? AND symbol = ?",
                   (user_id, symbol)).fetchone()
    if 行 is None:
        c.execute("INSERT INTO positions (user_id, symbol, quantity, available_qty, frozen_qty, "
                  "avg_cost) VALUES (?, ?, 0, 0, 0, 0)", (user_id, symbol))
        c.commit()
        return {"quantity": 0, "available_qty": 0, "frozen_qty": 0, "avg_cost": 0}
    return dict(行)


def 市值(c: sqlite3.Connection, user_id: int) -> int:
    with 行情锁:
        仓们 = c.execute("SELECT symbol, quantity FROM positions WHERE user_id = ?",
                         (user_id,)).fetchall()
        return sum(r["quantity"] * 行情表[r["symbol"]]["last"]
                   for r in 仓们 if r["symbol"] in 行情表)


# ---------------- 账户快照：给排行榜读 ----------------
def _更新账户(c: sqlite3.Connection, user_id: int, 写点: bool = False) -> None:
    """把 users/positions 换算成排行榜需要的 accounts 行。

    排行榜是只读另一个连接，不改交易数据；所以每次成交、行情变化、
    回合结算后都由交易端主动刷新这张快照表。
    """
    用户 = c.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if 用户 is None:
        return
    mv = 市值(c, user_id)
    cash = 用户["cash"]
    total = cash + mv
    成交数 = c.execute("SELECT COUNT(*) AS n FROM orders WHERE user_id = ? AND status = 'FILLED'",
                       (user_id,)).fetchone()["n"]
    起 = 起始资产.get(user_id, 用户["initial_cash"] or total)
    now = datetime.now(北京时间).isoformat(timespec="seconds")
    c.execute(
        "INSERT OR REPLACE INTO accounts "
        "(user_id, initial_cash, cash, frozen_cash, market_value, total_assets,"
        " round_start_equity, trades_count, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (user_id, 用户["initial_cash"], cash, 用户["frozen_cash"], mv, total, 起, 成交数, now),
    )
    if 写点:
        c.execute("INSERT INTO equity_points (user_id, ts, total_assets) VALUES (?,?,?)",
                  (user_id, now, total))


账户打点计数 = 0


def _更新全部账户(写点: bool = False) -> None:
    c = db.连接()
    try:
        for u in c.execute("SELECT id FROM users WHERE student_no IS NOT NULL AND student_no <> ''"):
            _更新账户(c, u["id"], 写点)
        c.commit()
    finally:
        c.close()


def _快照起始资产():
    c = db.连接()
    try:
        for u in c.execute("SELECT id, cash FROM users").fetchall():
            起始资产[u["id"]] = u["cash"] + 市值(c, u["id"])
    finally:
        c.close()


def _参赛选手(c: sqlite3.Connection) -> list[sqlite3.Row]:
    """当前这场比赛的参赛选手（演示机器人每场都参加）；没绑定比赛时算全部选手。

    为什么按比赛取：以前开赛/结算一律操作「所有有学号的人」，
    第二场比赛一开始就把第一场选手的钱和成绩冲掉了，这就是「比赛控制会干扰」的根。
    """
    条件 = "student_no IS NOT NULL AND student_no <> ''"
    if 当前比赛id is None:
        return c.execute(f"SELECT id, cash FROM users WHERE {条件}").fetchall()
    名单 = {
        r["id"]: r
        for r in c.execute(
            f"SELECT id, cash FROM users WHERE {条件} AND match_id = ?",
            (当前比赛id,),
        ).fetchall()
    }
    for 机器人id in 机器人:
        行 = c.execute(
            f"SELECT id, cash FROM users WHERE {条件} AND id = ?", (机器人id,)
        ).fetchone()
        if 行 is not None and 行["id"] not in 名单:
            名单[行["id"]] = 行
    return list(名单.values())


def _重置选手(c: sqlite3.Connection, ids: list[int]) -> None:
    """只把这场比赛的选手清回初始状态，别顺手把别的比赛也清了。"""
    if not ids:
        return
    占位 = ",".join("?" * len(ids))
    c.execute(f"UPDATE users SET cash = initial_cash, frozen_cash = 0 "
              f"WHERE id IN ({占位})", ids)
    c.execute(f"UPDATE positions SET quantity = 0, available_qty = 0, frozen_qty = 0,"
              f" avg_cost = 0 WHERE user_id IN ({占位})", ids)
    for 表 in ("orders", "round_results", "accounts", "equity_points"):
        c.execute(f"DELETE FROM {表} WHERE user_id IN ({占位})", ids)


def _写回比赛进度(status: str | None = None) -> None:
    """把引擎的第几回合写回「比赛管理」，两处显示才不会各说各话。"""
    if 当前比赛id is None:
        return
    c = db.连接()
    try:
        if status is None:
            c.execute("UPDATE matches SET current_round = ? WHERE id = ?",
                      (引擎.回合序号, 当前比赛id))
        else:
            c.execute("UPDATE matches SET current_round = ?, status = ? WHERE id = ?",
                      (引擎.回合序号, status, 当前比赛id))
        c.commit()
    except sqlite3.Error:
        pass
    finally:
        c.close()


def _比赛名(比赛id: int | None) -> str:
    if 比赛id is None:
        return ""
    c = db.连接()
    try:
        行 = c.execute("SELECT name FROM matches WHERE id = ?", (比赛id,)).fetchone()
        return 行["name"] if 行 else ""
    except sqlite3.Error:
        return ""
    finally:
        c.close()


def _记录强制平仓(c, 用户id: int, 回合序号: int) -> None:
    """回合结束按最后价强平：每只有持仓的股票补一笔免手续费的卖出成交。

    以前强平只改现金和持仓，选手会看到持仓「凭空消失」，委托/成交里什么都没有。
    现在补一条 FILLED 的卖出记录，选手能查到这笔平仓；手续费为 0。
    """
    仓们 = c.execute("SELECT symbol, quantity, avg_cost FROM positions "
                    " WHERE user_id = ? AND quantity > 0", (用户id,)).fetchall()
    if not 仓们:
        return
    时刻 = datetime.now(北京时间).isoformat(timespec="seconds")
    时间戳 = int(time.time() * 1000)
    for 仓 in 仓们:
        with 行情锁:
            价 = 行情表.get(仓["symbol"], {}).get("last") or 仓["avg_cost"]
        c.execute("INSERT INTO orders (user_id, client_order_id, symbol, side, order_type,"
                  " price, quantity, filled_qty, fee, status, created_at)"
                  " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (用户id, f"FORCED-{回合序号}-{用户id}-{仓['symbol']}-{时间戳}",
                   仓["symbol"], "SELL", "MARKET", 价, 仓["quantity"], 仓["quantity"], 0,
                   "FILLED", 时刻))
        新id = c.execute("SELECT last_insert_rowid() AS i").fetchone()["i"]
        c.execute("UPDATE orders SET order_id = ? WHERE id = ?", (_单号(新id), 新id))


def _结算并推进():
    """当前回合结束：所有人强制平仓 → 结算 → 资金带进下一回合。"""
    序号 = 引擎.回合序号
    _撤销全部挂单()             # 回合结束，没成交的挂单作废，冻结的钱股退回
    # 行情停在最后一分钟，保证结算价和选手看到的最后一个价格一致
    try:
        行情服务.engine.skip()
    except Exception:  # noqa: BLE001
        pass
    _同步行情()
    c = db.连接()
    try:
        for u in _参赛选手(c):
            终 = u["cash"] + 市值(c, u["id"])
            起 = 起始资产.get(u["id"], 终)
            # 先补强平成交记录，再清零持仓，这样选手能在委托/成交里查到这笔平仓
            _记录强制平仓(c, u["id"], 序号)
            # 强制平仓免手续费：市值直接全额变成现金，持仓清零
            c.execute("UPDATE users SET cash = ?, frozen_cash = 0 WHERE id = ?", (终, u["id"]))
            c.execute("UPDATE positions SET quantity = 0, available_qty = 0, frozen_qty = 0,"
                      " avg_cost = 0 WHERE user_id = ?", (u["id"],))
            c.execute("INSERT OR REPLACE INTO round_results "
                      "(user_id, round_index, start_equity, end_equity, pnl, forced_close,"
                      " settled_at, event_id) VALUES (?,?,?,?,?,1,?,?)",
                      (u["id"], 序号, 起, 终, 终 - 起,
                       datetime.now(北京时间).isoformat(timespec="seconds"),
                       回合事件(序号)["id"]))
        c.commit()
        for u in _参赛选手(c):
            _更新账户(c, u["id"], 写点=True)
        c.commit()
    finally:
        c.close()

    还有下一回合 = 引擎.进入下一回合()
    日志.append(f"第 {序号} 回合结束：已按最后成交价强制平仓并结算")
    if 还有下一回合:
        _快照起始资产()
        _启动回放(引擎.回合序号, 引擎.回合毫秒 // 1000)
        # 先切好回放再写日志，否则拿到的是上一回合的事件名
        日志.append(f"第 {引擎.回合序号} 回合开始：{当前事件()['title']}")
        _写回比赛进度("ongoing")
    else:
        日志.append("整场比赛已结算，可以导出成绩了")
        _写回比赛进度("finished")
    _存比赛状态()


# ---------------- 两个自动交易的选手（让排行榜有可比对象） ----------------
# 小李追着涨的买、下手重；小张只小额试水。它们走的是和真人**完全同一条**校验链，
# 所以被现金不足、涨跌停拦下时，和你看到的是同一个错误码。
机器人 = {
    2: {"昵称": "小李", "股数": 800, "概率": 0.18},
    3: {"昵称": "小张", "股数": 200, "概率": 0.10},
}


def _机器人行动():
    for 用户id, 设定 in 机器人.items():
        if 随机.random() > 设定["概率"]:
            continue
        买涨 = 当前事件()["direction"] == "BULL" or 随机.random() < 0.5
        标的 = sorted(行情表)[0] if 买涨 else sorted(行情表)[-1]
        with 行情锁:
            市价 = 行情表[标的]["last"]
        请求 = 下单请求(
            clientOrderId=f"bot{用户id}-{int(time.time()*1000)}-{随机.randint(0, 9999)}",
            symbol=标的, side="BUY", price=市价, quantity=设定["股数"])

        def 做一次():
            c = db.连接()
            try:
                return _下单(c, 用户id, 请求)
            finally:
                c.close()

        try:
            db.重试(做一次)
        except 规则拒绝:
            pass        # 钱不够、涨停、停牌：机器人和真人一样，被拒就算了
        except Exception as e:
            # 记上异常类型，不然「只读数据库」这类消息看不出是谁报的、报的什么
            日志.append(f"{设定['昵称']}下单异常：{type(e).__name__}: {e}")


休市暂停 = False        # 当前是不是因为现实休市而被自动冻结（用于开盘后自动继续）


def _行情线程():
    global 账户打点计数, 休市暂停
    下次存盘 = 0.0
    while True:
        time.sleep(0.3)
        try:
            with 账本锁:
                可交易, _ = _现实交易时段()
                # 休市时行情和回合计时一起冻住：半夜没人看盘，行情不该自己往前跑。
                # 没有正在回放的行情时不冻结（单测和练习场用的就是这种状态）。
                if not 可交易:
                    if 引擎.状态 == "RUNNING" and 行情服务.engine.event is not None:
                        if 引擎.暂停():
                            行情服务.engine.pause()
                            if not 休市暂停:
                                日志.append("进入非交易时段：行情与回合计时已暂停，开盘后自动继续")
                            休市暂停 = True
                    elif 休市暂停:
                        # 有人手动恢复了回放也不放行，休市期间行情必须停住
                        行情服务.engine.pause()
                elif 休市暂停:
                    休市暂停 = False
                    if 引擎.状态 == "PAUSED":
                        引擎.继续()
                        if 行情服务.engine.event is None:
                            _启动回放(引擎.回合序号, max(10, 引擎.剩余毫秒() // 1000))
                        else:
                            行情服务.engine.resume()
                        日志.append("进入交易时段：行情与回合计时已自动继续")
                if 引擎.状态 == "RUNNING":
                    _同步行情()
                    # 休市时即使有人把回合恢复了也不撮合、不跑机器人
                    if 可交易:
                        _机器人行动()
                        _撮合挂单()
                    # 每 5 秒记一个权益点，排行榜才能算最大回撤
                    账户打点计数 += 1
                    if 账户打点计数 >= 16:
                        _更新全部账户(写点=True)
                        账户打点计数 = 0
                    else:
                        _更新全部账户(写点=False)
                    if 引擎.剩余毫秒() <= 0:
                        _结算并推进()
                # 每 5 秒把剩余时间刷新一次。只在状态切换时存的话，
                # 跑到一半断电，重启会退回存盘那一刻的时间，白白多给选手几十秒。
                if time.monotonic() >= 下次存盘 and 引擎.状态 in ("RUNNING", "PAUSED"):
                    _存比赛状态()
                    下次存盘 = time.monotonic() + 5
        except Exception as e:                       # 后台线程不能死，否则比赛卡住
            日志.append(f"后台出错：{e}")


threading.Thread(target=_行情线程, daemon=True).start()
_载比赛状态()      # 有存档就接着上次的进度；没有就维持「未开始」


# ---------------- 比赛状态与控制 ----------------
@app.get("/api/v1/game/state")
def 比赛状态():
    ev = 当前事件()
    行情快照 = 行情服务.engine.snapshot()
    可交易, 现实时间 = _现实交易时段()
    return 成功({
        "status": 引擎.状态,
        "roundIndex": 引擎.回合序号,
        "totalRounds": 引擎.总回合数,
        "roundRemainMs": 引擎.剩余毫秒(),
        "roundTotalMs": 引擎.回合毫秒,
        # 比赛控制绑定的是哪场比赛，前端据此回显并禁止误操作别的比赛
        "matchId": 当前比赛id,
        "matchName": _比赛名(当前比赛id),
        # 是不是因为休市被自动暂停（不是管理员手动暂停），前端据此显示原因
        "pausedByMarket": 休市暂停,
        "simDate": 行情快照.sim_date or ev["date"],   # 模拟日期：T+1 判断用这个，不用真实日期
        "simTime": 行情快照.sim_time or "",
        # 按现实北京时间判断：每天 08:00–22:00 可交易，其他时间前端显示休市提示
        "realTime": 现实时间,
        "tradingOpen": 可交易,
        "tradingHours": "每天 08:00–22:00",
        "serverNow": datetime.now(北京时间).isoformat(timespec="seconds"),
        "event": ev,
        "logs": 日志[-10:],
    })


class 比赛请求(BaseModel):
    matchId: int | None = None          # 绑定到哪场比赛；不传就沿用当前绑定的比赛


@app.post("/api/v1/admin/game/practice")
def 练习模式(请求: 比赛请求 | None = None):
    """不限时的练习场：能一直买卖、不会自动结算。专门用来熟悉操作。"""
    global 开赛时刻, 回合事件id, 当前比赛id
    with 账本锁:
        选择的 = 请求.matchId if 请求 else None
        if 选择的 is not None:
            当前比赛id = 选择的
        c = db.连接()
        try:
            _重置选手(c, [u["id"] for u in _参赛选手(c)])
            c.commit()
        finally:
            c.close()
        所有 = 事件列表()
        回合事件id = [所有[0].id] if 所有 else []
        起始资产.clear()
        开赛时刻 = datetime.now(北京时间).isoformat(timespec="seconds")
        日志.clear()
        行情服务.engine.reset()
        引擎.开赛(总回合数=1, 回合毫秒=24 * 3600 * 1000)     # 24 小时，等于不会结束
        _启动回放(1, 3600)
        _快照起始资产()
        _更新全部账户(写点=True)
        日志.append("练习模式开始：不限时，可以随便买卖，不会结算")
        _存比赛状态()
    return 比赛状态()


class 开赛请求(BaseModel):
    rounds: int = 3
    seconds: int = 120
    eventIds: list[str] | None = None   # 不传就按时间顺序自动挑真实历史事件
    matchId: int | None = None          # 绑定到「比赛管理」里的哪场比赛


def _挑选回合事件(请求: 开赛请求) -> list[str]:
    """按时间先后排好本场每个回合用的事件，绝不重复。

    自动挑选时取事件池按日期排序后的前 N 个；手动勾选时也按日期重新排序，
    勾选顺序不算数。可用事件不够就直接报错，而不是偷偷把最后一段重播一遍。
    """
    全部 = [e.id for e in 事件列表()]
    指定 = [i for i in (请求.eventIds or []) if i in 行情服务.events]
    if 指定:
        # dict.fromkeys 去重并保留一份，排序交给日期
        候选 = sorted(dict.fromkeys(指定), key=lambda i: 行情服务.events[i].day)
    else:
        候选 = 全部
    需要 = max(1, 请求.rounds)
    if not 候选:
        raise 规则拒绝("NO_EVENT_DATA", "还没有可用的历史事件数据")
    if 需要 > len(候选):
        raise 规则拒绝(
            "NOT_ENOUGH_EVENTS",
            f"可用历史事件只有 {len(候选)} 个，最多只能设 {len(候选)} 个回合（不会重复播放同一段历史）",
        )
    return 候选[:需要]


@app.post("/api/v1/admin/game/start")
def 开始比赛(请求: 开赛请求):
    """管理员配置回合数和每回合秒数；行情从对应历史事件真实回放。"""
    global 开赛时刻, 回合事件id, 当前比赛id
    with 账本锁:
        if not 10 <= 请求.seconds <= 43200:
            raise 规则拒绝("INVALID_ROUND_SECONDS", "每回合时长必须在 10 秒到 12 小时之间")
        事件序 = _挑选回合事件(请求)
        if 请求.matchId is not None:
            c = db.连接()
            try:
                比赛 = c.execute("SELECT id FROM matches WHERE id = ?",
                                 (请求.matchId,)).fetchone()
            finally:
                c.close()
            if 比赛 is None:
                raise 规则拒绝("MATCH_NOT_FOUND", "要载入的比赛不存在")
        当前比赛id = 请求.matchId
        回合事件id = 事件序
        起始资产.clear()
        开赛时刻 = datetime.now(北京时间).isoformat(timespec="seconds")
        日志.clear()
        行情服务.engine.reset()
        引擎.开赛(总回合数=请求.rounds, 回合毫秒=max(10, 请求.seconds) * 1000)
        c = db.连接()
        try:
            # 只重置这场比赛自己的选手，别的比赛不受影响
            _重置选手(c, [u["id"] for u in _参赛选手(c)])
            c.commit()
        finally:
            c.close()
        if 当前比赛id is not None:
            _写回比赛进度("ongoing")
        _启动回放(1, 请求.seconds)
        _快照起始资产()
        _更新全部账户(写点=True)
        比赛名 = _比赛名(当前比赛id)
        日志.append(
            f"比赛开始：共 {请求.rounds} 回合，每回合 {请求.seconds} 秒"
            + (f"，比赛「{比赛名}」" if 比赛名 else "")
        )
        日志.append(f"第 1 回合：{当前事件()['title']}")
        _存比赛状态()
    return 比赛状态()


@app.post("/api/v1/admin/game/pause")
def 暂停():
    with 账本锁:
        if not 引擎.暂停():
            raise 规则拒绝("ROUND_NOT_RUNNING", "当前不是进行中状态")
        try:
            行情服务.engine.pause()
        except Exception:  # noqa: BLE001
            pass
        日志.append(f"管理员暂停，剩余 {引擎.剩余毫秒() // 1000} 秒已冻结")
        _存比赛状态()
    return 比赛状态()


@app.post("/api/v1/admin/game/resume")
def 继续():
    with 账本锁:
        if not 引擎.继续():
            raise 规则拒绝("ROUND_NOT_RUNNING", "当前不是暂停状态")
        try:
            行情服务.engine.resume()
        except Exception:  # noqa: BLE001
            pass
        日志.append("管理员继续比赛")
        _存比赛状态()
    return 比赛状态()


@app.post("/api/v1/admin/game/skip")
def 跳过本回合():
    with 账本锁:
        if 引擎.状态 not in ("RUNNING", "PAUSED"):
            raise 规则拒绝("ROUND_NOT_RUNNING", "比赛还没开始")
        日志.append("管理员跳过本回合，立即结算")
        _结算并推进()
    return 比赛状态()


@app.post("/api/v1/admin/game/settle")
def 结算整场():
    """立刻结束整场比赛：先结算当前回合，之后不再开新回合计。

    小技巧：把「总回合数」改成「当前回合」，结算完引擎就认为已经到最后一回合，
    自己进入 SETTLED，不会再推进。这样回合序号和成绩表的行数一定对得上。
    """
    with 账本锁:
        if 引擎.状态 not in ("RUNNING", "PAUSED"):
            raise 规则拒绝("ROUND_NOT_RUNNING", "比赛还没开始")
        引擎.总回合数 = 引擎.回合序号
        日志.append("管理员结束整场比赛，立即强制平仓并结算")
        _结算并推进()
    return 比赛状态()


@app.post("/api/v1/admin/game/end")
def 结束锁定():
    """结束并锁定：不解算、不平仓，只是把门关上，账停在当前状态。"""
    with 账本锁:
        if not 引擎.锁定():
            raise 规则拒绝("ROUND_NOT_RUNNING", "比赛还没开始或已经锁定")
        _撤销全部挂单()          # 锁了就别再留挂单，冻结的钱股要退回给选手
        日志.append("管理员结束并锁定比赛，之后不再接受下单")
        _写回比赛进度("finished")
        _存比赛状态()
    return 比赛状态()


# ---------------- 账户 / 交易 ----------------
@app.get("/api/v1/users")
def 选手列表():
    c = db.连接()
    结果 = c.execute("SELECT id, student_no, nickname FROM users "
                     "WHERE student_no IS NOT NULL ORDER BY id").fetchall()
    c.close()
    return 成功([dict(r) for r in 结果])


# ---------------- 选手登录（和管理端共用 users 表 + JWT） ----------------
class 选手登录请求(BaseModel):
    name: str = ""
    studentNo: str = ""
    nickname: str = ""
    inviteCode: str = ""


def _选手信息(行: sqlite3.Row, 比赛名: str = "") -> dict:
    return {
        "id": 行["id"],
        "name": 行["name"],
        "studentNo": 行["student_no"],
        "nickname": 行["nickname"],
        "matchId": 行["match_id"],
        "matchName": 比赛名,
        "role": 行["role"],
        "status": 行["status"],
    }


def _邀请码对应比赛(c: sqlite3.Connection, 邀请码: str):
    return c.execute(
        "SELECT id, name FROM matches WHERE invite_code = ? AND invite_code <> ''",
        (邀请码,),
    ).fetchone()


@app.post("/api/v1/auth/login")
def 选手登录(请求: 选手登录请求):
    """姓名 + 学号 + 昵称 + 邀请码登录；第一次登录自动建选手账户。

    邀请码决定加入哪场比赛，四项都必须填。
    """
    姓名 = 请求.name.strip()
    学号 = 请求.studentNo.strip()
    昵称 = 请求.nickname.strip()
    邀请码 = 请求.inviteCode.strip()
    if not 姓名 or not 学号 or not 昵称 or not 邀请码:
        raise 规则拒绝("BAD_REQUEST", "姓名、学号、昵称和邀请码都必须填写")
    c = db.连接()
    try:
        比赛 = _邀请码对应比赛(c, 邀请码)
        if 比赛 is None:
            raise 规则拒绝("INVALID_INVITE_CODE", "邀请码无效，请向管理员确认")
        行 = c.execute("SELECT * FROM users WHERE student_no = ?", (学号,)).fetchone()
        if 行 is None:
            开赛资金 = 10_000_000
            c.execute(
                "INSERT INTO users (name, student_no, nickname, match_id,"
                " cash, initial_cash, role, status) "
                "VALUES (?, ?, ?, ?, ?, ?, 'PLAYER', 'ACTIVE')",
                (姓名, 学号, 昵称, 比赛["id"], 开赛资金, 开赛资金),
            )
            c.execute(
                "INSERT OR IGNORE INTO accounts "
                "(user_id, initial_cash, cash, frozen_cash, market_value, total_assets,"
                " round_start_equity, trades_count, updated_at) "
                "SELECT id, initial_cash, cash, 0, 0, cash, initial_cash, 0, '' "
                "FROM users WHERE student_no = ?",
                (学号,),
            )
            c.commit()
            行 = c.execute("SELECT * FROM users WHERE student_no = ?", (学号,)).fetchone()
        else:
            c.execute(
                "UPDATE users SET name = ?, nickname = ?, match_id = ? WHERE id = ?",
                (姓名, 昵称, 比赛["id"], 行["id"]),
            )
            c.commit()
            行 = c.execute("SELECT * FROM users WHERE id = ?", (行["id"],)).fetchone()
        token = create_token_for(行["id"], 学号, 行["role"] or "PLAYER")
        return 成功({"token": token, "user": _选手信息(行, 比赛["name"])})
    finally:
        c.close()


@app.get("/api/v1/auth/me")
def 我是谁(用户: sqlite3.Row = Depends(认人)):
    比赛名 = ""
    if 用户["match_id"]:
        c = db.连接()
        try:
            行 = c.execute("SELECT name FROM matches WHERE id = ?", (用户["match_id"],)).fetchone()
            比赛名 = 行["name"] if 行 else ""
        except sqlite3.Error:
            比赛名 = ""
        finally:
            c.close()
    return 成功(_选手信息(用户, 比赛名))


@app.get("/api/v1/seat/me")
def 我的座位(用户: sqlite3.Row = Depends(认人)):
    return 成功({"seatNo": 用户["id"], "status": "ACTIVE"})


# ---------------- 小接口：资讯 / 盲盒 ----------------
def _事件配套新闻(event) -> list[dict]:
    """把事件自带的历史时间线整理成新闻条目，日期用于跟着回放逐步放出。

    内容全部来自 events.json 里已经核对过的时间线/摘要，不额外编造行情细节。
    """
    条目 = [
        {
            "date": event.window_start.isoformat(),
            "title": "阶段背景",
            "summary": (f"本回合行情取自 {event.window_start.year}～{event.window_end.year} 年的真实历史走势，"
                        "后续重要节点会按日期陆续出现，不提前透露结局。"),
        }
    ]
    for t in event.timeline:
        条目.append({"date": t.get("date", ""), "title": "历史快讯", "summary": t.get("fact", "")})
    for i, text in enumerate(event.news):
        条目.append({
            "date": event.day.isoformat(),
            "title": "事件要点" if i == 0 else "事件观察",
            "summary": text,
        })
    结果 = []
    seen = set()
    for idx, item in enumerate(条目):
        if not item["date"] or not item["summary"] or item["summary"] in seen:
            continue
        seen.add(item["summary"])
        结果.append({
            "id": f"{event.id}-{idx}",
            "eventId": event.id,
            "date": item["date"],
            "ts": item["date"],
            "title": item["title"],
            "summary": item["summary"],
            "source": "历史资料",
        })
    return 结果


@app.get("/api/v1/news")
def 选手新闻():
    """比赛新闻：已结束回合的新闻全部保留，当前回合并按模拟日期逐步放出。

    以前只看当前回放事件，回合一切换上一回合的新闻就消失了；现在按回合累计，
    提前结束回合也会把这一回合剩下的新闻一次性放出来。
    """
    event = 行情服务.engine.event
    if event is not None:
        快照 = 行情服务.engine.snapshot()
        模拟日 = 快照.sim_date
        状态 = 引擎.状态
        当前回合 = max(1, 引擎.回合序号)
        if 状态 in ("RUNNING", "PAUSED"):
            完整回合 = 当前回合 - 1
        elif 状态 in ("SETTLED", "ENDED"):
            完整回合 = 当前回合 if 状态 == "SETTLED" else 当前回合 - 1
        else:
            完整回合 = 0

        条目 = []
        for i in range(完整回合):
            eid = 回合事件id[i] if i < len(回合事件id) else ""
            e = 行情服务.events.get(eid)
            if e is None:
                continue
            for n in _事件配套新闻(e):
                条目.append({**n, "id": f"r{i + 1}-{n['id']}", "round": i + 1,
                            "eventTitle": e.title, "finished": True})
        # 还在进行的回合只放已经到日期的；整场结算后上面已经全量包含
        if 状态 not in ("SETTLED", "IDLE"):
            for n in _事件配套新闻(event):
                if n["date"] <= 模拟日:
                    条目.append({**n, "id": f"r{当前回合}-{n['id']}", "round": 当前回合,
                                "eventTitle": event.title, "finished": False})

        去重 = {}
        for n in 条目:
            去重.setdefault(n["id"], n)
        items = sorted(去重.values(), key=lambda n: (n["date"], n["id"]), reverse=True)
        return 成功({
            "items": items,
            "eventId": event.id,
            "eventTitle": event.title,
            "simDate": 模拟日,
        })

    c = db.连接()
    try:
        rows = c.execute("SELECT id, title, content, published_at FROM news "
                         "ORDER BY id DESC LIMIT 50").fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        c.close()
    return 成功({"items": [
        {"id": r["id"], "title": r["title"],
         "summary": (r["content"] or "")[:160], "content": r["content"],
         "ts": r["published_at"], "source": "赛事组委会"}
        for r in rows
    ]})


@app.get("/api/v1/boxes/me")
def 我的盲盒(_: sqlite3.Row = Depends(认人)):
    # 盲盒是活动包装层；交易/排行榜不依赖它，当前场次不发放盲盒。
    return 成功({"box": None})


@app.post("/api/v1/boxes/open")
def 开盲盒(_: sqlite3.Row = Depends(认人)):
    raise 规则拒绝("BOX_NOT_AVAILABLE", "本场没有可开启的盲盒")


@app.get("/api/v1/account")
def 查账户(用户: sqlite3.Row = Depends(认人)):
    c = db.连接()
    try:
        # 重新读一次：余额每时每刻都在被回合结算改，不能用手上这份旧数据
        用户 = c.execute("SELECT * FROM users WHERE id = ?", (用户["id"],)).fetchone()
        市值_ = 市值(c, 用户["id"])
        总 = 用户["cash"] + 市值_
        持仓数 = c.execute("SELECT COUNT(*) AS n FROM positions "
                          "WHERE user_id = ? AND quantity > 0",
                          (用户["id"],)).fetchone()["n"]
        return 成功({
            "initialCash": 用户["initial_cash"], "cash": 用户["cash"],
            "frozenCash": 用户["frozen_cash"],
            "availableCash": 用户["cash"] - 用户["frozen_cash"],
            "marketValue": 市值_, "totalAssets": 总,
            "pnl": 总 - 用户["initial_cash"],
            "pnlPct": (总 - 用户["initial_cash"]) / 用户["initial_cash"],
            "positionCount": 持仓数,
        })
    finally:
        c.close()


@app.get("/api/v1/positions")
def 查持仓(用户: sqlite3.Row = Depends(认人)):
    c = db.连接()
    try:
        结果 = c.execute("SELECT * FROM positions WHERE user_id = ?", (用户["id"],)).fetchall()
        项目 = []
        for 仓 in 结果:
            if 仓["symbol"] not in 行情表 or 仓["quantity"] == 0:
                continue
            with 行情锁:
                行 = 行情表[仓["symbol"]]
                最新 = 行["last"]
            项目.append({"symbol": 仓["symbol"], "name": 行["name"],
                        "quantity": 仓["quantity"], "availableQty": 仓["available_qty"],
                        "avgCost": 仓["avg_cost"], "last": 最新,
                        "marketValue": 仓["quantity"] * 最新,
                        # 浮盈按「现价 - 成本价」算，成本价是买入口径的平均成本（不含手续费）
                        "pnl": (最新 - 仓["avg_cost"]) * 仓["quantity"],
                        "pnlPct": ((最新 - 仓["avg_cost"]) / 仓["avg_cost"]
                                   if 仓["avg_cost"] else 0)})
        return 成功({"items": 项目})
    finally:
        c.close()


class 下单请求(BaseModel):
    clientOrderId: str
    symbol: str
    side: str
    type: str = "LIMIT"          # LIMIT / MARKET，契约要求；市价单可以不传 price
    price: int | None = None
    quantity: int


def _单号(订单id: int) -> str:
    """对内用自增整数，对外一律这个字符串。契约里 orderId 是字符串，前端直接展示。"""
    return f"ORD{订单id:012d}"


def _冻结额(价格: int, 数量: int) -> int:
    """买入挂单要冻住多少钱：成交金额 + 预估佣金。
    多冻一点没关系（撤单会全额退回），少冻会导致成交时钱不够。"""
    return 价格 * 数量 + 算费用(价格 * 数量, False).佣金


@app.post("/api/v1/orders")
def 下单(请求: 下单请求, 用户: sqlite3.Row = Depends(认人)):
    if 请求.symbol not in 行情表:
        raise 规则拒绝("SYMBOL_NOT_TRADABLE", "标的不在本回合股票池")
    可交易, _ = _现实交易时段()
    if not 可交易:
        raise 规则拒绝("MARKET_CLOSED", "当前是非交易时段，每天 08:00–22:00 可以下单")

    def 做一次():
        with 账本锁:
            c = db.连接()
            try:
                return 成功(_下单(c, 用户["id"], 请求))
            finally:
                c.close()

    # 数据库偶尔被别的进程/杀毒软件短暂锁住，重试一次就好；
    # 不能让这种情况变成「点了买入却提示数据库只读」。
    return db.重试(做一次)


def _下单(c: sqlite3.Connection, 用户id: int, 请求: 下单请求) -> dict:
    if not 引擎.可交易():
        raise 规则拒绝("ROUND_NOT_RUNNING", "当前不在交易状态（未开始/暂停/已结算）")
    if 请求.side not in ("BUY", "SELL"):
        raise 规则拒绝("INVALID_SIDE", "side 只能是 BUY 或 SELL")
    if 请求.type not in ("LIMIT", "MARKET"):
        raise 规则拒绝("INVALID_ORDER_TYPE", "type 只能是 LIMIT 或 MARKET")

    with 行情锁:
        市价 = 行情表[请求.symbol]["last"]
        涨停 = 行情表[请求.symbol]["limitUp"]
        跌停 = 行情表[请求.symbol]["limitDown"]

    # 市价单不传价，就用当前市价当限价（这样它必然能成交）
    限价 = 市价 if 请求.type == "MARKET" else (请求.price or 0)
    if 限价 <= 0:
        raise 规则拒绝("INVALID_PRICE", "限价单必须给 price")

    用户 = c.execute("SELECT * FROM users WHERE id = ?", (用户id,)).fetchone()
    仓 = 取持仓(c, 用户id, 请求.symbol)
    可用现金 = 用户["cash"] - 用户["frozen_cash"]

    校验(请求.side, 限价, 请求.quantity, 可用现金,
         仓["quantity"], 仓["available_qty"], 涨停, 跌停)

    能成交 = 限价 >= 市价 if 请求.side == "BUY" else 限价 <= 市价
    if not 能成交:
        # 挂单：钱（或股）先锁住，但现金和持股总数都不动 —— 只是"不能再拿去用"。
        冻结 = _冻结额(限价, 请求.quantity) if 请求.side == "BUY" else 0
        try:
            c.execute("INSERT INTO orders (user_id, client_order_id, symbol, side, order_type,"
                      " price, quantity, fee, frozen_amount, status, created_at)"
                      " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (用户id, 请求.clientOrderId, 请求.symbol, 请求.side, 请求.type,
                       限价, 请求.quantity, 0, 冻结, "PENDING",
                       datetime.now(北京时间).isoformat(timespec="seconds")))
            新id = c.execute("SELECT last_insert_rowid() AS i").fetchone()["i"]
            c.execute("UPDATE orders SET order_id = ? WHERE id = ?", (_单号(新id), 新id))
            if 请求.side == "BUY":
                c.execute("UPDATE users SET frozen_cash = frozen_cash + ? WHERE id = ?",
                          (冻结, 用户id))
            else:
                c.execute("UPDATE positions SET available_qty = available_qty - ?,"
                          " frozen_qty = frozen_qty + ? WHERE user_id = ? AND symbol = ?",
                          (请求.quantity, 请求.quantity, 用户id, 请求.symbol))
            _更新账户(c, 用户id)
            c.commit()
        except sqlite3.IntegrityError:
            raise 规则拒绝("DUPLICATE_CLIENT_ORDER_ID", "重复的下单请求")
        return {"orderId": _单号(新id), "status": "PENDING", "filledQty": 0,
                "avgPrice": 0, "fee": 0, "tax": 0, "transferFee": 0,
                "message": f"已挂单，现价 {市价} 还没到你的限价 {限价}，资金已冻结"}

    if 请求.side == "BUY":
        新现金, 新持股, 新成本, 费 = 买入(用户["cash"], 仓["quantity"],
                                          仓["avg_cost"], 市价, 请求.quantity)
        # 本回合内可自由买卖（回合结束会强制平仓，跨回合 T+1 没有意义），
        # 所以买入成交后立刻计入可卖数量，选手才能低买高卖。
        新可卖 = 仓["available_qty"] + 请求.quantity
    else:
        新现金, 新持股, 新成本, 费 = 卖出(用户["cash"], 仓["quantity"],
                                          仓["avg_cost"], 市价, 请求.quantity)
        新可卖 = 仓["available_qty"] - 请求.quantity

    try:
        c.execute("INSERT INTO orders (user_id, client_order_id, symbol, side, order_type,"
                  " price, quantity, filled_qty, fee, status, created_at)"
                  " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (用户id, 请求.clientOrderId, 请求.symbol, 请求.side, 请求.type,
                   限价, 请求.quantity, 请求.quantity, 费.合计, "FILLED",
                   datetime.now(北京时间).isoformat(timespec="seconds")))
        新id = c.execute("SELECT last_insert_rowid() AS i").fetchone()["i"]
        c.execute("UPDATE orders SET order_id = ? WHERE id = ?", (_单号(新id), 新id))
    except sqlite3.IntegrityError:
        raise 规则拒绝("DUPLICATE_CLIENT_ORDER_ID", "重复的下单请求")

    c.execute("UPDATE users SET cash = ? WHERE id = ?", (新现金, 用户id))
    c.execute("UPDATE positions SET quantity=?, available_qty=?, avg_cost=? "
              "WHERE user_id=? AND symbol=?",
              (新持股, 新可卖, 新成本, 用户id, 请求.symbol))
    _更新账户(c, 用户id)
    c.commit()
    return {"orderId": _单号(新id), "status": "FILLED", "filledQty": 请求.quantity,
            "avgPrice": 市价, "fee": 费.佣金, "tax": 费.印花税, "transferFee": 费.过户费}


@app.get("/api/v1/orders")
def 查委托(status: str | None = None, page: int = 1, pageSize: int = 20,
          用户: sqlite3.Row = Depends(认人)):
    """委托列表。契约里有分页，前端列表页直接用。"""
    page, pageSize = max(1, page), min(100, max(1, pageSize))
    条件, 参数 = "user_id = ?", [用户["id"]]
    if status:
        条件 += " AND status = ?"
        参数.append(status)
    c = db.连接()
    try:
        总 = c.execute(f"SELECT COUNT(*) AS n FROM orders WHERE {条件}", 参数).fetchone()["n"]
        行们 = c.execute(f"SELECT * FROM orders WHERE {条件} ORDER BY id DESC LIMIT ? OFFSET ?",
                        参数 + [pageSize, (page - 1) * pageSize]).fetchall()
    finally:
        c.close()
    return 成功({
        "items": [{
            "orderId": r["order_id"], "clientOrderId": r["client_order_id"],
            "symbol": r["symbol"], "side": r["side"], "type": r["order_type"],
            "price": r["price"], "quantity": r["quantity"], "filledQty": r["filled_qty"],
            "status": r["status"], "fee": r["fee"], "frozenAmount": r["frozen_amount"],
            "rejectReason": r["reject_reason"], "createdAt": r["created_at"],
            # 回合结束系统强平会补一条卖出委托，前端据此标出「强制平仓」
            "forced": r["client_order_id"].startswith("FORCED-"),
        } for r in 行们],
        "page": page, "pageSize": pageSize, "total": 总,
    })


@app.get("/api/v1/trades")
def 成交明细(symbol: str | None = None, page: int = 1, pageSize: int = 20,
              用户: sqlite3.Row = Depends(认人)):
    """成交明细：只有真正成交的委托才在这里。

    和 /orders 的区别必须讲清楚，这是新手最容易混的一对：
      orders = 「我提交过什么」，含挂单（PENDING）和撤单（CANCELED）
      trades = 「实际发生了什么」，只有 FILLED

    画资产曲线、算胜率、导对账单都要用 trades，不能用 orders 过滤——
    挂单和撤单没有产生任何现金流，混进去账就不平了。
    """
    page, pageSize = max(1, page), min(100, max(1, pageSize))
    条件, 参数 = "user_id = ? AND status = 'FILLED'", [用户["id"]]
    if symbol:
        条件 += " AND symbol = ?"
        参数.append(symbol)

    c = db.连接()
    try:
        总 = c.execute(f"SELECT COUNT(*) AS n FROM orders WHERE {条件}", 参数).fetchone()["n"]
        行们 = c.execute(f"SELECT * FROM orders WHERE {条件} ORDER BY id DESC LIMIT ? OFFSET ?",
                        参数 + [pageSize, (page - 1) * pageSize]).fetchall()
    finally:
        c.close()

    项目 = []
    for r in 行们:
        金额 = r["price"] * r["quantity"]
        强平 = r["client_order_id"].startswith("FORCED-")
        if 强平:
            # 强平免手续费，不能再按当前费率反推三费，否则会算出负数佣金
            佣 = 税 = 过户 = 0
        else:
            费 = 算费用(金额, r["side"] == "SELL")
            # 三费拆分按当前费率重算，合计以库里存的为准：
            # 万一以后费率改过，也不会出现「佣金+印花税+过户费 ≠ 实收」这种对不上的账。
            佣, 税, 过户 = r["fee"] - 费.印花税 - 费.过户费, 费.印花税, 费.过户费
        项目.append({
            "tradeId": "TRD" + r["order_id"].replace("ORD", ""),
            "orderId": r["order_id"],
            "symbol": r["symbol"],
            "name": 行情表.get(r["symbol"], {}).get("name", r["symbol"]),
            "side": r["side"],
            "price": r["price"],
            "quantity": r["quantity"],
            "amount": 金额,                       # 成交金额，不含费用
            "fee": 佣, "tax": 税, "transferFee": 过户,
            "feeTotal": r["fee"],
            "forced": 强平,                        # 回合结束系统强平
            # 现金流：买入是负数（钱出去），卖出是正数（钱进来）。
            # 一列加起来就应该是现金的变化，这是最好用的一栏。
            "cashFlow": -(金额 + r["fee"]) if r["side"] == "BUY" else 金额 - r["fee"],
            "ts": r["created_at"],                # 契约字段名是 ts，前端按文档取这个
            "tradedAt": r["created_at"],
        })
    return 成功({"items": 项目, "page": page, "pageSize": pageSize, "total": 总})


@app.get("/api/v1/account/equity")
def 资产曲线(用户: sqlite3.Row = Depends(认人)):
    """资产曲线：开赛一个点，每个回合结束一个点，最后补上「现在」。

    前端别自己拿 round_results 拼——横轴怎么对齐、当前回合算不算进去，
    每个页面各写一套，两个页面的曲线就会长得不一样。
    """
    c = db.连接()
    try:
        用户 = c.execute("SELECT * FROM users WHERE id = ?", (用户["id"],)).fetchone()
        轮 = c.execute("SELECT * FROM round_results WHERE user_id = ? ORDER BY round_index",
                       (用户["id"],)).fetchall()
        现 = 用户["cash"] + 用户["frozen_cash"] + 市值(c, 用户["id"])
    finally:
        c.close()

    点 = [{"roundIndex": 0, "label": "开赛", "equity": 用户["initial_cash"], "pnl": 0}]
    for r in 轮:
        点.append({"roundIndex": r["round_index"], "label": f"第 {r['round_index']} 回合",
                   "equity": r["end_equity"], "pnl": r["end_equity"] - r["start_equity"]})

    盈亏 = 现 - 用户["initial_cash"]

    # 契约里这个接口要的是 points[{ts, totalAssets}]，横轴是真实时刻。
    # 老库可能有结算过但没记时刻的回合，settled_at 是空的 → 用「现在」顶上，
    # 宁可横轴挤在一起，也不要给前端一个 null 让图表画不出来。
    现在 = datetime.now(北京时间).isoformat(timespec="seconds")
    曲线 = [{"ts": 开赛时刻 or (轮[0]["settled_at"] if 轮 else 现在) or 现在,
             "totalAssets": 用户["initial_cash"]}]
    for r in 轮:
        曲线.append({"ts": r["settled_at"] or 现在, "totalAssets": r["end_equity"]})
    曲线.append({"ts": 现在, "totalAssets": 现})

    return 成功({
        "points": 曲线,                               # 契约字段：画曲线用这个
        "items": 点,                                  # 已结算的每回合一个点（带中文标签，页面用）
        "current": {                                  # 还没结算的「现在」
            "equity": 现, "pnl": 盈亏,
            "pnlPct": 盈亏 / 用户["initial_cash"] if 用户["initial_cash"] else 0,
            "roundIndex": 引擎.回合序号, "status": 引擎.状态,
        },
    })


@app.delete("/api/v1/orders/{orderId}")
def 撤单(orderId: str, 用户: sqlite3.Row = Depends(认人)):
    """撤掉还没成交的挂单，把冻住的钱/股原路退回。"""
    with 账本锁:
        c = db.连接()
        try:
            单 = c.execute("SELECT * FROM orders WHERE order_id = ? AND user_id = ?",
                          (orderId, 用户["id"])).fetchone()
            if 单 is None:
                raise 规则拒绝("ORDER_NOT_FOUND", "找不到这笔订单")
            if 单["status"] != "PENDING":
                raise 规则拒绝("ORDER_NOT_CANCELABLE", f"订单已是 {单['status']}，不能撤")
            if 单["side"] == "BUY":
                c.execute("UPDATE users SET frozen_cash = MAX(0, frozen_cash - ?) WHERE id = ?",
                          (单["frozen_amount"], 用户["id"]))
            else:
                c.execute("UPDATE positions SET available_qty = available_qty + ?,"
                          " frozen_qty = MAX(0, frozen_qty - ?) WHERE user_id = ? AND symbol = ?",
                          (单["quantity"], 单["quantity"], 用户["id"], 单["symbol"]))
            c.execute("UPDATE orders SET status = 'CANCELED', frozen_amount = 0 WHERE id = ?",
                      (单["id"],))
            c.commit()
        finally:
            c.close()
    return 成功({"orderId": orderId, "status": "CANCELED"})


def _撮合挂单():
    """行情一变，就把所有能成交的挂单成交掉。
    没有这一步，挂单会永远躺在 PENDING 里 —— 等于一个假功能。
    注意：成交价永远是市价，限价只决定「能不能成交」。"""
    with 行情锁:
        报价 = {k: v["last"] for k, v in 行情表.items()}

    c = db.连接()
    try:
        挂单们 = c.execute("SELECT * FROM orders WHERE status = 'PENDING' AND order_type = 'LIMIT'"
                         ).fetchall()
        for 单 in 挂单们:
            市价 = 报价.get(单["symbol"])
            if 市价 is None:
                continue
            可成交 = 市价 <= 单["price"] if 单["side"] == "BUY" else 市价 >= 单["price"]
            if not 可成交:
                continue

            数量 = 单["quantity"]
            用户 = c.execute("SELECT * FROM users WHERE id = ?", (单["user_id"],)).fetchone()
            仓 = 取持仓(c, 单["user_id"], 单["symbol"])

            if 单["side"] == "BUY":
                新现金, 新持股, 新成本, 费 = 买入(用户["cash"], 仓["quantity"],
                                                  仓["avg_cost"], 市价, 数量)
                单行更新 = ("UPDATE users SET cash = ?, frozen_cash = MAX(0, frozen_cash - ?) "
                          "WHERE id = ?")
                参数 = (新现金, 单["frozen_amount"], 单["user_id"])
                c.execute(单行更新, 参数)
                # 同 _下单：买入成交后立刻把这部分计入可卖，本回合内可转手卖出
                c.execute("UPDATE positions SET quantity = ?, available_qty = available_qty + ?,"
                          " avg_cost = ? WHERE user_id = ? AND symbol = ?",
                          (新持股, 数量, 新成本, 单["user_id"], 单["symbol"]))
            else:
                新现金, 新持股, 新成本, 费 = 卖出(用户["cash"], 仓["quantity"],
                                                  仓["avg_cost"], 市价, 数量)
                c.execute("UPDATE users SET cash = ? WHERE id = ?", (新现金, 单["user_id"]))
                c.execute("UPDATE positions SET quantity = ?, frozen_qty = MAX(0, frozen_qty - ?),"
                          " avg_cost = ? WHERE user_id = ? AND symbol = ?",
                          (新持股, 数量, 新成本, 单["user_id"], 单["symbol"]))

            c.execute("UPDATE orders SET status = 'FILLED', filled_qty = ?, fee = ?,"
                      " frozen_amount = 0 WHERE id = ?", (数量, 费.合计, 单["id"]))
            _更新账户(c, 单["user_id"])
            日志.append(f"挂单成交：{单['order_id']} 按市价 {市价} 成交 {数量} 股")
        c.commit()
    finally:
        c.close()


def _撤销全部挂单():
    """回合结束，所有没成交的挂单作废，冻结的钱和股全部退回。"""
    c = db.连接()
    try:
        for 单 in c.execute("SELECT * FROM orders WHERE status = 'PENDING'").fetchall():
            if 单["side"] == "BUY":
                c.execute("UPDATE users SET frozen_cash = MAX(0, frozen_cash - ?) WHERE id = ?",
                          (单["frozen_amount"], 单["user_id"]))
            else:
                c.execute("UPDATE positions SET available_qty = available_qty + ?,"
                          " frozen_qty = MAX(0, frozen_qty - ?) WHERE user_id = ? AND symbol = ?",
                          (单["quantity"], 单["quantity"], 单["user_id"], 单["symbol"]))
            c.execute("UPDATE orders SET status = 'CANCELED', frozen_amount = 0 WHERE id = ?",
                      (单["id"],))
        c.commit()
    finally:
        c.close()
    _更新全部账户()


@app.post("/api/v1/debug/next_day")
def 下一交易日(用户: sqlite3.Row = Depends(认人)):
    """demo 用：把持仓解禁，模拟 T+1。正式版应该随回合切换自动处理。"""
    with 账本锁:
        c = db.连接()
        c.execute("UPDATE positions SET available_qty = quantity WHERE user_id = ?",
                  (用户["id"],))
        c.commit()
        c.close()
    return 成功({"ok": True})


# 排行榜统一走 app/ranking 模块（GET /api/v1/ranking、WS /ws/ranking），
# 交易端只负责把 accounts / equity_points 写准，不再自己算一份。
# 下面这个纯函数保留给单测直接调用，不注册成路由，避免和排行榜模块抢同一个路径。
def 排行榜():
    c = db.连接()
    try:
        结果 = c.execute("SELECT id, nickname, cash, initial_cash FROM users "
                         "WHERE student_no IS NOT NULL").fetchall()
        成交数 = {r["user_id"]: r["n"] for r in c.execute(
            "SELECT user_id, COUNT(*) AS n FROM orders WHERE status = 'FILLED' "
            "AND client_order_id NOT LIKE 'FORCED-%' "
            "GROUP BY user_id").fetchall()}
        榜 = []
        for r in 结果:
            总 = r["cash"] + 市值(c, r["id"])
            本回合起 = 起始资产.get(r["id"]) or r["initial_cash"]
            榜.append({
                "userId": r["id"], "nickname": r["nickname"], "totalAssets": 总,
                "returnPct": (总 - r["initial_cash"]) / r["initial_cash"],
                "roundReturnPct": (总 - 本回合起) / 本回合起 if 本回合起 else 0,
                "trades": 成交数.get(r["id"], 0),
            })
    finally:
        c.close()
    榜.sort(key=lambda x: (x["returnPct"], x["trades"]), reverse=True)
    for i, 项 in enumerate(榜, 1):
        项["rank"] = i
    return 成功({"items": 榜,
                "updatedAt": datetime.now(北京时间).isoformat(timespec="seconds")})


@app.get("/api/v1/results/me")
def 我的成绩(用户: sqlite3.Row = Depends(认人)):
    c = db.连接()
    try:
        用户 = c.execute("SELECT * FROM users WHERE id = ?", (用户["id"],)).fetchone()
        行们 = c.execute("SELECT * FROM round_results WHERE user_id = ? ORDER BY round_index",
                        (用户["id"],)).fetchall()
        总 = 用户["cash"] + 市值(c, 用户["id"])
        return 成功({
            "rounds": [{"roundIndex": r["round_index"],
                        "eventId": r["event_id"] or 回合事件(r["round_index"])["id"],
                        "startEquity": r["start_equity"],
                        "endEquity": r["end_equity"],
                        "pnl": r["pnl"],
                        # 收益率必须由后端给，不能让前端自己算：两边算法一旦不一致就会吵
                        "pnlPct": (r["pnl"] / r["start_equity"]) if r["start_equity"] else 0.0,
                        "forcedClose": bool(r["forced_close"])}
                       for r in 行们],
            "final": {"totalAssets": 总,
                      "totalReturnPct": (总 - 用户["initial_cash"]) / 用户["initial_cash"]},
        })
    finally:
        c.close()


# ---------------- 导出成绩 ----------------
# 文档里写的是 GET /admin/export?type=results|trades|orders|events，返回文件流。
# 这里出 CSV 而不是 XLSX：不引第三方库，Excel/WPS 双击就能开，也够交作业用。
def _元(分: int) -> str:
    """给导出的表格用「元」，行内选手看得懂；接口内部仍然全是整数分。"""
    return f"{分 / 100:.2f}"


def _csv文本(表头: list[str], 行们: list[list]) -> str:
    buf = io.StringIO()
    # Excel 只认 \r\n 换行；用 \n 在部分版本里会把整表挤成一行
    写 = csv.writer(buf, lineterminator="\r\n")
    写.writerow(表头)
    写.writerows(行们)
    return buf.getvalue()


@app.get("/api/v1/admin/export")
def 导出成绩(type: str = "results"):
    """导出 CSV。中文不乱码靠两点：utf-8-sig（带 BOM）+ CRLF 换行。"""
    类型 = (type or "results").lower()
    c = db.连接()
    try:
        if 类型 == "results":
            表头 = ["回合", "学号", "昵称", "事件", "期初资产(元)", "期末资产(元)",
                    "盈亏(元)", "收益率", "强制平仓", "结算时刻"]
            行们 = [[r["round_index"], r["student_no"], r["nickname"],
                     回合事件(r["round_index"])["title"],
                     _元(r["start_equity"]), _元(r["end_equity"]), _元(r["pnl"]),
                     f"{r['pnl'] / r['start_equity'] * 100:.2f}%" if r["start_equity"] else "0.00%",
                     "是" if r["forced_close"] else "否", r["settled_at"] or ""]
                    for r in c.execute(
                        "SELECT r.*, u.student_no, u.nickname FROM round_results r "
                        "JOIN users u ON u.id = r.user_id "
                        "ORDER BY r.round_index, r.user_id").fetchall()]

        elif 类型 in ("trades", "orders"):
            成交 = 类型 == "trades"
            条件 = "WHERE o.status = 'FILLED'" if 成交 else ""
            表头 = ["订单号", "学号", "昵称", "代码", "名称", "方向", "类型",
                    "价格(元)", "数量", "已成交", "状态", "费用合计(元)", "创建时间"]
            行们 = []
            for r in c.execute(
                    f"SELECT o.*, u.student_no, u.nickname FROM orders o "
                    f"JOIN users u ON u.id = o.user_id {条件} ORDER BY o.id").fetchall():
                行们.append([
                    r["order_id"], r["student_no"], r["nickname"], r["symbol"],
                    行情表.get(r["symbol"], {}).get("name", r["symbol"]),
                    "买入" if r["side"] == "BUY" else "卖出",
                    "限价" if r["order_type"] == "LIMIT" else "市价",
                    _元(r["price"]), r["quantity"], r["filled_qty"], r["status"],
                    _元(r["fee"]), r["created_at"]])

        elif 类型 == "events":
            表头 = ["事件编码", "标题", "日期", "类别", "方向", "数据精度", "摘要"]
            行们 = [[e.id, e.title, e.day.isoformat(), e.category, e.direction,
                     e.data_quality, e.summary] for e in 事件列表()]

        else:
            raise 规则拒绝("NOT_FOUND", "type 只能是 results / trades / orders / events")
    finally:
        c.close()

    文本 = _csv文本(表头, 行们)
    文件名 = f"{类型}-{datetime.now(北京时间).strftime('%Y%m%d-%H%M')}.csv"
    return Response(
        content=文本.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{文件名}"',
                 "Cache-Control": "no-store"},
    )


# ---------------- 页面 ----------------
@app.get("/api/v1/version")
def 版本():
    return 成功({"build": 构建})


@app.get("/", response_class=HTMLResponse)
def 首页():
    # no-store：不许浏览器缓存这个页面。
    # 之前页面被缓存成旧版，你看到的按钮和提示全都是上一版的，白折腾半天。
    return HTMLResponse(页面.replace("__BUILD__", 构建), headers={
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0",
    })


页面 = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>财富盲盒 · 回合引擎</title>
<style>
body{font-family:system-ui,-apple-system,"Microsoft YaHei",sans-serif;background:#f5f4ef;
     color:#2c2c2a;margin:0;padding:20px}
.wrap{display:flex;gap:14px;flex-wrap:wrap;align-items:flex-start;max-width:1120px;margin:0 auto}
.card{background:#fff;border:1px solid #e2e0d8;border-radius:12px;padding:16px}
.card h2{font-size:13px;font-weight:500;margin:0 0 10px;color:#555}
.row{display:flex;justify-content:space-between;padding:5px 0;font-size:13px;
     border-bottom:1px solid #f4f2ec}
.k{color:#8a8780}.v{font-weight:500;font-variant-numeric:tabular-nums}
select,input{padding:6px;border:1px solid #d5d3cb;border-radius:7px;font-size:13px;
             width:100%;box-sizing:border-box;margin-bottom:7px;background:#fff}
button{padding:7px 12px;border:1px solid #d5d3cb;border-radius:7px;background:#fff;
       font-size:13px;cursor:pointer}
button:hover{background:#f5f4ef}
button:disabled{opacity:.4;cursor:default}
.buy{border-color:#edb9b9;color:#a32d2d}.sell{border-color:#a8d5c5;color:#0f6e56}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:5px 3px;border-bottom:1px solid #f4f2ec}
th{color:#8a8780;font-weight:400}
#bar{height:6px;background:#eee;border-radius:3px;overflow:hidden;margin-top:8px}
#fill{height:100%;background:#0f6e56;width:0%;transition:width .3s linear}
.log{font-size:12px;color:#6b6862;line-height:1.7;max-height:120px;overflow:auto}
</style></head><body>
<div class="wrap">

  <div class="card" style="width:100%">
    <div id="banner" style="font-size:13px;padding:7px 10px;border-radius:8px;margin-bottom:10px;
         background:#f1efe8;color:#5f5e5a">比赛还没开始</div>
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px">
      <div>
        <span id="st" style="font-size:15px;font-weight:500">未开始</span>
        <span id="ev" style="font-size:13px;color:#8a8780;margin-left:8px"></span>
        <span id="build" style="font-size:11px;color:#c0bdb4;margin-left:8px"></span>
      </div>
      <div>
        <button id="btnPractice" onclick="练习()" style="border-color:#a8d5c5;color:#0f6e56">练习模式（不限时，随时能买）</button>
        <button id="btnStart" onclick="控制('start')">正式比赛（3 回合 × 2 分钟）</button>
        <button id="btnPause" onclick="控制('pause')">暂停</button>
        <button id="btnResume" onclick="控制('resume')">继续</button>
        <button id="btnSkip" onclick="控制('skip')">跳过本回合</button>
        <button onclick="location.href='/api/v1/admin/export?type=results'"
                style="border-color:#cfc3ae;color:#8a6d3b">导出成绩 CSV</button>
        <button onclick="location.href='/api/v1/admin/export?type=trades'"
                style="border-color:#cfc3ae;color:#8a6d3b">导出成交 CSV</button>
      </div>
    </div>
    <div id="bar"><div id="fill"></div></div>
    <div style="font-size:12px;color:#8a8780;margin-top:6px" id="clock"></div>
  </div>

  <div class="card" style="width:250px">
    <h2>当前选手 / 账户</h2>
    <select id="who" onchange="刷新全部()"></select>
    <div class="row"><span class="k">可用现金</span><span class="v" id="cash"></span></div>
    <div class="row"><span class="k">冻结资金</span><span class="v" id="frozen"></span></div>
    <div class="row"><span class="k">持仓市值</span><span class="v" id="mv"></span></div>
    <div class="row"><span class="k">总资产</span><span class="v" id="total"></span></div>
    <div class="row"><span class="k">累计盈亏</span><span class="v" id="pnl"></span></div>
    <div class="row"><span class="k">持股 / 可卖</span><span class="v" id="holdQty"></span></div>
  </div>

  <div class="card" style="width:250px">
    <h2>下单</h2>
    <select id="symbol" onchange="选股票()"></select>

    <div style="background:#faf9f6;border:1px solid #e8e5dc;border-radius:8px;padding:9px 10px;margin-bottom:8px">
      <div style="display:flex;justify-content:space-between;align-items:baseline">
        <span style="font-size:12px;color:#8a8780">现价</span>
        <span id="lastPrice" style="font-size:19px;font-weight:500">—</span>
      </div>
      <div style="display:flex;justify-content:space-between;font-size:11px;margin-top:5px;gap:6px">
        <span id="chg">—</span>
        <span id="limits" style="color:#b0ada6;text-align:right">—</span>
      </div>
      <div id="availHint" style="font-size:11px;color:#8a8780;margin-top:6px;line-height:1.5">—</div>
    </div>

    <select id="otype">
      <option value="MARKET">市价单（立刻按现价成交）</option>
      <option value="LIMIT">限价单（价格不到就挂着，等它回来）</option>
    </select>
    <div style="display:flex;gap:6px;align-items:center">
      <input id="price" type="number" step="0.01" placeholder="限价（元）" style="flex:1;min-width:0">
      <button style="padding:8px 8px;font-size:11px;white-space:nowrap" onclick="用现价()">用现价</button>
    </div>
    <input id="qty" type="number" value="100" step="100" placeholder="数量（股）">
    <div style="display:flex;gap:7px">
      <button class="buy" id="btnBuy" onclick="下单('BUY')">买入</button>
      <button class="sell" id="btnSell" onclick="下单('SELL')">卖出</button>
    </div>
    <div id="msg" style="font-size:12px;margin-top:8px;min-height:16px"></div>
    <button style="margin-top:8px;width:100%" onclick="下一日()">进入下一交易日（T+1 解禁）</button>
  </div>

  <div class="card" style="width:340px">
    <h2>实时行情（点一行切换股票）</h2>
    <table><thead><tr><th>股票</th><th>现价</th><th>涨跌</th><th>涨停 / 跌停</th></tr></thead>
    <tbody id="quotes"></tbody></table>
  </div>

  <div class="card" style="width:330px">
    <h2>我的委托</h2>
    <table><thead><tr><th>单号</th><th>方向</th><th>价/量</th><th>状态</th><th></th></tr></thead>
    <tbody id="orders"></tbody></table>
  </div>

  <div class="card" style="width:220px">
    <h2>排行榜</h2>
    <table><tbody id="rank"></tbody></table>
  </div>

  <div class="card" style="width:330px">
    <h2>我的每回合成绩</h2>
    <table><thead><tr><th>回合</th><th>期初</th><th>期末</th><th>收益率</th><th>盈亏</th></tr></thead>
    <tbody id="results"></tbody></table>
  </div>

  <div class="card" style="width:100%">
    <h2>比赛日志</h2>
    <div class="log" id="log"></div>
  </div>

</div>
<script>
const 元 = f => (f/100).toFixed(2);
const 选 = () => ({'Content-Type':'application/json','Authorization':'Bearer '+document.getElementById('who').value});
const 调 = (u, o={}) => fetch(u, {...o, headers: 选()}).then(r => r.json());
let 行情 = {}, 上次总资产 = null, 总资产历史 = [];
// 下单面板要算「最多能买多少股」，得记住最新的可用现金和每只股票的可卖量。
// 不要从页面文字里反解析数字，那是最容易出错的做法。
let 现金分 = 0, 每只可卖 = {}, 手动改过价 = false;

// 这一页是哪个版本构建出来的。服务端每次重启都会换号，
// 对不上就自动刷新，省得你对着旧页面研究半天。
const 本页版本 = "__BUILD__";
build.textContent = '界面版本 ' + 本页版本;
const 版本有效 = 本页版本.indexOf('__') === -1;   // 占位符没被替换就不自动刷新，免得死循环
async function 查版本(){
  if (!版本有效) return;
  try {
    const v = (await (await fetch('/api/v1/version', {cache:'no-store'})).json()).data.build;
    if (v && v !== 本页版本) location.reload();
  } catch (e) {}
}

function 画状态(s){
  const 名 = {IDLE:'未开始', RUNNING:'进行中', PAUSED:'已暂停', SETTLED:'已结算', ENDED:'已锁定'};
  st.textContent = '第 ' + (s.roundIndex||0) + ' / ' + (s.totalRounds||0) + ' 回合 · ' + (名[s.status]||s.status);
  ev.textContent = s.event ? s.event.title : '';

  // 顶部横幅：一句话说清「现在能不能买」。这是整个页面最容易让人困惑的地方。
  const 幅 = {
    RUNNING: ['比赛进行中，可以正常下单', '#e1f5ee', '#0f6e56'],
    PAUSED:  ['比赛已暂停，下单会被拒绝 —— 点「继续」', '#faeeda', '#854f0b'],
    SETTLED: ['比赛已结束，现在下单一定会失败 —— 点「练习模式」继续试', '#fcebeb', '#a32d2d'],
    IDLE:    ['比赛还没开始，下单一定失败 —— 先点「练习模式」或「正式比赛」', '#f1efe8', '#5f5e5a'],
    ENDED:   ['比赛已锁定，只能查看成绩', '#f1efe8', '#5f5e5a'],
  }[s.status] || ['', '#f1efe8', '#5f5e5a'];
  banner.textContent = 幅[0];
  banner.style.background = 幅[1];
  banner.style.color = 幅[2];

  const 总 = s.roundTotalMs || 1;
  fill.style.width = s.status === 'RUNNING' ? (100 - s.roundRemainMs/总*100) + '%'
                   : s.status === 'PAUSED' ? (100 - s.roundRemainMs/总*100) + '%' : '0%';
  clock.textContent = s.status === 'RUNNING' ? '剩余 ' + (s.roundRemainMs/1000).toFixed(1) + ' 秒'
                    : s.status === 'PAUSED' ? '已冻结，剩余 ' + (s.roundRemainMs/1000).toFixed(1) + ' 秒'
                    : '';
  // 重开比赛任何时候都允许（会清空当前这场的成绩），否则练习模式下就再也开不了正式赛
  btnStart.disabled = false;
  btnPause.disabled = s.status !== 'RUNNING';
  btnResume.disabled = s.status !== 'PAUSED';
  btnSkip.disabled = !(s.status === 'RUNNING' || s.status === 'PAUSED');

  // 只有 RUNNING 才能下单。按钮直接灰掉，比点了再报错友好得多。
  const 能下单 = s.status === 'RUNNING';
  btnBuy.disabled = !能下单;
  btnSell.disabled = !能下单;
  if (!能下单) {
    const 提示 = {IDLE:'比赛还没开始', PAUSED:'比赛已暂停', SETTLED:'比赛已结束',
                ENDED:'比赛已锁定'}[s.status] || '当前不能交易';
    msg.textContent = 提示 + '，下单按钮暂时不可用';
    msg.style.color = '#8a8780';
  }
  log.innerHTML = (s.logs||[]).slice().reverse().map(x => '· ' + x).join('<br>');
}

async function 刷新状态(){
  const r = await (await fetch('/api/v1/game/state')).json();
  画状态(r.data);
}

async function 刷新全部(){
  const a = (await 调('/api/v1/account')).data;
  const ps = (await 调('/api/v1/positions')).data.items;
  const q = (await (await fetch('/api/v1/market/quotes')).json()).data.items;
  行情 = {}; q.forEach(x => 行情[x.symbol] = x);
  现金分 = a.availableCash;
  每只可卖 = {}; ps.forEach(x => 每只可卖[x.symbol] = x.availableQty);
  画行情();
  画现价();
  const 总股 = ps.reduce((s,x)=>s+x.quantity,0), 可卖 = ps.reduce((s,x)=>s+x.availableQty,0);
  cash.textContent = 元(a.availableCash) + ' 元'; mv.textContent = 元(a.marketValue) + ' 元';
  total.textContent = 元(a.totalAssets) + ' 元';
  pnl.textContent = 元(a.pnl) + ' 元';
  pnl.style.color = a.pnl >= 0 ? '#a32d2d' : '#0f6e56';
  frozen.textContent = a.frozenCash ? 元(a.frozenCash) + ' 元（挂单占用）' : '0.00 元';
  holdQty.textContent = 总股 + ' / ' + 可卖 + ' 股';

  if (上次总资产 === null) { 上次总资产 = a.totalAssets; }
  上次总资产 = a.totalAssets;

  // 收益率要 3 位小数：比赛里 0.01% 就可能决定名次，两位小数会把差别抹成 0.00%
  const 率 = v => (v*100).toFixed(3) + '%';
  const 率色 = v => v > 0 ? '#a32d2d' : v < 0 ? '#0f6e56' : '#8a8780';

  rank.innerHTML = (await (await fetch('/api/v1/ranking')).json()).data.items
    .map(x => '<tr><td>' + x.rank + '</td><td>' + x.nickname + '</td><td>' + 元(x.totalAssets) +
      '</td><td style="color:' + 率色(x.returnPct) + '">' + 率(x.returnPct) + '</td></tr>').join('');

  const res = (await 调('/api/v1/results/me')).data;
  results.innerHTML = res.rounds.length ? res.rounds.map(r =>
    '<tr><td>' + r.roundIndex + '</td><td>' + 元(r.startEquity) + '</td><td>' + 元(r.endEquity) +
      '</td><td style="color:' + 率色(r.pnlPct) + '">' + 率(r.pnlPct) +
      '</td><td>' + 元(r.pnl) + '</td></tr>').join('')
    : '<tr><td colspan="5" style="color:#b0ada6">还没有回合结束</td></tr>';

  // 委托列表：只有 PENDING 的才给「撤单」按钮
  const os = (await 调('/api/v1/orders?pageSize=6')).data.items;
  orders.innerHTML = os.length ? os.map(o =>
    '<tr><td style="font-size:11px">' + o.orderId.slice(-6) + '</td>' +
    '<td style="color:' + (o.side === 'BUY' ? '#a32d2d' : '#0f6e56') + '">' + (o.side === 'BUY' ? '买' : '卖') + '</td>' +
    '<td>' + 元(o.price) + ' × ' + o.quantity + '</td>' +
    '<td>' + ({PENDING:'挂单中', FILLED:'已成交', CANCELED:'已撤单'}[o.status] || o.status) + '</td>' +
    '<td>' + (o.status === 'PENDING'
      ? '<button style="padding:2px 8px;font-size:11px" onclick="撤单(&quot;' + o.orderId +
        '&quot;)">撤单</button>' : '') +
    '</td></tr>').join('')
    : '<tr><td colspan="5" style="color:#b0ada6">还没有委托</td></tr>';
}

// 涨了红色、跌了绿色：这是 A 股习惯，和欧美正好相反。
function 涨跌色(v){ return v > 0 ? '#a32d2d' : v < 0 ? '#0f6e56' : '#8a8780'; }
function 带符号(v){ return (v > 0 ? '+' : '') + 元(v); }

// 行情表格：每次刷新重画，点一行就切到那只股票
function 画行情(){
  const 行们 = Object.values(行情);
  if (!行们.length) return;
  quotes.innerHTML = 行们.map(x => {
    const 涨 = x.last - x.prevClose;
    const 率 = x.prevClose ? 涨 / x.prevClose : 0;
    const 选中 = x.symbol === symbol.value;
    return '<tr onclick="选这只(&quot;' + x.symbol + '&quot;)" style="cursor:pointer;'
      + (选中 ? 'background:#eef4fb;' : '') + '">'
      + '<td style="font-size:12px">' + x.name
      + '<br><span style="color:#b0ada6;font-size:10px">' + x.symbol + '</span></td>'
      + '<td style="font-size:13px;font-weight:500;color:' + 涨跌色(涨) + '">' + 元(x.last) + '</td>'
      + '<td style="font-size:11px;color:' + 涨跌色(涨) + '">' + 带符号(涨)
      + '<br>' + (率*100).toFixed(2) + '%</td>'
      + '<td style="font-size:10px;color:#b0ada6">' + 元(x.limitUp)
      + '<br>' + 元(x.limitDown) + '</td></tr>';
  }).join('');
}

// 下单卡片里的现价区。股价每 0.3 秒跳一次，这里必须跟着跳，
// 否则你看到的价格和你真正成交的价格不是一回事。
function 画现价(){
  const s = symbol.value, x = 行情[s];
  if (!x) { lastPrice.textContent = '—'; chg.textContent = '—';
            limits.textContent = '—'; availHint.textContent = '—'; return; }
  const 涨 = x.last - x.prevClose;
  const 率 = x.prevClose ? 涨 / x.prevClose : 0;
  const 色 = 涨跌色(涨);

  lastPrice.textContent = 元(x.last) + ' 元';
  lastPrice.style.color = 色;
  chg.textContent = 带符号(涨) + '  ' + (率*100).toFixed(2) + '%';
  chg.style.color = 色;
  limits.textContent = '涨停 ' + 元(x.limitUp) + ' / 跌停 ' + 元(x.limitDown);

  // 没手动改过价就跟着现价走；改过就不覆盖，免得边打字边被冲掉
  if (!手动改过价) price.value = (x.last / 100).toFixed(2);

  const 一手 = x.last * 100;
  const 手数 = 一手 > 0 ? Math.floor(现金分 / 一手) : 0;
  availHint.innerHTML = '按现价最多约买 <b>' + (手数 * 100) + '</b> 股（' + 手数 + ' 手）'
    + '　该股可卖 <b>' + (每只可卖[s] || 0) + '</b> 股';
}

function 选股票(){
  手动改过价 = false;
  画行情();
  画现价();
}

function 选这只(代码){
  symbol.value = 代码;
  选股票();
}

function 用现价(){
  手动改过价 = false;
  画现价();
}

// 行情单独一个更快的循环：股价 0.3 秒变一次，跟着状态一起刷太慢
async function 刷新行情(){
  try {
    const q = (await (await fetch('/api/v1/market/quotes', {cache:'no-store'})).json()).data.items;
    行情 = {}; q.forEach(x => 行情[x.symbol] = x);
    画行情();
    画现价();
  } catch (e) {}
}

// 错误码对机器友好，对人极不友好。前端必须把 code 翻译成「你该怎么办」。
const 怎么办 = {
  ROUND_NOT_RUNNING:      '比赛没开始、暂停中或已结束 —— 点左上角「开始比赛」',
  T1_RESTRICTED:          '今天买的股票今天不能卖（T+1）—— 点「进入下一交易日」解禁',
  INSUFFICIENT_CASH:      '可用现金不够（挂单冻住的钱不能再花）',
  INSUFFICIENT_POSITION:  '持仓不够卖',
  INVALID_LOT:            '数量必须是 100 的整数倍',
  LIMIT_UP:               '已涨停，买不进去',
  LIMIT_DOWN:             '已跌停，卖不出去',
  SYMBOL_NOT_TRADABLE:    '这只股票不在本回合的股票池里',
  INVALID_PRICE:          '限价单必须填价格',
  ORDER_NOT_CANCELABLE:   '这笔单已经成交或已撤，撤不了',
  DUPLICATE_CLIENT_ORDER_ID: '这笔单提交过两次（网络卡了一下），不会重复成交',
  BAD_REQUEST:            '请求参数不对（这条是程序问题，不是你的操作问题）',
  INTERNAL_ERROR:         '服务端出错了，看一下黑色窗口里的报错',
};

function 报错(文字){ msg.textContent = 文字; msg.style.color = '#a32d2d'; }

async function 下单(side){
  const t = otype.value;

  // 先在页面上自检一遍。以前这里直接读输入框，一旦读到空值就变成 NaN，
  // 发出去是 "quantity": null，服务器回一个 {detail:[...]}，页面就显示成
  // 「undefined [undefined]」——看着像后端崩了，其实是前端没拦住。
  const 数量 = Number(qty.value);
  const 标 = symbol.value;
  if (!标) { 报错('还没选股票'); return; }
  if (!Number.isFinite(数量) || 数量 <= 0) { 报错('数量没填对：填 100 的整数倍，比如 100'); return; }
  if (数量 % 100 !== 0) { 报错('A 股必须 100 股整手，' + 数量 + ' 股不行'); return; }

  const body = {clientOrderId:'c'+Date.now()+Math.random().toString(16).slice(2,6),
    symbol: 标, side, type: t, quantity: 数量};
  if (t === 'LIMIT') {
    const 元价 = Number(price.value);
    if (!Number.isFinite(元价) || 元价 <= 0) { 报错('限价单要先填价格（单位是元，比如 24.52）'); return; }
    // 页面用「元」，接口收「分」。必须 Math.round：24.52×100 在浮点里是
    // 2451.9999999999995，直接取整会变成 2451，差一分钱。
    body.price = Math.round(元价 * 100);              // 市价单不传价，契约允许
  }

  const r = await 调('/api/v1/orders', {method:'POST', body: JSON.stringify(body)});
  if (r.code === 0) {
    msg.textContent = r.data.status === 'PENDING' ? r.data.message
      : '成交 @' + 元(r.data.avgPrice) + ' 费用 ' + 元(r.data.fee + r.data.tax + r.data.transferFee);
    msg.style.color = '#0f6e56';
  } else if (r.code === undefined) {
    // 服务端没按 {code,message} 的约定回话，把原文露出来，别让人猜
    报错('服务端返回了意外内容：' + JSON.stringify(r).slice(0, 160));
  } else {
    msg.textContent = (怎么办[r.code] || r.message) + ' [' + r.code + ']';
    msg.style.color = '#a32d2d';
  }
  刷新全部();
}

async function 撤单(orderId){
  const r = await 调('/api/v1/orders/' + orderId, {method:'DELETE'});
  msg.textContent = r.code === 0 ? '已撤单，冻结的钱/股已退回' : '撤单失败：' + r.code;
  msg.style.color = r.code === 0 ? '#0f6e56' : '#a32d2d';
  刷新全部();
}

async function 下一日(){
  await 调('/api/v1/debug/next_day', {method:'POST'});
  msg.textContent = '持仓已解禁'; msg.style.color = '#0f6e56'; 刷新全部();
}

async function 练习(){
  const r = await (await fetch('/api/v1/admin/game/practice', {method:'POST'})).json();
  if (r.code === 0) {
    画状态(r.data);
    msg.textContent = '练习模式已开启：不限时，可以随便买卖';
    msg.style.color = '#0f6e56';
  } else { alert(r.message); }
  刷新全部();
}

async function 控制(动作){
  const r = await (await fetch('/api/v1/admin/game/' + 动作, {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: 动作 === 'start' ? JSON.stringify({rounds:3, seconds:120}) : undefined})).json();
  if (r.code === 0) 画状态(r.data); else alert(r.message);
  刷新全部();
}

(async function 启动(){
  const u = (await (await fetch('/api/v1/users')).json()).data;
  who.innerHTML = u.map(x => '<option value="' + x.id + '">' + x.nickname + '</option>').join('');
  const q = (await (await fetch('/api/v1/market/quotes')).json()).data.items;
  symbol.innerHTML = q.map(x => '<option value="' + x.symbol + '">' + x.symbol + ' ' +
    x.name + '</option>').join('');
  行情 = {}; q.forEach(x => 行情[x.symbol] = x);
  选股票();
  // 用户一旦手动输入限价，就不再让现价自动覆盖他的数字
  price.addEventListener('input', () => { 手动改过价 = true; });
  await 刷新状态();
  刷新全部();
  setInterval(刷新状态, 400);
  setInterval(刷新行情, 400);
  setInterval(刷新全部, 1500);
  setInterval(查版本, 3000);
})();
</script></body></html>"""
