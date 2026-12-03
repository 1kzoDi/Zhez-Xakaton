"""Unified VideoSource abstract interface and frame container."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import numpy as np

from vehicle_analytics.schemas import SourceType


@dataclass(slots=True)
class SourceMetadata:
    """Metadata describing an opened video source."""

    source_type: SourceType
    backend: str
    width: int = 0
    height: int = 0
    fps: float = 0.0
    frame_count: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class VideoFrame:
    """Single decoded BGR video frame with capture timing."""

    image: np.ndarray
    frame_index: int
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    capture_monotonic: float = 0.0


class VideoSource(ABC):
    """Unified interface for RTSP, MP4, and Webcam video sources."""

    @property
    @abstractmethod
    def source_type(self) -> SourceType:
        """Return the type of this video source."""

    @property
    @abstractmethod
    def backend_name(self) -> str:
        """Return active backend name (e.g. 'opencv-ffmpeg', 'ffmpeg-pipe', 'opencv-dshow')."""

    @property
    @abstractmethod
    def is_opened(self) -> bool:
        """Return True if the underlying video source is currently open."""

    @property
    @abstractmethod
    def metadata(self) -> SourceMetadata:
        """Return current source metadata (resolution, FPS, backend)."""

    @abstractmethod
    def open(self) -> bool:
        """Open the video source. Returns True on success."""

    @abstractmethod
    def read(self) -> tuple[bool, VideoFrame | None]:
        """Read the next BGR frame. Returns (ok, VideoFrame | None)."""

    @abstractmethod
    def release(self) -> None:
        """Release all underlying resources cleanly."""

    def __enter__(self) -> VideoSource:
        self.open()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.release()
