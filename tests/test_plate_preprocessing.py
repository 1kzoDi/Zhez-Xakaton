"""Tests for plate image cropping, upscaling, contrast enhancement, and deskewing."""

from __future__ import annotations

import cv2
import numpy as np

from plate_recognition.config import PlateRecognitionConfig
from plate_recognition.preprocessing import (
    PlatePreprocessor,
    crop_region,
    deskew_plate,
    enhance_contrast,
    upscale_if_needed,
)


def test_crop_region_clamps_to_bounds() -> None:
    img = np.full((200, 300, 3), 128, dtype=np.uint8)
    crop = crop_region(img, (-10.0, 10.0, 110.0, 50.0), padding_ratio=0.1)
    assert crop.shape[0] > 40
    assert crop.shape[1] > 100
    assert crop.shape[0] <= 200
    assert crop.shape[1] <= 300


def test_upscale_if_needed_scales_small_plate() -> None:
    small = np.zeros((20, 80, 3), dtype=np.uint8)
    upscaled = upscale_if_needed(small, min_height=60, max_height=160)
    assert upscaled.shape[0] == 60
    assert upscaled.shape[1] == 240


def test_enhance_contrast_preserves_shape() -> None:
    low_contrast = np.full((64, 240, 3), 100, dtype=np.uint8)
    cv2.putText(low_contrast, "123 ABC 20", (15, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (130, 130, 130), 2)
    enhanced = enhance_contrast(low_contrast, clip_limit=2.5)
    assert enhanced.shape == low_contrast.shape
    assert enhanced.dtype == np.uint8
    assert float(enhanced.std()) >= float(low_contrast.std())


def test_deskew_plate_rotates_tilted_rectangle() -> None:
    canvas = np.full((120, 320, 3), 240, dtype=np.uint8)
    cv2.rectangle(canvas, (40, 35), (280, 85), (15, 15, 15), 3)
    # Tilt by +10 degrees
    rot = cv2.getRotationMatrix2D((160, 60), 10.0, 1.0)
    tilted = cv2.warpAffine(canvas, rot, (320, 120), borderMode=cv2.BORDER_REPLICATE)

    corrected, angle = deskew_plate(tilted, max_angle_deg=20.0)
    assert corrected.shape == tilted.shape
    assert abs(angle) > 1.0


def test_preprocessor_pipeline_end_to_end() -> None:
    frame = np.full((480, 640, 3), 180, dtype=np.uint8)
    cv2.rectangle(frame, (200, 300), (310, 324), (255, 255, 255), -1)
    cv2.putText(frame, "123ABC20", (205, 318), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (20, 20, 20), 1)

    pre = PlatePreprocessor(PlateRecognitionConfig(min_plate_height=64))
    out = pre.process(frame, plate_bbox=(200.0, 300.0, 310.0, 324.0))
    assert out.shape[0] >= 64
    assert out.shape[2] == 3
