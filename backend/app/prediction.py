from __future__ import annotations

import json
import threading
import time
from collections import Counter, deque
from pathlib import Path
from typing import Any

from .events import EventType


class PredictionEngine:
    def __init__(self, history_path: Path, *, enabled: bool = True, history_limit: int = 4000) -> None:
        self.history_path = history_path
        self.enabled = enabled
        self.history_limit = history_limit
        self._lock = threading.Lock()
        self._history: deque[dict[str, Any]] = deque(maxlen=history_limit)
        self._load()

    def observe_event(self, event: dict[str, Any]) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        if event.get("type") not in {
            EventType.identity_seen.value,
            EventType.identity_lost.value,
            EventType.identity_reidentified.value,
            EventType.object_entered_source.value,
            EventType.object_left_source.value,
        }:
            return None
        row = {
            "ts": float(event["ts"]),
            "source_id": event["source_id"],
            "type": event["type"],
            "label": event.get("label"),
            "class_name": event.get("class_name"),
        }
        with self._lock:
            self._history.append(row)
            self._persist()
        return self.predict_for_source(event["source_id"], current_time=row["ts"])

    def predict_all(self, current_time: float | None = None) -> dict[str, dict[str, Any]]:
        if not self.enabled:
            return {}
        with self._lock:
            source_ids = {row["source_id"] for row in self._history}
        return {
            source_id: self.predict_for_source(source_id, current_time=current_time)
            for source_id in sorted(source_ids)
        }

    def predict_for_source(self, source_id: str, current_time: float | None = None) -> dict[str, Any]:
        now = current_time or time.time()
        if not self.enabled:
            return {
                "source_id": source_id,
                "enabled": False,
                "expected_activity_level": "disabled",
                "likely_arrival_window": None,
                "likely_departure_window": None,
                "unusual_activity_flag": False,
                "confidence": 0.0,
            }

        with self._lock:
            rows = [row for row in self._history if row["source_id"] == source_id]
        if not rows:
            return {
                "source_id": source_id,
                "enabled": True,
                "expected_activity_level": "unknown",
                "likely_arrival_window": None,
                "likely_departure_window": None,
                "unusual_activity_flag": False,
                "confidence": 0.0,
            }

        activity = Counter()
        arrivals = Counter()
        departures = Counter()
        bucket_occurrences = Counter()
        recent_count = 0
        for row in rows:
            stamp = time.localtime(row["ts"])
            bucket = (stamp.tm_wday, stamp.tm_hour)
            activity[bucket] += 1
            bucket_occurrences[bucket] += 1
            if row["type"] in {
                EventType.identity_seen.value,
                EventType.identity_reidentified.value,
                EventType.object_entered_source.value,
            }:
                arrivals[bucket] += 1
            if row["type"] in {
                EventType.identity_lost.value,
                EventType.object_left_source.value,
            }:
                departures[bucket] += 1
            if now - row["ts"] <= 3600:
                recent_count += 1

        current_struct = time.localtime(now)
        current_bucket = (current_struct.tm_wday, current_struct.tm_hour)
        current_activity = activity[current_bucket]
        max_activity = max(activity.values()) if activity else 1
        normalized_activity = current_activity / max_activity if max_activity else 0.0
        if normalized_activity >= 0.66:
            expected_activity_level = "high"
        elif normalized_activity >= 0.33:
            expected_activity_level = "medium"
        else:
            expected_activity_level = "low"

        likely_arrival_window = self._format_bucket(arrivals.most_common(1)[0][0]) if arrivals else None
        likely_departure_window = self._format_bucket(departures.most_common(1)[0][0]) if departures else None
        average_bucket_activity = (sum(activity.values()) / max(len(activity), 1)) if activity else 0.0
        unusual_activity_flag = recent_count > max(2, average_bucket_activity * 1.5) and current_activity <= average_bucket_activity
        confidence = min(1.0, (len(rows) / 25.0) * 0.7 + normalized_activity * 0.3)

        return {
            "source_id": source_id,
            "enabled": True,
            "expected_activity_level": expected_activity_level,
            "likely_arrival_window": likely_arrival_window,
            "likely_departure_window": likely_departure_window,
            "unusual_activity_flag": unusual_activity_flag,
            "confidence": round(confidence, 4),
            "recent_event_count_hour": recent_count,
        }

    @staticmethod
    def _format_bucket(bucket: tuple[int, int]) -> str:
        weekday, hour = bucket
        names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        return f"{names[weekday]} {hour:02d}:00-{(hour + 1) % 24:02d}:00"

    def _load(self) -> None:
        if not self.history_path.exists():
            return
        rows = json.loads(self.history_path.read_text(encoding="utf-8"))
        for row in rows[-self.history_limit :]:
            self._history.append(row)

    def _persist(self) -> None:
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        self.history_path.write_text(json.dumps(list(self._history), indent=2), encoding="utf-8")
