"""Production readiness tests: single-port SPA, full health-check, HTTPS tunnel auth, storage isolation, and restart persistence."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from backend.app import create_backend_app
from backend.config import BackendSettings


def test_forbid_evidence_or_db_inside_public_static_folder(tmp_path: Path) -> None:
    dist_dir = tmp_path / "frontend" / "dist"
    dist_dir.mkdir(parents=True)

    with pytest.raises(ValueError, match="evidence_dir"):
        BackendSettings(
            frontend_dist_dir=dist_dir,
            evidence_dir=dist_dir / "evidences",
            database_path=tmp_path / "data" / "ylg.sqlite3",
        )

    with pytest.raises(ValueError, match="database_path"):
        BackendSettings(
            frontend_dist_dir=dist_dir,
            evidence_dir=tmp_path / "data" / "evidences",
            database_path=dist_dir / "ylg.sqlite3",
        )


def test_real_frontend_dist_contains_no_secrets_or_evidence() -> None:
    dist = Path("frontend/dist")
    if not dist.exists():
        pytest.skip("frontend/dist not built yet")
    forbidden_Load = {".sqlite3", ".db", ".env", ".pem", ".key"}
    for f in dist.rglob("*"):
        if f.is_file():
            assert f.suffix.lower() not in forbidden_Load, f"Forbidden file in public dist: {f}"


@pytest.mark.asyncio
async def test_single_port_spa_healthcheck_and_https_cloudflare_tunnel_auth(tmp_path: Path) -> None:
    fake_dist = tmp_path / "dist"
    (fake_dist / "assets").mkdir(parents=True)
    (fake_dist / "index.html").write_text(
        '<!doctype html><html><body><div id="root">YLG SPA</div></body></html>',
        encoding="utf-8",
    )
    (fake_dist / "assets" / "app.js").write_text("console.log('ylg');", encoding="utf-8")

    cfg = BackendSettings(
        database_path=tmp_path / "secure_data" / "ylg.sqlite3",
        evidence_dir=tmp_path / "secure_data" / "evidence_store",
        frontend_dist_dir=fake_dist,
        models_dir=Path("models"),
        pbkdf2_iterations=100_000,
        bootstrap_admin_username="admin",
        bootstrap_admin_password="TunnelStrongPassword!1",
    )
    app = create_backend_app(settings=cfg)
    transport = httpx.ASGITransport(app=app)

    try:
        # Simulate external access through HTTPS Cloudflare Tunnel
        async with httpx.AsyncClient(
            transport=transport,
            base_url="https://demo-ylg.trycloudflare.com",
            headers={"X-Forwarded-Proto": "https"},
        ) as client:
            # 1. Root & deep SPA routes serve index.html on the same port
            r_root = await client.get("/")
            assert r_root.status_code == 200
            assert "YLG SPA" in r_root.text
            assert r_root.headers["x-frame-options"] == "DENY"
            assert r_root.headers["x-content-type-options"] == "nosniff"

            r_deep = await client.get("/violations/viol-123")
            assert r_deep.status_code == 200
            assert "YLG SPA" in r_deep.text

            r_asset = await client.get("/assets/app.js")
            assert r_asset.status_code == 200
            assert "console.log" in r_asset.text

            # Unknown /api/* must return JSON 404, never SPA HTML
            r_bad_api = await client.get("/api/v1/unknown-route")
            assert r_bad_api.status_code == 404
            assert "YLG SPA" not in r_bad_api.text

            # 2. Comprehensive Health-Check (backend, database, gpu, models, video_sources)
            health = await client.get("/api/v1/health")
            assert health.status_code == 200
            h_json = health.json()
            assert set(h_json["components"].keys()) == {
                "backend",
                "database",
                "gpu",
                "models",
                "video_sources",
            }
            assert h_json["components"]["backend"]["frontend_bundle_ready"] is True
            assert h_json["components"]["database"]["status"] == "ok"
            assert h_json["components"]["database"]["journal_mode"] == "wal"
            assert "secure_data" not in health.text

            # 3. HTTPS Tunnel Login sets Secure + HttpOnly + SameSite=lax cookie
            login = await client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "TunnelStrongPassword!1"},
            )
            assert login.status_code == 200
            cookie_hdr = login.headers.get("set-cookie", "")
            assert "HttpOnly" in cookie_hdr
            assert "Secure" in cookie_hdr
            assert "SameSite=lax" in cookie_hdr

            # Cookie auth works across external HTTPS origin
            me = await client.get("/api/v1/auth/me")
            assert me.status_code == 200
            assert me.json()["username"] == "admin"

            # Register RTSP camera & verify RTSP IP/host/password are completely hidden from external users
            cam_create = await client.post(
                "/api/v1/cameras",
                json={
                    "id": "cam-uct-01",
                    "name": "Перекрёсток №1",
                    "source": "rtsp://uct_user:TopSecretPass@192.168.88.25:554/h264/ch1/main",
                    "source_kind": "rtsp",
                },
            )
            assert cam_create.status_code == 201
            assert "192.168.88.25" not in cam_create.text
            assert "TopSecretPass" not in cam_create.text
            assert cam_create.json()["display_source"] == "rtsp://[скрыто]"

            det_health = await client.get("/api/v1/health/detailed")
            assert det_health.status_code == 200
            assert "192.168.88.25" not in det_health.text
    finally:
        app.state.coordinator.shutdown()

    # 4. Simulate post-reboot cold start on the same SQLite database
    app_after_reboot = create_backend_app(settings=cfg)
    try:
        cams = app_after_reboot.state.db.list_cameras_public()
        assert len(cams) == 1
        assert cams[0].id == "cam-uct-01"
        assert cams[0].display_source == "rtsp://[скрыто]"
    finally:
        app_after_reboot.state.coordinator.shutdown()
