"""把真实日线还原成分钟走势。

数据集只有真实日线（OHLCV 来自交易所），没有历史分钟数据。为了能在一个
5 分钟的回合里“看见”一天的走势，这里按日线的开、高、低、收生成一条确定性
的分钟路径：

- 开、高、低、收四个点与真实日线**完全一致**；
- 路径用 symbol+date 做种子，同一份数据每次生成结果相同，所有人看到同一条线；
- 中间的形状是还原出来的，不是真实分钟成交，接口里用 syntheticIntraday=true 标注。

因此这套数据可以用于教学回放和交易规则演练，但不能当作分钟级历史行情引用。
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone

from .marketdata import DailyBar

CST = timezone(timedelta(hours=8))
MINUTES_PER_DAY = 240
MORNING_OPEN = dtime(9, 31)
AFTERNOON_OPEN = dtime(13, 1)


@dataclass(frozen=True)
class MinuteBar:
    ts: datetime
    open: int
    high: int
    low: int
    close: int
    volume: int

    def as_dict(self) -> dict:
        return {
            "ts": self.ts.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
        }


def minute_clock(index: int) -> dtime:
    """第 index 根分钟线对应的时刻（A 股 9:31 第一根、15:00 最后一根）。"""
    if not 0 <= index < MINUTES_PER_DAY:
        raise ValueError(f"分钟序号越界：{index}")
    if index < 120:
        base = datetime(2000, 1, 1, 9, 31) + timedelta(minutes=index)
        return base.time()
    base = datetime(2000, 1, 1, 13, 1) + timedelta(minutes=index - 120)
    return base.time()


def _rng(key: str) -> random.Random:
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    return random.Random(int.from_bytes(digest, "big"))


def _anchors(bar: DailyBar, rng: random.Random) -> list[tuple[int, int]]:
    """返回 (分钟序号, 价格) 锚点，保证首尾与高低点被精确命中。"""
    if bar.high == bar.low:
        return [(0, bar.open), (MINUTES_PER_DAY - 1, bar.close)]

    high_at = rng.randrange(12, 228)
    low_at = rng.randrange(12, 228)
    while abs(high_at - low_at) < 15:
        low_at = rng.randrange(12, 228)

    points = [(0, bar.open)]
    for minute, price in sorted([(high_at, bar.high), (low_at, bar.low)]):
        points.append((minute, price))
    points.append((MINUTES_PER_DAY - 1, bar.close))
    return points


def _walk(points: list[tuple[int, int]], bar: DailyBar, rng: random.Random) -> list[int]:
    """在锚点之间做带噪声的均值回归插值，并裁剪到当日高低价之内。"""
    path: list[int] = [points[0][1]]
    span = max(bar.high - bar.low, 1)
    scale = max(1.0, span * 0.05)

    for (t0, p0), (t1, p1) in zip(points, points[1:]):
        steps = t1 - t0
        if steps <= 0:
            continue
        prev = float(p0)
        for step in range(1, steps + 1):
            frac = step / steps
            target = p0 + (p1 - p0) * frac
            noise = rng.gauss(0.0, scale)
            prev = prev + (target - prev) * 0.45 + noise
            clipped = min(max(prev, bar.low), bar.high)
            path.append(int(round(clipped)))
        path[-1] = p1
    return path


def _allocate_volume(total: int, rng: random.Random) -> list[int]:
    """把当日真实成交量按 U 形分布拆到 240 根分钟线，总和严格等于 total。"""
    if total <= 0:
        return [0] * MINUTES_PER_DAY
    weights = []
    for i in range(MINUTES_PER_DAY):
        edge = 1.0 + 0.9 * pow(2.718, -i / 25) + 0.9 * pow(2.718, -(MINUTES_PER_DAY - i) / 25)
        weights.append(max(0.05, edge + rng.uniform(-0.15, 0.15)))
    norm = sum(weights)
    raw = [total * w / norm for w in weights]
    base = [int(x) for x in raw]
    remainder = total - sum(base)
    order = sorted(range(MINUTES_PER_DAY), key=lambda i: raw[i] - base[i], reverse=True)
    for i in order[:remainder]:
        base[i] += 1
    return base


def build_day(symbol: str, bar: DailyBar) -> list[MinuteBar]:
    """生成某只股票某一天的 240 根分钟线（价格单位：分）。"""
    rng = _rng(f"{symbol}|{bar.day.isoformat()}")
    path = _walk(_anchors(bar, rng), bar, rng)
    volumes = _allocate_volume(bar.volume, rng)

    bars: list[MinuteBar] = []
    for i in range(MINUTES_PER_DAY):
        open_px = path[i - 1] if i > 0 else bar.open
        close_px = path[i]
        wick = rng.randint(0, max(0, int((bar.high - bar.low) * 0.04)))
        high_px = min(bar.high, max(open_px, close_px) + wick)
        low_px = max(bar.low, min(open_px, close_px) - wick)
        if i == 0:
            open_px = bar.open
        if i == MINUTES_PER_DAY - 1:
            close_px = bar.close
        bars.append(
            MinuteBar(
                ts=datetime.combine(bar.day, minute_clock(i), tzinfo=CST),
                open=open_px,
                high=high_px,
                low=low_px,
                close=close_px,
                volume=volumes[i],
            )
        )
    return bars


def build_event_day(symbol: str, bars: list[DailyBar]) -> list[MinuteBar]:
    """把多天拼成一条连续时间线。"""
    out: list[MinuteBar] = []
    for bar in bars:
        out.extend(build_day(symbol, bar))
    return out


def stats_until(bars: list[MinuteBar]) -> dict:
    """当天的实时统计：开盘、最高、最低、最新、累计成交量。"""
    if not bars:
        raise ValueError("没有分钟线")
    return {
        "open": bars[0].open,
        "high": max(b.high for b in bars),
        "low": min(b.low for b in bars),
        "last": bars[-1].close,
        "volume": sum(b.volume for b in bars),
        "ts": bars[-1].ts,
    }


def daily_pct(prev_close: int, last: int) -> float:
    return round(last / prev_close - 1, 6)


def date_at(index: int, days: list[date]) -> tuple[date, int]:
    """全局分钟序号 → (哪一天, 当天第几分钟)。"""
    if index < 0:
        index = 0
    day_idx, minute_idx = divmod(index, MINUTES_PER_DAY)
    day_idx = min(day_idx, len(days) - 1)
    return days[day_idx], minute_idx