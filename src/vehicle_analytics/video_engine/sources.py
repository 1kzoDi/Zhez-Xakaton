"""Concrete VideoSource implementations for RTSP, MP4, and Webcam."""

from __future__ import annotations

import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2

from vehicle_analytics.schemas import BackendType, SourceType
from vehicle_analytics.video_engine.base import SourceMetadata, VideoFrame, VideoSource
from vehicle_analytics.video_engine.ffmpeg_pipe import FFmpegPipeReader, resolve_ffmpeg_binary

logger = logging.getLogger(__name__)


class RTSPVideoSource(VideoSource):
    """RTSP stream source backed by OpenCV (CAP_FFMPEG) or direct FFmpeg pipe."""

    def __init__(
        self,
        url: str,
        backend: BackendType = BackendType.AUTO,
        timeout_sec: float = 10.0,
        buffer_size: int = 1,
    ) -> None:
        if not url.lower().startswith(("rtsp://", "rtsps://")):
            raise ValueError(f"Invalid RTSP URL: {url!r}")
        self._url = url
        self._requested_backend = backend
        self._timeout_sec = timeout_sec
        self._buffer_size = buffer_size

        self._cap: cv2.VideoCapture | None = None
        self._pipe: FFmpegPipeReader | None = None
        self._active_backend = "uninitialized"
        self._frame_index = 0
        self._metadata = SourceMetadata(source_type=SourceType.RTSP, backend=self._active_backend)

    @property
    def source_type(self) -> SourceType:
        return SourceType.RTSP

    @property
    def backend_name(self) -> str:
        return self._active_backend

    @property
    def is_opened(self) -> bool:
        if self._pipe is not None:
            return self._pipe.is_opened
        return self._cap is not None and self._cap.isOpened()

    @property
    def metadata(self) -> SourceMetadata:
        return self._metadata

    def open(self) -> bool:
        self.release()
        self._frame_index = 0

        if self._requested_backend == BackendType.FFMPEG:
            return self._open_ffmpeg_pipe()
        if self._requested_backend == BackendType.OPENCV:
            return self._open_opencv()

        # AUTO: try OpenCV CAP_FFMPEG first, then direct FFmpeg pipe
        if self._open_opencv():
            return True
        if resolve_ffmpeg_binary():
            return self._open_ffmpeg_pipe()
        return False

    def _open_opencv(self) -> bool:
        os.environ.setdefault(
            "OPENCV_FFMPEG_CAPTURE_OPTIONS",
            "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay",
        )
        cap = cv2.VideoCapture(self._url, cv2.CAP_FFMPEG)
        if not cap.isOpened():
            cap.release()
            return False
        cap.set(cv2.CAP_PROP_BUFFERSIZE, float(self._buffer_size))
        self._cap = cap
        self._active_backend = "opencv-ffmpeg"
        self._metadata = SourceMetadata(
            source_type=SourceType.RTSP,
            backend=self._active_backend,
            width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
            height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
            fps=float(cap.get(cv2.CAP_PROP_FPS) or 0.0),
        )
        return True

    def _open_ffmpeg_pipe(self) -> bool:
        pipe = FFmpegPipeReader(self._url, is_rtsp=True, timeout_sec=self._timeout_sec)
        if not pipe.open():
            return False
        self._pipe = pipe
        self._active_backend = "ffmpeg-pipe"
        self._metadata = SourceMetadata(
            source_type=SourceType.RTSP,
            backend=self._active_backend,
            width=pipe.width,
            height=pipe.height,
            fps=pipe.fps,
        )
        return True

    def read(self) -> tuple[bool, VideoFrame | None]:
        if self._pipe is not None:
            ok, img, ts, mono = self._pipe.read()
            if not ok or img is None:
                return False, None
            self._frame_index += 1
            return True, VideoFrame(image=img, frame_index=self._frame_index, timestamp=ts, capture_monotonic=mono)

        if self._cap is None or not self._cap.isOpened():
            return False, None
        ok, img = self._cap.read()
        now = datetime.now(timezone.utc)
        mono = time.monotonic()
        if not ok or img is None:
            return False, None
        self._frame_index += 1
        if self._metadata.width == 0:
            self._metadata.height, self._metadata.width = img.shape[:2]
        return True, VideoFrame(image=img, frame_index=self._frame_index, timestamp=now, capture_monotonic=mono)

    def release(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        if self._pipe is not None:
            self._pipe.release()
            self._pipe = None


class MP4VideoSource(VideoSource):
    """MP4 / local video file source using OpenCV (CAP_FFMPEG) or FFmpeg pipe."""

    def __init__(
        self,
        path: str | Path,
        backend: BackendType = BackendType.AUTO,
        loop: bool = False,
        max_fps: float | None = None,
    ) -> None:
        self._path = Path(path)
        self._requested_backend = backend
        self._loop = loop
        self._max_fps = max_fps

        self._cap: cv2.VideoCapture | None = None
        self._pipe: FFmpegPipeReader | None = None
        self._active_backend = "uninitialized"
        self._frame_index = 0
        self._skip_accum = 0.0
        self._metadata = SourceMetadata(source_type=SourceType.MP4, backend=self._active_backend)

    @property
    def source_type(self) -> SourceType:
        return SourceType.MP4

    @property
    def backend_name(self) -> str:
        return self._active_backend

    @property
    def is_opened(self) -> bool:
        if self._pipe is not None:
            return self._pipe.is_opened
        return self._cap is not None and self._cap.isOpened()

    @property
    def metadata(self) -> SourceMetadata:
        return self._metadata

    def open(self) -> bool:
        self.release()
        self._frame_index = 0
        if not self._path.exists():
            logger.error("Video file does not exist: %s", self._path)
            return False

        if self._requested_backend == BackendType.FFMPEG:
            return self._open_ffmpeg_pipe()
        if self._requested_backend == BackendType.OPENCV:
            return self._open_opencv()

        if self._open_opencv():
            return True
        if resolve_ffmpeg_binary():
            return self._open_ffmpeg_pipe()
        return False

    def _open_opencv(self) -> bool:
        cap = cv2.VideoCapture(str(self._path), cv2.CAP_FFMPEG)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(str(self._path))
        if not cap.isOpened():
            cap.release()
            return False

        self._cap = cap
        self._active_backend = "opencv-ffmpeg"
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self._metadata = SourceMetadata(
            source_type=SourceType.MP4,
            backend=self._active_backend,
            width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
            height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
            fps=float(cap.get(cv2.CAP_PROP_FPS) or 0.0),
            frame_count=total if total > 0 else None,
        )
        return True

    def _open_ffmpeg_pipe(self) -> bool:
        pipe = FFmpegPipeReader(str(self._path), is_rtsp=False)
        if not pipe.open():
            return False
        self._pipe = pipe
        self._active_backend = "ffmpeg-pipe"
        self._metadata = SourceMetadata(
            source_type=SourceType.MP4,
            backend=self._active_backend,
            width=pipe.width,
            height=pipe.height,
            fps=pipe.fps,
        )
        return True

    def read(self) -> tuple[bool, VideoFrame | None]:
        if self._pipe is not None:
            ok, img, ts, mono = self._pipe.read()
            if (not ok or img is None) and self._loop:
                if self._open_ffmpeg_pipe():
                    ok, img, ts, mono = self._pipe.read()
            if not ok or img is None:
                return False, None
            self._frame_index += 1
            return True, VideoFrame(image=img, frame_index=self._frame_index, timestamp=ts, capture_monotonic=mono)

        if self._cap is None or not self._cap.isOpened():
            return False, None

        src_fps = self._metadata.fps
        if self._max_fps and self._max_fps > 0 and src_fps > self._max_fps * 1.05:
            self._skip_accum += (src_fps / self._max_fps) - 1.0
            while self._skip_accum >= 1.0:
                self._skip_accum -= 1.0
                grabbed = self._cap.grab()
                if not grabbed and self._loop:
                    self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    if not self._cap.grab():
                        if self._open_opencv() and self._cap is not None:
                            self._cap.grab()
                self._frame_index += 1

        ok, img = self._cap.read()
        if (not ok or img is None) and self._loop:
            self._skip_accum = 0.0
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, img = self._cap.read()
            # Fallback for unindexed OBS .mkv / streaming containers where POS_FRAMES=0 seek fails
            if not ok or img is None:
                if self._open_opencv() and self._cap is not None:
                    ok, img = self._cap.read()
        now = datetime.now(timezone.utc)
        mono = time.monotonic()
        if not ok or img is None:
            return False, None
        self._frame_index += 1
        return True, VideoFrame(image=img, frame_index=self._frame_index, timestamp=now, capture_monotonic=mono)

    def release(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        if self._pipe is not None:
            self._pipe.release()
            self._pipe = None


class WebcamVideoSource(VideoSource):
    """Local webcam video source using OpenCV."""

    def __init__(
        self,
        device_index: int = 0,
        width: int | None = None,
        height: int | None = None,
        fps: float | None = None,
    ) -> None:
        if device_index < 0:
            raise ValueError(f"Webcam device index must be >= 0, got {device_index}")
        self._device_index = device_index
        self._req_width = width
        self._req_height = height
        self._req_fps = fps

        self._cap: cv2.VideoCapture | None = None
        self._active_backend = "uninitialized"
        self._frame_index = 0
        self._metadata = SourceMetadata(source_type=SourceType.WEBCAM, backend=self._active_backend)

    @property
    def source_type(self) -> SourceType:
        return SourceType.WEBCAM

    @property
    def backend_name(self) -> str:
        return self._active_backend

    @property
    def is_opened(self) -> bool:
        return self._cap is not None and self._cap.isOpened()

    @property
    def metadata(self) -> SourceMetadata:
        return self._metadata

    def open(self) -> bool:
        self.release()
        self._frame_index = 0

        if sys.platform.startswith("win"):
            cap = cv2.VideoCapture(self._device_index, cv2.CAP_DSHOW)
            backend = "opencv-dshow"
            if not cap.isOpened():
                cap.release()
                cap = cv2.VideoCapture(self._device_index)
                backend = "opencv-any"
        else:
            cap = cv2.VideoCapture(self._device_index)
            backend = "opencv-any"

        if not cap.isOpened():
            cap.release()
            return False

        if self._req_width:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, float(self._req_width))
        if self._req_height:
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, float(self._req_height))
        if self._req_fps:
            cap.set(cv2.CAP_PROP_FPS, float(self._req_fps))

        self._cap = cap
        self._active_backend = backend
        self._metadata = SourceMetadata(
            source_type=SourceType.WEBCAM,
            backend=self._active_backend,
            width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
            height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
            fps=float(cap.get(cv2.CAP_PROP_FPS) or 0.0),
        )
        return True

    def read(self) -> tuple[bool, VideoFrame | None]:
        if self._cap is None or not self._cap.isOpened():
            return False, None
        ok, img = self._cap.read()
        now = datetime.now(timezone.utc)
        mono = time.monotonic()
        if not ok or img is None:
            return False, None
        self._frame_index += 1
        return True, VideoFrame(image=img, frame_index=self._frame_index, timestamp=now, capture_monotonic=mono)

    def release(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None


def infer_source_type(source: str | int) -> SourceType:
    """Infer SourceType from a webcam index, RTSP URL, or file path."""
    if isinstance(source, int):
        return SourceType.WEBCAM
    text = str(source).strip()
    if text.isdigit():
        return SourceType.WEBCAM
    if text.lower().startswith(("rtsp://", "rtsps://")):
        return SourceType.RTSP
    return SourceType.MP4


def create_video_source(
    source: str | int,
    source_type: SourceType | None = None,
    backend: BackendType = BackendType.AUTO,
    loop: bool = False,
    max_fps: float | None = None,
) -> VideoSource:
    """Factory that constructs the appropriate VideoSource implementation."""
    resolved_type = source_type or infer_source_type(source)
    if resolved_type == SourceType.WEBCAM:
        return WebcamVideoSource(device_index=int(source), fps=max_fps)
    if resolved_type == SourceType.RTSP:
        return RTSPVideoSource(url=str(source), backend=backend)
    if resolved_type == SourceType.MP4:
        return MP4VideoSource(path=str(source), backend=backend, loop=loop, max_fps=max_fps)
    raise ValueError(f"Unsupported source type: {resolved_type}")
