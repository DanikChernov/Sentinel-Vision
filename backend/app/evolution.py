from __future__ import annotations

import json
import random
import threading
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(slots=True)
class MatchWeights:
    weight_tracker: float = 1.8
    weight_appearance: float = 1.3
    weight_face: float = 1.0
    weight_clothing: float = 0.7
    weight_motion: float = 0.8
    weight_location: float = 1.1
    weight_source: float = 0.6
    weight_class: float = 1.0
    weight_time_gap: float = 0.9
    match_threshold: float = 0.56

    def to_dict(self) -> dict[str, float]:
        return asdict(self)


@dataclass(slots=True)
class MatchBreakdown:
    tracker_score: float = 0.0
    appearance_score: float = 0.0
    face_score: float = 0.0
    clothing_score: float = 0.0
    motion_score: float = 0.0
    location_score: float = 0.0
    source_score: float = 0.0
    class_score: float = 0.0
    time_gap_penalty: float = 0.0
    final_score: float = 0.0
    confidence: float = 0.0
    threshold: float = 0.0

    def to_dict(self) -> dict[str, float]:
        return {
            "tracker_score": round(self.tracker_score, 4),
            "appearance_score": round(self.appearance_score, 4),
            "face_score": round(self.face_score, 4),
            "clothing_score": round(self.clothing_score, 4),
            "motion_score": round(self.motion_score, 4),
            "location_score": round(self.location_score, 4),
            "source_score": round(self.source_score, 4),
            "class_score": round(self.class_score, 4),
            "time_gap_penalty": round(self.time_gap_penalty, 4),
            "final_score": round(self.final_score, 4),
            "confidence": round(self.confidence, 4),
            "threshold": round(self.threshold, 4),
        }


@dataclass(slots=True)
class OptimizationSample:
    tracker_score: float
    appearance_score: float
    face_score: float
    clothing_score: float
    motion_score: float
    location_score: float
    source_score: float
    class_score: float
    time_gap_penalty: float
    matched_existing: bool
    created_new: bool
    reacquired: bool
    class_consistent: bool
    low_confidence: bool


def compute_weighted_match_score(breakdown: MatchBreakdown, weights: MatchWeights) -> MatchBreakdown:
    positive_total = (
        (breakdown.tracker_score * weights.weight_tracker)
        + (breakdown.appearance_score * weights.weight_appearance)
        + (breakdown.face_score * weights.weight_face)
        + (breakdown.clothing_score * weights.weight_clothing)
        + (breakdown.motion_score * weights.weight_motion)
        + (breakdown.location_score * weights.weight_location)
        + (breakdown.source_score * weights.weight_source)
        + (breakdown.class_score * weights.weight_class)
    )
    penalty_total = breakdown.time_gap_penalty * weights.weight_time_gap
    max_positive = (
        weights.weight_tracker
        + weights.weight_appearance
        + weights.weight_face
        + weights.weight_clothing
        + weights.weight_motion
        + weights.weight_location
        + weights.weight_source
        + weights.weight_class
    )
    breakdown.final_score = positive_total - penalty_total
    breakdown.confidence = max(0.0, min((positive_total - penalty_total) / max(max_positive, 0.001), 1.0))
    breakdown.threshold = weights.match_threshold
    return breakdown


class EvolutionOptimizer:
    def __init__(
        self,
        store_path: Path,
        *,
        enabled: bool = True,
        population_size: int = 8,
        optimize_every: int = 40,
    ) -> None:
        self.store_path = store_path
        self.enabled = enabled
        self.population_size = population_size
        self.optimize_every = optimize_every
        self._lock = threading.Lock()
        self._samples: deque[OptimizationSample] = deque(maxlen=512)
        self._optimizing = False
        self._weights = self._load_weights()

    @property
    def weights(self) -> MatchWeights:
        with self._lock:
            return MatchWeights(**self._weights.to_dict())

    def snapshot(self) -> dict[str, float | bool]:
        with self._lock:
            payload = self._weights.to_dict()
        payload["enabled"] = self.enabled
        return payload

    def record_sample(self, sample: OptimizationSample) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._samples.append(sample)
            should_optimize = len(self._samples) >= self.optimize_every and len(self._samples) % self.optimize_every == 0
            if self._optimizing or not should_optimize:
                return
            self._optimizing = True
        thread = threading.Thread(target=self._optimize, daemon=True, name="identity-weight-evolution")
        thread.start()

    def _load_weights(self) -> MatchWeights:
        if not self.store_path.exists():
            return MatchWeights()
        try:
            payload = json.loads(self.store_path.read_text(encoding="utf-8"))
            return MatchWeights(**payload)
        except Exception:
            return MatchWeights()

    def _persist(self, weights: MatchWeights) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self.store_path.write_text(json.dumps(weights.to_dict(), indent=2), encoding="utf-8")

    def _optimize(self) -> None:
        try:
            with self._lock:
                samples = list(self._samples)
                best = MatchWeights(**self._weights.to_dict())
            if not samples:
                return
            population = [best]
            while len(population) < self.population_size:
                parent = random.choice(population)
                population.append(self._mutate(parent))
            population.extend(self._crossovers(population))
            scored = [(self._fitness(candidate, samples), candidate) for candidate in population]
            scored.sort(key=lambda row: row[0], reverse=True)
            candidate = scored[0][1]
            with self._lock:
                current_fitness = self._fitness(self._weights, samples)
                new_fitness = self._fitness(candidate, samples)
                if new_fitness >= current_fitness:
                    self._weights = candidate
                    self._persist(candidate)
        finally:
            with self._lock:
                self._optimizing = False

    def _crossovers(self, population: list[MatchWeights]) -> list[MatchWeights]:
        children: list[MatchWeights] = []
        for _ in range(max(1, self.population_size // 3)):
            left = random.choice(population)
            right = random.choice(population)
            child = MatchWeights(
                weight_tracker=random.choice([left.weight_tracker, right.weight_tracker]),
                weight_appearance=random.choice([left.weight_appearance, right.weight_appearance]),
                weight_face=random.choice([left.weight_face, right.weight_face]),
                weight_clothing=random.choice([left.weight_clothing, right.weight_clothing]),
                weight_motion=random.choice([left.weight_motion, right.weight_motion]),
                weight_location=random.choice([left.weight_location, right.weight_location]),
                weight_source=random.choice([left.weight_source, right.weight_source]),
                weight_class=random.choice([left.weight_class, right.weight_class]),
                weight_time_gap=random.choice([left.weight_time_gap, right.weight_time_gap]),
                match_threshold=random.choice([left.match_threshold, right.match_threshold]),
            )
            children.append(self._mutate(child))
        return children

    def _mutate(self, weights: MatchWeights) -> MatchWeights:
        mutated = MatchWeights(**weights.to_dict())
        for key in (
            "weight_tracker",
            "weight_appearance",
            "weight_face",
            "weight_clothing",
            "weight_motion",
            "weight_location",
            "weight_source",
            "weight_class",
            "weight_time_gap",
        ):
            current = getattr(mutated, key)
            setattr(mutated, key, max(0.0, min(current + random.uniform(-0.25, 0.25), 3.0)))
        mutated.match_threshold = max(0.2, min(mutated.match_threshold + random.uniform(-0.08, 0.08), 0.95))
        return mutated

    def _fitness(self, weights: MatchWeights, samples: list[OptimizationSample]) -> float:
        score = 0.0
        for sample in samples:
            breakdown = compute_weighted_match_score(
                MatchBreakdown(
                    tracker_score=sample.tracker_score,
                    appearance_score=sample.appearance_score,
                    face_score=sample.face_score,
                    clothing_score=sample.clothing_score,
                    motion_score=sample.motion_score,
                    location_score=sample.location_score,
                    source_score=sample.source_score,
                    class_score=sample.class_score,
                    time_gap_penalty=sample.time_gap_penalty,
                ),
                weights,
            )
            predicted_existing = breakdown.confidence >= weights.match_threshold
            target_existing = self._target_existing(sample)
            score += 2.0 if predicted_existing == target_existing else -1.5
            if sample.reacquired and predicted_existing:
                score += 0.3
            if sample.created_new and not predicted_existing:
                score += 0.25
            if sample.low_confidence and predicted_existing:
                score -= 0.5
            if sample.class_consistent and predicted_existing:
                score += 0.1
        return score

    @staticmethod
    def _target_existing(sample: OptimizationSample) -> bool:
        if sample.tracker_score >= 0.95:
            return True
        support = (
            (sample.appearance_score * 0.35)
            + (sample.location_score * 0.2)
            + (sample.motion_score * 0.15)
            + (sample.source_score * 0.1)
            + (sample.class_score * 0.2)
        )
        return support >= 0.48 and sample.time_gap_penalty < 0.92
