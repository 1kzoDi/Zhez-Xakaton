"""Configuration dataclasses for Video Engine & Vehicle Detection."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from video_engine.models import SourceType, VideoBackend


DEFAULT_MODELS_DIR = Path(__file__).resolve().parents[2] / "models"


@dataclass
class DetectorConfig:
    """Configuration for the YOLOX ONNX vehicle detector."""

    model_name: str = "yolox_s"
    model_path: Optional[Path] = None
    models_dir: Path = field(default_factory=lambda: DEFAULT_MODELS_DIR)
    auto_download: bool = True
    device: str = "auto"  # "auto" | "cuda" | "cpu"
    conf_threshold: float = 0.25
    nms_threshold: float = 0.45
    input_size: Optional[tuple[int, int]] = None  # (height, width), defaults per model


@dataclass
class TrackerConfig:
    """Configuration for ByteTrack multi-object vehicle tracking."""

    track_thresh: float = 0.5
    low_thresh: float = 0.1
    match_thresh: float = 0.8
    second_match_thresh: float = 0.5
    unconfirmed_match_thresh: float = 0.7
    track_buffer: int = 30
    frame_rate: float = 30.0
    min_box_area: float = 10.0


@dataclass
class SourceConfig:
    """Configuration for a VideoSource."""

    camera_id: str
    source_type: SourceType
    uri: str | int
    backend: VideoBackend = VideoBackend.OPENCV
    width: Optional[int] = None
    height: Optional[int] = None
    target_fps: Optional[float] = None
    loop_mp4: bool = False
    rtsp_transport: str = "tcp"  # "tcp" | "udp"
    open_timeout_ms: int = 10_000
    read_timeout_ms: int = 10_000
    ffmpeg_binary: Optional[str] = None


@dataclass
class PipelineConfig:
    """Configuration for stream reconnection, rendering, and MJPEG encoding."""

    reconnect_delay_sec: float = 1.0
    max_reconnect_delay_sec: float = 30.0
    reconnect_backoff_factor: float = 2.0
    max_reconnect_attempts: Optional[int] = None  # None = unlimited
    consecutive_failures_before_reconnect: int = 5
    jpeg_quality: int = 80
    draw_hud: bool = True
    annotate_frames: bool = True


@dataclass
class APIConfig:
    """Configuration for the FastAPI MJPEG and diagnostics server."""

    api_token: str = field(
        default_factory=lambda: os.environ.get("VIDEO_ENGINE_API_TOKEN", "")
    )
    allow_query_token: bool = True
    mjpeg_max_fps: float = 30.0
