"""排行榜读取的数据表定义（假设版本）。

真实建表由分支二（交易）与分支五（骨架）负责，这里只是把排行榜需要的
字段固化成一份可执行的 SQL，方便本地演示与联调时对照。

约定：
- 金额、价格一律整数分，不使用浮点。
- total_assets / cash / market_value / frozen_cash 由分支二在每次成交、
  行情推送、回合结算后更新；排行榜只读。
- equity_points 是资产曲线打点，分支二每 N 秒（建议 1~5 秒）写一行，
  排行榜用它算最大回撤（并列名次的第二关键字）。
"""
from __future__ import annotations

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    student_no  TEXT UNIQUE,
    nickname    TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT 'PLAYER',
    status      TEXT NOT NULL DEFAULT 'ACTIVE'
);

CREATE TABLE IF NOT EXISTS accounts (
    user_id            INTEGER PRIMARY KEY REFERENCES users(id),
    initial_cash       INTEGER NOT NULL,
    cash               INTEGER NOT NULL DEFAULT 0,
    frozen_cash        INTEGER NOT NULL DEFAULT 0,
    market_value       INTEGER NOT NULL DEFAULT 0,
    total_assets       INTEGER NOT NULL DEFAULT 0,
    round_start_equity INTEGER NOT NULL DEFAULT 0,
    trades_count       INTEGER NOT NULL DEFAULT 0,
    updated_at         TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS equity_points (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    ts           TEXT    NOT NULL,
    total_assets INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_equity_user_ts
    ON equity_points(user_id, ts, id);
"""
