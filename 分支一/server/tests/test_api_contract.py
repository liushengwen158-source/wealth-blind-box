"""接口契约：字段名、单位、错误码按 docs/api.md 验收。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from app.main import service

DATA = Path(__file__).resolve().parents[1] / "data"


def envelope(payload):
    assert set(payload) == {"code", "message", "data"}
    assert payload["code"] == 0
    assert payload["message"] == "ok"
    return payload["data"]


def test_health_and_meta(client):
    data = envelope(client.get("/api/v1/health").json())
    assert data["events"] == 10
    meta = envelope(client.get("/api/v1/meta/dataset").json())
    assert "新浪财经" in meta["provider"]
    assert meta["events"] == 10


def test_events_pagination_and_filters(client):
    data = envelope(client.get("/api/v1/events", params={"page": 1, "pageSize": 4}).json())
    assert data["page"] == 1 and data["pageSize"] == 4 and data["total"] == 10
    assert len(data["items"]) == 4
    first = data["items"][0]
    assert {"id", "title", "date", "era", "category", "region", "direction", "dataQuality", "enabled"} <= set(first)

    crisis = envelope(client.get("/api/v1/events", params={"category": "CRISIS"}).json())
    assert crisis["total"] >= 4
    assert all(item["category"] == "CRISIS" for item in crisis["items"])

    era = envelope(client.get("/api/v1/events", params={"era": "2000s"}).json())
    assert era["total"] == 1


def test_event_detail_fields(client):
    data = envelope(client.get("/api/v1/events/EV201506_LEVERAGE_CRASH").json())
    assert data["id"] == "EV201506_LEVERAGE_CRASH"
    assert data["date"] == "2015-06-15"
    assert data["symbols"] == ["600030", "601688", "300059", "601318"]
    assert data["timeline"] and data["news"]
    assert data["window"] == {"start": "2015-06-11", "end": "2015-06-19"}
    assert len(data["tradingDays"]) == 7
    assert data["dataQuality"] == "DAILY"


def test_event_not_found(client):
    response = client.get("/api/v1/events/NOT_EXIST")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "NOT_FOUND"
    assert body["data"] is None


def test_symbols_contract(client):
    client.post(
        "/api/v1/admin/replay/start",
        json={"eventId": "EV202409_POLICY_RALLY", "roundSeconds": 300},
    )
    data = envelope(client.get("/api/v1/market/symbols").json())
    assert data["simDate"] == "2024-09-24"
    item = data["items"][0]
    assert item["symbol"] == "600030"
    assert item["lotSize"] == 100
    assert item["limitUp"] == round(item["prevClose"] * 1.1)
    assert item["limitDown"] == round(item["prevClose"] * 0.9)
    assert item["tradable"] is True


def test_quotes_math(client):
    client.post(
        "/api/v1/admin/replay/start",
        json={"eventId": "EV202409_POLICY_RALLY", "roundSeconds": 300},
    )
    data = envelope(client.get("/api/v1/market/quotes", params={"symbols": "600030,300059"}).json())
    assert len(data["items"]) == 2
    for quote in data["items"]:
        assert quote["change"] == quote["last"] - quote["prevClose"]
        assert quote["changePct"] == round(quote["last"] / quote["prevClose"] - 1, 6)
        assert quote["low"] <= quote["last"] <= quote["high"]
        assert quote["ts"].startswith("2024-09-24T")


def test_quotes_reject_symbol_outside_pool(client):
    client.post(
        "/api/v1/admin/replay/start",
        json={"eventId": "EV202409_POLICY_RALLY", "roundSeconds": 300},
    )
    response = client.get("/api/v1/market/quotes", params={"symbols": "600519,000002"})
    assert response.status_code == 422
    assert response.json()["code"] == "SYMBOL_NOT_TRADABLE"


def test_kline_daily_matches_csv(client):
    event = service.events["EV202409_POLICY_RALLY"]
    data = envelope(
        client.get(
            "/api/v1/market/kline",
            params={"symbol": "600030", "period": "1d", "eventId": event.id},
        ).json()
    )
    assert data["period"] == "1d"
    assert data["syntheticIntraday"] is False
    assert len(data["bars"]) == len(event.days)
    last = data["bars"][-1]
    csv_bar = event.bars["600030"][date(2024, 9, 30)]
    assert last["close"] == csv_bar.close
    assert last["ts"] == "2024-09-30T15:00:00+08:00"


def test_kline_minute_is_limited_and_flagged(client):
    client.post(
        "/api/v1/admin/replay/start",
        json={"eventId": "EV202409_POLICY_RALLY", "roundSeconds": 300},
    )
    client.put("/api/v1/admin/replay/seek", json={"progress": 0.5})
    data = envelope(
        client.get(
            "/api/v1/market/kline",
            params={"symbol": "600030", "period": "1m", "limit": 30},
        ).json()
    )
    assert data["syntheticIntraday"] is True
    assert data["dataQuality"] == "DAILY"
    assert len(data["bars"]) == 30
    assert data["bars"][0]["ts"] <= data["bars"][-1]["ts"]


def test_kline_rejects_bad_period(client):
    response = client.get(
        "/api/v1/market/kline",
        params={"symbol": "600030", "period": "5m", "eventId": "EV202409_POLICY_RALLY"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_PERIOD"


def test_replay_lifecycle_contract(client):
    started = envelope(
        client.post(
            "/api/v1/admin/replay/start",
            json={"eventId": "EV201901_RRR_CUT", "roundSeconds": 120, "speed": 2},
        ).json()
    )
    assert started["status"] == "RUNNING"
    assert started["roundSeconds"] == 120
    assert started["speed"] == 2

    state = envelope(client.get("/api/v1/market/replay").json())
    assert state["eventId"] == "EV201901_RRR_CUT"
    assert state["event"]["id"] == "EV201901_RRR_CUT"
    assert state["benchmark"]["name"] == "上证指数"

    paused = envelope(client.post("/api/v1/admin/replay/pause").json())
    assert paused["status"] == "PAUSED"

    resumed = envelope(client.post("/api/v1/admin/replay/resume").json())
    assert resumed["status"] == "RUNNING"

    slowed = envelope(client.put("/api/v1/admin/replay/speed", json={"speed": 0.5}).json())
    assert slowed["speed"] == 0.5

    sought = envelope(client.put("/api/v1/admin/replay/seek", json={"progress": 0.25}).json())
    assert sought["progress"] == 0.25

    skipped = envelope(client.post("/api/v1/admin/replay/skip").json())
    assert skipped["status"] == "FINISHED"

    reset = envelope(client.post("/api/v1/admin/replay/reset").json())
    assert reset["status"] == "IDLE"


def test_start_rejects_invalid_round(client):
    response = client.post(
        "/api/v1/admin/replay/start",
        json={"eventId": "EV201901_RRR_CUT", "roundSeconds": 3},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_admin_token_guard(client, monkeypatch):
    monkeypatch.setenv("MARKET_EVENT_ADMIN_TOKEN", "secret-token")
    denied = client.post(
        "/api/v1/admin/replay/start",
        json={"eventId": "EV201901_RRR_CUT", "roundSeconds": 120},
    )
    assert denied.status_code == 403
    assert denied.json()["code"] == "FORBIDDEN"

    allowed = client.post(
        "/api/v1/admin/replay/start",
        json={"eventId": "EV201901_RRR_CUT", "roundSeconds": 120},
        headers={"Authorization": "Bearer secret-token"},
    )
    assert allowed.status_code == 200


def test_no_active_event_returns_404(client):
    response = client.get("/api/v1/market/symbols")
    assert response.status_code == 404
    assert response.json()["code"] == "NO_ACTIVE_EVENT"