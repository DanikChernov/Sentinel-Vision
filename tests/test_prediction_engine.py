from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.app.events import EventType
from backend.app.prediction import PredictionEngine


class PredictionEngineTest(unittest.TestCase):
    def test_event_bucketing_creates_prediction_window(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            history_path = Path(temp_dir) / "prediction.json"
            engine = PredictionEngine(history_path, enabled=True)
            base_ts = 1_700_000_000.0
            engine.observe_event({"ts": base_ts, "source_id": "cam-a", "type": EventType.identity_seen.value})
            prediction = engine.observe_event({"ts": base_ts + 7 * 24 * 3600, "source_id": "cam-a", "type": EventType.identity_seen.value})

            self.assertIsNotNone(prediction)
            self.assertEqual(prediction["source_id"], "cam-a")
            self.assertIsNotNone(prediction["likely_arrival_window"])
            self.assertGreaterEqual(prediction["confidence"], 0.0)


if __name__ == "__main__":
    unittest.main()
