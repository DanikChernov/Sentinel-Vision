from __future__ import annotations

import os
import unittest

from backend.app.config import Settings


class ConfigDefaultsTest(unittest.TestCase):
    def test_default_pipeline_payload_respects_env_override(self) -> None:
        previous = os.environ.get("SENTINEL_DEFAULT_PROCESSING_MODE")
        os.environ["SENTINEL_DEFAULT_PROCESSING_MODE"] = "delayed_intelligence"
        try:
            settings = Settings.from_env()
            payload = settings.default_pipeline_payload()
            self.assertEqual(payload["processing_mode"], "delayed_intelligence")
            self.assertIn("preprocess", payload)
            self.assertIn("target_output_fps", payload)
        finally:
            if previous is None:
                os.environ.pop("SENTINEL_DEFAULT_PROCESSING_MODE", None)
            else:
                os.environ["SENTINEL_DEFAULT_PROCESSING_MODE"] = previous


if __name__ == "__main__":
    unittest.main()
