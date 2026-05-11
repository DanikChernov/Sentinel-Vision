from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


BASE_DIR = Path(__file__).resolve().parents[2]


def _load_file_config() -> dict[str, Any]:
    raw_path = os.getenv("SENTINEL_CONFIG_PATH")
    candidates = [Path(raw_path)] if raw_path else [
        BASE_DIR / "config" / "sentinel.json",
        BASE_DIR / "config" / "sentinel.yml",
        BASE_DIR / "config" / "sentinel.yaml",
    ]
    for path in candidates:
        if not path.exists():
            continue
        if path.suffix.lower() == ".json":
            return json.loads(path.read_text(encoding="utf-8"))
        if path.suffix.lower() in {".yml", ".yaml"}:
            try:
                import yaml
            except ImportError:
                return {}
            return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {}


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _resolve(
    file_config: dict[str, Any],
    key: str,
    env_name: str,
    default: Any,
    parser: Callable[[Any], Any] | None = None,
) -> Any:
    if env_name in os.environ:
        value: Any = os.environ[env_name]
    else:
        value = file_config.get(key, default)
    if parser is None:
        return value
    return parser(value)


def _path_parser(value: Any) -> Path:
    return Path(str(value))


@dataclass(slots=True)
class Settings:
    app_name: str
    host: str
    port: int
    frontend_dir: Path
    data_dir: Path
    source_store_path: Path
    event_store_path: Path
    prediction_history_path: Path
    identity_weights_path: Path
    detector_model: str
    detector_confidence: float
    target_fps: int
    max_frame_width: int
    preview_jpeg_quality: int
    reid_similarity_threshold: float
    reid_memory_seconds: int
    track_absence_seconds: int
    appearance_refresh_seconds: float
    clip_model_name: str
    vlm_model_name: str
    vlm_adapter_path: str | None
    vlm_enabled: bool
    default_processing_mode: str
    default_delay_seconds: float
    default_target_output_fps: int
    default_max_buffer_seconds: float
    default_detect_every_n_frames_live: int
    default_detect_every_n_frames_delayed: int
    inference_width: int
    inference_height: int
    enable_preprocessing: bool
    enable_evolution_optimizer: bool
    enable_prediction_engine: bool
    enable_debug_overlays: bool
    event_history_limit: int
    metrics_window_size: int

    @classmethod
    def from_env(cls) -> "Settings":
        file_config = _load_file_config()
        data_dir = _resolve(
            file_config,
            "data_dir",
            "SENTINEL_DATA_DIR",
            BASE_DIR / "data" / "runtime",
            parser=_path_parser,
        )
        frontend_dir = _resolve(
            file_config,
            "frontend_dir",
            "SENTINEL_FRONTEND_DIR",
            BASE_DIR / "frontend",
            parser=_path_parser,
        )
        return cls(
            app_name=_resolve(file_config, "app_name", "SENTINEL_APP_NAME", "Sentinel Vision Console", str),
            host=_resolve(file_config, "host", "SENTINEL_HOST", "127.0.0.1", str),
            port=_resolve(file_config, "port", "SENTINEL_PORT", 8000, int),
            frontend_dir=frontend_dir,
            data_dir=data_dir,
            source_store_path=data_dir / "sources.json",
            event_store_path=data_dir / "events.json",
            prediction_history_path=data_dir / "prediction_history.json",
            identity_weights_path=BASE_DIR / "data" / "identity_weights.json",
            detector_model=_resolve(file_config, "detector_model", "SENTINEL_DETECTOR_MODEL", "yolov8n.pt", str),
            detector_confidence=_resolve(
                file_config,
                "detector_confidence",
                "SENTINEL_DETECTOR_CONFIDENCE",
                0.35,
                float,
            ),
            target_fps=_resolve(file_config, "target_fps", "SENTINEL_TARGET_FPS", 4, int),
            max_frame_width=_resolve(file_config, "max_frame_width", "SENTINEL_MAX_FRAME_WIDTH", 1280, int),
            preview_jpeg_quality=_resolve(
                file_config,
                "preview_jpeg_quality",
                "SENTINEL_PREVIEW_JPEG_QUALITY",
                82,
                int,
            ),
            reid_similarity_threshold=_resolve(
                file_config,
                "reid_similarity_threshold",
                "SENTINEL_REID_SIMILARITY",
                0.84,
                float,
            ),
            reid_memory_seconds=_resolve(
                file_config,
                "reid_memory_seconds",
                "SENTINEL_REID_MEMORY_SECONDS",
                120,
                int,
            ),
            track_absence_seconds=_resolve(
                file_config,
                "track_absence_seconds",
                "SENTINEL_TRACK_ABSENCE_SECONDS",
                8,
                int,
            ),
            appearance_refresh_seconds=_resolve(
                file_config,
                "appearance_refresh_seconds",
                "SENTINEL_APPEARANCE_REFRESH_SECONDS",
                1.0,
                float,
            ),
            clip_model_name=_resolve(
                file_config,
                "clip_model_name",
                "SENTINEL_CLIP_MODEL",
                "openai/clip-vit-base-patch32",
                str,
            ),
            vlm_model_name=_resolve(
                file_config,
                "vlm_model_name",
                "SENTINEL_VLM_MODEL",
                "Qwen/Qwen2-VL-2B-Instruct",
                str,
            ),
            vlm_adapter_path=_resolve(
                file_config,
                "vlm_adapter_path",
                "SENTINEL_VLM_ADAPTER_PATH",
                None,
                lambda value: str(value) if value is not None else None,
            ),
            vlm_enabled=_env_bool("SENTINEL_VLM_ENABLED", bool(file_config.get("vlm_enabled", False))),
            default_processing_mode=_resolve(
                file_config,
                "default_processing_mode",
                "SENTINEL_DEFAULT_PROCESSING_MODE",
                "live_low_latency",
                str,
            ),
            default_delay_seconds=_resolve(
                file_config,
                "default_delay_seconds",
                "SENTINEL_DEFAULT_DELAY_SECONDS",
                6.0,
                float,
            ),
            default_target_output_fps=_resolve(
                file_config,
                "target_output_fps",
                "SENTINEL_TARGET_OUTPUT_FPS",
                30,
                int,
            ),
            default_max_buffer_seconds=_resolve(
                file_config,
                "max_buffer_seconds",
                "SENTINEL_MAX_BUFFER_SECONDS",
                12.0,
                float,
            ),
            default_detect_every_n_frames_live=_resolve(
                file_config,
                "detect_every_n_frames_live",
                "SENTINEL_DETECT_EVERY_N_FRAMES_LIVE",
                1,
                int,
            ),
            default_detect_every_n_frames_delayed=_resolve(
                file_config,
                "detect_every_n_frames_delayed",
                "SENTINEL_DETECT_EVERY_N_FRAMES_DELAYED",
                4,
                int,
            ),
            inference_width=_resolve(
                file_config,
                "inference_width",
                "SENTINEL_INFERENCE_WIDTH",
                960,
                int,
            ),
            inference_height=_resolve(
                file_config,
                "inference_height",
                "SENTINEL_INFERENCE_HEIGHT",
                540,
                int,
            ),
            enable_preprocessing=_env_bool(
                "SENTINEL_ENABLE_PREPROCESSING",
                bool(file_config.get("enable_preprocessing", True)),
            ),
            enable_evolution_optimizer=_env_bool(
                "SENTINEL_ENABLE_EVOLUTION_OPTIMIZER",
                bool(file_config.get("enable_evolution_optimizer", True)),
            ),
            enable_prediction_engine=_env_bool(
                "SENTINEL_ENABLE_PREDICTION_ENGINE",
                bool(file_config.get("enable_prediction_engine", True)),
            ),
            enable_debug_overlays=_env_bool(
                "SENTINEL_ENABLE_DEBUG_OVERLAYS",
                bool(file_config.get("enable_debug_overlays", False)),
            ),
            event_history_limit=_resolve(
                file_config,
                "event_history_limit",
                "SENTINEL_EVENT_HISTORY_LIMIT",
                2000,
                int,
            ),
            metrics_window_size=_resolve(
                file_config,
                "metrics_window_size",
                "SENTINEL_METRICS_WINDOW_SIZE",
                180,
                int,
            ),
        )

    def default_pipeline_payload(self) -> dict[str, Any]:
        return {
            "processing_mode": self.default_processing_mode,
            "delay_seconds": self.default_delay_seconds,
            "target_output_fps": self.default_target_output_fps,
            "max_buffer_seconds": self.default_max_buffer_seconds,
            "detect_every_n_frames_live": self.default_detect_every_n_frames_live,
            "detect_every_n_frames_delayed": self.default_detect_every_n_frames_delayed,
            "enable_debug_overlays": self.enable_debug_overlays,
            "preprocess": {
                "enabled": self.enable_preprocessing,
                "inference_width": self.inference_width,
                "inference_height": self.inference_height,
                "denoise": False,
                "normalize_lighting": True,
                "compensate_motion_blur": False,
                "frame_stride": 1,
                "roi": {
                    "enabled": False,
                    "x": 0.0,
                    "y": 0.0,
                    "width": 1.0,
                    "height": 1.0,
                },
            },
        }


settings = Settings.from_env()
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.identity_weights_path.parent.mkdir(parents=True, exist_ok=True)
