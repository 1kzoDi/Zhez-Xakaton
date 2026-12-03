"""Tests for Telegram Bot API notifier, Asia/Almaty Analytics, and OpenPyXL Excel Export."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
import pytest
from openpyxl import load_workbook
from pydantic import SecretStr

from backend.analytics import compute_detailed_analytics
from backend.app import create_backend_app
from backend.config import BackendSettings
from backend.database import SQLiteDatabase
from backend.excel_export import (
    build_period_excel_report,
    build_violation_card_excel,
    sanitize_excel_cell,
)
from backend.schemas import NotificationChannel, NotificationRecipientCreate
from backend.telegram_notifier import TelegramNotifier, build_violation_telegram_text
from violation_engine import (
    Camera,
    CameraSettings,
    NormalizedPoint,
    VehicleObservation,
    ViolationEngine,
    ViolationStore,
    VirtualClock,
    Zone,
)


def _seed_sample_db(tmp_path: Path) -> tuple[SQLiteDatabase, ViolationStore, Path]:
    ev_dir = tmp_path / "evidences"
    db = SQLiteDatabase(tmp_path / "analytics_test.sqlite3")
    v_store = ViolationStore(evidence_dir=ev_dir)
    base_utc = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)  # 17:00 Asia/Almaty (Afternoon)
    clock = VirtualClock(initial_seconds=0.0, base_utc=base_utc)
    engine = ViolationEngine(store=v_store, clock=clock)

    cam = Camera(
        id="cam-01",
        name="=CMD|' /C calc'!A0 Пр. Алашахана",  # malicious formula + Cyrillic
        source="rtsp://10.0.0.1/live",
        zones=[
            Zone(
                id="z1",
                camera_id="cam-01",
                name="Жёлтая полоса №1",
                polygon=[
                    NormalizedPoint(x=0.1, y=0.1),
                    NormalizedPoint(x=0.9, y=0.1),
                    NormalizedPoint(x=0.9, y=0.9),
                    NormalizedPoint(x=0.1, y=0.9),
                ],
            )
        ],
        settings=CameraSettings(detection_stationary_seconds=60.0, confirmation_grace_seconds=30.0),
    )
    engine.register_camera(cam)
    frame = np.full((240, 320, 3), 180, dtype=np.uint8)

    def _run_stop(track_id: int, plate: str | None, start_sec: float, resolve_at: float | None = None) -> str:
        clock.set_seconds(start_sec)
        engine.process_frame(
            "cam-01",
            [VehicleObservation(camera_id="cam-01", track_id=track_id, bbox=(400, 400, 500, 500), frame_width=1000, frame_height=1000, plate_number=plate, raw_ocr_text=plate)],
            frame_bgr=frame,
        )
        clock.set_seconds(start_sec + 60.0)
        touched_det = engine.process_frame(
            "cam-01",
            [VehicleObservation(camera_id="cam-01", track_id=track_id, bbox=(400, 400, 500, 500), frame_width=1000, frame_height=1000, plate_number=plate, raw_ocr_text=plate)],
            frame_bgr=frame,
        )
        for v in touched_det:
            db.sync_violation_from_engine(v, cam.name, "Жёлтая полоса №1")

        if resolve_at is not None:
            clock.set_seconds(start_sec + resolve_at)
            touched_res = engine.process_frame(
                "cam-01",
                [VehicleObservation(camera_id="cam-01", track_id=track_id, bbox=(1, 1, 5, 5), frame_width=1000, frame_height=1000, plate_number=plate)],
                frame_bgr=frame,
            )
            for v in touched_res:
                db.sync_violation_from_engine(v, cam.name, "Жёлтая полоса №1")
            return touched_det[0].id

        clock.set_seconds(start_sec + 90.0)
        touched_cnf = engine.process_frame(
            "cam-01",
            [VehicleObservation(camera_id="cam-01", track_id=track_id, bbox=(400, 400, 500, 500), frame_width=1000, frame_height=1000, plate_number=plate, raw_ocr_text=plate)],
            frame_bgr=frame,
        )
        for v in touched_cnf:
            db.sync_violation_from_engine(v, cam.name, "Жёлтая полоса №1")
        return touched_cnf[0].id

    # Repeat offender: 777 KBM 20 (2 CONFIRMED incidents)
    _run_stop(1, "777 KBM 20", 0.0)
    _run_stop(2, "777 kbm 20", 200.0)
    # 1 RESOLVED incident
    _run_stop(3, "123 AB 20", 400.0, resolve_at=75.0)
    # 2 UNREADABLE plate incidents (must NEVER appear in repeat_offenders!)
    _run_stop(4, None, 600.0)
    _run_stop(5, None, 800.0)

    return db, v_store, ev_dir


def test_telegram_notifier_retry_dedup_no_resolved_and_photo_guard(tmp_path: Path) -> None:
    db, _, ev_dir = _seed_sample_db(tmp_path)
    try:
        rcp = db.create_recipient(
            NotificationRecipientCreate(
                name="Инспектор ДП",
                department="ЦОУ",
                channel=NotificationChannel.TELEGRAM,
                destination="123456789",
                enabled=True,
            )
        )

        # Simulate transient 503 -> 429 -> 200 OK
        call_log: list[tuple[str, str]] = []
        attempt_counter = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            call_log.append((request.method, str(request.url)))
            attempt_counter["n"] += 1
            if attempt_counter["n"] == 1:
                return httpx.Response(503, text="Service Unavailable")
            if attempt_counter["n"] == 2:
                return httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 0}})
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})

        mock_client = httpx.Client(transport=httpx.MockTransport(handler))
        cfg = BackendSettings(
            database_path=tmp_path / "analytics_test.sqlite3",
            evidence_dir=ev_dir,
            telegram_bot_token=SecretStr("123456:TEST_BOT_TOKEN"),
            telegram_send_photos=False,  # Customer photos disabled by default!
            telegram_max_attempts=3,
            telegram_retry_base_delay=0.0,
        )
        notifier = TelegramNotifier(cfg, db, http_client=mock_client, sleep_fn=lambda _: None)

        all_viols = db.query_violations(page=1, page_size=20).items
        confirmed_card = db.get_violation_card(
            next(v.id for v in all_viols if v.violation_status.value == "CONFIRMED" and v.plate_number)
        )
        resolved_card = db.get_violation_card(
            next(v.id for v in all_viols if v.violation_status.value == "RESOLVED")
        )
        unreadable_card = db.get_violation_card(
            next(v.id for v in all_viols if not v.is_plate_readable)
        )
        assert confirmed_card and resolved_card and unreadable_card

        # 1. RESOLVED must NEVER send notification
        res_resolved = notifier.notify_violation(resolved_card)
        assert res_resolved[0].status == "skipped_status"
        assert len(call_log) == 0

        # 2. CONFIRMED retries transient errors and succeeds on 3rd attempt via sendMessage (no customer photo!)
        res_conf = notifier.notify_violation(confirmed_card)
        assert len(res_conf) == 1
        assert res_conf[0].status == "sent"
        assert res_conf[0].attempts == 3
        assert res_conf[0].photo_attached is False
        assert call_log[-1][1].endswith("/sendMessage")

        # 3. Deduplication prevents second send for the same violation + recipient
        prev_calls = len(call_log)
        res_dup = notifier.notify_violation(confirmed_card)
        assert res_dup[0].status == "skipped_duplicate"
        assert len(call_log) == prev_calls

        # 4. Incomplete evidence / unreadable plate text includes manual review warning & Asia/Almaty time
        txt = build_violation_telegram_text(unreadable_card, "https://ylg.gov.kz", tz_name="Asia/Almaty")
        assert "Требуется ручная проверка" in txt
        assert "Asia/Almaty" in txt
        assert f"https://ylg.gov.kz/violations/{unreadable_card.violation_id}" in txt

        # 5. Test notification uses synthetic authorized banner via sendPhoto
        test_res = notifier.send_test_notification(recipient_id=rcp.id, include_sample_photo=True)
        assert len(test_res) == 1
        assert test_res[0].status == "sent"
        assert test_res[0].photo_attached is True
        assert call_log[-1][1].endswith("/sendPhoto")
    finally:
        db.close()


def test_analytics_asia_almaty_formulas_and_repeat_offenders_exclude_unknown(tmp_path: Path) -> None:
    db, _, _ = _seed_sample_db(tmp_path)
    try:
        ref_now = datetime(2026, 12, 1, 13, 0, 0, tzinfo=timezone.utc)  # 18:00 Asia/Almaty
        res = compute_detailed_analytics(
            db=db,
            tz_name="Asia/Almaty",
            reference_now_utc=ref_now,
        )
        assert res.timezone == "Asia/Almaty"
        assert res.day.total == 5
        assert res.week.total == 5
        assert res.month.total == 5
        # 1 RESOLVED, 4 CONFIRMED -> 1 / 5 * 100 = 20.0%
        assert res.resolution_rate_percent == 20.0
        assert res.unreadable_plate_count == 2
        assert "resolution_rate_percent" in res.formulas

        # Only `777 KBM 20` is in repeat_offenders; the 2 unreadable-plate incidents MUST be excluded!
        assert len(res.repeat_offenders) == 1
        assert res.repeat_offenders[0].plate_number.upper() == "777 KBM 20"
        assert res.repeat_offenders[0].total_incidents == 2

        # 12:00 UTC + 5h = 17:00 Asia/Almaty -> hour 17 has events
        hour_17 = next(h for h in res.by_hour if h.hour == 17)
        assert hour_17.count >= 1
    finally:
        db.close()


def test_excel_export_cyrillic_formula_injection_and_embedded_evidence_frames(tmp_path: Path) -> None:
    assert sanitize_excel_cell("=SUM(A1:A10)") == "'=SUM(A1:A10)"
    assert sanitize_excel_cell(" +cmd|' /C calc'!A0") == "' +cmd|' /C calc'!A0"
    assert sanitize_excel_cell("-1+1") == "'-1+1"
    assert sanitize_excel_cell("@HYPERLINK()") == "'@HYPERLINK()"
    assert sanitize_excel_cell("777 KBM 20") == "777 KBM 20"
    assert sanitize_excel_cell(123.5) == 123.5

    db, _, _ = _seed_sample_db(tmp_path)
    try:
        # 1. Period report workbook
        report_bytes = build_period_excel_report(db=db, tz_name="Asia/Almaty")
        wb = load_workbook(io.BytesIO(report_bytes))
        assert wb.sheetnames == ["Сводка", "Журнал нарушений"]

        ws_log = wb["Журнал нарушений"]
        assert ws_log["A1"].value == "ID события"
        # Malicious camera name starting with '=' must be neutralized with leading apostrophe
        cam_cell = ws_log["D2"]
        assert isinstance(cam_cell.value, str)
        assert cam_cell.value.startswith("'=CMD|")
        assert "Пр. Алашахана" in cam_cell.value

        # 2. Single Violation Card workbook with 2 embedded evidence images
        all_viols = db.query_violations(page=1, page_size=10).items
        conf_id = next(v.id for v in all_viols if v.violation_status.value == "CONFIRMED" and v.plate_number)
        card = db.get_violation_card(conf_id)
        assert card is not None

        def resolver(ev_id: str) -> Path | None:
            p = db.get_evidence_internal_path(ev_id)
            return Path(p) if p else None

        card_bytes = build_violation_card_excel(card=card, evidence_path_resolver=resolver, tz_name="Asia/Almaty")
        wb_card = load_workbook(io.BytesIO(card_bytes))
        ws_card = wb_card["Карточка нарушения"]
        assert ws_card["B5"].value == card.plate_number
        assert len(ws_card._images) == 2
    finally:
        db.close()


@pytest.mark.asyncio
async def test_api_endpoints_for_detailed_analytics_excel_export_and_telegram(tmp_path: Path) -> None:
    cfg = BackendSettings(
        database_path=tmp_path / "api_ext.sqlite3",
        evidence_dir=tmp_path / "ev",
        pbkdf2_iterations=100_000,
        bootstrap_admin_username="admin",
        bootstrap_admin_password="AdminStrongPassword!1",
        telegram_bot_token=SecretStr("999:SUPER_SECRET_TG_TOKEN"),
        telegram_send_photos=False,
    )
    app = create_backend_app(settings=cfg)
    transport = httpx.ASGITransport(app=app)

    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "admin", "password": "AdminStrongPassword!1"},
                )
            ).json()["access_token"]
            headers = {"Authorization": f"Bearer {tok}"}

            # Telegram status never leaks token
            tg_st = await client.get("/api/v1/telegram/status", headers=headers)
            assert tg_st.status_code == 200
            assert tg_st.json()["bot_token_configured"] is True
            assert tg_st.json()["send_customer_photos_enabled"] is False
            assert "SUPER_SECRET_TG_TOKEN" not in tg_st.text

            # Detailed analytics endpoint
            det_an = await client.get("/api/v1/analytics/detailed", headers=headers)
            assert det_an.status_code == 200
            assert det_an.json()["timezone"] == "Asia/Almaty"
            assert "resolution_rate_percent" in det_an.json()["formulas"]

            # Period Excel export endpoint
            xlsx_resp = await client.get("/api/v1/export/report.xlsx", headers=headers)
            assert xlsx_resp.status_code == 200
            assert "spreadsheetml.sheet" in xlsx_resp.headers["content-type"]
            wb = load_workbook(io.BytesIO(xlsx_resp.content))
            assert "Сводка" in wb.sheetnames
    finally:
        app.state.coordinator.shutdown()
