from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from .config import Settings
from .detector import YoloDetector
from .embeddings import AppearanceEncoder
from .events import EventEngine, EventType
from .evolution import EvolutionOptimizer
from .identity import IdentityRegistry
from .prediction import PredictionEngine
from .runtime import get_runtime_matrix, missing_video_pipeline_dependencies
from .schemas import SourceCreate, SourcePatch, SourcePipelineConfig, SourceRecord, merge_pipeline_config
from .video import SharedInferenceStack, VideoSourceWorker
from .vlm import MiniVisionAssistant


class SourceManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._sources: dict[str, SourceRecord] = {}
        self._workers: dict[str, VideoSourceWorker] = {}
        self.event_engine = EventEngine(settings.event_store_path, history_limit=settings.event_history_limit)
        self.prediction_engine = PredictionEngine(
            settings.prediction_history_path,
            enabled=settings.enable_prediction_engine,
            history_limit=max(settings.event_history_limit * 2, 4000),
        )
        self.evolution_optimizer = EvolutionOptimizer(
            settings.identity_weights_path,
            enabled=settings.enable_evolution_optimizer,
        )
        self.identity_registry = IdentityRegistry(
            similarity_threshold=settings.reid_similarity_threshold,
            memory_seconds=settings.reid_memory_seconds,
            track_absence_seconds=settings.track_absence_seconds,
            optimizer=self.evolution_optimizer,
        )
        self.inference = SharedInferenceStack(
            detector=YoloDetector(settings.detector_model, settings.detector_confidence),
            appearance_encoder=AppearanceEncoder(settings.clip_model_name),
            labeler=MiniVisionAssistant(
                model_name=settings.vlm_model_name,
                adapter_path=settings.vlm_adapter_path,
                enabled=settings.vlm_enabled,
            ),
        )
        self._load_sources()

    def create_source(self, payload: SourceCreate) -> dict[str, object]:
        source_id = f"src-{uuid.uuid4().hex[:8]}"
        record = SourceRecord(
            source_id=source_id,
            name=payload.name,
            source_type=payload.source_type,
            uri=payload.uri,
            camera_index=payload.camera_index,
            target_fps=payload.target_fps or self.settings.target_fps,
            enabled_classes=payload.enabled_classes,
            auto_start=payload.auto_start,
            pipeline=payload.pipeline or self._default_pipeline_config(),
        )
        with self._lock:
            self._sources[source_id] = record
            self._persist_sources()
        if record.auto_start:
            return self.start_source(source_id)
        return self.get_source_state(source_id)

    def update_source(self, source_id: str, payload: SourcePatch) -> dict[str, object]:
        with self._lock:
            record = self._require_source(source_id)
            update = record.model_dump()
            changes = payload.model_dump(exclude_none=True)
            pipeline_patch = changes.pop("pipeline", None)
            update.update(changes)
            if pipeline_patch is not None:
                merged_pipeline = merge_pipeline_config(record.pipeline, pipeline_patch)
                update["pipeline"] = merged_pipeline.model_dump()
            updated = SourceRecord(**update)
            self._sources[source_id] = updated
            self._persist_sources()
        if source_id in self._workers and self._workers[source_id].is_alive():
            self.stop_source(source_id)
            self.start_source(source_id)
        return self.get_source_state(source_id)

    def delete_source(self, source_id: str) -> None:
        self.stop_source(source_id)
        with self._lock:
            self._sources.pop(source_id, None)
            self._workers.pop(source_id, None)
            self._persist_sources()

    def list_sources(self) -> list[dict[str, object]]:
        with self._lock:
            source_ids = list(self._sources.keys())
        return [self.get_source_state(source_id) for source_id in source_ids]

    def get_source_state(self, source_id: str) -> dict[str, object]:
        with self._lock:
            record = self._require_source(source_id)
            worker = self._workers.get(source_id)
        state = record.model_dump()
        if worker:
            state.update(worker.public_state())
        else:
            state.update(self._idle_source_state(record))
        return state

    def start_source(self, source_id: str) -> dict[str, object]:
        missing = missing_video_pipeline_dependencies()
        if missing:
            raise RuntimeError(f"Video pipeline dependencies are missing: {', '.join(missing)}")
        with self._lock:
            record = self._require_source(source_id)
            worker = self._workers.get(source_id)
            if worker and worker.is_alive():
                return worker.public_state()
            worker = VideoSourceWorker(
                config=record,
                settings=self.settings,
                inference=self.inference,
                identity_registry=self.identity_registry,
                event_engine=self.event_engine,
                prediction_engine=self.prediction_engine,
            )
            self._workers[source_id] = worker
            worker.start()
        time.sleep(0.05)
        return self.get_source_state(source_id)

    def stop_source(self, source_id: str) -> dict[str, object]:
        with self._lock:
            worker = self._workers.pop(source_id, None)
        if worker:
            worker.stop()
            worker.join(timeout=5.0)
        lost_rows = self.identity_registry.deactivate_source(source_id)
        self._publish_lost_rows(source_id, lost_rows)
        return self.get_source_state(source_id)

    def dashboard_snapshot(self) -> dict[str, object]:
        sources = self.list_sources()
        summary = self.identity_registry.summary()
        active_sources = sum(1 for source in sources if source["status"] == "running")
        total_tracks = sum(len(source["objects"]) for source in sources)
        aggregate_input_fps = round(sum(source["pipeline_stats"]["input_fps"] for source in sources), 2) if sources else 0.0
        aggregate_processing_fps = round(sum(source["pipeline_stats"]["processing_fps"] for source in sources), 2) if sources else 0.0
        aggregate_output_fps = round(sum(source["pipeline_stats"]["output_fps"] for source in sources), 2) if sources else 0.0
        latency_values = [source["pipeline_stats"]["total_pipeline_latency_ms"] for source in sources if source["pipeline_stats"]["total_pipeline_latency_ms"] > 0]
        average_latency = round(sum(latency_values) / len(latency_values), 2) if latency_values else 0.0
        predictions = self.prediction_engine.predict_all()
        return {
            "app_name": self.settings.app_name,
            "generated_at": time.time(),
            "sources": sources,
            "identities": self.identity_registry.snapshot(),
            "summary": {
                **summary,
                "active_sources": active_sources,
                "configured_sources": len(sources),
                "tracked_objects": total_tracks,
                "input_fps": aggregate_input_fps,
                "processing_fps": aggregate_processing_fps,
                "output_fps": aggregate_output_fps,
                "average_latency_ms": average_latency,
            },
            "runtime": get_runtime_matrix(),
            "model_config": {
                "detector_model": self.settings.detector_model,
                "clip_model": self.settings.clip_model_name,
                "vlm_model": self.settings.vlm_model_name,
                "vlm_enabled": self.settings.vlm_enabled,
                "vlm_adapter_path": self.settings.vlm_adapter_path,
                "identity_weights": self.evolution_optimizer.snapshot(),
            },
            "predictions": predictions,
            "recent_events": self.event_engine.recent(50),
            "config_defaults": self.settings.default_pipeline_payload(),
        }

    def recent_events(self, limit: int = 50) -> list[dict[str, object]]:
        return self.event_engine.recent(limit)

    def predictions(self) -> dict[str, dict[str, object]]:
        return self.prediction_engine.predict_all()

    def preview_stream(self, source_id: str):
        with self._lock:
            worker = self._workers.get(source_id)
        if worker is None:
            raise KeyError(source_id)
        return worker.iter_preview_stream()

    def preview_frame(self, source_id: str) -> tuple[bytes, int]:
        with self._lock:
            worker = self._workers.get(source_id)
        if worker is None:
            raise KeyError(source_id)
        frame_bytes, revision = worker.latest_preview_bytes()
        if frame_bytes is None:
            raise RuntimeError("Preview not ready")
        return frame_bytes, revision

    def shutdown(self) -> None:
        with self._lock:
            source_ids = list(self._workers.keys())
        for source_id in source_ids:
            self.stop_source(source_id)

    def _publish_lost_rows(self, source_id: str, rows: list[dict[str, object]]) -> None:
        for row in rows:
            event = self.event_engine.publish(
                EventType.identity_lost,
                source_id=source_id,
                global_identity_id=str(row["global_id"]),
                local_track_id=str(row["tracker_id"]),
                class_name=str(row["class_name"]),
                label=str(row["label"]),
                confidence=float(row.get("confidence") or 0.0),
                metadata={},
            )
            self.prediction_engine.observe_event(event)
            leave_event = self.event_engine.publish(
                EventType.object_left_source,
                source_id=source_id,
                global_identity_id=str(row["global_id"]),
                local_track_id=str(row["tracker_id"]),
                class_name=str(row["class_name"]),
                label=str(row["label"]),
                confidence=float(row.get("confidence") or 0.0),
                metadata={},
            )
            self.prediction_engine.observe_event(leave_event)

    def _default_pipeline_config(self) -> SourcePipelineConfig:
        return SourcePipelineConfig(**self.settings.default_pipeline_payload())

    def _idle_source_state(self, record: SourceRecord) -> dict[str, object]:
        prediction = self.prediction_engine.predict_for_source(record.source_id)
        return {
            "status": "idle",
            "last_error": None,
            "preview_jpeg_base64": None,
            "last_frame_at": None,
            "fps": 0.0,
            "counts_by_class": {},
            "objects": [],
            "events": self.event_engine.by_source(record.source_id, limit=15),
            "pipeline_stats": {
                "capture_time_ms": 0.0,
                "preprocess_time_ms": 0.0,
                "detection_time_ms": 0.0,
                "tracking_time_ms": 0.0,
                "identity_time_ms": 0.0,
                "postprocess_time_ms": 0.0,
                "render_time_ms": 0.0,
                "total_pipeline_latency_ms": 0.0,
                "buffer_delay_seconds": 0.0,
                "configured_delay_seconds": record.pipeline.delay_seconds,
                "input_fps": 0.0,
                "processing_fps": 0.0,
                "output_fps": 0.0,
                "backend_fps": 0.0,
            },
            "buffered_frame_count": 0,
            "buffered_seconds": 0.0,
            "mode_status": "idle",
            "prediction": prediction,
        }

    def _require_source(self, source_id: str) -> SourceRecord:
        record = self._sources.get(source_id)
        if record is None:
            raise KeyError(source_id)
        return record

    def _persist_sources(self) -> None:
        rows = [record.model_dump() for record in self._sources.values()]
        self.settings.source_store_path.parent.mkdir(parents=True, exist_ok=True)
        self.settings.source_store_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")

    def _load_sources(self) -> None:
        path = self.settings.source_store_path
        if not path.exists():
            return
        rows = json.loads(path.read_text(encoding="utf-8"))
        with self._lock:
            self._sources = {row["source_id"]: self._coerce_source_record(row) for row in rows}
        for source in self._sources.values():
            if source.auto_start and not missing_video_pipeline_dependencies():
                self.start_source(source.source_id)

    def _coerce_source_record(self, row: dict[str, object]) -> SourceRecord:
        if "pipeline" not in row or not row["pipeline"]:
            row = dict(row)
            row["pipeline"] = self._default_pipeline_config().model_dump()
        return SourceRecord(**row)
