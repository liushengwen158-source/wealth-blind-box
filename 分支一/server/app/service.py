"""把事件数据 + 回放位置换算成接口要的行情结构。"""

from __future__ import annotations

from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from .intraday import (
    MINUTES_PER_DAY,
    MinuteBar,
    build_day,
    date_at,
    stats_until,
)
from .marketdata import DATA_DIR, Event, SymbolMeta, dataset_meta, load_events, load_symbols
from .replay import ReplayEngine

CST = timezone(timedelta(hours=8))
DATA_SOURCE = "新浪财经历史行情（不复权），2026-12-04 抓取"


def limit_pct(meta: SymbolMeta, day: date) -> float:
    """涨跌幅限制：创业板 2020-08-24 起由 10% 调整为 20%。"""
    if meta.board == "STAR":
        return 0.20
    if meta.board == "GEM" and day >= date(2020, 8, 24):
        return 0.20
    return 0.10


def limit_price(prev_close: int, pct: float, up: bool) -> int:
    factor = Decimal("1") + Decimal(str(pct if up else -pct))
    raw = Decimal(prev_close) * factor
    return int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


class MarketService:
    def __init__(self, data_dir: Path = DATA_DIR) -> None:
        self.events = load_events(data_dir)
        self.symbol_meta = load_symbols(data_dir)
        self.engine = ReplayEngine()
        self.dataset = dataset_meta(data_dir)
        self._minutes: dict[tuple[str, str], list[MinuteBar]] = {}

    # ---------------- 基础 ----------------
    def get_event(self, event_id: str) -> Event:
        event = self.events.get(event_id)
        if event is None:
            raise KeyError(event_id)
        return event

    def active_event(self) -> Event | None:
        return self.engine.event

    def minutes(self, event: Event, symbol: str) -> list[MinuteBar]:
        key = (event.id, symbol)
        cached = self._minutes.get(key)
        if cached is None:
            cached = []
            for day in event.trade_days:
                cached.extend(build_day(symbol, event.bars[symbol][day]))
            self._minutes[key] = cached
        return cached

    def day_minutes(self, event: Event, symbol: str, day: date) -> list[MinuteBar]:
        return build_day(symbol, event.bars[symbol][day])

    def current_minute_bars(self, event: Event, minute_index: int) -> dict[str, dict]:
        """当前这一分钟的 K 线，随 tick 一起推送，前端无需再拉一次 K 线。"""
        out: dict[str, dict] = {}
        for symbol in event.symbols:
            series = self.minutes(event, symbol)
            out[symbol] = series[minute_index].as_dict()
        return out

    # ---------------- 标的与报价 ----------------
    def symbols_payload(self, event: Event, minute_index: int) -> dict:
        day, _ = date_at(minute_index, event.trade_days)
        items = []
        for code in event.symbols:
            meta = self.symbol_meta[code]
            prev_close = event.prev_close(code, day)
            pct = limit_pct(meta, day)
            items.append(
                {
                    "symbol": code,
                    "name": meta.name,
                    "sector": meta.sector,
                    "lotSize": meta.lot_size,
                    "prevClose": prev_close,
                    "limitUp": limit_price(prev_close, pct, True),
                    "limitDown": limit_price(prev_close, pct, False),
                    "tradable": True,
                }
            )
        return {"items": items, "simDate": day.isoformat()}

    def quote(self, event: Event, symbol: str, minute_index: int) -> dict:
        meta = self.symbol_meta[symbol]
        day, minute_idx = date_at(minute_index, event.trade_days)
        bars = self.day_minutes(event, symbol, day)[: minute_idx + 1]
        stat = stats_until(bars)
        prev_close = event.prev_close(symbol, day)
        return {
            "symbol": symbol,
            "name": meta.name,
            "last": stat["last"],
            "open": stat["open"],
            "high": stat["high"],
            "low": stat["low"],
            "change": stat["last"] - prev_close,
            "changePct": round(stat["last"] / prev_close - 1, 6),
            "volume": stat["volume"],
            "ts": stat["ts"].isoformat(),
            "prevClose": prev_close,
        }

    def quotes(self, event: Event, symbols: list[str], minute_index: int) -> dict:
        unknown = [s for s in symbols if s not in event.symbols]
        if unknown:
            raise KeyError(",".join(unknown))
        return {"items": [self.quote(event, s, minute_index) for s in symbols]}

    # ---------------- K 线 ----------------
    def kline(
        self,
        event: Event,
        symbol: str,
        period: str,
        limit: int,
        minute_index: int | None,
    ) -> dict:
        if symbol not in event.symbols:
            raise KeyError(symbol)
        if period == "1d":
            bars = []
            for day in event.days:
                bar = event.bars[symbol][day]
                bars.append(
                    {
                        "ts": datetime.combine(day, datetime.min.time(), tzinfo=CST)
                        .replace(hour=15)
                        .isoformat(),
                        "open": bar.open,
                        "high": bar.high,
                        "low": bar.low,
                        "close": bar.close,
                        "volume": bar.volume,
                    }
                )
            return {
                "symbol": symbol,
                "period": "1d",
                "bars": bars[-limit:],
                "dataQuality": "DAILY",
                "syntheticIntraday": False,
                "dataSource": DATA_SOURCE,
            }

        if period != "1m":
            raise ValueError("period 只支持 1m 或 1d")

        series = self.minutes(event, symbol)
        if minute_index is None:
            window = series
        else:
            window = series[: minute_index + 1]
        return {
            "symbol": symbol,
            "period": "1m",
            "bars": [b.as_dict() for b in window[-limit:]],
            "dataQuality": event.data_quality,
            "syntheticIntraday": True,
            "dataSource": DATA_SOURCE,
        }

    # ---------------- 指数（回放背景） ----------------
    def benchmark(self, event: Event, minute_index: int) -> dict:
        day, _ = date_at(minute_index, event.trade_days)
        days = event.days
        idx = days.index(day)
        prev_close = event.index_close(days[idx - 1]) if idx > 0 else event.index_close(day)
        last = event.index_close(day)
        return {
            "symbol": event.benchmark,
            "name": "上证指数",
            "last": round(last, 2),
            "prevClose": round(prev_close, 2),
            "changePct": round(last / prev_close - 1, 6),
            "ts": datetime.combine(day, datetime.min.time(), tzinfo=CST)
            .replace(hour=15)
            .isoformat(),
        }