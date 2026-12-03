"""End-to-end integration test: MP4 stream -> Detection -> ByteTrack -> Plate OCR -> ViolationEngine -> SQLite -> Telegram & Excel."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest
from openpyxl import load_workbook
from pydantic import SecretStr

from backend.app import create_backend_app
from backend.config import BackendSettings
from backend.telegram_notifier import TelegramNotifier
from plate_recognition.config import PlateRecognitionConfig
from plate_recognition.detector import PlateDetector
from plate_recognition.ocr import PlateOCR
from plate_recognition.schemas import PlateBox
from plate_recognition.service import PlateRecognitionService
from vehicle_analytics.tracking import RawDetection


class _TwoScenarioDetector:
    """Emits two cars in an MP4 video:
    - Left car (zone-left): stops from frame 1..15, then drives out at frame 16..22 -> RESOLVED
    - Right car (zone-right): stays stationary across all frames 1..25 -> CONFIRMED
    """

    device_active = "cpu"

    def __init__(self) -> None:
        self._call = 0

    def detect(self, image_bgr: np.ndarray, conf_threshold: float | None = None) -> list[RawDetection]:
        self._call += 1
        dets: list[RawDetection] = [
            # Stationary car in right zone (bottom-center = 240/320=0.75, 180/240=0.75)
            RawDetection(bbox=(210.0, 120.0, 270.0, 180.0), confidence=0.93, class_id=2, class_name="car"),
        ]
        if self._call <= 12:
            # Stationary car in left zone (bottom-center = 80/320=0.25, 150/240=0.625 -> inside y=[0.50..0.95])
            dets.append(
                RawDetection(bbox=(50.0, 90.0, 110.0, 150.0), confidence=0.91, class_id=2, class_name="car")
            )
        else:
            # Drives smoothly upward out of left zone (20px/frame -> high IoU for ByteTrack, crosses y<120)
            dy = min(80.0, (self._call - 12) * 20.0)
            dets.append(
                RawDetection(
                    bbox=(50.0, 90.0 - dy, 110.0, 150.0 - dy),
                    confidence=0.91,
                    class_id=2,
                    class_name="car",
                )
            )
        return dets


class _StubPlateDet(PlateDetector):
    @property
    def backend_name(self) -> str:
        return "e2e-plate-det"

    def detect(self, image_bgr: np.ndarray) -> list[PlateBox]:
        return [PlateBox(bbox=(5.0, 5.0, 50.0, 25.0), confidence=0.95, source=self.backend_name)]


class _StubPlateOCR(PlateOCR):
    def recognize(self, plate_bgr: np.ndarray) -> tuple[str, float]:
        return "777 KBM 20", 0.94


def _write_test_mp4(path: Path, frames: int = 25, fps: float = 5.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (320, 240))
    assert writer.isOpened()
    for i in range(frames):
        img = np.full((240, 320, 3), 60 + (i % 40), dtype=np.uint8)
        writer.write(img)
    writer.release()
    return path


@pytest.mark.asyncio
async def test_full_end_to_end_stream_both_jury_scenarios(tmp_path: Path) -> None:
    """Verifies the complete live pipeline for BOTH mandatory TZ scenarios:
    - Scenario A: detected at 2.0s (frame 10 @ 5fps), leaves at 3.2s (frame 16) before +2.0s grace -> RESOLVED (no Telegram alert!)
    - Scenario B: detected at 2.0s (frame 10 @ 5fps), stays past 4.0s (frame 20) -> CONFIRMED + 2 evidence frames + Telegram photo alert + Excel card!
    """
    mp4_path = _write_test_mp4(tmp_path / "e2e_road.mp4", frames=25, fps=5.0)
    tg_requests: list[str] = []

    def tg_handler(req: httpx.Request) -> httpx.Response:
        tg_requests.append(str(req.url))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    cfg = BackendSettings(
        database_path=tmp_path / "db" / "e2e.sqlite3",
        evidence_dir=tmp_path / "db" / "evidences",
        pbkdf2_iterations=100_000,
        bootstrap_admin_username="admin",
        bootstrap_admin_password="AdminE2EPassword!1",
        mjpeg_max_fps=60.0,
        detect_every_n_frames=1,
        telegram_bot_token=SecretStr("111:E2E_TOKEN"),
        telegram_send_photos=True,
    )
    plate_svc = PlateRecognitionService(
        config=PlateRecognitionConfig(
            ocr_frame_interval=5,
            storage_dir=tmp_path / "db" / "plates",
            save_frames=True,
        ),
        detector=_StubPlateDet(),
        ocr=_StubPlateOCR(),
    )

    app = create_backend_app(
        settings=cfg,
        detector=_TwoScenarioDetector(),
        plate_service=plate_svc,
    )
    # Attach mock HTTP client onto coordinator's telegram_notifier
    app.state.coordinator.telegram_notifier = TelegramNotifier(
        settings=cfg,
        db=app.state.db,
        http_client=httpx.Client(transport=httpx.MockTransport(tg_handler)),
    )

    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "admin", "password": "AdminE2EPassword!1"},
                )
            ).json()["access_token"]
            hdr = {"Authorization": f"Bearer {tok}"}

            # Add Telegram recipient
            await client.post(
                "/api/v1/notification-recipients",
                headers=hdr,
                json={
                    "name": "Jury Demo Officer",
                    "department": "УЦТ",
                    "channel": "telegram",
                    "destination": "987654321",
                    "enabled": True,
                },
            )

            # Register MP4 camera with 2 zones and fast demo thresholds (2.0s detect + 2.0s grace)
            create_cam = await client.post(
                "/api/v1/cameras",
                headers=hdr,
                json={
                    "id": "cam-e2e",
                    "name": "Демо-перекрёсток Улытау",
                    "source": str(mp4_path),
                    "source_kind": "mp4",
                    "enabled": True,
                    "start_stream": False,
                    "settings": {
                        "detection_stationary_seconds": 2.0,
                        "confirmation_grace_seconds": 2.0,
                        "stationary_min_samples": 2,
                    },
                    "zones": [
                        {
                            "id": "zone-left",
                            "name": "Левая полоса",
                            "polygon": [
                                {"x": 0.10, "y": 0.50},
                                {"x": 0.45, "y": 0.50},
                                {"x": 0.45, "y": 0.95},
                                {"x": 0.10, "y": 0.95},
                            ],
                        },
                        {
                            "id": "zone-right",
                            "name": "Правая полоса",
                            "polygon": [
                                {"x": 0.55, "y": 0.50},
                                {"x": 0.95, "y": 0.50},
                                {"x": 0.95, "y": 0.95},
                                {"x": 0.55, "y": 0.95},
                            ],
                        },
                    ],
                },
            )
            assert create_cam.status_code == 201

            # Start non-looping MP4 stream so all 25 frames play once end-to-end
            app.state.coordinator.start_camera_stream("cam-e2e", loop_mp4=False)

            for _ in range(60):
                viols = (await client.get("/api/v1/violations", headers=hdr)).json()["items"]
                statuses = {v["zone_id"]: v["violation_status"] for v in viols}
                if (
                    statuses.get("zone-left") == "RESOLVED"
                    and statuses.get("zone-right") == "CONFIRMED"
                    and len(tg_requests) >= 1
                ):
                    break
                await asyncio.sleep(0.05)

            journal = (await client.get("/api/v1/violations", headers=hdr)).json()["items"]
            by_zone = {v["zone_id"]: v for v in journal}
            assert set(by_zone.keys()) == {"zone-left", "zone-right"}
            assert by_zone["zone-left"]["violation_status"] == "RESOLVED"
            assert by_zone["zone-right"]["violation_status"] == "CONFIRMED"
            assert by_zone["zone-right"]["plate_number"] == "777 KBM 20"
            assert by_zone["zone-right"]["evidence_count"] == 2

            # Exactly ONE Telegram photo notification sent (strictly for CONFIRMED, never RESOLVED!)
            assert len(tg_requests) == 1
            assert tg_requests[0].endswith("/sendPhoto")

            # Export CONFIRMED card to Excel with 2 embedded frames
            conf_id = by_zone["zone-right"]["id"]
            xlsx = await client.get(f"/api/v1/export/violations/{conf_id}.xlsx", headers=hdr)
            assert xlsx.status_code == 200
            wb = load_workbook(io.BytesIO(xlsx.content))
            assert len(wb["Карточка нарушения"]._images) == 2
    finally:
        app.state.coordinator.shutdown()
