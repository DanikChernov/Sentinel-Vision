from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from statistics import fmean
from typing import Any


@dataclass(slots=True)
class FramePacket:
    source_id: str
    frame_index: int
    captured_at: float
    frame: Any


class RollingFrameBuffer:
    def __init__(self, max_seconds: float) -> None:
        self.max_seconds = max_seconds
        self._frames: deque[FramePacket] = deque()

    def set_max_seconds(self, max_seconds: float) -> None:
        self.max_seconds = max_seconds
        self._trim()

    def append(self, packet: FramePacket) -> None:
        self._frames.append(packet)
        self._trim()

    def pop_ready_frame(self, ready_at: float, delay_seconds: float) -> FramePacket | None:
        if not self._frames:
            return None
        if ready_at - self._frames[0].captured_at < delay_seconds:
            return None
        target_index = None
        for index, packet in enumerate(self._frames):
            if ready_at - packet.captured_at >= delay_seconds:
                target_index = index
            else:
                break
        if target_index is None:
            return None
        packet = self._frames[target_index]
        for _ in range(target_index + 1):
            self._frames.popleft()
        return packet

    def pop_delayed_frame(self, delay_seconds: float) -> FramePacket | None:
        if not self._frames:
            return None
        return self.pop_ready_frame(self._frames[-1].captured_at, delay_seconds)

    def depth(self) -> int:
        return len(self._frames)

    def buffered_seconds(self) -> float:
        if len(self._frames) < 2:
            return 0.0
        return max(self._frames[-1].captured_at - self._frames[0].captured_at, 0.0)

    def _trim(self) -> None:
        if not self._frames:
            return
        newest = self._frames[-1].captured_at
        while len(self._frames) > 1 and newest - self._frames[0].captured_at > self.max_seconds:
            self._frames.popleft()


class PerformanceTracker:
    def __init__(self, window_size: int = 180) -> None:
        self.window_size = window_size
        self._durations: dict[str, deque[float]] = {}
        self._timestamps: dict[str, deque[float]] = {
            "input": deque(maxlen=window_size),
            "processing": deque(maxlen=window_size),
            "output": deque(maxlen=window_size),
        }

    def record_duration(self, metric: str, milliseconds: float) -> None:
        bucket = self._durations.setdefault(metric, deque(maxlen=self.window_size))
        bucket.append(max(milliseconds, 0.0))

    def record_timestamp(self, channel: str, timestamp: float | None = None) -> None:
        if channel not in self._timestamps:
            self._timestamps[channel] = deque(maxlen=self.window_size)
        self._timestamps[channel].append(timestamp or time.time())

    def snapshot(
        self,
        *,
        total_latency_ms: float,
        buffer_delay_seconds: float,
        configured_delay_seconds: float,
    ) -> dict[str, float]:
        metrics = {
            "capture_time_ms": self._average("capture"),
            "preprocess_time_ms": self._average("preprocess"),
            "detection_time_ms": self._average("detection"),
            "tracking_time_ms": self._average("tracking"),
            "identity_time_ms": self._average("identity"),
            "postprocess_time_ms": self._average("postprocess"),
            "render_time_ms": self._average("render"),
            "total_pipeline_latency_ms": round(total_latency_ms, 2),
            "buffer_delay_seconds": round(buffer_delay_seconds, 2),
            "configured_delay_seconds": round(configured_delay_seconds, 2),
            "input_fps": self._fps("input"),
            "processing_fps": self._fps("processing"),
            "output_fps": self._fps("output"),
        }
        metrics["backend_fps"] = metrics["processing_fps"]
        return metrics

    def _average(self, metric: str) -> float:
        values = self._durations.get(metric)
        if not values:
            return 0.0
        return round(float(fmean(values)), 2)

    def _fps(self, metric: str) -> float:
        values = self._timestamps.get(metric)
        if not values or len(values) < 2:
            return 0.0
        elapsed = values[-1] - values[0]
        if elapsed <= 0.0:
            return 0.0
        return round((len(values) - 1) / elapsed, 2)
