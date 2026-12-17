from __future__ import annotations

import base64
import time
import threading
from collections import Counter, deque
from dataclasses import dataclass

from .config import Settings
from .detector import YoloDetector
from .embeddings import AppearanceEncoder
from .events import EventEngine, EventType
from .identity import IdentityRegistry
from .pipeline import FramePacket, PerformanceTracker, RollingFrameBuffer
from .postprocess import StableOutputAssembler
from .prediction import PredictionEngine
from .preprocess import FramePreprocessor
from .schemas import ProcessingMode, SourceRecord, SourceType
from .tracker import ObjectTracker
from .vlm import MiniVisionAssistant


@dataclass(slots=True)
class SharedInferenceStack:
    detector: YoloDetector
    appearance_encoder: AppearanceEncoder
    labeler: MiniVisionAssistant


class VideoSourceWorker(threading.Thread):
    def __init__(
        self,
        *,
        config: SourceRecord,
        settings: Settings,
        inference: SharedInferenceStack,
        identity_registry: IdentityRegistry,
        event_engine: EventEngine,
        prediction_engine: PredictionEngine,
    ) -> None:
        super().__init__(name=f"source-{config.source_id}", daemon=True)
        self.config = config
        self.settings = settings
        self.inference = inference
        self.identity_registry = identity_registry
        self.event_engine = event_engine
        self.prediction_engine = prediction_engine
        self.tracker = ObjectTracker(use_appearance=True)
        self.preprocessor = FramePreprocessor()
        self.postprocessor = StableOutputAssembler()
        self.frame_buffer = RollingFrameBuffer(max_seconds=max(config.pipeline.max_buffer_seconds, 1.0))
        self.performance = PerformanceTracker(window_size=settings.metrics_window_size)
        self.stop_event = threading.Event()
        self.state_lock = threading.Lock()
        self.status = "idle"
        self.last_error: str | None = None
        self.preview_jpeg_base64: str | None = None
        self.preview_jpeg_bytes: bytes | None = None
        self.last_frame_at: float | None = None
        self.recent_objects: list[dict[str, object]] = []
        self.recent_events: deque[dict[str, object]] = deque(maxlen=40)
        self.fps: float = 0.0
        self.counts_by_class: Counter[str] = Counter()
        self.frame_index = 0
        self.mode_status = "idle"
        self.pipeline_stats = {
            "capture_time_ms": 0.0,
            "preprocess_time_ms": 0.0,
            "detection_time_ms": 0.0,
            "tracking_time_ms": 0.0,
            "identity_time_ms": 0.0,
            "postprocess_time_ms": 0.0,
            "render_time_ms": 0.0,
            "total_pipeline_latency_ms": 0.0,
            "buffer_delay_seconds": 0.0,
            "configured_delay_seconds": self.config.pipeline.delay_seconds,
            "input_fps": 0.0,
            "processing_fps": 0.0,
            "output_fps": 0.0,
            "backend_fps": 0.0,
        }
        self._last_embedding_refresh: dict[str, float] = {}
        self._last_track_centers: dict[str, tuple[float, float, float]] = {}
        self._prediction_snapshot = prediction_engine.predict_for_source(config.source_id)
        self._preview_condition = threading.Condition()
        self._preview_revision = 0

    def run(self) -> None:
        try:
            self._run_loop()
        except Exception as exc:
            with self.state_lock:
                self.status = "error"
                self.last_error = str(exc)
        finally:
            self.identity_registry.cleanup_source_trackers(self.config.source_id, set(), time.time())

    def stop(self) -> None:
        self.stop_event.set()
        with self._preview_condition:
            self._preview_condition.notify_all()

    def public_state(self) -> dict[str, object]:
        with self.state_lock:
            return {
                "source_id": self.config.source_id,
                "name": self.config.name,
                "source_type": self.config.source_type.value,
                "target_fps": self.config.target_fps,
                "enabled_classes": list(self.config.enabled_classes),
                "status": self.status,
                "last_error": self.last_error,
                "preview_jpeg_base64": self.preview_jpeg_base64,
                "preview_revision": self._preview_revision,
                "last_frame_at": self.last_frame_at,
                "fps": round(self.fps, 2),
                "counts_by_class": dict(self.counts_by_class),
                "objects": list(self.recent_objects),
                "events": list(self.recent_events),
                "uri": self.config.uri,
                "camera_index": self.config.camera_index,
                "auto_start": self.config.auto_start,
                "buffered_frame_count": self.frame_buffer.depth(),
                "buffered_seconds": round(self.frame_buffer.buffered_seconds(), 2),
                "mode_status": self.mode_status,
                "pipeline_stats": dict(self.pipeline_stats),
                "prediction": dict(self._prediction_snapshot),
            }

    def latest_preview_bytes(self) -> tuple[bytes | None, int]:
        with self.state_lock:
            return self.preview_jpeg_bytes, self._preview_revision

    def iter_preview_stream(self):
        boundary = b"--frame\r\nContent-Type: image/jpeg\r\n"
        last_revision = -1
        while not self.stop_event.is_set():
            with self._preview_condition:
                self._preview_condition.wait_for(
                    lambda: self._preview_revision != last_revision or self.stop_event.is_set(),
                    timeout=1.0,
                )
                frame_bytes = self.preview_jpeg_bytes
                revision = self._preview_revision
            if frame_bytes is None:
                continue
            last_revision = revision
            yield boundary + f"Content-Length: {len(frame_bytes)}\r\n\r\n".encode("ascii") + frame_bytes + b"\r\n"

    def _run_loop(self) -> None:
        import cv2

        from .capture import open_capture

        capture_target = self._resolve_capture_target()
        capture = open_capture(capture_target, cv2)
        if not capture.isOpened():
            capture.release()
            raise RuntimeError(f"Unable to open source {self.config.name}; check camera index, permissions and other applications")
        try:
            frame_interval = 1.0 / max(self.config.target_fps, 1)
            with self.state_lock:
                self.status = "running"
                self.mode_status = "starting"
                self.last_error = None

            while not self.stop_event.is_set():
                loop_started = time.perf_counter()
                capture_started = time.perf_counter()
                ok, frame = capture.read()
                capture_ms = (time.perf_counter() - capture_started) * 1000
                self.performance.record_duration("capture", capture_ms)
                if not ok:
                    with self.state_lock:
                        self.status = "reconnecting"
                        self.mode_status = "reconnecting"
                        self.last_error = "Frame read failed; retrying"
                    time.sleep(1.0)
                    capture.release()
                    capture = open_capture(capture_target, cv2)
                    continue

                captured_at = time.time()
                self.performance.record_timestamp("input", captured_at)
                frame = self._resize_frame(frame)
                packet = FramePacket(
                    source_id=self.config.source_id,
                    frame_index=self.frame_index,
                    captured_at=captured_at,
                    frame=frame,
                )
                self.frame_buffer.set_max_seconds(max(self.config.pipeline.max_buffer_seconds, self.config.pipeline.delay_seconds + 1.0))
                self.frame_buffer.append(packet)

                process_packet = self._select_packet(packet, captured_at)
                if process_packet is None:
                    stats = self.performance.snapshot(
                        total_latency_ms=0.0,
                        buffer_delay_seconds=self.frame_buffer.buffered_seconds(),
                        configured_delay_seconds=self.config.pipeline.delay_seconds,
                    )
                    with self.state_lock:
                        self.status = "buffering"
                        self.mode_status = "buffering_delay"
                        self.last_error = None
                        self.last_frame_at = captured_at
                        self.pipeline_stats = stats
                        self.fps = stats["output_fps"]
                    self._pace_loop(loop_started, frame_interval)
                    self.frame_index += 1
                    continue

                with self.state_lock:
                    self.status = "running"
                    self.mode_status = (
                        "running_live" if self.config.pipeline.processing_mode == ProcessingMode.live_low_latency else "running_delayed"
                    )

                preprocess_started = time.perf_counter()
                preprocess_result = self.preprocessor.process(
                    process_packet.frame,
                    self.config.pipeline.preprocess,
                    process_packet.frame_index,
                )
                self.performance.record_duration("preprocess", (time.perf_counter() - preprocess_started) * 1000)

                detection_started = time.perf_counter()
                detections = []
                if self._should_run_detector(process_packet.frame_index, preprocess_result.transform.should_skip_inference):
                    detections = self.inference.detector.detect(
                        preprocess_result.frame,
                        allowed_classes=set(self.config.enabled_classes) if self.config.enabled_classes else None,
                    )
                self.performance.record_duration("detection", (time.perf_counter() - detection_started) * 1000)

                tracking_started = time.perf_counter()
                tracks = self.tracker.update(preprocess_result.frame, detections)
                self.performance.record_duration("tracking", (time.perf_counter() - tracking_started) * 1000)

                identity_started = time.perf_counter()
                objects, active_trackers = self._resolve_tracks(
                    frame=process_packet.frame,
                    preprocess_result=preprocess_result,
                    tracks=tracks,
                    timestamp=process_packet.captured_at,
                )
                lost_rows = self.identity_registry.cleanup_source_trackers(self.config.source_id, active_trackers, process_packet.captured_at)
                self._publish_lost_rows(lost_rows, timestamp=process_packet.captured_at)
                self.performance.record_duration("identity", (time.perf_counter() - identity_started) * 1000)

                postprocess_started = time.perf_counter()
                assembly = self.postprocessor.assemble(
                    frame=process_packet.frame,
                    objects=objects,
                    timestamp=process_packet.captured_at,
                    pipeline=self.config.pipeline,
                )
                self.performance.record_duration("postprocess", (time.perf_counter() - postprocess_started) * 1000)

                render_started = time.perf_counter()
                if assembly.rendered_frame is not None:
                    preview, preview_bytes = self._encode_preview(assembly.rendered_frame)
                    self.performance.record_timestamp("output", time.time())
                else:
                    preview = None
                    preview_bytes = None
                render_ms = (time.perf_counter() - render_started) * 1000
                self.performance.record_duration("render", render_ms)
                self.performance.record_timestamp("processing", time.time())

                latency_ms = (time.time() - process_packet.captured_at) * 1000
                stats = self.performance.snapshot(
                    total_latency_ms=latency_ms,
                    buffer_delay_seconds=max(latency_ms / 1000.0, 0.0),
                    configured_delay_seconds=self.config.pipeline.delay_seconds,
                )

                if preview is not None and preview_bytes is not None:
                    self._publish_preview(preview, preview_bytes)
                with self.state_lock:
                    self.status = "running"
                    self.last_error = None
                    self.last_frame_at = process_packet.captured_at
                    self.recent_objects = assembly.objects
                    self.counts_by_class = Counter(assembly.counts_by_class)
                    self.pipeline_stats = stats
                    self.fps = stats["output_fps"] or stats["processing_fps"]

                self._pace_loop(loop_started, frame_interval)
                self.frame_index += 1

        finally:
            capture.release()
        with self.state_lock:
            self.status = "stopped"
            self.mode_status = "stopped"

    def _resolve_tracks(self, *, frame, preprocess_result, tracks, timestamp: float) -> tuple[list[dict[str, object]], set[str]]:
        objects: list[dict[str, object]] = []
        active_trackers: set[str] = set()

        for track in tracks:
            active_trackers.add(track.tracker_id)
            mapped_bbox = preprocess_result.transform.map_bbox_to_original((track.x1, track.y1, track.x2, track.y2))
            crop = self._crop(frame, *mapped_bbox)
            appearance_embedding = None
            clothing_embedding = None
            last_refresh = self._last_embedding_refresh.get(track.tracker_id, 0.0)
            if crop is not None and timestamp - last_refresh >= self.settings.appearance_refresh_seconds:
                appearance_embedding = self.inference.appearance_encoder.encode(crop)
                clothing_embedding = self._encode_clothing_embedding(crop)
                self._last_embedding_refresh[track.tracker_id] = timestamp
            motion_vector = self._motion_vector(track.tracker_id, mapped_bbox, timestamp)
            match = self.identity_registry.register_observation(
                source_id=self.config.source_id,
                tracker_id=track.tracker_id,
                class_name=track.class_name,
                timestamp=timestamp,
                embedding=appearance_embedding,
                bbox=mapped_bbox,
                clothing_embedding=clothing_embedding,
                motion_vector=motion_vector,
            )
            semantic_label = match.semantic_label
            if crop is not None and self.inference.labeler.enabled and self._should_run_labeler(match, track.tracker_id):
                label_info = self.inference.labeler.describe_crop(crop, track.class_name)
                if label_info and isinstance(label_info.get("label"), str):
                    previous_label, changed = self.identity_registry.annotate_identity(
                        match.global_id,
                        label_info["label"],
                        notes=str(label_info),
                    )
                    semantic_label = label_info["label"].strip()
                    if changed:
                        self._publish_event(
                            EventType.label_changed,
                            source_id=self.config.source_id,
                            global_identity_id=match.global_id,
                            local_track_id=track.tracker_id,
                            class_name=track.class_name,
                            label=semantic_label,
                            confidence=match.confidence,
                            metadata={"previous_label": previous_label},
                            timestamp=timestamp,
                        )

            combined_confidence = max(float(track.confidence), float(match.confidence))
            row = {
                "identity_id": match.global_id,
                "label": match.label,
                "class_name": track.class_name,
                "semantic_label": semantic_label,
                "tracker_id": track.tracker_id,
                "confidence": round(combined_confidence, 4),
                "detector_confidence": round(float(track.confidence), 4),
                "match_confidence": round(match.confidence, 4),
                "reacquired": match.reacquired,
                "similarity": round(match.similarity, 4),
                "bbox": list(mapped_bbox),
                "score_breakdown": match.score_breakdown,
            }
            objects.append(row)

            if match.new_identity_created:
                self._publish_event(
                    EventType.identity_seen,
                    source_id=self.config.source_id,
                    global_identity_id=match.global_id,
                    local_track_id=track.tracker_id,
                    class_name=track.class_name,
                    label=match.label,
                    confidence=match.confidence,
                    metadata={"mode": self.config.pipeline.processing_mode.value},
                    timestamp=timestamp,
                )
                self._publish_event(
                    EventType.object_entered_source,
                    source_id=self.config.source_id,
                    global_identity_id=match.global_id,
                    local_track_id=track.tracker_id,
                    class_name=track.class_name,
                    label=match.label,
                    confidence=match.confidence,
                    metadata={},
                    timestamp=timestamp,
                )
            elif match.reacquired:
                self._publish_event(
                    EventType.identity_reidentified,
                    source_id=self.config.source_id,
                    global_identity_id=match.global_id,
                    local_track_id=track.tracker_id,
                    class_name=track.class_name,
                    label=match.label,
                    confidence=match.confidence,
                    metadata={"score_breakdown": match.score_breakdown},
                    timestamp=timestamp,
                )

            if match.confidence < 0.45:
                self._publish_event(
                    EventType.low_confidence_identity_match,
                    source_id=self.config.source_id,
                    global_identity_id=match.global_id,
                    local_track_id=track.tracker_id,
                    class_name=track.class_name,
                    label=match.label,
                    confidence=match.confidence,
                    metadata={"score_breakdown": match.score_breakdown},
                    timestamp=timestamp,
                )

        return objects, active_trackers

    def _publish_lost_rows(self, rows: list[dict[str, object]], *, timestamp: float) -> None:
        for row in rows:
            self._publish_event(
                EventType.identity_lost,
                source_id=self.config.source_id,
                global_identity_id=str(row["global_id"]),
                local_track_id=str(row["tracker_id"]),
                class_name=str(row["class_name"]),
                label=str(row["label"]),
                confidence=float(row.get("confidence") or 0.0),
                metadata={},
                timestamp=timestamp,
            )
            self._publish_event(
                EventType.object_left_source,
                source_id=self.config.source_id,
                global_identity_id=str(row["global_id"]),
                local_track_id=str(row["tracker_id"]),
                class_name=str(row["class_name"]),
                label=str(row["label"]),
                confidence=float(row.get("confidence") or 0.0),
                metadata={},
                timestamp=timestamp,
            )

    def _publish_event(
        self,
        event_type: EventType,
        *,
        source_id: str,
        global_identity_id: str | None,
        local_track_id: str | None,
        class_name: str | None,
        label: str | None,
        confidence: float | None,
        metadata: dict[str, object],
        timestamp: float,
    ) -> None:
        event = self.event_engine.publish(
            event_type,
            source_id=source_id,
            global_identity_id=global_identity_id,
            local_track_id=local_track_id,
            class_name=class_name,
            label=label,
            confidence=confidence,
            metadata=metadata,
            timestamp=timestamp,
        )
        self.recent_events.appendleft(event)
        prediction = self.prediction_engine.observe_event(event)
        if prediction:
            self._prediction_snapshot = prediction
            if event_type in {
                EventType.identity_seen,
                EventType.identity_reidentified,
                EventType.object_entered_source,
            }:
                outcome_type = EventType.prediction_missed if prediction["unusual_activity_flag"] else EventType.prediction_matched
                self.recent_events.appendleft(
                    self.event_engine.publish(
                        outcome_type,
                        source_id=source_id,
                        global_identity_id=global_identity_id,
                        local_track_id=local_track_id,
                        class_name=class_name,
                        label=label,
                        confidence=prediction["confidence"],
                        metadata={"prediction": prediction},
                        timestamp=timestamp,
                    )
                )
                if prediction["unusual_activity_flag"]:
                    self.recent_events.appendleft(
                        self.event_engine.publish(
                            EventType.unusual_activity,
                            source_id=source_id,
                            global_identity_id=global_identity_id,
                            local_track_id=local_track_id,
                            class_name=class_name,
                            label=label,
                            confidence=prediction["confidence"],
                            metadata={"prediction": prediction},
                            timestamp=timestamp,
                        )
                    )

    def _motion_vector(self, tracker_id: str, bbox: tuple[int, int, int, int], timestamp: float) -> tuple[float, float] | None:
        center_x = (bbox[0] + bbox[2]) / 2.0
        center_y = (bbox[1] + bbox[3]) / 2.0
        previous = self._last_track_centers.get(tracker_id)
        self._last_track_centers[tracker_id] = (center_x, center_y, timestamp)
        if previous is None:
            return None
        elapsed = max(timestamp - previous[2], 0.001)
        return ((center_x - previous[0]) / elapsed, (center_y - previous[1]) / elapsed)

    def _should_run_detector(self, frame_index: int, skip_from_preprocess: bool) -> bool:
        if skip_from_preprocess:
            return False
        detect_every = (
            self.config.pipeline.detect_every_n_frames_live
            if self.config.pipeline.processing_mode == ProcessingMode.live_low_latency
            else self.config.pipeline.detect_every_n_frames_delayed
        )
        return frame_index % max(detect_every, 1) == 0

    def _should_run_labeler(self, match, tracker_id: str) -> bool:
        if match.new_identity_created or match.reacquired:
            return True
        detect_every = (
            self.config.pipeline.detect_every_n_frames_live
            if self.config.pipeline.processing_mode == ProcessingMode.live_low_latency
            else self.config.pipeline.detect_every_n_frames_delayed
        )
        return (self.frame_index + len(tracker_id)) % max(detect_every * 3, 6) == 0

    def _select_packet(self, packet: FramePacket, now: float) -> FramePacket | None:
        if self.config.pipeline.processing_mode == ProcessingMode.live_low_latency:
            return packet
        return self.frame_buffer.pop_ready_frame(now, self.config.pipeline.delay_seconds)

    def _resolve_capture_target(self):
        if self.config.source_type == SourceType.camera:
            return int(self.config.camera_index or 0)
        return self.config.uri

    def _resize_frame(self, frame):
        import cv2

        height, width = frame.shape[:2]
        if width <= self.settings.max_frame_width:
            return frame
        scale = self.settings.max_frame_width / width
        resized = cv2.resize(frame, (int(width * scale), int(height * scale)))
        return resized

    @staticmethod
    def _crop(frame, x1: int, y1: int, x2: int, y2: int):
        height, width = frame.shape[:2]
        x1 = max(0, min(x1, width))
        x2 = max(0, min(x2, width))
        y1 = max(0, min(y1, height))
        y2 = max(0, min(y2, height))
        if x2 <= x1 or y2 <= y1:
            return None
        return frame[y1:y2, x1:x2].copy()

    def _encode_preview(self, frame) -> tuple[str | None, bytes | None]:
        import cv2

        success, buffer = cv2.imencode(
            ".jpg",
            frame,
            [int(cv2.IMWRITE_JPEG_QUALITY), self.settings.preview_jpeg_quality],
        )
        if not success:
            return None, None
        frame_bytes = buffer.tobytes()
        return base64.b64encode(frame_bytes).decode("ascii"), frame_bytes

    def _publish_preview(self, preview_base64: str, preview_bytes: bytes) -> None:
        with self.state_lock:
            self.preview_jpeg_base64 = preview_base64
            self.preview_jpeg_bytes = preview_bytes
        with self._preview_condition:
            self._preview_revision += 1
            self._preview_condition.notify_all()

    @staticmethod
    def _encode_clothing_embedding(crop) -> list[float] | None:
        if crop is None:
            return None
        import cv2
        import numpy as np

        resized = cv2.resize(crop, (12, 12))
        hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
        histogram = []
        for channel in range(3):
            values, _ = np.histogram(hsv[:, :, channel], bins=6, range=(0, 255), density=True)
            histogram.extend(values.tolist())
        return histogram

    def _pace_loop(self, loop_started: float, frame_interval: float) -> None:
        sleep_for = max(frame_interval - (time.perf_counter() - loop_started), 0.0)
        if sleep_for > 0:
            time.sleep(sleep_for)
