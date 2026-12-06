"""WebSocket 并发压测（README 分支四「副责」+「专项」）。

模拟比赛现场：N 个选手同时挂着排行榜页面，测三件事
1. 端到端延迟：服务端 ts 到客户端收到的时差（同机时钟一致）
2. 推送间隔抖动：相邻两条 ranking 消息的间隔，是否稳定在配置间隔附近
3. 断线/超时：有没有客户端在压测期间被踢

用法（先起演示服务）：
    python -m uvicorn app.main:app --port 8000
    python scripts/perf_ws_test.py --clients 60 --duration 30

拿 token：POST /api/v1/auth/login {"nickname":"压测"} 或直接复用页面上的 token。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from datetime import datetime

try:
    import websockets
except ImportError:  # pragma: no cover
    raise SystemExit("缺少依赖：pip install websockets")


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(ratio * (len(ordered) - 1)))))
    return ordered[index]


def parse_ts(text: str) -> float | None:
    try:
        return datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return None


async def one_client(url: str, deadline: float, bucket: dict) -> None:
    lags: list[float] = []
    gaps: list[float] = []
    count = 0
    last_rx: float | None = None
    try:
        async with websockets.connect(url, max_queue=8) as socket:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    raw = await asyncio.wait_for(socket.recv(), timeout=remaining)
                except asyncio.TimeoutError:
                    break
                now = time.monotonic()
                count += 1
                if last_rx is not None:
                    gaps.append(now - last_rx)
                last_rx = now
                message = json.loads(raw)
                if message.get("type") == "ranking":
                    sent_at = parse_ts(message.get("ts", ""))
                    if sent_at is not None:
                        lags.append(max(0.0, time.time() - sent_at))
    except Exception as exc:  # noqa: BLE001
        bucket["errors"].append(repr(exc))
    finally:
        bucket["lags"].extend(lags)
        bucket["gaps"].extend(gaps)
        bucket["messages"] += count


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1:8000")
    parser.add_argument("--token", default="", help="选手 token，留空则自动登录拿一个")
    parser.add_argument("--clients", type=int, default=60)
    parser.add_argument("--duration", type=float, default=30.0, help="压测秒数")
    parser.add_argument("--ramp", type=float, default=0.02, help="每建一条连接间隔秒数")
    args = parser.parse_args()

    token = args.token
    if not token:
        import urllib.request

        request = urllib.request.Request(
            f"http://{args.host}/api/v1/auth/login",
            data=json.dumps({"nickname": "压测观众"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            token = json.loads(response.read())["data"]["token"]
        print(f"已自动登录，token 长度 {len(token)}")

    url = f"ws://{args.host}/api/v1/ws/ranking?token={token}"
    bucket = {"lags": [], "gaps": [], "messages": 0, "errors": []}
    deadline = time.monotonic() + args.duration + 3

    print(f"连接 {args.clients} 个客户端，持续 {args.duration:.0f}s ...")
    tasks = []
    for _ in range(args.clients):
        tasks.append(asyncio.create_task(one_client(url, deadline, bucket)))
        await asyncio.sleep(args.ramp)

    started = time.monotonic()
    await asyncio.gather(*tasks)
    elapsed = time.monotonic() - started

    lags_ms = [value * 1000 for value in bucket["lags"]]
    gaps_ms = [value * 1000 for value in bucket["gaps"]]
    total_messages = bucket["messages"]

    print("\n===== 压测结果 =====")
    print(f"客户端数        : {args.clients}")
    print(f"总时长          : {elapsed:.1f}s")
    print(f"消息总数        : {total_messages}")
    print(f"消息速率        : {total_messages / max(elapsed, 1e-6):.1f} msg/s")
    if lags_ms:
        print(f"端到端延迟 p50  : {percentile(lags_ms, 0.50):.1f} ms")
        print(f"端到端延迟 p95  : {percentile(lags_ms, 0.95):.1f} ms")
        print(f"端到端延迟 p99  : {percentile(lags_ms, 0.99):.1f} ms")
        print(f"端到端延迟 max  : {max(lags_ms):.1f} ms")
    if gaps_ms:
        print(f"推送间隔 p50    : {percentile(gaps_ms, 0.50):.1f} ms")
        print(f"推送间隔 p95    : {percentile(gaps_ms, 0.95):.1f} ms")
        print(f"推送间隔 抖动σ  : {statistics.pstdev(gaps_ms):.1f} ms")
    print(f"连接异常        : {len(bucket['errors'])}")
    for item in bucket["errors"][:5]:
        print(f"  - {item}")


if __name__ == "__main__":
    asyncio.run(main())
