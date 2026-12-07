"""行情回放引擎（纯状态机，不碰网络）。

把“一个回合”映射成事件窗口内的模拟时间轴：
    总模拟分钟数 = 可交易天数 × 240
    真实经过 round_seconds 秒，正好播完整个事件。

暂停时倒计时冻结；变速只改变播放速度，不改总时长；跳过等于直接播到结尾。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from .marketdata import Event


@dataclass
class ReplaySnapshot:
    status: str
    event_id: str | None
    round_seconds: int
    speed: float
    progress: float
    minute_index: int
    total_minutes: int
    round_remain_ms: int
    sim_date: str | None
    sim_time: str | None

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "eventId": self.event_id,
            "roundSeconds": self.round_seconds,
            "speed": self.speed,
            "progress": round(self.progress, 6),
            "minuteIndex": self.minute_index,
            "totalMinutes": self.total_minutes,
            "roundRemainMs": self.round_remain_ms,
            "simDate": self.sim_date,
            "simTime": self.sim_time,
        }


class ReplayEngine:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._event: Event | None = None
        self._status = "IDLE"
        self._round_seconds = 300
        self._speed = 1.0
        self._elapsed_ms = 0.0
        self._last_tick: float | None = None

    # ---------------- 查询 ----------------
    @property
    def event(self) -> Event | None:
        with self._lock:
            return self._event

    @property
    def status(self) -> str:
        with self._lock:
            return self._status

    @property
    def speed(self) -> float:
        with self._lock:
            return self._speed

    @property
    def progress(self) -> float:
        with self._lock:
            self._advance()
            return self._progress_unlocked()

    @property
    def minute_index(self) -> int:
        with self._lock:
            self._advance()
            return self._minute_index_unlocked()

    def _progress_unlocked(self) -> float:
        if self._event is None:
            return 0.0
        total_ms = self._round_seconds * 1000
        return min(1.0, self._elapsed_ms / total_ms) if total_ms else 0.0

    def _minute_index_unlocked(self) -> int:
        if self._event is None:
            return 0
        total = self._event.total_minutes
        if self._status == "FINISHED":
            return max(0, total - 1)
        return min(int(self._progress_unlocked() * total), total - 1)

    def snapshot(self) -> ReplaySnapshot:
        with self._lock:
            self._advance()
            event = self._event
            idx = self._minute_index_unlocked()
            if event is None:
                return ReplaySnapshot(
                    status=self._status,
                    event_id=None,
                    round_seconds=self._round_seconds,
                    speed=self._speed,
                    progress=0.0,
                    minute_index=0,
                    total_minutes=0,
                    round_remain_ms=0,
                    sim_date=None,
                    sim_time=None,
                )
            days = event.trade_days
            day_idx, minute_idx = divmod(idx, 240)
            day_idx = min(day_idx, len(days) - 1)
            from .intraday import minute_clock

            remain = max(0, int(self._round_seconds * 1000 - self._elapsed_ms))
            return ReplaySnapshot(
                status=self._status,
                event_id=event.id,
                round_seconds=self._round_seconds,
                speed=self._speed,
                progress=self._progress_unlocked(),
                minute_index=idx,
                total_minutes=event.total_minutes,
                round_remain_ms=remain,
                sim_date=days[day_idx].isoformat(),
                sim_time=minute_clock(minute_idx).strftime("%H:%M"),
            )

    # ---------------- 控制 ----------------
    def start(self, event: Event, round_seconds: int = 300, speed: float = 1.0) -> ReplaySnapshot:
        with self._lock:
            if not 10 <= round_seconds <= 3600:
                raise ValueError("roundSeconds 必须在 10~3600 秒之间")
            if not 0.25 <= speed <= 16:
                raise ValueError("speed 必须在 0.25~16 之间")
            self._event = event
            self._round_seconds = round_seconds
            self._speed = speed
            self._elapsed_ms = 0.0
            self._status = "RUNNING"
            self._last_tick = time.monotonic()
            return self.snapshot()

    def pause(self) -> ReplaySnapshot:
        with self._lock:
            self._advance()
            if self._status == "RUNNING":
                self._status = "PAUSED"
            return self.snapshot()

    def resume(self) -> ReplaySnapshot:
        with self._lock:
            if self._status == "PAUSED":
                self._status = "RUNNING"
                self._last_tick = time.monotonic()
            return self.snapshot()

    def skip(self) -> ReplaySnapshot:
        """跳到本回合结束：行情停在最后一分钟，状态置为 FINISHED。"""
        with self._lock:
            if self._event is None:
                return self.snapshot()
            self._elapsed_ms = self._round_seconds * 1000
            self._status = "FINISHED"
            self._last_tick = None
            return self.snapshot()

    def reset(self) -> ReplaySnapshot:
        with self._lock:
            self._event = None
            self._status = "IDLE"
            self._elapsed_ms = 0.0
            self._last_tick = None
            self._speed = 1.0
            return self.snapshot()

    def set_speed(self, speed: float) -> ReplaySnapshot:
        with self._lock:
            if not 0.25 <= speed <= 16:
                raise ValueError("speed 必须在 0.25~16 之间")
            self._advance()
            self._speed = speed
            return self.snapshot()

    def seek(self, progress: float) -> ReplaySnapshot:
        """跳到指定进度（0~1），用于管理员手动定位。"""
        with self._lock:
            if self._event is None:
                raise ValueError("当前没有加载事件")
            if not 0 <= progress <= 1:
                raise ValueError("progress 必须在 0~1 之间")
            self._elapsed_ms = self._round_seconds * 1000 * progress
            if progress >= 1:
                self._status = "FINISHED"
                self._last_tick = None
            else:
                self._last_tick = time.monotonic()
            return self.snapshot()

    def _advance(self) -> None:
        """按真实时间推进。只在 RUNNING 时走动，暂停/结束都不动。"""
        if self._status != "RUNNING" or self._event is None:
            return
        now = time.monotonic()
        if self._last_tick is None:
            self._last_tick = now
            return
        delta_ms = (now - self._last_tick) * 1000 * self._speed
        self._last_tick = now
        self._elapsed_ms = min(self._elapsed_ms + delta_ms, self._round_seconds * 1000)
        if self._elapsed_ms >= self._round_seconds * 1000:
            self._status = "FINISHED"
            self._last_tick = None