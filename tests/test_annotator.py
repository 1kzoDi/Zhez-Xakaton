"""Tests for bounding box, track_id, and HUD frame annotation."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np

from vehicle_analytics.detection import annotate_frame
from vehicle_analytics.schemas import SourceType, StreamDiagnostics, StreamStatus, VehicleDetection


def test_annotate_frame_draws_without_mutating_source() -> None:
    base = np.zeros((360, 640, 3), dtype=np.uint8)
    original_copy = base.copy()

    detections = [
        VehicleDetection(
            track_id=42,
            bbox=(100.0, 120.0, 260.0, 240.0),
            class_name="car",
            confidence=0.91,
            timestamp=datetime.now(timezone.utc),
            camera_id="cam-01",
        ),
        VehicleDetection(
            track_id=7,
            bbox=(300.0, 100.0, 500.0, 260.0),
            class_name="bus",
            confidence=0.84,
            timestamp=datetime.now(timezone.utc),
            camera_id="cam-01",
        ),
    ]
    diag = StreamDiagnostics(
        camera_id="cam-01",
        source_type=SourceType.MP4,
        backend="opencv-ffmpeg",
        status=StreamStatus.RUNNING,
        processing_fps=24.5,
        total_latency_ms=18.2,
        device_active="cpu",
    )

    out = annotate_frame(base, detections, diagnostics=diag, draw_hud=True)
    assert out.shape == base.shape
    assert np.array_equal(base, original_copy)
    # Annotated frame must contain drawn pixels
    assert int(out.sum()) > 0
