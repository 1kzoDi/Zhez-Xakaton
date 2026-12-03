"""Video Engine package: unified VideoSource, FFmpeg/OpenCV backends, diagnostics, and worker."""

from vehicle_analytics.video_engine.base import SourceMetadata, VideoFrame, VideoSource
from vehicle_analytics.video_engine.diagnostics import DiagnosticsTracker
from vehicle_analytics.video_engine.ffmpeg_pipe import FFmpegPipeReader, probe_video_stream, resolve_ffmpeg_binary
from vehicle_analytics.video_engine.sources import (
    MP4VideoSource,
    RTSPVideoSource,
    WebcamVideoSource,
    create_video_source,
    infer_source_type,
)
from vehicle_analytics.video_engine.worker import VideoStreamWorker

__all__ = [
    "DiagnosticsTracker",
    "FFmpegPipeReader",
    "MP4VideoSource",
    "RTSPVideoSource",
    "SourceMetadata",
    "VideoFrame",
    "VideoSource",
    "VideoStreamWorker",
    "WebcamVideoSource",
    "create_video_source",
    "infer_source_type",
    "probe_video_stream",
    "resolve_ffmpeg_binary",
]
