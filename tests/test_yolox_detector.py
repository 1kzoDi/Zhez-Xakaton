"""Tests for YOLOX preprocessing, vehicle class filtering, and real ONNX inference."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from vehicle_analytics.detection import (
    OFFICIAL_LICENSE,
    VEHICLE_CLASS_MAP,
    YOLOX_MODEL_REGISTRY,
    YOLOXDetector,
    postprocess_vehicle_detections,
    yolox_preprocess,
)


def test_official_weights_registry_metadata() -> None:
    assert OFFICIAL_LICENSE == "Apache-2.0"
    spec = YOLOX_MODEL_REGISTRY["yolox_s"]
    assert spec.url.startswith("https://github.com/Megvii-BaseDetection/YOLOX/releases/")
    assert spec.license == "Apache-2.0"
    assert spec.input_size == (640, 640)


def test_yolox_preprocess_shape_and_padding() -> None:
    img = np.full((360, 640, 3), 200, dtype=np.uint8)
    blob, ratio = yolox_preprocess(img, (640, 640))
    assert blob.shape == (1, 3, 640, 640)
    assert blob.dtype == np.float32
    assert pytest.approx(ratio, rel=1e-4) == 1.0
    # Bottom padded region should be 114.0
    assert float(blob[0, 0, 500, 100]) == pytest.approx(114.0)
    # Top active image region should be 200.0
    assert float(blob[0, 0, 10, 10]) == pytest.approx(200.0)


def test_postprocess_filters_only_vehicle_classes() -> None:
    # Build synthetic raw YOLOX output tensor for 640x640 -> 8400 anchors
    raw = np.zeros((1, 8400, 85), dtype=np.float32)

    # Anchor 0 is stride=8, grid=(0,0). Place a car (class 2) and a person (class 0).
    # For decoded cx = (dx + 0)*8 = 160 -> dx = 20; cy = (dy + 0)*8 = 160 -> dy = 20
    # w = exp(dw)*8 = 80 -> dw = ln(10); h = exp(dh)*8 = 64 -> dh = ln(8)
    raw[0, 0, 0] = 20.0
    raw[0, 0, 1] = 20.0
    raw[0, 0, 2] = np.log(10.0)
    raw[0, 0, 3] = np.log(8.0)
    raw[0, 0, 4] = 0.95
    raw[0, 0, 5 + 2] = 0.90  # car -> score 0.855

    # Anchor 1: person (class 0) with very high score — must be ignored!
    raw[0, 1, 0] = 30.0
    raw[0, 1, 1] = 30.0
    raw[0, 1, 2] = np.log(10.0)
    raw[0, 1, 3] = np.log(10.0)
    raw[0, 1, 4] = 0.99
    raw[0, 1, 5 + 0] = 0.99  # person

    # Anchor 2: truck (class 7)
    raw[0, 2, 0] = 40.0
    raw[0, 2, 1] = 30.0
    raw[0, 2, 2] = np.log(15.0)
    raw[0, 2, 3] = np.log(10.0)
    raw[0, 2, 4] = 0.90
    raw[0, 2, 5 + 7] = 0.80  # truck -> score 0.72

    dets = postprocess_vehicle_detections(
        raw_output=raw,
        input_size=(640, 640),
        ratio=1.0,
        orig_shape=(640, 640),
        conf_threshold=0.35,
        nms_threshold=0.45,
    )
    class_names = {d.class_name for d in dets}
    assert class_names == {"car", "truck"}
    assert set(VEHICLE_CLASS_MAP.values()) == {"car", "motorcycle", "bus", "truck"}


def test_real_yolox_onnx_inference_if_weights_present() -> None:
    weights = Path("models/yolox_s.onnx")
    if not weights.exists():
        pytest.skip("models/yolox_s.onnx not downloaded yet")

    detector = YOLOXDetector(
        variant="yolox_s",
        weights_path=weights,
        device="auto",
        allow_download=False,
    )
    assert detector.device_active in ("cuda", "cpu")
    blank = np.zeros((480, 640, 3), dtype=np.uint8)
    dets = detector.detect(blank)
    assert isinstance(dets, list)
    assert dets == []
