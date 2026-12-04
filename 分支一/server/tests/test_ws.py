"""WebSocket：连上就给状态，订阅生效，开赛能收到 round_start。"""

from __future__ import annotations


def _until(ws, wanted: str, limit: int = 6) -> dict:
    for _ in range(limit):
        message = ws.receive_json()
        if message["type"] == wanted:
            return message
    raise AssertionError(f"未收到 {wanted} 消息")


def test_market_ws_initial_state_and_subscribe(client):
    with client.websocket_connect("/api/v1/ws/market") as ws:
        state = ws.receive_json()
        assert state["type"] == "game_state"
        assert state["data"]["status"] == "IDLE"

        ws.send_json({"type": "subscribe", "data": {"symbols": ["600030"]}})
        subscribed = ws.receive_json()
        assert subscribed["type"] == "subscribed"
        assert subscribed["data"]["symbols"] == ["600030"]


def test_market_ws_broadcasts_round_start(client):
    with client.websocket_connect("/api/v1/ws/market") as ws:
        assert ws.receive_json()["type"] == "game_state"
        response = client.post(
            "/api/v1/admin/replay/start",
            json={"eventId": "EV201508_BLACK_MONDAY", "roundSeconds": 300},
        )
        assert response.status_code == 200
        message = _until(ws, "round_start")
        assert message["data"]["eventId"] == "EV201508_BLACK_MONDAY"
        assert message["data"]["event"]["title"].startswith("2015 年 8 月")


def test_game_ws_receives_state(client):
    with client.websocket_connect("/api/v1/ws/game") as ws:
        state = ws.receive_json()
        assert state["type"] == "game_state"
        assert state["data"]["status"] == "IDLE"
        client.post(
            "/api/v1/admin/replay/start",
            json={"eventId": "EV201901_RRR_CUT", "roundSeconds": 300},
        )
        message = _until(ws, "round_start")
        assert message["data"]["totalMinutes"] == 1200