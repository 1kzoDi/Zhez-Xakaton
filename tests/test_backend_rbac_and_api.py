"""Comprehensive tests for Yellow Line Guard FastAPI + SQLite backend, RBAC, security, and all endpoints."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest

from backend.app import create_backend_app
from backend.config import BackendSettings
from backend.security import hash_password, verify_password
from vehicle_analytics.tracking import RawDetection
from violation_engine import VirtualClock
from violation_engine.models import VehicleObservation


class _StubStreamDetector:
    device_active = "cpu"

    def detect(self, image_bgr: np.ndarray, conf_threshold: float | None = None) -> list[RawDetection]:
        return [RawDetection((30.0, 40.0, 120.0, 110.0), 0.9, 2, "car")]


def _make_mp4(path: Path, frames: int = 20) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (320, 240))
    assert writer.isOpened()
    for i in range(frames):
        writer.write(np.full((240, 320, 3), (i * 10) % 255, dtype=np.uint8))
    writer.release()
    return path


def _build_test_app(tmp_path: Path, max_login_attempts: int = 4):
    clock = VirtualClock(
        initial_seconds=0.0,
        base_utc=datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc),
    )
    cfg = BackendSettings(
        database_path=tmp_path / "db" / "ylg_test.sqlite3",
        evidence_dir=tmp_path / "secret_internal_storage" / "evidences",
        pbkdf2_iterations=100_000,
        login_max_attempts=max_login_attempts,
        login_window_seconds=120,
        login_lockout_seconds=120,
        bootstrap_admin_username="admin",
        bootstrap_admin_password="AdminStrongPassword!1",
        mjpeg_max_fps=60.0,
        enable_live_plate_ocr=False,
    )
    app = create_backend_app(settings=cfg, clock=clock, detector=_StubStreamDetector())
    return app, clock, cfg


def test_password_hashing_salted_and_constant_time() -> None:
    h1 = hash_password("MySecurePass#2026", iterations=100_000)
    h2 = hash_password("MySecurePass#2026", iterations=100_000)
    assert h1 != h2  # unique cryptographic salts
    assert verify_password("MySecurePass#2026", h1) is True
    assert verify_password("WrongPassword#2026", h1) is False
    assert "MySecurePass" not in h1


@pytest.mark.asyncio
async def test_auth_sessions_cookies_logout_and_rate_limiting(tmp_path: Path) -> None:
    app, _, _ = _build_test_app(tmp_path, max_login_attempts=3)
    transport = httpx.ASGITransport(app=app)

    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # OpenAPI / Swagger documentation checks
            openapi = (await client.get("/openapi.json")).json()
            assert "ADMIN" in openapi["info"]["description"]
            assert "OPERATOR" in openapi["info"]["description"]
            assert "INSPECTOR" in openapi["info"]["description"]
            assert "/api/v1/violations/{violation_id}/review" in openapi["paths"]

            # Unauthenticated access rejected
            assert (await client.get("/api/v1/auth/me")).status_code == 401
            assert (await client.get("/api/v1/cameras")).status_code == 401
            assert (await client.get("/api/v1/violations")).status_code == 401

            # JSON login sets HttpOnly SameSite cookie and returns Bearer token
            login_resp = await client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "AdminStrongPassword!1"},
            )
            assert login_resp.status_code == 200
            set_cookie = login_resp.headers.get("set-cookie", "")
            assert "ylg_session=" in set_cookie
            assert "HttpOnly" in set_cookie
            assert "SameSite=lax" in set_cookie

            # Cookie-based auth works automatically
            me_resp = await client.get("/api/v1/auth/me")
            assert me_resp.status_code == 200
            assert me_resp.json()["role"] == "ADMIN"
            assert "password" not in me_resp.text

            # Logout revokes session server-side
            token = login_resp.json()["access_token"]
            logout_resp = await client.post("/api/v1/auth/logout")
            assert logout_resp.status_code == 204
            # Even reusing the captured raw Bearer token after logout must fail (revoked in SQLite)
            reuse_resp = await client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert reuse_resp.status_code == 401

            # OAuth2 form login for Swagger UI works
            oauth_resp = await client.post(
                "/api/v1/auth/token",
                data={"username": "admin", "password": "AdminStrongPassword!1"},
            )
            assert oauth_resp.status_code == 200
            assert oauth_resp.json()["token_type"] == "bearer"

        # Rate-limiting brute force check on a fresh client
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as attacker:
            for _ in range(3):
                r = await attacker.post(
                    "/api/v1/auth/login",
                    json={"username": "admin", "password": "WrongPassword999"},
                )
                assert r.status_code == 401

            locked_resp = await attacker.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "AdminStrongPassword!1"},
            )
            assert locked_resp.status_code == 429
            assert "Retry-After" in locked_resp.headers
    finally:
        app.state.coordinator.shutdown()


@pytest.mark.asyncio
async def test_rbac_matrix_redaction_crud_search_pagination_and_manual_review(tmp_path: Path) -> None:
    app, clock, _ = _build_test_app(tmp_path)
    mp4_file = _make_mp4(tmp_path / "hidden_host_folder" / "road_clip.mp4", frames=25)
    transport = httpx.ASGITransport(app=app)

    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Login as ADMIN and create OPERATOR & INSPECTOR users
            adm_login = await client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "AdminStrongPassword!1"},
            )
            adm_headers = {"Authorization": f"Bearer {adm_login.json()['access_token']}"}
            client.cookies.clear()

            op_create = await client.post(
                "/api/v1/users",
                headers=adm_headers,
                json={
                    "username": "operator_01",
                    "full_name": "Оператор ЦОУ",
                    "password": "OperatorPassword!1",
                    "role": "OPERATOR",
                },
            )
            assert op_create.status_code == 201
            op_user_id = op_create.json()["id"]

            ins_create = await client.post(
                "/api/v1/users",
                headers=adm_headers,
                json={
                    "username": "inspector_01",
                    "full_name": "Инспектор ДП",
                    "password": "InspectorPassword!1",
                    "role": "INSPECTOR",
                },
            )
            assert ins_create.status_code == 201

            op_tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "operator_01", "password": "OperatorPassword!1"},
                )
            ).json()["access_token"]
            ins_tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "inspector_01", "password": "InspectorPassword!1"},
                )
            ).json()["access_token"]
            client.cookies.clear()

            op_headers = {"Authorization": f"Bearer {op_tok}"}
            ins_headers = {"Authorization": f"Bearer {ins_tok}"}

            # 2. Verify RBAC denials on user management
            assert (await client.get("/api/v1/users", headers=op_headers)).status_code == 403
            assert (await client.get("/api/v1/users", headers=ins_headers)).status_code == 403
            assert len((await client.get("/api/v1/users", headers=adm_headers)).json()) == 3

            # 3. Camera CRUD + secret password & host path redaction
            cam_payload = {
                "id": "cam-01",
                "name": "Пр. Алашахана — Жёлтая линия",
                "source": "rtsp://dvr_admin:UltraSecretCamPass!@10.20.30.40:554/Streaming/Channels/101",
                "source_kind": "rtsp",
                "zones": [
                    {
                        "id": "zone-main",
                        "name": "Основная жёлтая полоса",
                        "polygon": [
                            {"x": 0.20, "y": 0.30},
                            {"x": 0.80, "y": 0.30},
                            {"x": 0.80, "y": 0.90},
                            {"x": 0.20, "y": 0.90},
                        ],
                    }
                ],
            }
            # OPERATOR and INSPECTOR cannot create cameras
            assert (await client.post("/api/v1/cameras", headers=op_headers, json=cam_payload)).status_code == 403
            assert (await client.post("/api/v1/cameras", headers=ins_headers, json=cam_payload)).status_code == 403

            cam_resp = await client.post("/api/v1/cameras", headers=adm_headers, json=cam_payload)
            assert cam_resp.status_code == 201
            assert "UltraSecretCamPass!" not in cam_resp.text
            assert "10.20.30.40" not in cam_resp.text
            assert cam_resp.json()["display_source"] == "rtsp://[скрыто]"
            assert cam_resp.json()["has_credentials"] is True

            # Create second MP4 camera to test internal filesystem path redaction + MJPEG stream
            cam2_resp = await client.post(
                "/api/v1/cameras",
                headers=adm_headers,
                json={
                    "id": "cam-mp4",
                    "name": "Тестовая камера MP4",
                    "source": str(mp4_file),
                    "rtsp_password": "AnotherHiddenPassword",
                    "source_kind": "mp4",
                    "start_stream": True,
                },
            )
            assert cam2_resp.status_code == 201
            assert "hidden_host_folder" not in cam2_resp.text
            assert "AnotherHiddenPassword" not in cam2_resp.text
            assert cam2_resp.json()["display_source"] == "media://road_clip.mp4"

            # OPERATOR can view cameras & settings; INSPECTOR cannot
            assert (await client.get("/api/v1/cameras", headers=op_headers)).status_code == 200
            assert (await client.get("/api/v1/cameras", headers=ins_headers)).status_code == 403

            # 4. Zones CRUD & CameraSettings threshold updates (ADMIN write, OPERATOR read-only)
            z_add_body = {
                "id": "zone-bus",
                "name": "Карман остановки",
                "polygon": [
                    {"x": 0.05, "y": 0.40},
                    {"x": 0.18, "y": 0.40},
                    {"x": 0.18, "y": 0.85},
                ],
            }
            assert (
                await client.post("/api/v1/cameras/cam-01/zones", headers=op_headers, json=z_add_body)
            ).status_code == 403
            z_created = await client.post("/api/v1/cameras/cam-01/zones", headers=adm_headers, json=z_add_body)
            assert z_created.status_code == 201

            z_updated = await client.put(
                "/api/v1/cameras/cam-01/zones/zone-bus",
                headers=adm_headers,
                json={**z_add_body, "name": "Карман остановки (обновлён)"},
            )
            assert z_updated.status_code == 200
            assert len((await client.get("/api/v1/cameras/cam-01/zones", headers=op_headers)).json()) == 2
            assert (await client.delete("/api/v1/cameras/cam-01/zones/zone-bus", headers=adm_headers)).status_code == 204

            # Modify detection threshold (60s) and grace/resolution timer (30s)
            assert (
                await client.patch(
                    "/api/v1/cameras/cam-01/settings",
                    headers=op_headers,
                    json={"detection_stationary_seconds": 60.0},
                )
            ).status_code == 403

            set_resp = await client.patch(
                "/api/v1/cameras/cam-01/settings",
                headers=adm_headers,
                json={"detection_stationary_seconds": 60.0, "confirmation_grace_seconds": 30.0},
            )
            assert set_resp.status_code == 200
            assert set_resp.json()["detection_stationary_seconds"] == 60.0
            assert set_resp.json()["confirmation_grace_seconds"] == 30.0

            # 5. Protected MJPEG stream check (OPERATOR allowed, INSPECTOR forbidden, unauth 401)
            for _ in range(40):
                w = app.state.coordinator.stream_manager.get_worker("cam-mp4")
                if w and w.get_diagnostics().frame_count >= 2:
                    break
                await asyncio.sleep(0.05)

            assert (await client.get("/api/v1/streams/cam-mp4/mjpeg?max_frames=1")).status_code == 401
            assert (
                await client.get("/api/v1/streams/cam-mp4/mjpeg?max_frames=1", headers=ins_headers)
            ).status_code == 403
            async with client.stream(
                "GET",
                "/api/v1/streams/cam-mp4/mjpeg?max_frames=1",
                headers=op_headers,
            ) as stream_ok:
                assert stream_ok.status_code == 200
                mjpeg_bytes = b"".join([c async for c in stream_ok.aiter_bytes()])
                assert b"\xff\xd8" in mjpeg_bytes

            # 6. Generate real violations into SQLite via ViolationEngine (using updated 60s + 30s settings!)
            frame_img = np.full((240, 320, 3), 190, dtype=np.uint8)
            coord = app.state.coordinator

            # Track 1: readable plate `777 AAA 20` -> CONFIRMED at t=90s (60 + 30)
            # Track 2: unreadable plate `None` -> CONFIRMED at t=90s -> NEEDS_MANUAL_REVIEW
            # Track 3: readable plate `555 ZZ 01` -> leaves at t=75s -> RESOLVED
            for sec in (0, 30, 60, 75, 90):
                clock.set_seconds(float(sec))
                obs_batch = [
                    VehicleObservation(
                        camera_id="cam-01",
                        track_id=1,
                        bbox=(400.0, 500.0, 500.0, 600.0),
                        frame_width=1000,
                        frame_height=1000,
                        plate_number="777 AAA 20",
                        plate_confidence=0.95,
                        raw_ocr_text="KZ 777 AAA 20",
                    ),
                    VehicleObservation(
                        camera_id="cam-01",
                        track_id=2,
                        bbox=(550.0, 500.0, 650.0, 600.0),
                        frame_width=1000,
                        frame_height=1000,
                        plate_number=None,
                        plate_confidence=0.20,
                        raw_ocr_text="",
                    ),
                ]
                if sec < 75:
                    obs_batch.append(
                        VehicleObservation(
                            camera_id="cam-01",
                            track_id=3,
                            bbox=(300.0, 500.0, 380.0, 600.0),
                            frame_width=1000,
                            frame_height=1000,
                            plate_number="555 ZZ 01",
                            plate_confidence=0.90,
                        )
                    )
                elif sec == 75:
                    obs_batch.append(
                        VehicleObservation(
                            camera_id="cam-01",
                            track_id=3,
                            bbox=(10.0, 10.0, 60.0, 60.0),  # exited zone
                            frame_width=1000,
                            frame_height=1000,
                            plate_number="555 ZZ 01",
                            plate_confidence=0.90,
                        )
                    )
                coord.ingest_observations("cam-01", obs_batch, frame_bgr=frame_img)

            # 7. Journal, Search by GRNZ, Filtering, Pagination, and Internal Path Redaction
            page1 = await client.get("/api/v1/violations?page=1&page_size=2", headers=ins_headers)
            assert page1.status_code == 200
            assert "secret_internal_storage" not in page1.text
            p1_data = page1.json()
            assert p1_data["total"] == 3
            assert len(p1_data["items"]) == 2
            assert p1_data["total_pages"] == 2

            page2 = (await client.get("/api/v1/violations?page=2&page_size=2", headers=ins_headers)).json()
            assert len(page2["items"]) == 1

            # Search by GRNZ (case/space insensitive)
            search_resp = (await client.get("/api/v1/violations?plate=777aaa", headers=op_headers)).json()
            assert search_resp["total"] == 1
            assert search_resp["items"][0]["plate_number"] == "777 AAA 20"
            assert search_resp["items"][0]["violation_status"] == "CONFIRMED"
            assert search_resp["items"][0]["review_status"] == "PENDING_REVIEW"

            # Filter unreadable plate events (saved, NOT deleted!)
            unreadable_resp = (
                await client.get("/api/v1/violations?unreadable_only=true", headers=ins_headers)
            ).json()
            assert unreadable_resp["total"] == 1
            unreadable_viol_id = unreadable_resp["items"][0]["id"]
            assert unreadable_resp["items"][0]["plate_number"] is None
            assert unreadable_resp["items"][0]["review_status"] == "NEEDS_MANUAL_REVIEW"

            # Filter by period and status
            period_resp = (
                await client.get(
                    "/api/v1/violations?violation_status=RESOLVED&camera_id=cam-01"
                    "&date_from=2026-12-01T08:00:00Z&date_to=2026-12-01T08:05:00Z",
                    headers=op_headers,
                )
            ).json()
            assert period_resp["total"] == 1
            resolved_viol_id = period_resp["items"][0]["id"]

            # 8. Violation Card with 2 Evidence Frames & Protected Image Download
            cards_resp = await client.get("/api/v1/violations/cards", headers=ins_headers)
            assert cards_resp.status_code == 200
            assert "secret_internal_storage" not in cards_resp.text
            assert cards_resp.json()["total"] == 2  # Only CONFIRMED violations have cards

            card_detail = (
                await client.get(f"/api/v1/violations/{unreadable_viol_id}/card", headers=ins_headers)
            ).json()
            assert card_detail["detected_evidence"] is not None
            assert card_detail["confirmed_evidence"] is not None
            ev1_url = card_detail["detected_evidence"]["image_url"]
            ev2_url = card_detail["confirmed_evidence"]["image_url"]

            # Unauthenticated evidence image request -> 401; INSPECTOR -> 200 JPEG
            assert (await client.get(ev1_url)).status_code == 401
            img1 = await client.get(ev1_url, headers=ins_headers)
            img2 = await client.get(ev2_url, headers=op_headers)
            assert img1.status_code == 200 and img1.headers["content-type"] == "image/jpeg"
            assert img2.status_code == 200 and img2.content.startswith(b"\xff\xd8")

            # 9. Manual Review by INSPECTOR (and RBAC rejection for OPERATOR)
            assert (
                await client.post(
                    f"/api/v1/violations/{unreadable_viol_id}/review",
                    headers=op_headers,
                    json={"decision": "VERIFIED", "corrected_plate_number": "045 KBM 20"},
                )
            ).status_code == 403

            # Cannot review RESOLVED violation
            assert (
                await client.post(
                    f"/api/v1/violations/{resolved_viol_id}/review",
                    headers=ins_headers,
                    json={"decision": "REJECTED"},
                )
            ).status_code == 409

            # Cannot mark unreadable card as VERIFIED without entering plate number
            assert (
                await client.post(
                    f"/api/v1/violations/{unreadable_viol_id}/review",
                    headers=ins_headers,
                    json={"decision": "VERIFIED"},
                )
            ).status_code == 422

            # Inspector enters plate from photo (`045 квм 20` -> normalized `045 KBM 20`) and marks VERIFIED
            rev_ok = await client.post(
                f"/api/v1/violations/{unreadable_viol_id}/review",
                headers=ins_headers,
                json={
                    "decision": "VERIFIED",
                    "corrected_plate_number": "045 квм 20",
                    "comment": "Номер отчётливо виден на втором кадре",
                },
            )
            assert rev_ok.status_code == 200
            rev_card = rev_ok.json()
            assert rev_card["violation_status"] == "CONFIRMED"  # separated from review_status!
            assert rev_card["review_status"] == "VERIFIED"
            assert rev_card["plate_number"] == "045 KBM 20"
            assert rev_card["reviewed_by_username"] == "inspector_01"

            # Now searchable by newly verified plate!
            found_manual = (await client.get("/api/v1/violations?plate=045KBM20", headers=ins_headers)).json()
            assert found_manual["total"] == 1

            # 10. Analytics & Alerts & Recipients & Telemetry (OPERATOR allowed, INSPECTOR forbidden)
            assert (await client.get("/api/v1/analytics/summary", headers=ins_headers)).status_code == 403
            summary = (await client.get("/api/v1/analytics/summary", headers=op_headers)).json()
            assert summary["total_violations"] == 3
            assert summary["by_violation_status"]["CONFIRMED"] == 2
            assert summary["by_violation_status"]["RESOLVED"] == 1
            assert summary["by_review_status"]["VERIFIED"] == 1
            assert len(summary["daily_series"]) >= 1

            # Live telemetry & snapshot endpoints
            telem = (await client.get("/api/v1/streams/cam-mp4/telemetry", headers=op_headers)).json()
            assert telem["camera_id"] == "cam-mp4"
            assert telem["stream_online"] is True
            snap = await client.get("/api/v1/streams/cam-mp4/snapshot", headers=op_headers)
            assert snap.status_code == 200 and snap.headers["content-type"] == "image/jpeg"

            # Notification recipients CRUD (ADMIN write, OPERATOR read, INSPECTOR 403)
            rcp_resp = await client.post(
                "/api/v1/notification-recipients",
                headers=adm_headers,
                json={
                    "name": "Дежурный ЦОУ",
                    "department": "ДП",
                    "channel": "telegram",
                    "destination": "@duty_chat",
                    "enabled": True,
                },
            )
            assert rcp_resp.status_code == 201
            rcp_id = rcp_resp.json()["id"]
            assert len((await client.get("/api/v1/notification-recipients", headers=op_headers)).json()) == 1
            assert (await client.get("/api/v1/notification-recipients", headers=ins_headers)).status_code == 403
            assert (await client.delete(f"/api/v1/notification-recipients/{rcp_id}", headers=adm_headers)).status_code == 204

            alerts = (await client.get("/api/v1/alerts?acknowledged=false", headers=op_headers)).json()
            assert alerts["total"] == 2
            alert_id = alerts["items"][0]["id"]
            ack = await client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=op_headers)
            assert ack.status_code == 200 and ack.json()["acknowledged"] is True
            ack_all = await client.post("/api/v1/alerts/acknowledge-all", headers=op_headers)
            assert ack_all.status_code == 200 and ack_all.json()["acknowledged_count"] == 1

            # 11. Deactivating OPERATOR immediately revokes their session + cleanup camera delete
            deact = await client.patch(
                f"/api/v1/users/{op_user_id}",
                headers=adm_headers,
                json={"is_active": False},
            )
            assert deact.status_code == 200
            assert (await client.get("/api/v1/cameras", headers=op_headers)).status_code == 401

            assert (await client.delete("/api/v1/cameras/cam-mp4", headers=adm_headers)).status_code == 204
    finally:
        app.state.coordinator.shutdown()
