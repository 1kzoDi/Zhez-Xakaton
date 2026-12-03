"""Timeline and clock abstractions for MP4 video timelines, live monotonic+UTC, and virtual unit tests."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Protocol


class ClockProtocol(Protocol):
    """Provides monotonic interval seconds and UTC wall-clock timestamps."""

    def monotonic(self) -> float:
        ...

    def utc_now(self) -> datetime:
        ...


class SystemClock:
    """Production clock for live sources (RTSP / Webcam): monotonic intervals + UTC timestamps."""

    def monotonic(self) -> float:
        return time.monotonic()

    def utc_now(self) -> datetime:
        return datetime.now(timezone.utc)


class MP4VideoClock:
    """Computes timeline strictly from MP4 frame index / PTS rather than wall processing speed."""

    def __init__(
        self,
        fps: float = 25.0,
        start_utc: datetime | None = None,
    ) -> None:
        if fps <= 0.0:
            raise ValueError(f"FPS must be > 0, got {fps}")
        self._fps = fps
        self._start_utc = start_utc or datetime.now(timezone.utc)
        self._current_sec = 0.0

    def update_from_frame(self, frame_index: int, pts_seconds: float | None = None) -> tuple[float, datetime]:
        """Update timeline position from MP4 PTS or frame_index / fps."""
        if pts_seconds is not None and pts_seconds >= 0.0:
            self._current_sec = float(pts_seconds)
        else:
            self._current_sec = max(0.0, float(frame_index)) / self._fps
        return self._current_sec, self.utc_now()

    def monotonic(self) -> float:
        return self._current_sec

    def utc_now(self) -> datetime:
        return self._start_utc + timedelta(seconds=self._current_sec)


class VirtualClock:
    """Deterministic controllable clock for instant unit testing without sleep."""

    def __init__(
        self,
        initial_seconds: float = 0.0,
        base_utc: datetime | None = None,
    ) -> None:
        self._elapsed = float(initial_seconds)
        self._base_utc = base_utc or datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)

    def advance(self, seconds: float) -> None:
        if seconds < 0.0:
            raise ValueError("Cannot advance VirtualClock backwards.")
        self._elapsed += float(seconds)

    def set_seconds(self, seconds: float) -> None:
        if seconds < self._elapsed:
            raise ValueError("VirtualClock is monotonic; new time must be >= current time.")
        self._elapsed = float(seconds)

    def monotonic(self) -> float:
        return self._elapsed

    def utc_now(self) -> datetime:
        return self._base_utc + timedelta(seconds=self._elapsed)
