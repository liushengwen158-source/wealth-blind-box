"""从新浪财经抓取真实历史日线，按事件窗口切片写入 data/bars/。

用法：
    python tools/fetch_sina.py            # 抓取并覆盖本地数据
    python tools/fetch_sina.py --check    # 只核对，不写文件

数据源：https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData
参数 scale=240 表示日线，datalen 控制回溯条数。返回的是不复权的真实成交价，
与同花顺个股历史行情逐日核对一致（见 data/reference_checks.json）。

脚本只在开发期运行；比赛期间服务只读本地 CSV，不访问外网。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CACHE = Path(__file__).resolve().parent / ".cache"
API = (
    "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "CN_MarketData.getKLineData?symbol={symbol}&scale=240&ma=no&datalen=6000"
)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Referer": "https://finance.sina.com.cn",
}


def fetch(symbol: str) -> list[dict]:
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE / f"{symbol}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text("utf-8"))

    url = API.format(symbol=symbol)
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as resp:
                rows = json.loads(resp.read().decode("utf-8"))
            if not isinstance(rows, list) or not rows:
                raise ValueError(f"{symbol} 返回为空")
            cache_file.write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
            time.sleep(0.3)
            return rows
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last_error = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"抓取 {symbol} 失败：{last_error}")


def slice_window(rows: list[dict], start: str, end: str) -> list[dict]:
    return [r for r in rows if start <= r["day"] <= end]


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["date,open,high,low,close,volume"]
    for r in rows:
        lines.append(
            f"{r['day']},{r['open']},{r['high']},{r['low']},{r['close']},{r['volume']}"
        )
    path.write_text("\n".join(lines) + "\n", "utf-8")


def pct(a: float, b: float) -> float:
    return (b / a - 1) * 100


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="只核对，不写文件")
    args = parser.parse_args()

    events = json.loads((DATA / "events.json").read_text("utf-8"))["events"]
    symbols = json.loads((DATA / "symbols.json").read_text("utf-8"))

    history: dict[str, list[dict]] = {}
    for code, meta in symbols.items():
        history[code] = fetch(meta["sina"])
    history["000001"] = fetch("sh000001")

    report: list[dict] = []
    for ev in events:
        start, end = ev["window"]["start"], ev["window"]["end"]
        index_rows = slice_window(history["000001"], start, end)
        if len(index_rows) < 5:
            print(f"[FAIL] {ev['id']} 指数窗口不足 5 个交易日", file=sys.stderr)
            return 1

        for i in range(1, len(index_rows)):
            row, prev = index_rows[i], index_rows[i - 1]
            print(
                f"{ev['id']:<28} {row['day']}  上证 {row['close']:>9}  "
                f"{pct(float(prev['close']), float(row['close'])):+6.2f}%"
            )

        for code in ev["symbols"]:
            meta = symbols[code]
            if ev["date"] < meta["listedAt"]:
                print(f"[FAIL] {code} 在 {ev['date']} 尚未上市", file=sys.stderr)
                return 1
            rows = slice_window(history[code], start, end)
            if len(rows) != len(index_rows):
                print(
                    f"[FAIL] {ev['id']} {code} 交易日数量 {len(rows)} != 指数 {len(index_rows)}"
                    f"（可能停牌）",
                    file=sys.stderr,
                )
                return 1
            if not args.check:
                write_csv(DATA / "bars" / ev["id"] / f"{code}.csv", rows)

        if not args.check:
            write_csv(DATA / "bars" / ev["id"] / "_index.csv", index_rows)

        report.append(
            {
                "eventId": ev["id"],
                "window": [start, end],
                "tradingDays": [r["day"] for r in index_rows],
                "indexClose": {r["day"]: float(r["close"]) for r in index_rows},
            }
        )

    if not args.check:
        digest = {}
        for path in sorted((DATA / "bars").rglob("*.csv")):
            digest[str(path.relative_to(DATA))] = hashlib.sha256(path.read_bytes()).hexdigest()
        meta = {
            "source": "新浪财经 CN_MarketData.getKLineData（scale=240，不复权）",
            "endpoint": API,
            "fetchedAt": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "windows": report,
            "sha256": digest,
        }
        (DATA / "_dataset_meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n", "utf-8"
        )
        print(f"\n写入 {len(digest)} 个 CSV，元数据见 data/_dataset_meta.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())