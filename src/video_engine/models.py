"""Core data models for Video Engine and Vehicle Detection."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

import numpy as np


VEHICLE_CLASSES: dict[int, str] = {
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
}

ALLOWED_VEHICLE_CLASS_NAMES: frozenset[str] = frozenset(VEHICLE_CLASSES.values())


class SourceType(str, Enum):
    RTSP = "rtsp"
    MP4 = "mp4"
    WEBCAM = "webcam"


class VideoBackend(str, Enum):
    OPENCV = "opencv"
    FFMPEG = "ffmpeg"


class SourceState(str, Enum):
    INITIALIZING = "initializing"
    CONNECTING = "connecting"
    RUNNING = "running"
    RECONNECTING = "reconnecting"
    DISCONNECTED = "disconnected"
    STOPPING = "stopping"
    STOPPED = "stopped"
    ERROR = "error"


@dataclass(slots=True)
class RawDetection:
    """Single un-tracked vehicle detection from YOLOX."""

    bbox: tuple[float, float, float, float]  # (x1, y1, x2, y2) in pixel coordinates
    class_id: int
    class_name: str
    confidence: float


@dataclass(slots=True)
class TrackedVehicle:
    """Tracked vehicle returned by the pipeline for every detected object."""

    track_id: int
    bbox: list[float]  # [x1, y1, x2, y2]
    class_name: str
    confidence: float
    timestamp: datetime
    camera_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": int(self.track_id),
            "bbox": [round(float(v), 2) for v in self.bbox],
            "class_name": self.class_name,
            "confidence": round(float(self.confidence), 4),
            "timestamp": self.timestamp.astimezone(timezone.utc).isoformat(),
            "camera_id": self.camera_id,
        }


@dataclass(slots=True)
class FramePacket:
    """Raw video frame read from a VideoSource."""

    frame: np.ndarray
    timestamp: datetime
    frame_index: int
    camera_id: str


@dataclass(slots=True)
class DiagnosticsSnapshot:
    """Point-in-time diagnostics for a video stream."""

    camera_id: str
    source_type: str
    backend: str
    state: SourceState
    source_fps: float
    processing_fps: float
    inference_latency_ms: float
    tracking_latency_ms: float
    total_latency_ms: float
    frames_read: int
    frames_processed: int
    dropped_frames: int
    reconnect_count: int
    active_tracks: int
    device: str
    execution_provider: str
    last_frame_timestamp: Optional[datetime] = None
    last_error: Optional[str] = None
    uptime_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "camera_id": self.camera_id,
            "source_type": self.source_type,
            "backend": self.backend,
            "state": self.state.value,
            "source_fps": round(self.source_fps, 2),
            "processing_fps": round(self.processing_fps, 2),
            "inference_latency_ms": round(self.inference_latency_ms, 2),
            "tracking_latency_ms": round(self.tracking_latency_ms, 2),
            "total_latency_ms": round(self.total_latency_ms, 2),
            "frames_read": self.frames_read,
            "frames_processed": self.frames_processed,
            "dropped_frames": self.dropped_frames,
            "reconnect_count": self.reconnect_count,
            "active_tracks": self.active_tracks,
            "device": self.device,
            "execution_provider": self.execution_provider,
            "last_frame_timestamp": (
                self.last_frame_timestamp.astimezone(timezone.utc).isoformat()
                if self.last_frame_timestamp is not None
                else None
            ),
            "last_error": self.last_error,
            "uptime_seconds": round(self.uptime_seconds, 2),
        }


@dataclass(slots=True)
class ProcessedFrame:
    """Processed frame with tracked vehicles and optional annotated image."""

    camera_id: str
    frame_index: int
    timestamp: datetime
    vehicles: list[TrackedVehicle] = field(default_factory=list)
    annotated_frame: Optional[np.ndarray] = None
    inference_latency_ms: float = 0.0
    tracking_latency_ms: float = 0.0
    total_latency_ms: float = 0.0
