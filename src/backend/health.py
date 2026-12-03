"""Comprehensive health-check diagnostics for Backend, SQLite DB, GPU, AI Models, and Video Sources."""

from __future__ import annotations

import ctypes
import importlib.util
import sys
import time
from typing import Any

import onnxruntime as ort

from backend import __version__
from backend.config import BackendSettings
from backend.database import SQLiteDatabase
from backend.services import YellowLineCoordinator
from vehicle_analytics.detection.yolox import preload_cuda_runtime_dlls


def _probe_gpu_status() -> dict[str, Any]:
    """Inspect ONNX Runtime CUDA provider and runtime library availability without crashing."""
    preload_cuda_runtime_dlls()
    providers = ort.get_available_providers()
    if "CUDAExecutionProvider" not in providers:
        return {
            "status": "cpu_fallback",
            "active_device": "cpu",
            "cuda_provider_listed": False,
            "available_providers": providers,
            "note": "CUDAExecutionProvider not installed; CPU fallback active.",
        }

    # On Windows, onnxruntime-gpu 1.32 requires cublasLt64_13.dll / cudart64_*.dll in PATH
    cuda_dll_ok = True
    missing_lib: str | None = None
    if sys.platform.startswith("win"):
        try:
            ctypes.WinDLL("cublasLt64_13.dll")
        except OSError:
            cuda_dll_ok = False
            missing_lib = "cublasLt64_13.dll (CUDA 13.x / cuDNN 9.x runtime)"
    else:
        try:
            ctypes.CDLL("libcublasLt.so.13")
        except OSError:
            try:
                ctypes.CDLL("libcublasLt.so.12")
            except OSError:
                cuda_dll_ok = False
                missing_lib = "libcublasLt.so (CUDA / cuDNN runtime)"

    if cuda_dll_ok:
        return {
            "status": "cuda_available",
            "active_device": "cuda",
            "cuda_provider_listed": True,
            "available_providers": providers,
            "note": "NVIDIA CUDA runtime libraries detected.",
        }
    return {
        "status": "cpu_fallback",
        "active_device": "cpu",
        "cuda_provider_listed": True,
        "available_providers": providers,
        "note": f"Missing {missing_lib}; automatic CPU fallback active.",
    }


def _probe_models_status(settings: BackendSettings) -> dict[str, Any]:
    """Check presence of pretrained YOLOX weights, plate detector package, and PaddleOCR."""
    yolox_file = settings.models_dir / f"{settings.yolox_variant}.onnx"
    yolox_ready = yolox_file.is_file() and yolox_file.stat().st_size > 1024
    plate_det_installed = importlib.util.find_spec("open_image_models") is not None
    paddle_installed = importlib.util.find_spec("paddleocr") is not None
    ffmpeg_installed = importlib.util.find_spec("imageio_ffmpeg") is not None

    all_ready = yolox_ready and plate_det_installed and paddle_installed
    return {
        "status": "ok" if all_ready else "degraded",
        "yolox_variant": settings.yolox_variant,
        "yolox_weights_ready": yolox_ready,
        "plate_detector_installed": plate_det_installed,
        "paddleocr_installed": paddle_installed,
        "ffmpeg_backend_installed": ffmpeg_installed,
    }


def _probe_video_sources(
    db: SQLiteDatabase,
    coord: YellowLineCoordinator,
    include_per_camera: bool = False,
) -> dict[str, Any]:
    """Summarize registered cameras and live stream workers without exposing RTSP addresses."""
    cameras = db.list_cameras_public()
    diagnostics = coord.stream_manager.list_diagnostics()

    running = sum(1 for d in diagnostics if d.status.value == "running")
    reconnecting = sum(1 for d in diagnostics if d.status.value == "reconnecting")
    errored = sum(1 for d in diagnostics if d.status.value == "error")

    overall = "ok"
    if errored > 0:
        overall = "degraded"
    elif reconnecting > 0 and running == 0:
        overall = "reconnecting"

    payload: dict[str, Any] = {
        "status": overall,
        "registered_cameras": len(cameras),
        "enabled_cameras": sum(1 for c in cameras if c.enabled),
        "active_workers": len(diagnostics),
        "running_streams": running,
        "reconnecting_streams": reconnecting,
        "error_streams": errored,
    }
    if include_per_camera:
        payload["streams"] = [
            {
                "camera_id": d.camera_id,
                "status": d.status.value,
                "processing_fps": d.processing_fps,
                "total_latency_ms": d.total_latency_ms,
                "reconnect_count": d.reconnect_count,
                "device_active": d.device_active,
            }
            for d in diagnostics
        ]
    return payload


def build_health_report(
    settings: BackendSettings,
    db: SQLiteDatabase,
    coord: YellowLineCoordinator,
    started_monotonic: float,
    detailed: bool = False,
) -> dict[str, Any]:
    """Build structured health report across backend, database, GPU, models, and video sources."""
    db_health = db.check_health()
    gpu_health = _probe_gpu_status()
    models_health = _probe_models_status(settings)
    video_health = _probe_video_sources(db, coord, include_per_camera=detailed)

    spa_index = settings.frontend_dist_dir / "index.html"
    frontend_ready = spa_index.is_file()

    overall_ok = db_health["status"] == "ok"
    overall_status = "ok" if overall_ok else "error"
    if overall_ok and (models_health["status"] != "ok" or video_health["status"] == "degraded"):
        overall_status = "degraded"

    summary = {
        "status": overall_status,
        "version": __version__,
        "components": {
            "backend": {
                "status": "ok",
                "uptime_seconds": round(max(0.0, time.monotonic() - started_monotonic), 1),
                "frontend_bundle_ready": frontend_ready,
                "timezone": settings.display_timezone,
            },
            "database": db_health,
            "gpu": (
                gpu_health
                if detailed
                else {
                    "status": gpu_health["status"],
                    "active_device": gpu_health["active_device"],
                }
            ),
            "models": models_health,
            "video_sources": video_health,
        },
    }
    return summary
