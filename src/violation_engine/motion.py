"""Coordinate smoothing and continuous stationarity evaluation."""

from __future__ import annotations

from collections import deque

from violation_engine.geometry import normalized_distance
from violation_engine.models import CameraSettings, NormalizedPoint


class StationaryTracker:
    """Tracks smoothed normalized coordinates and continuous stationary duration."""

    def __init__(self, smoothing_window_size: int = 5) -> None:
        self._window_size = max(1, smoothing_window_size)
        self._recent_points: deque[NormalizedPoint] = deque(maxlen=self._window_size)
        self._stationary_anchor: NormalizedPoint | None = None
        self._stationary_since_elapsed: float = 0.0
        self._stationary_samples: int = 0

    def update(
        self,
        raw_point: NormalizedPoint,
        elapsed_seconds: float,
        settings: CameraSettings,
    ) -> tuple[float, int, NormalizedPoint]:
        """Add an anchor observation and return (stationary_duration_sec, sample_count, smoothed_point)."""
        if self._recent_points.maxlen != settings.smoothing_window_size:
            self._recent_points = deque(
                self._recent_points,
                maxlen=max(1, settings.smoothing_window_size),
            )

        self._recent_points.append(raw_point)
        avg_x = sum(p.x for p in self._recent_points) / len(self._recent_points)
        avg_y = sum(p.y for p in self._recent_points) / len(self._recent_points)
        smoothed = NormalizedPoint(x=avg_x, y=avg_y)

        if self._stationary_anchor is None:
            self._stationary_anchor = smoothed
            self._stationary_since_elapsed = elapsed_seconds
            self._stationary_samples = 1
            return 0.0, 1, smoothed

        disp = normalized_distance(smoothed, self._stationary_anchor)
        if disp > settings.stationary_max_displacement_norm:
            # Vehicle moved beyond threshold -> reset stationary anchor & timer
            self._stationary_anchor = smoothed
            self._stationary_since_elapsed = elapsed_seconds
            self._stationary_samples = 1
            return 0.0, 1, smoothed

        self._stationary_samples += 1
        duration = max(0.0, elapsed_seconds - self._stationary_since_elapsed)
        return duration, self._stationary_samples, smoothed
