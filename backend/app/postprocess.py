from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field

from .schemas import ProcessingMode, SourcePipelineConfig


@dataclass(slots=True)
class StableObjectState:
    identity_id: str
    bbox: tuple[float, float, float, float]
    confidence: float
    label: str
    class_name: str
    semantic_label: str | None
    last_seen_at: float
    score_breakdown: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class OutputAssembly:
    objects: list[dict[str, object]]
    counts_by_class: dict[str, int]
    rendered_frame: object | None
    emitted: bool
    timing_ms: dict[str, float]


class StableOutputAssembler:
    def __init__(self) -> None:
        self._states: dict[str, StableObjectState] = {}
        self._next_output_at = 0.0

    def assemble(
        self,
        *,
        frame,
        objects: list[dict[str, object]],
        timestamp: float,
        pipeline: SourcePipelineConfig,
    ) -> OutputAssembly:
        started = time.perf_counter()
        alpha = 0.55 if pipeline.processing_mode == ProcessingMode.live_low_latency else 0.35
        hold_seconds = 0.9 if pipeline.processing_mode == ProcessingMode.live_low_latency else 2.8
        seen_ids: set[str] = set()

        for row in objects:
            identity_id = str(row["identity_id"])
            bbox = tuple(float(value) for value in row["bbox"])
            state = self._states.get(identity_id)
            if state is None:
                self._states[identity_id] = StableObjectState(
                    identity_id=identity_id,
                    bbox=bbox,
                    confidence=float(row["confidence"]),
                    label=str(row["label"]),
                    class_name=str(row["class_name"]),
                    semantic_label=row.get("semantic_label"),
                    last_seen_at=timestamp,
                    score_breakdown=dict(row.get("score_breakdown") or {}),
                )
            else:
                state.bbox = tuple(
                    ((1.0 - alpha) * current) + (alpha * new)
                    for current, new in zip(state.bbox, bbox)
                )
                state.confidence = ((1.0 - alpha) * state.confidence) + (alpha * float(row["confidence"]))
                if row.get("semantic_label") or not state.semantic_label:
                    state.semantic_label = row.get("semantic_label")
                state.label = str(row["label"])
                state.class_name = str(row["class_name"])
                state.last_seen_at = timestamp
                state.score_breakdown = dict(row.get("score_breakdown") or {})
            seen_ids.add(identity_id)

        stable_rows: list[dict[str, object]] = []
        counts: Counter[str] = Counter()
        for identity_id, state in list(self._states.items()):
            age = timestamp - state.last_seen_at
            if age > hold_seconds:
                del self._states[identity_id]
                continue
            interpolated = identity_id not in seen_ids
            confidence = max(state.confidence - (0.2 if interpolated else 0.0), 0.05)
            row = {
                "identity_id": identity_id,
                "label": state.label,
                "class_name": state.class_name,
                "semantic_label": state.semantic_label,
                "confidence": round(confidence, 4),
                "bbox": [int(round(value)) for value in state.bbox],
                "interpolated": interpolated,
                "score_breakdown": state.score_breakdown,
            }
            stable_rows.append(row)
            counts[state.class_name] += 1

        emitted = self._should_emit(pipeline.target_output_fps)
        rendered_frame = None
        if emitted:
            rendered_frame = frame.copy()
            self._draw_overlay(rendered_frame, stable_rows, pipeline)

        timing_ms = {"total_ms": round((time.perf_counter() - started) * 1000, 2)}
        return OutputAssembly(
            objects=stable_rows,
            counts_by_class=dict(counts),
            rendered_frame=rendered_frame,
            emitted=emitted,
            timing_ms=timing_ms,
        )

    def _should_emit(self, output_fps: int) -> bool:
        interval = 1.0 / max(output_fps, 1)
        now = time.perf_counter()
        if self._next_output_at == 0.0:
            self._next_output_at = now + interval
            return True
        if now + 0.002 < self._next_output_at:
            return False
        while self._next_output_at <= now:
            self._next_output_at += interval
        return True

    @staticmethod
    def _draw_overlay(frame, objects: list[dict[str, object]], pipeline: SourcePipelineConfig) -> None:
        import cv2

        for row in objects:
            x1, y1, x2, y2 = row["bbox"]
            label = str(row["label"])
            semantic_label = row.get("semantic_label") or row["class_name"]
            confidence = float(row["confidence"])
            suffix = " interp" if row.get("interpolated") else ""
            title = f"{label} | {semantic_label} {int(confidence * 100)}%{suffix}"
            if pipeline.enable_debug_overlays and row.get("score_breakdown"):
                score = row["score_breakdown"].get("confidence", confidence)
                title = f"{title} [{score:.2f}]"
            cv2.rectangle(frame, (x1, y1), (x2, y2), (62, 188, 255), 2)
            cv2.rectangle(frame, (x1, max(y1 - 24, 0)), (min(x2, x1 + 360), y1), (20, 28, 40), -1)
            cv2.putText(frame, title, (x1 + 6, max(y1 - 8, 14)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (240, 245, 250), 1)
