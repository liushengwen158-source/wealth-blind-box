"""排行榜模块自测（README 六：每人 1 个可运行的自测）。

覆盖：
1. 排序规则：收益率降序、并列看回撤、再看交易次数
2. 最大回撤计算（SQL 窗口函数）
3. GET /api/v1/ranking 返回结构与 limit
4. 未带 token → 401 + AUTH_REQUIRED
5. WS /api/v1/ws/ranking 握手即收到 ranking 快照；非法 token 被拒

    cd backend && python -m pytest -q
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import create_app  # noqa: E402
from app.ranking.auth import encode_token  # noqa: E402
from app.ranking.models import AccountRow, rank_accounts  # noqa: E402
from app.ranking.schema import SCHEMA_SQL  # noqa: E402

INITIAL = 100_000_000


# ----------------------------------------------------------------- 造库
def build_db(path: Path, players, points: dict[int, list[int]] | None = None) -> str:
    """players: [(user_id, nickname, total_assets, round_start_equity, trades)]"""
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA_SQL)
        for user_id, nickname, total, round_start, trades in players:
            conn.execute(
                "INSERT INTO users(id, student_no, nickname, role, status) VALUES (?, ?, ?, 'PLAYER', 'ACTIVE')",
                (user_id, f"S{user_id:04d}", nickname),
            )
            conn.execute(
                """
                INSERT INTO accounts(user_id, initial_cash, cash, total_assets,
                                     round_start_equity, trades_count, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, '2026-12-01T10:00:00+08:00')
                """,
                (user_id, INITIAL, total, total, round_start, trades),
            )
        for user_id, series in (points or {}).items():
            for index, value in enumerate(series):
                conn.execute(
                    "INSERT INTO equity_points(user_id, ts, total_assets) VALUES (?, ?, ?)",
                    (user_id, f"2026-12-01T10:00:{index:02d}+08:00", value),
                )
        conn.commit()
    finally:
        conn.close()
    return str(path)


@pytest.fixture()
def client(tmp_path):
    db_path = build_db(
        tmp_path / "ranking.db",
        players=[
            (1, "小李", 112_000_000, 108_000_000, 12),   # +12%
            (2, "小王", 99_800_000, 99_000_000, 3),      # -0.2%
            (3, "小张", 106_000_000, 106_000_000, 7),    # +6%
        ],
        points={1: [100_000_000, 105_000_000, 112_000_000]},
    )
    app = create_app(db_path, simulate=False)
    with TestClient(app) as test_client:
        yield test_client


# ----------------------------------------------------------------- 纯函数
def test_sort_by_return_desc():
    rows = [
        AccountRow(3, "小张", INITIAL, 106_000_000, 106_000_000, 7, 0.0),
        AccountRow(1, "小李", INITIAL, 112_000_000, 108_000_000, 12, 0.0),
        AccountRow(2, "小王", INITIAL, 99_800_000, 99_000_000, 3, 0.0),
    ]
    ranked = rank_accounts(rows)
    assert [item.user_id for item in ranked] == [1, 3, 2]
    assert [item.rank for item in ranked] == [1, 2, 3]
    assert ranked[0].return_pct == pytest.approx(0.12)
    assert ranked[0].round_return_pct == pytest.approx(112_000_000 / 108_000_000 - 1, rel=1e-6)


def test_tie_break_by_drawdown_then_trades():
    # 收益率完全一样：回撤小的排前面
    rows = [
        AccountRow(1, "回撤大", INITIAL, 110_000_000, INITIAL, 5, 0.18),
        AccountRow(2, "回撤小", INITIAL, 110_000_000, INITIAL, 5, 0.04),
    ]
    assert [item.user_id for item in rank_accounts(rows)] == [2, 1]

    # 回撤也一样：交易次数多的排前面
    rows = [
        AccountRow(1, "少交易", INITIAL, 110_000_000, INITIAL, 2, 0.05),
        AccountRow(2, "多交易", INITIAL, 110_000_000, INITIAL, 9, 0.05),
    ]
    assert [item.user_id for item in rank_accounts(rows)] == [2, 1]


def test_full_tie_shares_rank():
    rows = [
        AccountRow(1, "A", INITIAL, 110_000_000, INITIAL, 5, 0.05),
        AccountRow(2, "B", INITIAL, 110_000_000, INITIAL, 5, 0.05),
        AccountRow(3, "C", INITIAL, 101_000_000, INITIAL, 5, 0.0),
    ]
    ranked = rank_accounts(rows)
    assert [item.rank for item in ranked] == [1, 1, 3]


def test_zero_denominator_is_safe():
    ranked = rank_accounts([AccountRow(1, "空账户", 0, 0, 0, 0, 0.0)])
    assert ranked[0].return_pct == 0.0
    assert ranked[0].round_return_pct == 0.0


# ----------------------------------------------------------------- 接口
def auth_headers(user_id: int = 1) -> dict:
    return {"Authorization": f"Bearer {encode_token({'sub': user_id, 'role': 'PLAYER'})}"}


def test_ranking_endpoint_shape(client):
    response = client.get("/api/v1/ranking", headers=auth_headers())
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["updatedAt"]
    assert [item["nickname"] for item in data["items"]] == ["小李", "小张", "小王"]
    assert set(data["items"][0]) == {
        "rank",
        "userId",
        "nickname",
        "totalAssets",
        "returnPct",
        "roundReturnPct",
        "trades",
    }


def test_ranking_limit(client):
    response = client.get("/api/v1/ranking?limit=1", headers=auth_headers())
    assert len(response.json()["data"]["items"]) == 1

    # 契约规定 limit 上限 100
    assert client.get("/api/v1/ranking?limit=101", headers=auth_headers()).status_code == 422


def test_ranking_requires_token(client):
    response = client.get("/api/v1/ranking")
    assert response.status_code == 401
    assert response.json() == {"code": "AUTH_REQUIRED", "message": "未登录或 token 失效", "data": None}


def test_stats_endpoint(client):
    client.get("/api/v1/ranking", headers=auth_headers())
    stats = client.get("/api/v1/ranking/_stats", headers=auth_headers()).json()["data"]
    assert stats["connections"] == 0
    assert stats["refreshes"] >= 1


def test_drawdown_tie_break_uses_equity_points(tmp_path):
    """两人收益完全相同（都是 +10%），回撤小的排前面：
    波动大：100 → 130 → 110，回撤 15.38%
    平稳：  100 → 111 → 110，回撤 0.9%
    """
    db_path = build_db(
        tmp_path / "drawdown.db",
        players=[
            (1, "波动大", 110_000_000, INITIAL, 5),
            (2, "平稳", 110_000_000, INITIAL, 5),
        ],
        points={
            1: [100_000_000, 130_000_000, 110_000_000],
            2: [100_000_000, 111_000_000, 110_000_000],
        },
    )
    app = create_app(db_path, simulate=False)
    with TestClient(app) as test_client:
        items = test_client.get("/api/v1/ranking", headers=auth_headers()).json()["data"]["items"]

    assert [item["nickname"] for item in items] == ["平稳", "波动大"]
    assert [item["rank"] for item in items] == [1, 2]


def test_ws_pushes_snapshot_on_connect(client):
    token = encode_token({"sub": 1, "role": "PLAYER"})
    with client.websocket_connect(f"/api/v1/ws/ranking?token={token}") as websocket:
        message = websocket.receive_json()
    assert message["type"] == "ranking"
    assert message["ts"]
    assert len(message["data"]["items"]) == 3
    assert message["data"]["items"][0]["nickname"] == "小李"


def test_ws_rejects_bad_token(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/ws/ranking?token=not-a-token") as websocket:
            websocket.receive_json()
