"""FFmpeg subprocess video reader and binary discovery."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np

logger = logging.getLogger(__name__)

_RESOLUTION_RE = re.compile(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})")
_FPS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:fps|tbr)")


@dataclass(slots=True)
class ProbeInfo:
    """Probed video stream geometry and frame rate."""

    width: int
    height: int
    fps: float


def resolve_ffmpeg_binary() -> str | None:
    """Locate ffmpeg binary from system PATH or bundled imageio-ffmpeg."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def probe_video_stream(
    source: str,
    ffmpeg_bin: str | None = None,
    is_rtsp: bool = False,
    timeout_sec: float = 10.0,
) -> ProbeInfo | None:
    """Probe resolution and FPS using `ffmpeg -i` stderr output."""
    binary = ffmpeg_bin or resolve_ffmpeg_binary()
    if not binary:
        return None

    cmd = [binary, "-hide_banner"]
    if is_rtsp:
        cmd.extend(["-rtsp_transport", "tcp", "-rw_timeout", str(int(timeout_sec * 1_000_000))])
    cmd.extend(["-i", source])

    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning("FFmpeg probe failed for %s: %s", source, exc)
        return None

    stderr = proc.stderr or ""
    res_match = _RESOLUTION_RE.search(stderr)
    if not res_match:
        return None

    width = int(res_match.group(1))
    height = int(res_match.group(2))
    fps_match = _FPS_RE.search(stderr)
    fps = float(fps_match.group(1)) if fps_match else 25.0
    return ProbeInfo(width=width, height=height, fps=fps)


class FFmpegPipeReader:
    """Reads raw BGR24 frames from an FFmpeg subprocess stdout pipe."""

    def __init__(
        self,
        source: str,
        is_rtsp: bool = False,
        width: int | None = None,
        height: int | None = None,
        ffmpeg_bin: str | None = None,
        timeout_sec: float = 10.0,
    ) -> None:
        self._source = source
        self._is_rtsp = is_rtsp
        self._requested_width = width
        self._requested_height = height
        self._ffmpeg_bin = ffmpeg_bin or resolve_ffmpeg_binary()
        self._timeout_sec = timeout_sec

        self._proc: subprocess.Popen[bytes] | None = None
        self.width: int = 0
        self.height: int = 0
        self.fps: float = 0.0
        self._frame_bytes: int = 0

    @property
    def is_opened(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def open(self) -> bool:
        self.release()
        if not self._ffmpeg_bin:
            logger.error("FFmpeg binary is not available.")
            return False

        if self._requested_width and self._requested_height:
            self.width = self._requested_width
            self.height = self._requested_height
            self.fps = 25.0
        else:
            info = probe_video_stream(
                self._source,
                ffmpeg_bin=self._ffmpeg_bin,
                is_rtsp=self._is_rtsp,
                timeout_sec=self._timeout_sec,
            )
            if info is None:
                logger.warning("FFmpeg could not probe stream: %s", self._source)
                return False
            self.width = info.width
            self.height = info.height
            self.fps = info.fps

        self._frame_bytes = self.width * self.height * 3
        cmd = [self._ffmpeg_bin, "-hide_banner", "-loglevel", "error"]
        if self._is_rtsp:
            cmd.extend(
                [
                    "-rtsp_transport",
                    "tcp",
                    "-fflags",
                    "nobuffer",
                    "-flags",
                    "low_delay",
                    "-rw_timeout",
                    str(int(self._timeout_sec * 1_000_000)),
                ]
            )
        cmd.extend(["-i", self._source])
        if self._requested_width and self._requested_height:
            cmd.extend(["-vf", f"scale={self.width}:{self.height}"])
        cmd.extend(["-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"])

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=self._frame_bytes * 2,
            )
            return True
        except OSError as exc:
            logger.error("Failed to start FFmpeg process: %s", exc)
            self._proc = None
            return False

    def read(self) -> tuple[bool, np.ndarray | None, datetime, float]:
        if not self._proc or self._proc.stdout is None:
            return False, None, datetime.now(timezone.utc), time.monotonic()

        raw = self._proc.stdout.read(self._frame_bytes)
        now = datetime.now(timezone.utc)
        mono = time.monotonic()
        if len(raw) != self._frame_bytes:
            return False, None, now, mono

        frame = np.frombuffer(raw, dtype=np.uint8).reshape((self.height, self.width, 3)).copy()
        return True, frame, now, mono

    def release(self) -> None:
        if self._proc is None:
            return
        proc = self._proc
        self._proc = None
        try:
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
        except OSError:
            pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)
