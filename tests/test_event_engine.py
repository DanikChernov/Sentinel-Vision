from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.app.events import EventEngine, EventType


class EventEngineTest(unittest.TestCase):
    def test_publish_and_read_recent_events(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "events.json"
            engine = EventEngine(store_path, history_limit=10)
            event = engine.publish(
                EventType.identity_seen,
                source_id="cam-a",
                global_identity_id="person-001",
                local_track_id="12",
                class_name="person",
                label="person-001",
                confidence=0.88,
                metadata={"mode": "live"},
                timestamp=100.0,
            )
            self.assertEqual(event["source_id"], "cam-a")
            self.assertEqual(event["type"], EventType.identity_seen.value)
            recent = engine.recent()
            self.assertEqual(recent[0]["identity_id"], "person-001")


if __name__ == "__main__":
    unittest.main()
