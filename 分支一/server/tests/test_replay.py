"""回放状态机：开始、暂停、变速、定位、跳过。"""

from __future__ import annotations

import time

import pytest

from app.replay import ReplayEngine


@pytest.fixture()
def engine(market):
    return ReplayEngine()


def test_start_requires_valid_params(engine, market):
    event = market.events["EV201506_LEVERAGE_CRASH"]
    with pytest.raises(ValueError):
        engine.start(event, round_seconds=5)
    with pytest.raises(ValueError):
        engine.start(event, round_seconds=300, speed=0)
    with pytest.raises(ValueError):
        engine.start(event, round_seconds=300, speed=99)


def test_start_sets_first_minute(engine, market):
    event = market.events["EV201506_LEVERAGE_CRASH"]
    snap = engine.start(event, round_seconds=10)
    assert snap.status == "RUNNING"
    assert snap.event_id == event.id
    assert snap.minute_index == 0
    assert snap.sim_date == event.trade_days[0].isoformat()
    assert snap.sim_time == "09:31"
    assert snap.total_minutes == len(event.trade_days) * 240


def test_progress_advances_and_stops_at_end(engine, market):
    event = market.events["EV202409_POLICY_RALLY"]
    engine.start(event, round_seconds=10, speed=16)
    time.sleep(0.1)
    snap = engine.snapshot()
    assert 0 < snap.progress < 1
    time.sleep(0.7)
    snap = engine.snapshot()
    assert snap.status == "FINISHED"
    assert snap.progress == 1.0
    assert snap.minute_index == event.total_minutes - 1
    assert snap.round_remain_ms == 0


def test_pause_freezes_progress(engine, market):
    event = market.events["EV201506_LEVERAGE_CRASH"]
    engine.start(event, round_seconds=10)
    time.sleep(0.12)
    paused = engine.pause()
    assert paused.status == "PAUSED"
    time.sleep(0.15)
    again = engine.snapshot()
    assert again.progress == paused.progress
    assert again.minute_index == paused.minute_index


def test_resume_continues_from_pause(engine, market):
    event = market.events["EV201506_LEVERAGE_CRASH"]
    engine.start(event, round_seconds=10)
    time.sleep(0.1)
    paused = engine.pause()
    engine.resume()
    time.sleep(0.2)
    assert engine.snapshot().progress > paused.progress


def test_speed_changes_pace_not_total(engine, market):
    event = market.events["EV201506_LEVERAGE_CRASH"]
    engine.start(event, round_seconds=10, speed=1)
    time.sleep(0.15)
    slow = engine.snapshot().progress
    engine.reset()

    engine.start(event, round_seconds=10, speed=4)
    time.sleep(0.15)
    fast = engine.snapshot().progress
    assert fast > slow * 2
    assert engine.snapshot().round_seconds == 10


def test_seek_and_skip(engine, market):
    event = market.events["EV202002_PANDEMIC"]
    engine.start(event, round_seconds=10)
    mid = engine.seek(0.5)
    assert mid.progress == pytest.approx(0.5, abs=1e-6)
    assert mid.minute_index == event.total_minutes // 2

    end = engine.skip()
    assert end.status == "FINISHED"
    assert end.minute_index == event.total_minutes - 1

    with pytest.raises(ValueError):
        engine.seek(1.5)


def test_reset_returns_to_idle(engine, market):
    engine.start(market.events["EV201508_BLACK_MONDAY"], round_seconds=10)
    snap = engine.reset()
    assert snap.status == "IDLE"
    assert snap.event_id is None
    assert engine.event is None