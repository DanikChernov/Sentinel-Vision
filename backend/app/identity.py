from __future__ import annotations

import math
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field

from .evolution import EvolutionOptimizer, MatchBreakdown, MatchWeights, OptimizationSample, compute_weighted_match_score


def _slugify(value: str) -> str:
    cleaned = "".join(char if char.isalnum() else "-" for char in value.lower()).strip("-")
    return cleaned or "object"


def cosine_similarity(left: list[float] | None, right: list[float] | None) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    numerator = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for left_value, right_value in zip(left, right):
        numerator += left_value * right_value
        left_norm += left_value * left_value
        right_norm += right_value * right_value
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return numerator / math.sqrt(left_norm * right_norm)


def _bbox_iou(left: tuple[int, int, int, int] | None, right: tuple[int, int, int, int] | None) -> float:
    if left is None or right is None:
        return 0.0
    x1 = max(left[0], right[0])
    y1 = max(left[1], right[1])
    x2 = min(left[2], right[2])
    y2 = min(left[3], right[3])
    inter_width = max(0, x2 - x1)
    inter_height = max(0, y2 - y1)
    intersection = inter_width * inter_height
    if intersection == 0:
        return 0.0
    left_area = max(left[2] - left[0], 0) * max(left[3] - left[1], 0)
    right_area = max(right[2] - right[0], 0) * max(right[3] - right[1], 0)
    union = left_area + right_area - intersection
    if union <= 0:
        return 0.0
    return intersection / union


def _center_distance_score(left: tuple[int, int, int, int] | None, right: tuple[int, int, int, int] | None) -> float:
    if left is None or right is None:
        return 0.0
    left_center = ((left[0] + left[2]) / 2.0, (left[1] + left[3]) / 2.0)
    right_center = ((right[0] + right[2]) / 2.0, (right[1] + right[3]) / 2.0)
    distance = math.sqrt(((left_center[0] - right_center[0]) ** 2) + ((left_center[1] - right_center[1]) ** 2))
    left_diag = math.sqrt(((left[2] - left[0]) ** 2) + ((left[3] - left[1]) ** 2))
    right_diag = math.sqrt(((right[2] - right[0]) ** 2) + ((right[3] - right[1]) ** 2))
    normalizer = max((left_diag + right_diag) / 2.0, 1.0)
    return max(0.0, 1.0 - (distance / (normalizer * 2.0)))


def _motion_similarity(left: tuple[float, float] | None, right: tuple[float, float] | None) -> float:
    if left is None or right is None:
        return 0.5
    left_mag = math.sqrt((left[0] ** 2) + (left[1] ** 2))
    right_mag = math.sqrt((right[0] ** 2) + (right[1] ** 2))
    if left_mag == 0.0 or right_mag == 0.0:
        return 0.5
    dot = (left[0] * right[0]) + (left[1] * right[1])
    return max(0.0, min(dot / (left_mag * right_mag), 1.0))


def _optional_similarity(left: list[float] | None, right: list[float] | None) -> float:
    if left is None or right is None:
        return 0.5
    return cosine_similarity(left, right)


def _gallery_similarity(
    observation_embedding: list[float] | None,
    gallery: list[list[float]],
    latest_embedding: list[float] | None,
) -> float:
    if observation_embedding is None:
        return 0.5
    candidates = list(gallery)
    if not candidates and latest_embedding is not None:
        candidates = [latest_embedding]
    if not candidates:
        return 0.5
    return max(cosine_similarity(observation_embedding, candidate) for candidate in candidates)


@dataclass(slots=True)
class IdentityRecord:
    global_id: str
    label: str
    class_name: str
    primary_source_id: str
    created_at: float
    last_seen_at: float
    last_similarity: float = 0.0
    last_match_confidence: float = 0.0
    sightings: int = 0
    active: bool = True
    last_tracker_id: str | None = None
    embedding: list[float] | None = None
    face_embedding: list[float] | None = None
    clothing_embedding: list[float] | None = None
    appearance_gallery: list[list[float]] = field(default_factory=list)
    face_gallery: list[list[float]] = field(default_factory=list)
    clothing_gallery: list[list[float]] = field(default_factory=list)
    semantic_label: str | None = None
    notes: str | None = None
    source_ids: set[str] = field(default_factory=set)
    last_bbox: tuple[int, int, int, int] | None = None
    motion_vector: tuple[float, float] | None = None
    last_score_breakdown: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class IdentityMatch:
    global_id: str
    label: str
    class_name: str
    semantic_label: str | None
    reacquired: bool
    similarity: float
    confidence: float
    score_breakdown: dict[str, float]
    new_identity_created: bool
    matched_existing: bool


@dataclass(slots=True)
class _Observation:
    source_id: str
    tracker_id: str
    class_name: str
    timestamp: float
    bbox: tuple[int, int, int, int] | None
    appearance_embedding: list[float] | None = None
    face_embedding: list[float] | None = None
    clothing_embedding: list[float] | None = None
    motion_vector: tuple[float, float] | None = None


class IdentityRegistry:
    def __init__(
        self,
        similarity_threshold: float = 0.84,
        memory_seconds: int = 120,
        track_absence_seconds: int = 8,
        optimizer: EvolutionOptimizer | None = None,
    ) -> None:
        self.similarity_threshold = similarity_threshold
        self.memory_seconds = memory_seconds
        self.track_absence_seconds = track_absence_seconds
        self.optimizer = optimizer
        self._lock = threading.Lock()
        self._records: dict[str, IdentityRecord] = {}
        self._bindings: dict[str, dict[str, str]] = defaultdict(dict)
        self._tracker_last_seen: dict[tuple[str, str], float] = {}
        self._class_counters: dict[str, int] = defaultdict(int)

    def register_observation(
        self,
        *,
        source_id: str,
        tracker_id: str,
        class_name: str,
        timestamp: float | None = None,
        embedding: list[float] | None = None,
        bbox: tuple[int, int, int, int] | None = None,
        face_embedding: list[float] | None = None,
        clothing_embedding: list[float] | None = None,
        motion_vector: tuple[float, float] | None = None,
    ) -> IdentityMatch:
        now = timestamp or time.time()
        observation = _Observation(
            source_id=source_id,
            tracker_id=tracker_id,
            class_name=class_name,
            timestamp=now,
            bbox=bbox,
            appearance_embedding=embedding,
            face_embedding=face_embedding,
            clothing_embedding=clothing_embedding,
            motion_vector=motion_vector,
        )
        weights = self._weights()
        with self._lock:
            bindings = self._bindings[source_id]
            existing_global_id = bindings.get(tracker_id)
            if existing_global_id:
                record = self._records[existing_global_id]
                breakdown = self._score_record(record, observation, weights, force_tracker_continuity=True)
                self._tracker_last_seen[(source_id, tracker_id)] = now
                self._update_record(record, observation, breakdown)
                self._record_optimization_sample(breakdown, matched_existing=True, created_new=False, reacquired=False)
                return IdentityMatch(
                    global_id=record.global_id,
                    label=record.label,
                    class_name=record.class_name,
                    semantic_label=record.semantic_label,
                    reacquired=False,
                    similarity=breakdown.appearance_score,
                    confidence=breakdown.confidence,
                    score_breakdown=breakdown.to_dict(),
                    new_identity_created=False,
                    matched_existing=True,
                )

            best_record, best_breakdown = self._best_candidate(observation, weights)
            acceptance_threshold = None
            if best_record and best_breakdown:
                acceptance_threshold = self._acceptance_threshold(best_record, best_breakdown, observation, weights)
                best_breakdown.threshold = acceptance_threshold
            if best_record and best_breakdown and acceptance_threshold is not None and best_breakdown.confidence >= acceptance_threshold:
                bindings[tracker_id] = best_record.global_id
                self._tracker_last_seen[(source_id, tracker_id)] = now
                reacquired = (not best_record.active) or (best_record.last_tracker_id != tracker_id)
                self._update_record(best_record, observation, best_breakdown)
                self._record_optimization_sample(
                    best_breakdown,
                    matched_existing=True,
                    created_new=False,
                    reacquired=reacquired,
                )
                return IdentityMatch(
                    global_id=best_record.global_id,
                    label=best_record.label,
                    class_name=best_record.class_name,
                    semantic_label=best_record.semantic_label,
                    reacquired=reacquired,
                    similarity=best_breakdown.appearance_score,
                    confidence=best_breakdown.confidence,
                    score_breakdown=best_breakdown.to_dict(),
                    new_identity_created=False,
                    matched_existing=True,
                )

            record = self._create_record(observation)
            bindings[tracker_id] = record.global_id
            self._tracker_last_seen[(source_id, tracker_id)] = now
            breakdown = self._score_record(record, observation, weights, force_tracker_continuity=True)
            self._update_record(record, observation, breakdown)
            self._record_optimization_sample(breakdown, matched_existing=False, created_new=True, reacquired=False)
            return IdentityMatch(
                global_id=record.global_id,
                label=record.label,
                class_name=record.class_name,
                semantic_label=record.semantic_label,
                reacquired=False,
                similarity=0.0,
                confidence=breakdown.confidence,
                score_breakdown=breakdown.to_dict(),
                new_identity_created=True,
                matched_existing=False,
            )

    def cleanup_source_trackers(self, source_id: str, active_tracker_ids: set[str], timestamp: float | None = None) -> list[dict[str, object]]:
        now = timestamp or time.time()
        lost: list[dict[str, object]] = []
        with self._lock:
            bindings = self._bindings.get(source_id, {})
            for tracker_id, global_id in list(bindings.items()):
                last_seen = self._tracker_last_seen.get((source_id, tracker_id), now)
                if tracker_id in active_tracker_ids:
                    continue
                if now - last_seen <= self.track_absence_seconds:
                    continue
                record = self._records.get(global_id)
                if record:
                    record.active = False
                    lost.append(self._lost_payload(record, tracker_id))
                del bindings[tracker_id]
                self._tracker_last_seen.pop((source_id, tracker_id), None)
            self._prune_expired(now)
        return lost

    def deactivate_source(self, source_id: str, timestamp: float | None = None) -> list[dict[str, object]]:
        now = timestamp or time.time()
        lost: list[dict[str, object]] = []
        with self._lock:
            bindings = self._bindings.pop(source_id, {})
            for tracker_id, global_id in bindings.items():
                self._tracker_last_seen.pop((source_id, tracker_id), None)
                record = self._records.get(global_id)
                if record:
                    record.active = False
                    lost.append(self._lost_payload(record, tracker_id))
            self._prune_expired(now)
        return lost

    def annotate_identity(self, global_id: str, semantic_label: str, notes: str | None = None) -> tuple[str | None, bool]:
        with self._lock:
            record = self._records.get(global_id)
            if not record:
                return None, False
            previous = record.semantic_label
            normalized = semantic_label.strip() or None
            changed = previous != normalized
            record.semantic_label = normalized
            record.notes = notes
            return previous, changed

    def snapshot(self, *, limit: int = 50) -> list[dict[str, object]]:
        with self._lock:
            ordered = sorted(self._records.values(), key=lambda record: record.last_seen_at, reverse=True)
            rows = []
            for record in ordered[:limit]:
                rows.append(
                    {
                        "global_id": record.global_id,
                        "label": record.label,
                        "class_name": record.class_name,
                        "semantic_label": record.semantic_label,
                        "primary_source_id": record.primary_source_id,
                        "last_seen_at": record.last_seen_at,
                        "created_at": record.created_at,
                        "sightings": record.sightings,
                        "active": record.active,
                        "last_similarity": record.last_similarity,
                        "last_match_confidence": record.last_match_confidence,
                        "last_score_breakdown": record.last_score_breakdown,
                        "notes": record.notes,
                    }
                )
            return rows

    def summary(self) -> dict[str, int]:
        with self._lock:
            total = len(self._records)
            active = sum(1 for record in self._records.values() if record.active)
            return {"total_identities": total, "active_identities": active}

    def _best_candidate(
        self,
        observation: _Observation,
        weights: MatchWeights,
    ) -> tuple[IdentityRecord | None, MatchBreakdown | None]:
        best_record = None
        best_breakdown = None
        for record in self._records.values():
            if observation.timestamp - record.last_seen_at > self.memory_seconds:
                continue
            breakdown = self._score_record(record, observation, weights)
            if best_breakdown is None or breakdown.confidence > best_breakdown.confidence:
                best_record = record
                best_breakdown = breakdown
        return best_record, best_breakdown

    def _score_record(
        self,
        record: IdentityRecord,
        observation: _Observation,
        weights: MatchWeights,
        *,
        force_tracker_continuity: bool = False,
    ) -> MatchBreakdown:
        tracker_score = 1.0 if force_tracker_continuity or (record.last_tracker_id == observation.tracker_id) else 0.0
        appearance_score = _gallery_similarity(observation.appearance_embedding, record.appearance_gallery, record.embedding)
        face_score = _gallery_similarity(observation.face_embedding, record.face_gallery, record.face_embedding)
        clothing_score = _gallery_similarity(observation.clothing_embedding, record.clothing_gallery, record.clothing_embedding)
        motion_score = _motion_similarity(observation.motion_vector, record.motion_vector)
        if observation.bbox is None or record.last_bbox is None:
            location_score = 0.5
        else:
            iou_score = _bbox_iou(observation.bbox, record.last_bbox)
            spatial_score = _center_distance_score(observation.bbox, record.last_bbox)
            location_score = (iou_score * 0.65) + (spatial_score * 0.35)
        source_score = 1.0 if observation.source_id in record.source_ids or observation.source_id == record.primary_source_id else 0.3
        class_score = 1.0 if observation.class_name == record.class_name else 0.0
        time_gap_penalty = min(max((observation.timestamp - record.last_seen_at) / max(self.memory_seconds, 1), 0.0), 1.0)
        breakdown = MatchBreakdown(
            tracker_score=tracker_score,
            appearance_score=appearance_score,
            face_score=face_score,
            clothing_score=clothing_score,
            motion_score=motion_score,
            location_score=location_score,
            source_score=source_score,
            class_score=class_score,
            time_gap_penalty=time_gap_penalty,
        )
        return compute_weighted_match_score(breakdown, weights)

    def _create_record(self, observation: _Observation) -> IdentityRecord:
        class_slug = _slugify(observation.class_name)
        self._class_counters[class_slug] += 1
        global_id = f"{class_slug}-{self._class_counters[class_slug]:03d}"
        appearance_gallery = [observation.appearance_embedding] if observation.appearance_embedding else []
        face_gallery = [observation.face_embedding] if observation.face_embedding else []
        clothing_gallery = [observation.clothing_embedding] if observation.clothing_embedding else []
        record = IdentityRecord(
            global_id=global_id,
            label=global_id,
            class_name=observation.class_name,
            primary_source_id=observation.source_id,
            created_at=observation.timestamp,
            last_seen_at=observation.timestamp,
            embedding=observation.appearance_embedding,
            face_embedding=observation.face_embedding,
            clothing_embedding=observation.clothing_embedding,
            appearance_gallery=appearance_gallery,
            face_gallery=face_gallery,
            clothing_gallery=clothing_gallery,
            last_bbox=observation.bbox,
            motion_vector=observation.motion_vector,
            source_ids={observation.source_id},
        )
        self._records[global_id] = record
        return record

    def _update_record(
        self,
        record: IdentityRecord,
        observation: _Observation,
        breakdown: MatchBreakdown,
    ) -> None:
        record.last_seen_at = observation.timestamp
        record.last_similarity = breakdown.appearance_score
        record.last_match_confidence = breakdown.confidence
        record.last_score_breakdown = breakdown.to_dict()
        record.sightings += 1
        record.active = True
        record.last_tracker_id = observation.tracker_id
        record.source_ids.add(observation.source_id)
        record.last_bbox = observation.bbox
        record.motion_vector = observation.motion_vector
        if observation.appearance_embedding:
            record.embedding = observation.appearance_embedding
            self._remember_embedding(record.appearance_gallery, observation.appearance_embedding)
        if observation.face_embedding:
            record.face_embedding = observation.face_embedding
            self._remember_embedding(record.face_gallery, observation.face_embedding)
        if observation.clothing_embedding:
            record.clothing_embedding = observation.clothing_embedding
            self._remember_embedding(record.clothing_gallery, observation.clothing_embedding)

    def _lost_payload(self, record: IdentityRecord, tracker_id: str) -> dict[str, object]:
        return {
            "global_id": record.global_id,
            "label": record.label,
            "class_name": record.class_name,
            "tracker_id": tracker_id,
            "confidence": record.last_match_confidence,
        }

    def _prune_expired(self, timestamp: float) -> None:
        for record in self._records.values():
            if record.active:
                continue
            if timestamp - record.last_seen_at > self.memory_seconds:
                record.embedding = None
                record.face_embedding = None
                record.clothing_embedding = None
                record.appearance_gallery.clear()
                record.face_gallery.clear()
                record.clothing_gallery.clear()

    def _acceptance_threshold(
        self,
        record: IdentityRecord,
        breakdown: MatchBreakdown,
        observation: _Observation,
        weights: MatchWeights,
    ) -> float:
        threshold = weights.match_threshold
        same_source = observation.source_id in record.source_ids or observation.source_id == record.primary_source_id
        same_class = observation.class_name == record.class_name
        time_gap = max(observation.timestamp - record.last_seen_at, 0.0)
        reentry_window = max(float(self.track_absence_seconds) * 3.0, 12.0)

        if same_source and same_class and not record.active:
            threshold -= 0.05
            if time_gap <= reentry_window:
                threshold -= 0.04
        if breakdown.appearance_score >= max(self.similarity_threshold - 0.12, 0.62):
            threshold -= 0.05
        elif breakdown.appearance_score >= max(self.similarity_threshold - 0.2, 0.54):
            threshold -= 0.03
        if breakdown.clothing_score >= 0.84:
            threshold -= 0.02
        if same_source and breakdown.location_score >= 0.78:
            threshold -= 0.01

        return max(0.44, min(threshold, weights.match_threshold))

    @staticmethod
    def _remember_embedding(gallery: list[list[float]], embedding: list[float], limit: int = 6) -> None:
        if not gallery:
            gallery.append(list(embedding))
            return
        similarity = max(cosine_similarity(embedding, current) for current in gallery)
        if similarity < 0.985:
            gallery.append(list(embedding))
        else:
            gallery[-1] = list(embedding)
        if len(gallery) > limit:
            del gallery[:-limit]

    def _weights(self) -> MatchWeights:
        if self.optimizer:
            return self.optimizer.weights
        threshold = max(0.35, min((self.similarity_threshold * 0.6) + 0.05, 0.75))
        return MatchWeights(match_threshold=threshold)

    def _record_optimization_sample(
        self,
        breakdown: MatchBreakdown,
        *,
        matched_existing: bool,
        created_new: bool,
        reacquired: bool,
    ) -> None:
        if not self.optimizer:
            return
        self.optimizer.record_sample(
            OptimizationSample(
                tracker_score=breakdown.tracker_score,
                appearance_score=breakdown.appearance_score,
                face_score=breakdown.face_score,
                clothing_score=breakdown.clothing_score,
                motion_score=breakdown.motion_score,
                location_score=breakdown.location_score,
                source_score=breakdown.source_score,
                class_score=breakdown.class_score,
                time_gap_penalty=breakdown.time_gap_penalty,
                matched_existing=matched_existing,
                created_new=created_new,
                reacquired=reacquired,
                class_consistent=breakdown.class_score >= 0.999,
                low_confidence=breakdown.confidence < 0.45,
            )
        )
