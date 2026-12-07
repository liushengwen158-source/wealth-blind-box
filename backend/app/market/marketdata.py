"""行情数据装载与校验。

服务启动时把 data/ 下的 CSV 全部读进内存，并做一轮严格校验：
任何一天缺数据、OHLC 不自洽、事件日早于上市日，都直接拒绝启动并指出文件，
避免“数据错了但比赛照跑”这种最难排查的问题。

价格统一用整数分，与 docs/api.md 的约定一致。
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

# backend/app/market -> backend/data（合并后行情数据跟着统一后端走）
DATA_DIR = Path(__file__).resolve().parents[2] / "data"


class DataError(RuntimeError):
    """数据集不合法。消息里必须带文件名，方便定位。"""


@dataclass(frozen=True)
class DailyBar:
    day: date
    open: int
    high: int
    low: int
    close: int
    volume: int

    def as_dict(self) -> dict:
        return {
            "date": self.day.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
        }


@dataclass(frozen=True)
class SymbolMeta:
    symbol: str
    name: str
    sector: str
    board: str
    listed_at: date
    lot_size: int = 100


@dataclass
class Event:
    id: str
    title: str
    day: date
    era: str
    category: str
    region: str
    direction: str
    data_quality: str
    summary: str
    sectors: list[dict]
    timeline: list[dict]
    news: list[str]
    symbols: list[str]
    window_start: date
    window_end: date
    benchmark: str
    days: list[date]
    bars: dict[str, dict[date, DailyBar]]
    index_rows: dict[date, dict]
    enabled: bool = True

    @property
    def trade_days(self) -> list[date]:
        """可交易的日子：窗口第一天只作为 prevClose 基准，不参与回放。"""
        return self.days[1:]

    @property
    def total_minutes(self) -> int:
        return len(self.trade_days) * 240

    def prev_close(self, symbol: str, day: date) -> int:
        idx = self.days.index(day)
        if idx == 0:
            raise DataError(f"{self.id} {symbol} {day} 缺少前收盘价")
        return self.bars[symbol][self.days[idx - 1]].close

    def index_close(self, day: date) -> float:
        return float(self.index_rows[day]["close"])


def _money(text: str, where: str) -> int:
    try:
        value = Decimal(text)
    except Exception as exc:  # noqa: BLE001 - 需要把坏数据原样报出来
        raise DataError(f"{where} 价格无法解析：{text!r}") from exc
    if value <= 0:
        raise DataError(f"{where} 价格必须大于 0：{text!r}")
    return int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _read_bars(path: Path) -> dict[date, DailyBar]:
    rows: dict[date, DailyBar] = {}
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        required = {"date", "open", "high", "low", "close", "volume"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise DataError(f"{path.name} 表头缺少字段：需要 {sorted(required)}")
        for line_no, row in enumerate(reader, start=2):
            where = f"{path.parent.name}/{path.name}:{line_no}"
            try:
                day = date.fromisoformat(row["date"])
                bar = DailyBar(
                    day=day,
                    open=_money(row["open"], where),
                    high=_money(row["high"], where),
                    low=_money(row["low"], where),
                    close=_money(row["close"], where),
                    volume=int(row["volume"]),
                )
            except ValueError as exc:
                raise DataError(f"{where} 格式错误：{exc}") from exc
            if bar.high < max(bar.open, bar.close) or bar.low > min(bar.open, bar.close):
                raise DataError(f"{where} OHLC 不自洽：{bar}")
            if bar.high < bar.low:
                raise DataError(f"{where} 最高价低于最低价：{bar}")
            if bar.volume < 0:
                raise DataError(f"{where} 成交量为负：{bar.volume}")
            if day in rows:
                raise DataError(f"{where} 日期重复：{day}")
            rows[day] = bar
    if not rows:
        raise DataError(f"{path.name} 没有任何数据")
    ordered = sorted(rows)
    for prev, cur in zip(ordered, ordered[1:]):
        if prev >= cur:
            raise DataError(f"{path.name} 日期未按升序排列")
    return rows


def _read_index(path: Path) -> dict[date, dict]:
    rows: dict[date, dict] = {}
    with path.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            day = date.fromisoformat(row["date"])
            rows[day] = {
                "date": day,
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": int(row["volume"]),
            }
    return rows


def load_events(data_dir: Path = DATA_DIR) -> dict[str, Event]:
    events_file = data_dir / "events.json"
    symbols_file = data_dir / "symbols.json"
    if not events_file.exists():
        raise DataError(f"缺少事件配置：{events_file}")

    raw = json.loads(events_file.read_text("utf-8"))["events"]
    metas = {
        code: SymbolMeta(
            symbol=code,
            name=info["name"],
            sector=info["sector"],
            board=info["board"],
            listed_at=date.fromisoformat(info["listedAt"]),
        )
        for code, info in json.loads(symbols_file.read_text("utf-8")).items()
    }

    events: dict[str, Event] = {}
    for item in raw:
        eid = item["id"]
        if eid in events:
            raise DataError(f"事件编码重复：{eid}")
        if item["dataQuality"] not in {"MINUTE", "DAILY"}:
            raise DataError(f"{eid} dataQuality 只能是 MINUTE 或 DAILY")
        window_start = date.fromisoformat(item["window"]["start"])
        window_end = date.fromisoformat(item["window"]["end"])

        index_path = data_dir / "bars" / eid / "_index.csv"
        if not index_path.exists():
            raise DataError(f"{eid} 缺少基准指数文件 {index_path.name}")
        index_rows = _read_index(index_path)
        days = sorted(index_rows)
        if len(days) < 5:
            raise DataError(
                f"{eid} 只有 {len(days)} 个交易日，至少需要 5 个（1 个基准日 + 4 个回放日）"
            )
        if days[0] < window_start or days[-1] > window_end:
            raise DataError(f"{eid} 行情日期超出 window 范围")

        bars: dict[str, dict[date, DailyBar]] = {}
        for code in item["symbols"]:
            if code not in metas:
                raise DataError(f"{eid} 引用了未登记的股票代码 {code}")
            meta = metas[code]
            if days[0] < meta.listed_at:
                raise DataError(
                    f"{eid} 起始日 {days[0]} 早于 {code} 上市日 {meta.listed_at}"
                )
            path = data_dir / "bars" / eid / f"{code}.csv"
            if not path.exists():
                raise DataError(f"{eid} 缺少 {code} 的行情文件")
            symbol_bars = _read_bars(path)
            missing = [d for d in days if d not in symbol_bars]
            if missing:
                raise DataError(
                    f"{eid} {code} 缺少 {missing[0]} 等 {len(missing)} 天数据"
                    "（若为停牌，请从该事件股票池移除）"
                )
            extra = [d for d in symbol_bars if d not in index_rows]
            if extra:
                raise DataError(f"{eid} {code} 含窗口外日期 {extra[0]}")
            bars[code] = symbol_bars

        events[eid] = Event(
            id=eid,
            title=item["title"],
            day=date.fromisoformat(item["date"]),
            era=item["era"],
            category=item["category"],
            region=item["region"],
            direction=item["direction"],
            data_quality=item["dataQuality"],
            summary=item["summary"],
            sectors=item["sectors"],
            timeline=item["timeline"],
            news=item["news"],
            symbols=list(item["symbols"]),
            window_start=window_start,
            window_end=window_end,
            benchmark=item.get("benchmark", "000001"),
            days=days,
            bars=bars,
            index_rows=index_rows,
            enabled=item.get("enabled", True),
        )
    if not events:
        raise DataError("事件池为空")
    return events


def load_symbols(data_dir: Path = DATA_DIR) -> dict[str, SymbolMeta]:
    raw = json.loads((data_dir / "symbols.json").read_text("utf-8"))
    return {
        code: SymbolMeta(
            symbol=code,
            name=info["name"],
            sector=info["sector"],
            board=info["board"],
            listed_at=date.fromisoformat(info["listedAt"]),
        )
        for code, info in raw.items()
    }


def dataset_meta(data_dir: Path = DATA_DIR) -> dict:
    path = data_dir / "_dataset_meta.json"
    if not path.exists():
        return {}
    meta = json.loads(path.read_text("utf-8"))
    meta.pop("sha256", None)  # 文件哈希太长，不往接口里塞
    return meta