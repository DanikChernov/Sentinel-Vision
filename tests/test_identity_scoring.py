from __future__ import annotations

import unittest

from backend.app.evolution import MatchBreakdown, MatchWeights, compute_weighted_match_score
from backend.app.identity import IdentityRegistry


class IdentityScoringTest(unittest.TestCase):
    def test_weighted_match_prefers_strong_signal(self) -> None:
        weights = MatchWeights()
        strong = compute_weighted_match_score(
            MatchBreakdown(
                tracker_score=1.0,
                appearance_score=0.9,
                motion_score=0.8,
                location_score=0.85,
                source_score=1.0,
                class_score=1.0,
                time_gap_penalty=0.1,
            ),
            weights,
        )
        weak = compute_weighted_match_score(
            MatchBreakdown(
                tracker_score=0.0,
                appearance_score=0.2,
                motion_score=0.1,
                location_score=0.2,
                source_score=0.3,
                class_score=1.0,
                time_gap_penalty=0.7,
            ),
            weights,
        )
        self.assertGreater(strong.confidence, weak.confidence)
        self.assertGreaterEqual(strong.confidence, weights.match_threshold)

    def test_registry_returns_debug_breakdown(self) -> None:
        registry = IdentityRegistry(similarity_threshold=0.5, memory_seconds=20, track_absence_seconds=1)
        first = registry.register_observation(
            source_id="cam-a",
            tracker_id="1",
            class_name="person",
            timestamp=10.0,
            embedding=[1.0, 0.0],
            bbox=(10, 10, 50, 100),
            motion_vector=(1.0, 0.0),
        )
        second = registry.register_observation(
            source_id="cam-a",
            tracker_id="2",
            class_name="person",
            timestamp=11.0,
            embedding=[0.99, 0.01],
            bbox=(12, 10, 52, 100),
            motion_vector=(1.0, 0.0),
        )
        self.assertFalse(first.matched_existing)
        self.assertTrue(second.matched_existing)
        self.assertIn("appearance_score", second.score_breakdown)
        self.assertIn("confidence", second.score_breakdown)


if __name__ == "__main__":
    unittest.main()
