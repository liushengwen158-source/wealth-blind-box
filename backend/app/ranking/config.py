"""排行榜配置。全部可由环境变量覆盖，现场只改环境变量，不改代码。"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class RankingConfig:
    db_path: str
    # 推送节流：两次广播的最小间隔。场上几十人时 1000ms 足够，
    # 想更"跟手"可以调到 500，别再低——按 tick 广播会白白吃 CPU。
    push_interval_ms: int = 1000
    # 契约约定 limit 默认 100、最大 100
    default_limit: int = 100
    max_limit: int = 100
    # 服务端心跳间隔，契约要求 30s；客户端 60s 收不到就重连
    heartbeat_seconds: int = 30
    # 单条连接发送超时：超时直接断开，避免一个卡住的客户端拖垮广播
    send_timeout_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> "RankingConfig":
        return cls(
            db_path=os.getenv("WB_DB_PATH", "data/wealth_blind_box.db"),
            push_interval_ms=_int("RANK_PUSH_INTERVAL_MS", 1000),
            default_limit=_int("RANK_DEFAULT_LIMIT", 100),
            max_limit=_int("RANK_MAX_LIMIT", 100),
            heartbeat_seconds=_int("WS_HEARTBEAT_SECONDS", 30),
            send_timeout_seconds=_float("WS_SEND_TIMEOUT_SECONDS", 2.0),
        )
