"""排行榜的领域模型与排序规则（纯函数，方便单测）。

排名规则（README 三-6）：
    按累计收益率降序；并列时依次比较最大回撤（小的在前）、交易次数（多的在前）。

契约（docs/api.md 9. 排行榜）只下发 7 个字段，最大回撤仅用于排序，
不下发、不改契约。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


@dataclass(slots=True)
class AccountRow:
    """从 SQLite 读出来的一行原始数据。"""

    user_id: int
    nickname: str
    initial_cash: int
    total_assets: int
    round_start_equity: int
    trades: int
    max_drawdown: float


@dataclass(slots=True)
class RankItem:
    rank: int
    user_id: int
    nickname: str
    total_assets: int
    return_pct: float
    round_return_pct: float
    trades: int
    max_drawdown: float = field(default=0.0)

    def compare_key(self) -> tuple:
        """决定成绩的关键字，不含 user_id——完整相同才算并列。"""
        return (-self.return_pct, self.max_drawdown, -self.trades)

    def sort_key(self) -> tuple:
        """排序用：关键字相同时用 user_id 兜底，保证每次顺序稳定。"""
        return (*self.compare_key(), self.user_id)

    def to_api(self) -> dict:
        # 字段顺序与 docs/api.md 示例保持一致，便于前端对照
        return {
            "rank": self.rank,
            "userId": self.user_id,
            "nickname": self.nickname,
            "totalAssets": self.total_assets,
            "returnPct": self.return_pct,
            "roundReturnPct": self.round_return_pct,
            "trades": self.trades,
        }


def _pct(numerator: int, denominator: int) -> float:
    """(numerator / denominator - 1)，保留 6 位小数；分母非法时返回 0。"""
    if denominator <= 0:
        return 0.0
    return round(numerator / denominator - 1, 6)


def rank_accounts(rows: Iterable[AccountRow]) -> list[RankItem]:
    """把账户快照排成榜单。

    完整关键字都相同的选手名次并列（1,1,3 的竞赛排名），
    这样大屏上不会出现"同样的成绩一个第 3 一个第 4"的争议。
    """
    items: list[RankItem] = []
    for row in rows:
        base = row.round_start_equity if row.round_start_equity > 0 else row.initial_cash
        items.append(
            RankItem(
                rank=0,
                user_id=row.user_id,
                nickname=row.nickname,
                total_assets=row.total_assets,
                return_pct=_pct(row.total_assets, row.initial_cash),
                round_return_pct=_pct(row.total_assets, base),
                trades=int(row.trades or 0),
                max_drawdown=round(float(row.max_drawdown or 0.0), 6),
            )
        )

    items.sort(key=lambda item: item.sort_key())

    previous_key: tuple | None = None
    current_rank = 0
    for index, item in enumerate(items, start=1):
        key = item.compare_key()
        if key != previous_key:
            current_rank = index
            previous_key = key
        item.rank = current_rank
    return items
