"""Background video stream worker with automatic reconnection and graceful shutdown."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import cv2
import numpy as np

from vehicle_analytics.schemas import SourceType, StreamDiagnostics, StreamStatus, VehicleDetection
from vehicle_analytics.video_engine.base import VideoFrame, VideoSource
from vehicle_analytics.video_engine.diagnostics import DiagnosticsTracker

logger = logging.getLogger(__name__)

FrameProcessor = Callable[[str, VideoFrame], tuple[np.ndarray, list[VehicleDetection], float, float]]


class VideoStreamWorker:
    """Manages reading, processing, reconnecting, and publishing frames for one camera."""

    def __init__(
        self,
        camera_id: str,
        source: VideoSource,
        processor: FrameProcessor,
        device_active: str = "cpu",
        reconnect_delay_initial: float = 1.0,
        reconnect_delay_max: float = 15.0,
        max_reconnect_attempts: int = 0,
        target_fps: float | None = None,
        mjpeg_quality: int = 72,
        reconnect_on_eof: bool | None = None,
    ) -> None:
        self.camera_id = camera_id
        self._source = source
        self._processor = processor
        self._device_active = device_active
        self._reconnect_delay_initial = reconnect_delay_initial
        self._reconnect_delay_max = reconnect_delay_max
        self._max_reconnect_attempts = max_reconnect_attempts
        self._target_fps = target_fps
        self._mjpeg_quality = mjpeg_quality
        self._reconnect_on_eof = (
            reconnect_on_eof
            if reconnect_on_eof is not None
            else source.source_type != SourceType.MP4
        )

        self._diagnostics = DiagnosticsTracker(
            camera_id=camera_id,
            source_type=source.source_type,
        )
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._frame_cond = threading.Condition()
        self._latest_frame: np.ndarray | None = None
        self._latest_jpeg: bytes | None = None
        self._latest_frame_seq: int = 0
        self._latest_detections: list[VehicleDetection] = []

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f"video-worker-{self.camera_id}",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Signal the worker to stop and wait for clean resource release."""
        self._stop_event.set()
        with self._frame_cond:
            self._frame_cond.notify_all()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._source.release()
        self._diagnostics.set_status(StreamStatus.STOPPED)

    def get_diagnostics(self) -> StreamDiagnostics:
        return self._diagnostics.snapshot()

    def get_latest_detections(self) -> list[VehicleDetection]:
        with self._frame_cond:
            return list(self._latest_detections)

    def get_latest_frame(self) -> np.ndarray | None:
        with self._frame_cond:
            return None if self._latest_frame is None else self._latest_frame.copy()

    def wait_for_jpeg(self, last_seq: int, timeout: float = 1.0) -> tuple[int, bytes | None]:
        """Wait until a newer JPEG frame is available or timeout/shutdown occurs."""
        with self._frame_cond:
            if self._latest_frame_seq == last_seq and not self._stop_event.is_set():
                self._frame_cond.wait(timeout=timeout)
            if self._stop_event.is_set():
                return self._latest_frame_seq, None
            if self._latest_frame_seq == last_seq or self._latest_jpeg is None:
                return last_seq, None
            return self._latest_frame_seq, self._latest_jpeg

    def _sleep_interruptible(self, seconds: float) -> bool:
        """Sleep up to `seconds`; returns True if stop was requested."""
        return self._stop_event.wait(timeout=seconds)

    def _run_loop(self) -> None:
        attempt = 0
        delay = self._reconnect_delay_initial
        min_frame_interval = (1.0 / self._target_fps) if self._target_fps else 0.0
        next_deadline = 0.0
        win_timer_set = False
        if sys.platform.startswith("win") and min_frame_interval > 0.0:
            try:
                ctypes.windll.winmm.timeBeginPeriod(1)
                win_timer_set = True
            except Exception:
                win_timer_set = False

        try:
            while not self._stop_event.is_set():
                if not self._source.is_opened:
                    opened = False
                    try:
                        opened = self._source.open()
                    except Exception as exc:
                        logger.exception("Error opening source for camera %s: %s", self.camera_id, exc)
                        self._diagnostics.record_reconnect(str(exc))

                    if not opened:
                        attempt += 1
                        self._diagnostics.record_reconnect("Failed to open video source")
                        if self._max_reconnect_attempts > 0 and attempt >= self._max_reconnect_attempts:
                            self._diagnostics.set_status(
                                StreamStatus.ERROR,
                                f"Max reconnect attempts ({self._max_reconnect_attempts}) reached",
                            )
                            break
                        if self._sleep_interruptible(delay):
                            break
                        delay = min(delay * 2.0, self._reconnect_delay_max)
                        continue

                    attempt = 0
                    delay = self._reconnect_delay_initial
                    meta = self._source.metadata
                    self._diagnostics.set_source_info(
                        backend=self._source.backend_name,
                        width=meta.width,
                        height=meta.height,
                        device_active=self._device_active,
                    )
                    self._diagnostics.set_status(StreamStatus.RUNNING)

                loop_start = time.monotonic()
                ok, frame = self._source.read()
                if not ok or frame is None:
                    self._source.release()
                    if not self._reconnect_on_eof:
                        self._diagnostics.set_status(StreamStatus.EOF)
                        break
                    attempt += 1
                    self._diagnostics.record_dropped_frame()
                    self._diagnostics.record_reconnect("Source disconnected or frame read failed")
                    if self._max_reconnect_attempts > 0 and attempt >= self._max_reconnect_attempts:
                        self._diagnostics.set_status(
                            StreamStatus.ERROR,
                            f"Max reconnect attempts ({self._max_reconnect_attempts}) reached",
                        )
                        break
                    if self._sleep_interruptible(delay):
                        break
                    delay = min(delay * 2.0, self._reconnect_delay_max)
                    continue

                try:
                    annotated, detections, inf_ms, trk_ms = self._processor(self.camera_id, frame)
                except Exception as exc:
                    logger.exception("Frame processing error on camera %s: %s", self.camera_id, exc)
                    self._diagnostics.record_dropped_frame()
                    self._diagnostics.set_status(StreamStatus.ERROR, str(exc))
                    continue

                total_ms = (time.monotonic() - loop_start) * 1000.0
                h, w = annotated.shape[:2]
                self._diagnostics.record_frame(
                    capture_monotonic=frame.capture_monotonic,
                    frame_timestamp=frame.timestamp,
                    inference_ms=inf_ms,
                    tracking_ms=trk_ms,
                    total_ms=total_ms,
                    active_tracks=len(detections),
                    width=w,
                    height=h,
                )

                enc_img = annotated
                if w > 960:
                    scale = 960.0 / float(w)
                    enc_img = cv2.resize(
                        annotated,
                        (960, max(1, int(round(h * scale)))),
                        interpolation=cv2.INTER_AREA,
                    )
                ok_enc, buf = cv2.imencode(
                    ".jpg",
                    enc_img,
                    [int(cv2.IMWRITE_JPEG_QUALITY), int(self._mjpeg_quality)],
                )
                jpeg_bytes = buf.tobytes() if ok_enc else None

                with self._frame_cond:
                    self._latest_frame = annotated
                    self._latest_jpeg = jpeg_bytes
                    self._latest_detections = detections
                    self._latest_frame_seq += 1
                    self._frame_cond.notify_all()

                if min_frame_interval > 0.0:
                    now_m = time.monotonic()
                    if next_deadline <= 0.0 or (now_m - next_deadline) > min_frame_interval * 2.0:
                        next_deadline = now_m + min_frame_interval
                    else:
                        next_deadline += min_frame_interval
                    remaining = next_deadline - now_m
                    if remaining > 0.001 and self._sleep_interruptible(remaining):
                        break
        finally:
            if win_timer_set:
                try:
                    ctypes.windll.winmm.timeEndPeriod(1)
                except Exception:
                    pass
            self._source.release()
            with self._frame_cond:
                self._frame_cond.notify_all()
            if self._stop_event.is_set():
                self._diagnostics.set_status(StreamStatus.STOPPED)
