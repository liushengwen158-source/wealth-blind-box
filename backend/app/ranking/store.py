"""排行榜的数据读取层：只读 SQLite，绝不在库里写任何东西。

为什么用只读 URI：排行榜和交易共用同一个库，排行榜如果把连接句柄、
事务或者表锁玩坏了，直接就是全场事故。只读连接 + WAL，读不挡写。

最大回撤在 SQL 里用窗口函数算（SQLite 3.25+，Python 3.11 自带 3.4x）：
    回撤 = max over t of (历史峰值 - 当前权益) / 历史峰值
"""
from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

from .models import AccountRow

SNAPSHOT_SQL = """
WITH equity AS (
    SELECT
        user_id,
        total_assets,
        MAX(total_assets) OVER (
            PARTITION BY user_id
            ORDER BY ts, id
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS peak
    FROM equity_points
),
drawdown AS (
    SELECT
        user_id,
        MAX(
            CASE WHEN peak > 0 THEN (peak - total_assets) * 1.0 / peak ELSE 0.0 END
        ) AS max_drawdown
    FROM equity
    GROUP BY user_id
)
SELECT
    u.id                                AS user_id,
    u.nickname                          AS nickname,
    a.initial_cash                      AS initial_cash,
    a.total_assets                      AS total_assets,
    a.round_start_equity                AS round_start_equity,
    a.trades_count                      AS trades,
    COALESCE(d.max_drawdown, 0.0)       AS max_drawdown
FROM accounts a
JOIN users u ON u.id = a.user_id
LEFT JOIN drawdown d ON d.user_id = a.user_id
WHERE u.role = 'PLAYER' AND u.status = 'ACTIVE'
"""


class RankingStore:
    def __init__(self, db_path: str) -> None:
        self._path = Path(db_path).resolve()

    @property
    def path(self) -> Path:
        return self._path

    def _connect(self) -> sqlite3.Connection:
        # Windows 下 sqlite URI 要用正斜杠；路径里有空格时转义
        posix = self._path.as_posix().replace(" ", "%20").replace("#", "%23")
        uri = f"file:{posix}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def fetch_snapshot_sync(self) -> list[AccountRow]:
        conn = self._connect()
        try:
            rows = conn.execute(SNAPSHOT_SQL).fetchall()
        finally:
            conn.close()
        return [
            AccountRow(
                user_id=int(row["user_id"]),
                nickname=str(row["nickname"]),
                initial_cash=int(row["initial_cash"] or 0),
                total_assets=int(row["total_assets"] or 0),
                round_start_equity=int(row["round_start_equity"] or 0),
                trades=int(row["trades"] or 0),
                max_drawdown=float(row["max_drawdown"] or 0.0),
            )
            for row in rows
        ]

    async def fetch_snapshot(self) -> list[AccountRow]:
        """放到线程池执行，别让 sqlite 的同步 IO 堵住事件循环。"""
        return await asyncio.to_thread(self.fetch_snapshot_sync)
