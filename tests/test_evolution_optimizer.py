from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.app.evolution import EvolutionOptimizer, MatchWeights


class EvolutionOptimizerTest(unittest.TestCase):
    def test_save_and_load_weights(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store_path = Path(temp_dir) / "weights.json"
            optimizer = EvolutionOptimizer(store_path, enabled=True)
            weights = MatchWeights(weight_tracker=2.4, match_threshold=0.61)
            optimizer._persist(weights)  # noqa: SLF001 - direct persistence check

            reloaded = EvolutionOptimizer(store_path, enabled=True)
            snapshot = reloaded.snapshot()
            self.assertEqual(snapshot["weight_tracker"], 2.4)
            self.assertEqual(snapshot["match_threshold"], 0.61)


if __name__ == "__main__":
    unittest.main()
