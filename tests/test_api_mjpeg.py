"""Tests for protected MJPEG streaming endpoint and camera management API."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest

from vehicle_analytics.api import create_app
from vehicle_analytics.config import Settings
from vehicle_analytics.tracking import RawDetection


class StubDetector:
    """Deterministic detector stub strictly for HTTP/MJPEG API unit testing."""

    device_active = "cpu"

    def detect(self, image_bgr: np.ndarray, conf_threshold: float | None = None) -> list[RawDetection]:
        return [
            RawDetection(
                bbox=(40.0, 50.0, 180.0, 160.0),
                confidence=0.92,
                class_id=2,
                class_name="car",
            )
        ]


def _make_video(path: Path, frames: int = 30) -> Path:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (320, 240))
    for i in range(frames):
        frame = np.full((240, 320, 3), (i * 8) % 255, dtype=np.uint8)
        writer.write(frame)
    writer.release()
    return path


@pytest.mark.asyncio
async def test_protected_endpoints_reject_unauthorized() -> None:
    settings = Settings(api_token="super-secret-token")
    app = create_app(settings=settings, detector=StubDetector())
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/api/v1/health")).status_code == 200
        assert (await client.get("/api/v1/cameras")).status_code == 401
        assert (await client.get("/api/v1/streams/cam1/mjpeg")).status_code == 401
        resp_wrong = await client.get(
            "/api/v1/streams/cam1/mjpeg",
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert resp_wrong.status_code == 401


@pytest.mark.asyncio
async def test_camera_lifecycle_detections_and_protected_mjpeg(tmp_path: Path) -> None:
    video_path = _make_video(tmp_path / "loop.mp4", frames=20)
    token = "test-api-token-123"
    settings = Settings(api_token=token, mjpeg_max_fps=60.0)
    app = create_app(settings=settings, detector=StubDetector())
    auth_headers = {"Authorization": f"Bearer {token}"}
    transport = httpx.ASGITransport(app=app)

    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Register camera
            resp = await client.post(
                "/api/v1/cameras",
                headers=auth_headers,
                json={
                    "camera_id": "cam-test",
                    "source": str(video_path),
                    "source_type": "mp4",
                    "backend": "opencv",
                    "loop": True,
                    "target_fps": 30.0,
                },
            )
            assert resp.status_code == 201

            # Wait for frames to be processed
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                d = await client.get("/api/v1/cameras/cam-test/diagnostics", headers=auth_headers)
                assert d.status_code == 200
                if d.json()["frame_count"] >= 3:
                    break
                await asyncio.sleep(0.05)

            diag_data = (
                await client.get("/api/v1/cameras/cam-test/diagnostics", headers=auth_headers)
            ).json()
            assert diag_data["camera_id"] == "cam-test"
            assert diag_data["frame_count"] >= 3
            assert diag_data["status"] == "running"

            # Check VehicleDetection schema fields
            det_resp = await client.get("/api/v1/cameras/cam-test/detections", headers=auth_headers)
            assert det_resp.status_code == 200
            dets = det_resp.json()
            assert len(dets) >= 1
            first = dets[0]
            assert set(first.keys()) == {
                "track_id",
                "bbox",
                "class_name",
                "confidence",
                "timestamp",
                "camera_id",
            }
            assert first["class_name"] == "car"
            assert first["camera_id"] == "cam-test"

            # Stream 2 frames from protected MJPEG endpoint using X-API-Key
            async with client.stream(
                "GET",
                "/api/v1/streams/cam-test/mjpeg?max_frames=2",
                headers={"X-API-Key": token},
            ) as mjpeg_resp:
                assert mjpeg_resp.status_code == 200
                assert "multipart/x-mixed-replace" in mjpeg_resp.headers["content-type"]
                body = b"".join([chunk async for chunk in mjpeg_resp.aiter_bytes()])
                assert b"--frame\r\n" in body
                assert b"Content-Type: image/jpeg\r\n" in body
                assert b"\xff\xd8" in body and b"\xff\xd9" in body

            # Delete camera cleanly
            del_resp = await client.delete("/api/v1/cameras/cam-test", headers=auth_headers)
            assert del_resp.status_code == 204
            assert (
                await client.get("/api/v1/cameras/cam-test/diagnostics", headers=auth_headers)
            ).status_code == 404
    finally:
        app.state.stream_manager.shutdown()
