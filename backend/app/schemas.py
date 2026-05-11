from __future__ import annotations

from copy import deepcopy
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class SourceType(str, Enum):
    camera = "camera"
    rtsp = "rtsp"
    http = "http"
    file = "file"


class ProcessingMode(str, Enum):
    live_low_latency = "live_low_latency"
    delayed_intelligence = "delayed_intelligence"


class RoiConfig(BaseModel):
    enabled: bool = False
    x: float = Field(default=0.0, ge=0.0, le=1.0)
    y: float = Field(default=0.0, ge=0.0, le=1.0)
    width: float = Field(default=1.0, gt=0.0, le=1.0)
    height: float = Field(default=1.0, gt=0.0, le=1.0)


class RoiPatch(BaseModel):
    enabled: bool | None = None
    x: float | None = Field(default=None, ge=0.0, le=1.0)
    y: float | None = Field(default=None, ge=0.0, le=1.0)
    width: float | None = Field(default=None, gt=0.0, le=1.0)
    height: float | None = Field(default=None, gt=0.0, le=1.0)


class PreprocessConfig(BaseModel):
    enabled: bool = True
    inference_width: int = Field(default=960, ge=64, le=4096)
    inference_height: int = Field(default=540, ge=64, le=4096)
    denoise: bool = False
    normalize_lighting: bool = True
    compensate_motion_blur: bool = False
    frame_stride: int = Field(default=1, ge=1, le=16)
    roi: RoiConfig = Field(default_factory=RoiConfig)


class PreprocessPatch(BaseModel):
    enabled: bool | None = None
    inference_width: int | None = Field(default=None, ge=64, le=4096)
    inference_height: int | None = Field(default=None, ge=64, le=4096)
    denoise: bool | None = None
    normalize_lighting: bool | None = None
    compensate_motion_blur: bool | None = None
    frame_stride: int | None = Field(default=None, ge=1, le=16)
    roi: RoiPatch | None = None


class SourcePipelineConfig(BaseModel):
    processing_mode: ProcessingMode = ProcessingMode.live_low_latency
    delay_seconds: float = Field(default=6.0, ge=0.0, le=20.0)
    target_output_fps: int = Field(default=30, ge=1, le=60)
    max_buffer_seconds: float = Field(default=12.0, ge=1.0, le=60.0)
    detect_every_n_frames_live: int = Field(default=1, ge=1, le=120)
    detect_every_n_frames_delayed: int = Field(default=4, ge=1, le=240)
    enable_debug_overlays: bool = False
    preprocess: PreprocessConfig = Field(default_factory=PreprocessConfig)


class SourcePipelinePatch(BaseModel):
    processing_mode: ProcessingMode | None = None
    delay_seconds: float | None = Field(default=None, ge=0.0, le=20.0)
    target_output_fps: int | None = Field(default=None, ge=1, le=60)
    max_buffer_seconds: float | None = Field(default=None, ge=1.0, le=60.0)
    detect_every_n_frames_live: int | None = Field(default=None, ge=1, le=120)
    detect_every_n_frames_delayed: int | None = Field(default=None, ge=1, le=240)
    enable_debug_overlays: bool | None = None
    preprocess: PreprocessPatch | None = None


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def merge_pipeline_config(
    base: SourcePipelineConfig,
    patch: SourcePipelinePatch | SourcePipelineConfig | dict[str, Any],
) -> SourcePipelineConfig:
    base_dict = base.model_dump()
    if isinstance(patch, BaseModel):
        patch_dict = patch.model_dump(exclude_none=True)
    else:
        patch_dict = deepcopy(patch)
    return SourcePipelineConfig(**_deep_merge(base_dict, patch_dict))


class SourceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    source_type: SourceType
    uri: str | None = None
    camera_index: int | None = None
    target_fps: int | None = Field(default=None, ge=1, le=60)
    enabled_classes: list[str] = Field(default_factory=list)
    auto_start: bool = True
    pipeline: SourcePipelineConfig | None = None

    @model_validator(mode="after")
    def validate_source(self) -> "SourceCreate":
        if self.source_type == SourceType.camera and self.camera_index is None:
            raise ValueError("camera_index is required for camera sources")
        if self.source_type != SourceType.camera and not self.uri:
            raise ValueError("uri is required for non-camera sources")
        return self


class SourcePatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    target_fps: int | None = Field(default=None, ge=1, le=60)
    enabled_classes: list[str] | None = None
    auto_start: bool | None = None
    pipeline: SourcePipelinePatch | None = None


class SourceRecord(BaseModel):
    source_id: str
    name: str
    source_type: SourceType
    uri: str | None = None
    camera_index: int | None = None
    target_fps: int
    enabled_classes: list[str] = Field(default_factory=list)
    auto_start: bool = True
    pipeline: SourcePipelineConfig = Field(default_factory=SourcePipelineConfig)


class ApiEnvelope(BaseModel):
    ok: bool = True
    payload: dict[str, Any]
