"""分钟线还原：必须精确落在真实日线的开高低收上，且可复现。"""

from __future__ import annotations

from datetime import date

from app.intraday import MINUTES_PER_DAY, build_day, stats_until


def test_minute_bars_hit_daily_ohlc(market):
    event = market.events["EV201506_LEVERAGE_CRASH"]
    checked = 0
    for symbol in event.symbols:
        for day in event.trade_days:
            daily = event.bars[symbol][day]
            bars = build_day(symbol, daily)
            stats = stats_until(bars)
            where = f"{symbol} {day}"
            assert len(bars) == MINUTES_PER_DAY, where
            assert stats["open"] == daily.open, where
            assert stats["high"] == daily.high, where
            assert stats["low"] == daily.low, where
            assert stats["last"] == daily.close, where
            assert sum(b.volume for b in bars) == daily.volume, where
            checked += 1
    assert checked == len(event.symbols) * len(event.trade_days)


def test_minute_bars_are_deterministic(market):
    event = market.events["EV202002_PANDEMIC"]
    daily = event.bars["600519"][event.trade_days[0]]
    first = build_day("600519", daily)
    second = build_day("600519", daily)
    assert [b.close for b in first] == [b.close for b in second]
    assert [b.volume for b in first] == [b.volume for b in second]


def test_minute_bars_stay_inside_daily_range(market):
    event = market.events["EV202409_POLICY_RALLY"]
    for symbol in event.symbols:
        for day in event.trade_days:
            daily = event.bars[symbol][day]
            for bar in build_day(symbol, daily):
                assert daily.low <= bar.low <= bar.high <= daily.high, f"{symbol} {day}"
                assert bar.low <= min(bar.open, bar.close)
                assert bar.high >= max(bar.open, bar.close)


def test_minute_path_is_continuous(market):
    event = market.events["EV201508_BLACK_MONDAY"]
    daily = event.bars["300059"][event.trade_days[0]]
    bars = build_day("300059", daily)
    for prev, cur in zip(bars, bars[1:]):
        assert cur.open == prev.close


def test_minute_clock_covers_both_sessions(market):
    event = market.events["EV202002_PANDEMIC"]
    bars = build_day("600519", event.bars["600519"][event.trade_days[0]])
    assert bars[0].ts.strftime("%H:%M") == "09:31"
    assert bars[119].ts.strftime("%H:%M") == "11:30"
    assert bars[120].ts.strftime("%H:%M") == "13:01"
    assert bars[-1].ts.strftime("%H:%M") == "15:00"
    assert len({b.ts for b in bars}) == MINUTES_PER_DAY


def test_one_price_limit_day(market):
    """2020-02-03 中信证券一字跌停：开高低收相同，分钟线应是一条直线。"""
    event = market.events["EV202002_PANDEMIC"]
    day = date(2020, 2, 3)
    daily = event.bars["600030"][day]
    assert daily.open == daily.high == daily.low == daily.close
    bars = build_day("600030", daily)
    assert {b.close for b in bars} == {daily.close}
    assert all(b.high == b.low == daily.close for b in bars)