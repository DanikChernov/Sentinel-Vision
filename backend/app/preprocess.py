from __future__ import annotations

import time
from dataclasses import dataclass

from .schemas import PreprocessConfig


@dataclass(slots=True)
class FrameTransform:
    original_width: int
    original_height: int
    crop_offset_x: int
    crop_offset_y: int
    crop_width: int
    crop_height: int
    scale: float
    pad_x: int
    pad_y: int
    processed_width: int
    processed_height: int
    should_skip_inference: bool

    def map_bbox_to_original(self, bbox: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        x1, y1, x2, y2 = bbox
        scaled_x1 = max((x1 - self.pad_x) / self.scale, 0.0)
        scaled_y1 = max((y1 - self.pad_y) / self.scale, 0.0)
        scaled_x2 = max((x2 - self.pad_x) / self.scale, 0.0)
        scaled_y2 = max((y2 - self.pad_y) / self.scale, 0.0)
        mapped = (
            int(round(self.crop_offset_x + min(scaled_x1, self.crop_width))),
            int(round(self.crop_offset_y + min(scaled_y1, self.crop_height))),
            int(round(self.crop_offset_x + min(scaled_x2, self.crop_width))),
            int(round(self.crop_offset_y + min(scaled_y2, self.crop_height))),
        )
        return mapped


@dataclass(slots=True)
class PreprocessResult:
    frame: object
    transform: FrameTransform
    timing_ms: dict[str, float]


class FramePreprocessor:
    def process(self, frame, config: PreprocessConfig, frame_index: int) -> PreprocessResult:
        import cv2
        import numpy as np

        timings: dict[str, float] = {}
        started = time.perf_counter()
        original_height, original_width = frame.shape[:2]
        working = frame
        crop_offset_x = 0
        crop_offset_y = 0

        if config.enabled and config.roi.enabled:
            roi_started = time.perf_counter()
            crop_offset_x = int(config.roi.x * original_width)
            crop_offset_y = int(config.roi.y * original_height)
            crop_width = max(1, int(config.roi.width * original_width))
            crop_height = max(1, int(config.roi.height * original_height))
            working = frame[crop_offset_y : crop_offset_y + crop_height, crop_offset_x : crop_offset_x + crop_width].copy()
            timings["roi_ms"] = round((time.perf_counter() - roi_started) * 1000, 2)
        else:
            crop_width = original_width
            crop_height = original_height

        if config.enabled and config.denoise:
            denoise_started = time.perf_counter()
            working = cv2.fastNlMeansDenoisingColored(working, None, 3, 3, 7, 21)
            timings["denoise_ms"] = round((time.perf_counter() - denoise_started) * 1000, 2)

        if config.enabled and config.normalize_lighting:
            normalize_started = time.perf_counter()
            yuv = cv2.cvtColor(working, cv2.COLOR_BGR2YCrCb)
            y_channel, cr_channel, cb_channel = cv2.split(yuv)
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
            y_channel = clahe.apply(y_channel)
            working = cv2.cvtColor(cv2.merge((y_channel, cr_channel, cb_channel)), cv2.COLOR_YCrCb2BGR)
            timings["normalize_ms"] = round((time.perf_counter() - normalize_started) * 1000, 2)

        if config.enabled and config.compensate_motion_blur:
            blur_started = time.perf_counter()
            # Placeholder hook for future deblurring models.
            working = cv2.GaussianBlur(working, (3, 3), 0)
            timings["motion_comp_ms"] = round((time.perf_counter() - blur_started) * 1000, 2)

        if config.enabled:
            resize_started = time.perf_counter()
            target_width = config.inference_width
            target_height = config.inference_height
            scale = min(target_width / max(crop_width, 1), target_height / max(crop_height, 1))
            scaled_width = max(1, int(round(crop_width * scale)))
            scaled_height = max(1, int(round(crop_height * scale)))
            resized = cv2.resize(working, (scaled_width, scaled_height))
            canvas = np.zeros((target_height, target_width, 3), dtype=working.dtype)
            pad_x = (target_width - scaled_width) // 2
            pad_y = (target_height - scaled_height) // 2
            canvas[pad_y : pad_y + scaled_height, pad_x : pad_x + scaled_width] = resized
            working = canvas
            timings["resize_ms"] = round((time.perf_counter() - resize_started) * 1000, 2)
            processed_width = target_width
            processed_height = target_height
        else:
            scale = 1.0
            pad_x = 0
            pad_y = 0
            processed_height, processed_width = working.shape[:2]

        transform = FrameTransform(
            original_width=original_width,
            original_height=original_height,
            crop_offset_x=crop_offset_x,
            crop_offset_y=crop_offset_y,
            crop_width=crop_width,
            crop_height=crop_height,
            scale=scale,
            pad_x=pad_x,
            pad_y=pad_y,
            processed_width=processed_width,
            processed_height=processed_height,
            should_skip_inference=(frame_index % max(config.frame_stride, 1) != 0) if config.enabled else False,
        )
        timings["total_ms"] = round((time.perf_counter() - started) * 1000, 2)
        return PreprocessResult(frame=working, transform=transform, timing_ms=timings)
