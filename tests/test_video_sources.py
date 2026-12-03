"""Tests for VideoSource interface, OpenCV/FFmpeg backends, reconnect, and graceful stop."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import pytest

from vehicle_analytics.schemas import BackendType, SourceType, StreamStatus
from vehicle_analytics.video_engine import (
    MP4VideoSource,
    RTSPVideoSource,
    SourceMetadata,
    VideoFrame,
    VideoSource,
    VideoStreamWorker,
    WebcamVideoSource,
    create_video_source,
    infer_source_type,
    resolve_ffmpeg_binary,
)


def _create_temp_mp4(path: Path, frames: int = 12, width: int = 320, height: int = 240, fps: float = 15.0) -> Path:
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (width, height))
    assert writer.isOpened()
    for i in range(frames):
        img = np.full((height, width, 3), fill_value=(i * 15) % 255, dtype=np.uint8)
        cv2.putText(img, f"F{i}", (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
        writer.write(img)
    writer.release()
    return path


class FlakyVideoSource(VideoSource):
    """Test source that simulates a mid-stream disconnect and subsequent recovery."""

    def __init__(self, fail_after: int = 3) -> None:
        self._fail_after = fail_after
        self._opened = False
        self._reads = 0
        self._open_calls = 0
        self._disconnected_once = False
        self._metadata = SourceMetadata(
            source_type=SourceType.RTSP,
            backend="flaky-test",
            width=160,
            height=120,
            fps=30.0,
        )

    @property
    def source_type(self) -> SourceType:
        return SourceType.RTSP

    @property
    def backend_name(self) -> str:
        return "flaky-test"

    @property
    def is_opened(self) -> bool:
        return self._opened

    @property
    def metadata(self) -> SourceMetadata:
        return self._metadata

    def open(self) -> bool:
        self._open_calls += 1
        self._opened = True
        return True

    def read(self) -> tuple[bool, VideoFrame | None]:
        if not self._opened:
            return False, None
        self._reads += 1
        if not self._disconnected_once and self._reads == self._fail_after:
            self._disconnected_once = True
            return False, None
        img = np.zeros((120, 160, 3), dtype=np.uint8)
        return True, VideoFrame(
            image=img,
            frame_index=self._reads,
            timestamp=datetime.now(timezone.utc),
            capture_monotonic=time.monotonic(),
        )

    def release(self) -> None:
        self._opened = False


def test_source_type_inference_and_factory(tmp_path: Path) -> None:
    assert infer_source_type("rtsp://127.0.0.1:8554/stream") == SourceType.RTSP
    assert infer_source_type("0") == SourceType.WEBCAM
    assert infer_source_type(1) == SourceType.WEBCAM
    assert infer_source_type(str(tmp_path / "sample.mp4")) == SourceType.MP4

    assert isinstance(create_video_source("rtsp://127.0.0.1/live"), RTSPVideoSource)
    assert isinstance(create_video_source(0), WebcamVideoSource)
    assert isinstance(create_video_source(str(tmp_path / "sample.mp4")), MP4VideoSource)


def test_mp4_source_opencv_backend_and_loop(tmp_path: Path) -> None:
    mp4_path = _create_temp_mp4(tmp_path / "test.mp4", frames=6)
    with MP4VideoSource(mp4_path, backend=BackendType.OPENCV, loop=False) as src:
        assert src.is_opened
        assert src.metadata.width == 320
        assert src.metadata.height == 240
        count = 0
        while True:
            ok, frame = src.read()
            if not ok or frame is None:
                break
            assert frame.image.shape == (240, 320, 3)
            count += 1
        assert count == 6
    assert not src.is_opened

    # Loop mode reads more frames than file length
    with MP4VideoSource(mp4_path, backend=BackendType.OPENCV, loop=True) as src_loop:
        for _ in range(10):
            ok, frame = src_loop.read()
            assert ok and frame is not None


def test_mp4_source_ffmpeg_pipe_backend(tmp_path: Path) -> None:
    if not resolve_ffmpeg_binary():
        pytest.skip("FFmpeg binary not available")
    mp4_path = _create_temp_mp4(tmp_path / "test_ffmpeg.mp4", frames=5)
    with MP4VideoSource(mp4_path, backend=BackendType.FFMPEG) as src:
        assert src.is_opened
        assert src.backend_name == "ffmpeg-pipe"
        frames = 0
        while True:
            ok, frame = src.read()
            if not ok or frame is None:
                break
            assert frame.image.shape == (240, 320, 3)
            frames += 1
        assert frames == 5
    assert not src.is_opened


def test_worker_auto_reconnect_and_graceful_shutdown() -> None:
    src = FlakyVideoSource(fail_after=3)

    def passthrough_processor(cam_id: str, frame: VideoFrame):
        return frame.image, [], 1.5, 0.5

    worker = VideoStreamWorker(
        camera_id="cam-flaky",
        source=src,
        processor=passthrough_processor,
        device_active="cpu",
        reconnect_delay_initial=0.05,
        reconnect_delay_max=0.2,
        target_fps=60.0,
    )
    worker.start()

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        diag = worker.get_diagnostics()
        if diag.reconnect_count >= 1 and diag.frame_count >= 6:
            break
        time.sleep(0.05)

    diag = worker.get_diagnostics()
    assert diag.reconnect_count >= 1
    assert diag.frame_count >= 6
    assert diag.status == StreamStatus.RUNNING
    assert diag.processing_fps > 0.0
    assert diag.total_latency_ms >= 0.0

    worker.stop(timeout=3.0)
    assert not worker.is_running
    assert not src.is_opened
    assert worker.get_diagnostics().status == StreamStatus.STOPPED
