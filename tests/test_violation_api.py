"""REST API tests for managing cameras, normalized polygonal zones, and CameraSettings."""

from __future__ import annotations

import httpx
import pytest

from violation_engine import AnchorMethod, ViolationEngine, create_violation_app


@pytest.mark.asyncio
async def test_zones_and_camera_settings_rest_api() -> None:
    engine = ViolationEngine()
    app = create_violation_app(engine)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Create camera with initial normalized zone
        create_resp = await client.post(
            "/api/v1/ylg/cameras",
            json={
                "id": "cam-zhez-01",
                "name": "Абая - Сатпаева",
                "source": "rtsp://10.0.0.10:554/stream1",
                "source_kind": "rtsp",
                "zones": [
                    {
                        "id": "zone-north",
                        "name": "Северная жёлтая линия",
                        "polygon": [
                            {"x": 0.10, "y": 0.50},
                            {"x": 0.45, "y": 0.50},
                            {"x": 0.45, "y": 0.90},
                            {"x": 0.10, "y": 0.90},
                        ],
                    }
                ],
            },
        )
        assert create_resp.status_code == 201
        cam_data = create_resp.json()
        assert len(cam_data["zones"]) == 1
        assert cam_data["settings"]["detection_stationary_seconds"] == 120.0
        assert cam_data["settings"]["confirmation_grace_seconds"] == 60.0

        # 2. Add a second polygonal prohibition zone on the same camera
        z2_resp = await client.post(
            "/api/v1/ylg/cameras/cam-zhez-01/zones",
            json={
                "id": "zone-south",
                "name": "Южная жёлтая линия",
                "polygon": [
                    {"x": 0.55, "y": 0.45},
                    {"x": 0.95, "y": 0.45},
                    {"x": 0.95, "y": 0.85},
                ],
            },
        )
        assert z2_resp.status_code == 201
        zones = (await client.get("/api/v1/ylg/cameras/cam-zhez-01/zones")).json()
        assert len(zones) == 2

        # 3. Reject out-of-bounds non-normalized coordinates (> 1.0)
        bad_zone = await client.post(
            "/api/v1/ylg/cameras/cam-zhez-01/zones",
            json={
                "name": "Invalid Pixel Coordinates",
                "polygon": [
                    {"x": 100.0, "y": 200.0},
                    {"x": 300.0, "y": 200.0},
                    {"x": 300.0, "y": 400.0},
                ],
            },
        )
        assert bad_zone.status_code == 422

        # 4. Update zone polygon
        upd_zone = await client.put(
            "/api/v1/ylg/cameras/cam-zhez-01/zones/zone-south",
            json={
                "name": "Южная жёлтая линия (обновлена)",
                "polygon": [
                    {"x": 0.50, "y": 0.40},
                    {"x": 0.95, "y": 0.40},
                    {"x": 0.95, "y": 0.90},
                    {"x": 0.50, "y": 0.90},
                ],
                "enabled": True,
            },
        )
        assert upd_zone.status_code == 200
        assert len(upd_zone.json()["polygon"]) == 4

        # 5. Patch CameraSettings thresholds & anchor method
        patch_resp = await client.patch(
            "/api/v1/ylg/cameras/cam-zhez-01/settings",
            json={
                "detection_stationary_seconds": 90.0,
                "confirmation_grace_seconds": 45.0,
                "zone_anchor_method": AnchorMethod.BOTTOM_FOOTPRINT_MAJORITY.value,
                "stationary_max_displacement_norm": 0.02,
            },
        )
        assert patch_resp.status_code == 200
        patched = patch_resp.json()
        assert patched["detection_stationary_seconds"] == 90.0
        assert patched["confirmation_grace_seconds"] == 45.0
        assert patched["zone_anchor_method"] == "bottom_footprint_majority"

        # 6. Delete one zone and verify
        del_resp = await client.delete("/api/v1/ylg/cameras/cam-zhez-01/zones/zone-north")
        assert del_resp.status_code == 204
        remaining = (await client.get("/api/v1/ylg/cameras/cam-zhez-01/zones")).json()
        assert [z["id"] for z in remaining] == ["zone-south"]
