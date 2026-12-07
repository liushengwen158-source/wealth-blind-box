"""数据集质量：真实、完整、可用。

这些测试同时是“数据合同”：
- 每个事件至少 5 个交易日（1 个基准日 + 4 个可回放日），T+1 才有意义；
- 股票在事件发生日必须已经上市，且窗口内不能有停牌缺口；
- 与独立来源（同花顺 / 上交所）的收盘价、涨跌幅逐点比对。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / "data"


def test_event_pool_size_and_required_fields(market):
    assert len(market.events) == 10
    required = {
        "id",
        "title",
        "date",
        "era",
        "category",
        "region",
        "direction",
        "summary",
        "timeline",
        "news",
        "symbols",
    }
    for event in market.events.values():
        payload = {
            "id": event.id,
            "title": event.title,
            "date": event.day.isoformat(),
            "era": event.era,
            "category": event.category,
            "region": event.region,
            "direction": event.direction,
            "summary": event.summary,
            "timeline": event.timeline,
            "news": event.news,
            "symbols": event.symbols,
        }
        assert required.issubset(payload), event.id
        assert len(event.title) >= 4
        assert len(event.summary) >= 20, f"{event.id} 摘要太短，无法作为新闻播报"
        assert event.timeline, f"{event.id} 缺少时间线"
        assert all(item["fact"] for item in event.timeline)
        assert 4 <= len(event.symbols) <= 6, f"{event.id} 股票池大小不合理"


def test_event_days_and_window(market):
    for event in market.events.values():
        assert len(event.days) >= 5, f"{event.id} 交易日不足"
        assert len(event.trade_days) == len(event.days) - 1
        assert event.days == sorted(event.days)
        assert event.days[0] >= event.window_start
        assert event.days[-1] <= event.window_end
        assert event.total_minutes == len(event.trade_days) * 240
        assert event.day in event.trade_days, f"{event.id} 事件日不在可回放区间"


def test_daily_bars_are_consistent(market):
    for event in market.events.values():
        for symbol in event.symbols:
            for day, bar in event.bars[symbol].items():
                where = f"{event.id}/{symbol}/{day}"
                assert bar.high >= max(bar.open, bar.close), where
                assert bar.low <= min(bar.open, bar.close), where
                assert bar.high >= bar.low, where
                assert bar.volume > 0, f"{where} 成交量为 0，疑似停牌"
                assert 1 <= bar.low <= bar.high <= 100_000_00, f"{where} 价格异常"


def test_symbols_listed_before_event(market):
    for event in market.events.values():
        for symbol in event.symbols:
            meta = market.symbol_meta[symbol]
            assert meta.listed_at <= event.days[0], (
                f"{event.id} 使用了 {symbol}，但它在 {meta.listed_at} 才上市"
            )


def test_suspended_stock_is_not_in_pool(market):
    """中信证券 2018-12-25 至 2019-01-09 因收购广州证券停牌，不能进降准事件。"""
    event = market.events["EV201901_RRR_CUT"]
    assert "600030" not in event.symbols
    assert "601688" in event.symbols
    raw = json.loads((DATA / "events.json").read_text("utf-8"))
    days = {e["id"]: e["window"] for e in raw["events"]}
    assert days["EV201901_RRR_CUT"]["start"] == "2018-12-28"


def test_reference_stock_closes(market):
    checks = json.loads((DATA / "reference_checks.json").read_text("utf-8"))
    for check in checks["stocks"]:
        event = market.events[check["eventId"]]
        bar = event.bars[check["symbol"]][date.fromisoformat(check["date"])]
        expected = round(check["close"] * 100)
        assert bar.close == expected, (
            f"{check['eventId']} {check['symbol']} {check['date']} "
            f"本地 {bar.close / 100:.2f} != 参考 {check['close']:.2f}"
        )


def test_reference_index_moves(market):
    checks = json.loads((DATA / "reference_checks.json").read_text("utf-8"))
    for check in checks["index"]:
        event = market.events[check["eventId"]]
        day = date.fromisoformat(check["date"])
        assert event.index_close(day) == pytest.approx(check["close"], abs=0.001)

        if "dayPct" in check:
            idx = event.days.index(day)
            prev = event.index_close(event.days[idx - 1])
            pct = event.index_close(day) / prev - 1
            assert pct == pytest.approx(check["dayPct"], abs=0.0015), (
                f"{check['date']} 日涨跌幅 {pct:.4%} 与公开数据 {check['dayPct']:.2%} 不符"
            )

        if "weekPct" in check:
            idx = event.days.index(day)
            base = event.index_close(event.days[idx - 5])
            pct = event.index_close(day) / base - 1
            assert pct == pytest.approx(check["weekPct"], abs=0.0015)


def test_event_pool_covers_multiple_eras_and_categories(market):
    eras = {e.era for e in market.events.values()}
    categories = {e.category for e in market.events.values()}
    assert {"2000s", "2010s", "2020s"}.issubset(eras)
    assert {"CRISIS", "POLICY"}.issubset(categories)
    assert len({e.direction for e in market.events.values()}) == 2


def test_dataset_meta_matches_files(market):
    meta = json.loads((DATA / "_dataset_meta.json").read_text("utf-8"))
    assert meta["source"].startswith("新浪财经")
    assert len(meta["sha256"]) == len(list((DATA / "bars").rglob("*.csv")))
    assert market.dataset["fetchedAt"]