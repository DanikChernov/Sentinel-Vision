from __future__ import annotations

import json
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class EventType(str, Enum):
    identity_seen = "identity_seen"
    identity_lost = "identity_lost"
    identity_reidentified = "identity_reidentified"
    object_entered_source = "object_entered_source"
    object_left_source = "object_left_source"
    unusual_activity = "unusual_activity"
    prediction_matched = "prediction_matched"
    prediction_missed = "prediction_missed"
    label_changed = "label_changed"
    low_confidence_identity_match = "low_confidence_identity_match"


@dataclass(slots=True)
class EventRecord:
    timestamp: float
    event_type: str
    source_id: str
    global_identity_id: str | None = None
    local_track_id: str | None = None
    class_name: str | None = None
    label: str | None = None
    confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["ts"] = payload.pop("timestamp")
        payload["type"] = payload.pop("event_type")
        payload["identity_id"] = payload.pop("global_identity_id")
        payload["track_id"] = payload.pop("local_track_id")
        return payload


class EventEngine:
    def __init__(self, store_path: Path, history_limit: int = 2000) -> None:
        self.store_path = store_path
        self.history_limit = history_limit
        self._lock = threading.Lock()
        self._events: deque[dict[str, Any]] = deque(maxlen=history_limit)
        self._load()

    def publish(
        self,
        event_type: EventType | str,
        *,
        source_id: str,
        global_identity_id: str | None = None,
        local_track_id: str | None = None,
        class_name: str | None = None,
        label: str | None = None,
        confidence: float | None = None,
        metadata: dict[str, Any] | None = None,
        timestamp: float | None = None,
    ) -> dict[str, Any]:
        record = EventRecord(
            timestamp=timestamp or time.time(),
            event_type=event_type.value if isinstance(event_type, EventType) else str(event_type),
            source_id=source_id,
            global_identity_id=global_identity_id,
            local_track_id=local_track_id,
            class_name=class_name,
            label=label,
            confidence=confidence,
            metadata=metadata or {},
        ).to_dict()
        with self._lock:
            self._events.append(record)
            self._persist()
        return record

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._events)[-limit:][::-1]

    def by_source(self, source_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = [event for event in self._events if event["source_id"] == source_id]
        return rows[-limit:][::-1]

    def _load(self) -> None:
        if not self.store_path.exists():
            return
        rows = json.loads(self.store_path.read_text(encoding="utf-8"))
        for row in rows[-self.history_limit :]:
            self._events.append(row)

    def _persist(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self.store_path.write_text(json.dumps(list(self._events), indent=2), encoding="utf-8")
