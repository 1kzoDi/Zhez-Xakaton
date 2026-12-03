"""Vehicle analytics pipeline and multi-camera StreamManager."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Protocol

import numpy as np

from vehicle_analytics.config import Settings
from vehicle_analytics.detection.annotator import annotate_frame
from vehicle_analytics.detection.yolox import YOLOXDetector
from vehicle_analytics.schemas import (
    BackendType,
    SourceType,
    StreamDiagnostics,
    VehicleDetection,
)
from vehicle_analytics.tracking.bytetrack import ByteTracker, RawDetection
from vehicle_analytics.video_engine.base import VideoFrame, VideoSource
from vehicle_analytics.video_engine.sources import create_video_source
from vehicle_analytics.video_engine.worker import VideoStreamWorker


logger = logging.getLogger(__name__)

FrameDetectionsHook = Callable[[str, VideoFrame, list[VehicleDetection], float], None]


class DetectorProtocol(Protocol):
    """Minimal detector interface for VehicleAnalyticsPipeline."""

    device_active: str

    def detect(self, image_bgr: np.ndarray, conf_threshold: float | None = None) -> list[RawDetection]:
        ...


class VehicleAnalyticsPipeline:
    """Combines YOLOX detection, ByteTrack tracking, and frame annotation."""

    def __init__(
        self,
        detector: DetectorProtocol,
        settings: Settings,
        draw_hud: bool = True,
    ) -> None:
        self._detector = detector
        self._settings = settings
        self._draw_hud = draw_hud
        self._detector_lock = threading.Lock()
        self._trackers: dict[str, ByteTracker] = {}
        self._frame_counts: dict[str, int] = {}
        self._trackers_lock = threading.Lock()

    @property
    def device_active(self) -> str:
        return self._detector.device_active

    def _get_tracker(self, camera_id: str) -> tuple[ByteTracker, int]:
        with self._trackers_lock:
            tracker = self._trackers.get(camera_id)
            if tracker is None:
                tracker = ByteTracker(
                    track_high_thresh=self._settings.track_high_thresh,
                    track_low_thresh=self._settings.track_low_thresh,
                    new_track_thresh=self._settings.track_new_thresh,
                    track_buffer=self._settings.track_buffer,
                    match_thresh=self._settings.track_match_thresh,
                )
                self._trackers[camera_id] = tracker
            cnt = self._frame_counts.get(camera_id, 0) + 1
            self._frame_counts[camera_id] = cnt
            return tracker, cnt

    def remove_camera_state(self, camera_id: str) -> None:
        with self._trackers_lock:
            self._trackers.pop(camera_id, None)
            self._frame_counts.pop(camera_id, None)

    def process_frame(
        self,
        camera_id: str,
        frame: VideoFrame,
        diagnostics: StreamDiagnostics | None = None,
    ) -> tuple[np.ndarray, list[VehicleDetection], float, float]:
        """Run YOLOX + ByteTrack on a single frame and return annotated image + detections."""
        det_thresh = min(self._settings.confidence_threshold, self._settings.track_low_thresh)
        tracker, frame_num = self._get_tracker(camera_id)
        stride = max(1, int(self._settings.detect_every_n_frames))

        if stride > 1 and (frame_num - 1) % stride != 0:
            inference_ms = 0.0
            t1 = time.monotonic()
            tracked = tracker.predict_only()
            tracking_ms = (time.monotonic() - t1) * 1000.0
        else:
            t0 = time.monotonic()
            with self._detector_lock:
                raw_detections = self._detector.detect(frame.image, conf_threshold=det_thresh)
            inference_ms = (time.monotonic() - t0) * 1000.0

            t1 = time.monotonic()
            tracked = tracker.update(raw_detections)
            tracking_ms = (time.monotonic() - t1) * 1000.0

        results: list[VehicleDetection] = [
            VehicleDetection(
                track_id=obj.track_id,
                bbox=obj.bbox,
                class_name=obj.class_name,  # type: ignore[arg-type]
                confidence=obj.confidence,
                timestamp=frame.timestamp,
                camera_id=camera_id,
            )
            for obj in tracked
        ]

        annotated = annotate_frame(
            frame.image,
            results,
            diagnostics=diagnostics,
            draw_hud=self._draw_hud,
        )
        return annotated, results, inference_ms, tracking_ms


class StreamManager:
    """Thread-safe registry managing active VideoStreamWorker instances."""

    def __init__(
        self,
        settings: Settings,
        detector: DetectorProtocol | None = None,
        on_frame_processed: FrameDetectionsHook | None = None,
    ) -> None:
        self._settings = settings
        self._detector = detector
        self._on_frame_processed = on_frame_processed
        self._pipeline: VehicleAnalyticsPipeline | None = (
            VehicleAnalyticsPipeline(detector, settings) if detector is not None else None
        )
        self._workers: dict[str, VideoStreamWorker] = {}
        self._lock = threading.Lock()

    def _ensure_pipeline(self) -> VehicleAnalyticsPipeline:
        if self._pipeline is None:
            detector = YOLOXDetector(
                variant=self._settings.yolox_variant,
                models_dir=self._settings.models_dir,
                device=self._settings.device,
                conf_threshold=self._settings.confidence_threshold,
                nms_threshold=self._settings.nms_threshold,
            )
            self._detector = detector
            self._pipeline = VehicleAnalyticsPipeline(detector, self._settings)
        return self._pipeline

    def add_camera(
        self,
        camera_id: str,
        source: str | int | VideoSource,
        source_type: SourceType | None = None,
        backend: BackendType = BackendType.AUTO,
        loop: bool = False,
        target_fps: float | None = None,
    ) -> StreamDiagnostics:
        """Create and start a VideoStreamWorker for the given camera_id."""
        with self._lock:
            if camera_id in self._workers:
                raise ValueError(f"Camera {camera_id!r} is already registered.")

            pipeline = self._ensure_pipeline()
            video_source = (
                source
                if isinstance(source, VideoSource)
                else create_video_source(
                    source=source,
                    source_type=source_type,
                    backend=backend,
                    loop=loop,
                    max_fps=target_fps,
                )
            )

            worker_ref: list[VideoStreamWorker] = []

            def _process(cam_id: str, frame: VideoFrame):
                diag = worker_ref[0].get_diagnostics() if worker_ref else None
                annotated, dets, inf_ms, trk_ms = pipeline.process_frame(cam_id, frame, diagnostics=diag)
                if self._on_frame_processed is not None:
                    try:
                        fps_val = video_source.metadata.fps
                        self._on_frame_processed(cam_id, frame, dets, fps_val)
                    except Exception as exc:
                        logger.exception("Error in on_frame_processed hook for %s: %s", cam_id, exc)
                return annotated, dets, inf_ms, trk_ms

            worker = VideoStreamWorker(
                camera_id=camera_id,
                source=video_source,
                processor=_process,
                device_active=pipeline.device_active,
                reconnect_delay_initial=self._settings.reconnect_delay_initial,
                reconnect_delay_max=self._settings.reconnect_delay_max,
                max_reconnect_attempts=self._settings.max_reconnect_attempts,
                target_fps=target_fps,
                mjpeg_quality=self._settings.mjpeg_quality,
            )
            worker_ref.append(worker)
            self._workers[camera_id] = worker
            worker.start()
            return worker.get_diagnostics()

    def get_worker(self, camera_id: str) -> VideoStreamWorker | None:
        with self._lock:
            return self._workers.get(camera_id)

    def remove_camera(self, camera_id: str, timeout: float = 5.0) -> bool:
        with self._lock:
            worker = self._workers.pop(camera_id, None)
        if worker is None:
            return False
        worker.stop(timeout=timeout)
        if self._pipeline is not None:
            self._pipeline.remove_camera_state(camera_id)
        return True

    def list_diagnostics(self) -> list[StreamDiagnostics]:
        with self._lock:
            workers = list(self._workers.values())
        return [w.get_diagnostics() for w in workers]

    def shutdown(self, timeout: float = 5.0) -> None:
        """Gracefully stop all camera streams."""
        with self._lock:
            items = list(self._workers.items())
            self._workers.clear()
        for camera_id, worker in items:
            worker.stop(timeout=timeout)
            if self._pipeline is not None:
                self._pipeline.remove_camera_state(camera_id)
