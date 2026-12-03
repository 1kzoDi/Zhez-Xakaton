"""Pydantic data models for detections, diagnostics, and camera configuration."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class SourceType(str, Enum):
    """Supported video source types."""

    RTSP = "rtsp"
    MP4 = "mp4"
    WEBCAM = "webcam"


class BackendType(str, Enum):
    """Video decoding backend."""

    OPENCV = "opencv"
    FFMPEG = "ffmpeg"
    AUTO = "auto"


class StreamStatus(str, Enum):
    """Lifecycle state of a video stream worker."""

    INITIALIZING = "initializing"
    RUNNING = "running"
    RECONNECTING = "reconnecting"
    STOPPED = "stopped"
    EOF = "eof"
    ERROR = "error"


VehicleClassName = Literal["car", "truck", "bus", "motorcycle"]


class VehicleDetection(BaseModel):
    """Tracked vehicle detection payload returned for each detected vehicle."""

    track_id: int = Field(..., ge=0, description="Unique ByteTrack object identifier.")
    bbox: tuple[float, float, float, float] = Field(
        ...,
        description="Bounding box in pixel coordinates (x1, y1, x2, y2).",
    )
    class_name: VehicleClassName = Field(
        ...,
        description="Vehicle class: car, truck, bus, or motorcycle.",
    )
    confidence: float = Field(..., ge=0.0, le=1.0, description="Detection confidence score.")
    timestamp: datetime = Field(..., description="UTC timestamp when the frame was processed.")
    camera_id: str = Field(..., min_length=1, description="Camera identifier.")


class StreamDiagnostics(BaseModel):
    """Live diagnostics for a video stream."""

    camera_id: str
    source_type: SourceType
    backend: str
    status: StreamStatus
    capture_fps: float = 0.0
    processing_fps: float = 0.0
    inference_latency_ms: float = 0.0
    tracking_latency_ms: float = 0.0
    total_latency_ms: float = 0.0
    frame_count: int = 0
    dropped_frames: int = 0
    reconnect_count: int = 0
    active_tracks_count: int = 0
    width: int = 0
    height: int = 0
    device_active: str = "cpu"
    last_frame_timestamp: datetime | None = None
    last_error: str | None = None


class CameraCreateRequest(BaseModel):
    """Request payload to register and start a camera stream."""

    camera_id: str = Field(..., min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    source: str | int = Field(..., description="RTSP URL, MP4 file path, or webcam device index.")
    source_type: SourceType | None = Field(
        default=None,
        description="Explicit source type; auto-detected if omitted.",
    )
    backend: BackendType = Field(default=BackendType.AUTO)
    loop: bool = Field(default=False, description="Loop MP4 playback on EOF.")
    target_fps: float | None = Field(default=None, gt=0.0, le=120.0)
