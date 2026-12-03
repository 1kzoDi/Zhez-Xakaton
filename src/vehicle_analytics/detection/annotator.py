"""Frame annotation utilities for bounding boxes, track IDs, and diagnostics HUD."""

from __future__ import annotations

import cv2
import numpy as np

from vehicle_analytics.schemas import StreamDiagnostics, VehicleDetection

CLASS_COLORS_BGR: dict[str, tuple[int, int, int]] = {
    "car": (80, 200, 80),
    "truck": (40, 140, 255),
    "bus": (235, 175, 45),
    "motorcycle": (210, 80, 220),
}


def annotate_frame(
    frame_bgr: np.ndarray,
    detections: list[VehicleDetection],
    diagnostics: StreamDiagnostics | None = None,
    draw_hud: bool = True,
) -> np.ndarray:
    """Draw bounding boxes, track_id labels, and optional diagnostics HUD on a BGR frame."""
    canvas = frame_bgr.copy()
    h, w = canvas.shape[:2]

    for det in detections:
        x1, y1, x2, y2 = [int(round(v)) for v in det.bbox]
        x1 = max(0, min(x1, w - 1))
        y1 = max(0, min(y1, h - 1))
        x2 = max(0, min(x2, w - 1))
        y2 = max(0, min(y2, h - 1))

        color = CLASS_COLORS_BGR.get(det.class_name, (255, 255, 255))
        cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2, lineType=cv2.LINE_AA)

        label = f"ID {det.track_id} | {det.class_name} {det.confidence:.2f}"
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale = 0.55
        thickness = 1
        (tw, th), baseline = cv2.getTextSize(label, font, scale, thickness)

        label_top = max(0, y1 - th - baseline - 6)
        label_bottom = min(h - 1, label_top + th + baseline + 6)
        label_right = min(w - 1, x1 + tw + 8)
        cv2.rectangle(canvas, (x1, label_top), (label_right, label_bottom), color, cv2.FILLED)
        cv2.putText(
            canvas,
            label,
            (x1 + 4, label_bottom - baseline - 2),
            font,
            scale,
            (15, 15, 15),
            thickness,
            lineType=cv2.LINE_AA,
        )

    if draw_hud and diagnostics is not None:
        hud_text = (
            f"CAM:{diagnostics.camera_id} | {diagnostics.status.value.upper()} | "
            f"FPS:{diagnostics.processing_fps:.1f} | LAT:{diagnostics.total_latency_ms:.1f}ms | "
            f"VEH:{len(detections)} | DEV:{diagnostics.device_active.upper()}"
        )
        cv2.rectangle(canvas, (0, 0), (w, 30), (20, 20, 20), cv2.FILLED)
        cv2.putText(
            canvas,
            hud_text,
            (10, 21),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (240, 240, 240),
            1,
            lineType=cv2.LINE_AA,
        )

    return canvas
