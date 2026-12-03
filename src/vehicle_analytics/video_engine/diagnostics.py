"""Real-time FPS, latency, and source health diagnostics tracker."""

from __future__ import annotations

import threading
import time
from collections import deque
from datetime import datetime

from vehicle_analytics.schemas import SourceType, StreamDiagnostics, StreamStatus


class DiagnosticsTracker:
    """Thread-safe rolling metrics for a single video stream."""

    def __init__(
        self,
        camera_id: str,
        source_type: SourceType,
        window_size: int = 30,
    ) -> None:
        self._lock = threading.Lock()
        self._camera_id = camera_id
        self._source_type = source_type
        self._backend = "uninitialized"
        self._status = StreamStatus.INITIALIZING
        self._device_active = "cpu"

        self._capture_times: deque[float] = deque(maxlen=window_size)
        self._process_times: deque[float] = deque(maxlen=window_size)
        self._inference_latencies: deque[float] = deque(maxlen=window_size)
        self._tracking_latencies: deque[float] = deque(maxlen=window_size)
        self._total_latencies: deque[float] = deque(maxlen=window_size)

        self._frame_count = 0
        self._dropped_frames = 0
        self._reconnect_count = 0
        self._active_tracks_count = 0
        self._width = 0
        self._height = 0
        self._last_frame_timestamp: datetime | None = None
        self._last_error: str | None = None

    @staticmethod
    def _compute_fps(timestamps: deque[float]) -> float:
        if len(timestamps) < 2:
            return 0.0
        span = timestamps[-1] - timestamps[0]
        if span <= 0.0:
            return 0.0
        return round((len(timestamps) - 1) / span, 2)

    @staticmethod
    def _avg(values: deque[float]) -> float:
        if not values:
            return 0.0
        return round(sum(values) / len(values), 2)

    def set_status(self, status: StreamStatus, error: str | None = None) -> None:
        with self._lock:
            self._status = status
            if error is not None:
                self._last_error = error
            elif status == StreamStatus.RUNNING:
                self._last_error = None

    def set_source_info(self, backend: str, width: int, height: int, device_active: str) -> None:
        with self._lock:
            self._backend = backend
            self._width = width
            self._height = height
            self._device_active = device_active

    def record_reconnect(self, error: str | None = None) -> None:
        with self._lock:
            self._reconnect_count += 1
            self._status = StreamStatus.RECONNECTING
            if error:
                self._last_error = error

    def record_dropped_frame(self) -> None:
        with self._lock:
            self._dropped_frames += 1

    def record_frame(
        self,
        capture_monotonic: float,
        frame_timestamp: datetime,
        inference_ms: float,
        tracking_ms: float,
        total_ms: float,
        active_tracks: int,
        width: int,
        height: int,
    ) -> None:
        now = time.monotonic()
        with self._lock:
            self._frame_count += 1
            self._capture_times.append(capture_monotonic if capture_monotonic > 0 else now)
            self._process_times.append(now)
            self._inference_latencies.append(inference_ms)
            self._tracking_latencies.append(tracking_ms)
            self._total_latencies.append(total_ms)
            self._active_tracks_count = active_tracks
            self._width = width
            self._height = height
            self._last_frame_timestamp = frame_timestamp
            self._status = StreamStatus.RUNNING
            self._last_error = None

    def snapshot(self) -> StreamDiagnostics:
        with self._lock:
            return StreamDiagnostics(
                camera_id=self._camera_id,
                source_type=self._source_type,
                backend=self._backend,
                status=self._status,
                capture_fps=self._compute_fps(self._capture_times),
                processing_fps=self._compute_fps(self._process_times),
                inference_latency_ms=self._avg(self._inference_latencies),
                tracking_latency_ms=self._avg(self._tracking_latencies),
                total_latency_ms=self._avg(self._total_latencies),
                frame_count=self._frame_count,
                dropped_frames=self._dropped_frames,
                reconnect_count=self._reconnect_count,
                active_tracks_count=self._active_tracks_count,
                width=self._width,
                height=self._height,
                device_active=self._device_active,
                last_frame_timestamp=self._last_frame_timestamp,
                last_error=self._last_error,
            )
