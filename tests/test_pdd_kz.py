"""Tests for strict law-compliant Kazakhstan PDD analyzer and Camera Calibration Exception Rules."""

from __future__ import annotations

from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest

from backend.app import create_backend_app
from backend.config import BackendSettings
from violation_engine.models import NormalizedPoint, Zone
from violation_engine.pdd_kz import (
    CalibrationExceptionRule,
    PddKzAnalyzer,
    classify_zone_pdd_kz,
)


def test_classify_zone_pdd_kz_strict_1_4_vs_1_10_law() -> None:
    # Solid 1.4: stopping prohibited immediately upon confirmed stop
    unlawful, vtype, rule, koap, _ = classify_zone_pdd_kz("Жёлтая линия 1.4", 20.0)
    assert unlawful is True
    assert vtype == "yellow_line_1_4"
    assert "12.4" in rule and "597 ч. 1" in koap

    # Dashed 1.10 (ПДД РК п. 12.5): stopping <= 5 min (300s) is LAWFUL!
    unlawful_40s, _, rule_110, _, _ = classify_zone_pdd_kz("Прерывистая 1.10 стоянка", 40.0)
    assert unlawful_40s is False
    assert "12.5" in rule_110

    # Dashed 1.10 > 5 min (320s): parking is UNLAWFUL!
    unlawful_320s, vtype_320s, _, koap_320s, _ = classify_zone_pdd_kz("Прерывистая 1.10 стоянка", 320.0)
    assert unlawful_320s is True
    assert vtype_320s == "yellow_dashed_1_10"
    assert "597 ч. 1" in koap_320s

    # Disabled ch. 4, Sidewalk ch. 2, Driving lane ch. 3
    assert "597 ч. 4" in classify_zone_pdd_kz("Парковка для инвалидов", 30.0)[3]
    assert "597 ч. 2" in classify_zone_pdd_kz("Тротуар и газон", 30.0)[3]
    assert "597 ч. 3" in classify_zone_pdd_kz("Проезд со стрелками / второй ряд", 30.0)[3]


def test_moving_and_brief_yielding_never_false_positive() -> None:
    analyzer = PddKzAnalyzer(min_lawful_stop_seconds=5.0)
    frame = np.full((360, 640, 3), 60, dtype=np.uint8)
    zone = Zone(
        id="z-14",
        camera_id="cam-1",
        name="Сплошная жёлтая 1.4",
        polygon=[
            NormalizedPoint(x=0.1, y=0.4),
            NormalizedPoint(x=0.9, y=0.4),
            NormalizedPoint(x=0.9, y=0.9),
            NormalizedPoint(x=0.1, y=0.9),
        ],
    )

    # 1. Moving across zone -> NEVER a violation
    res_move = analyzer.analyze_frame("cam-1", frame, [(1, (200.0, 180.0, 300.0, 260.0), "car", 0.92)], [zone], now_monotonic=1.0)
    assert res_move[1].is_violation is False
    assert res_move[1].parking_state == "moving"

    # 2. Stopped for only 3 seconds (< 5s yield guard) -> yielding, NOT a violation yet
    res_yield = analyzer.analyze_frame("cam-1", frame, [(1, (200.0, 180.0, 300.0, 260.0), "car", 0.92)], [zone], now_monotonic=4.0)
    assert res_yield[1].is_violation is False
    assert res_yield[1].parking_state == "yielding"

    # 3. Continuously stationary >= 5s in solid 1.4 zone -> verified stopping violation
    res_stop = analyzer.analyze_frame("cam-1", frame, [(1, (200.0, 180.0, 300.0, 260.0), "car", 0.92)], [zone], now_monotonic=7.0)
    assert res_stop[1].is_violation is True
    assert res_stop[1].parking_state == "stopping"
    assert res_stop[1].koap_article and "597 ч. 1" in res_stop[1].koap_article


def test_calibration_exception_rule_suppresses_false_positive() -> None:
    analyzer = PddKzAnalyzer(min_lawful_stop_seconds=3.0)
    frame = np.full((360, 640, 3), 60, dtype=np.uint8)
    zone = Zone(
        id="z-14",
        camera_id="cam-cal",
        name="Жёлтая линия 1.4",
        polygon=[
            NormalizedPoint(x=0.1, y=0.4),
            NormalizedPoint(x=0.9, y=0.4),
            NormalizedPoint(x=0.9, y=0.9),
            NormalizedPoint(x=0.1, y=0.9),
        ],
    )
    analyzer.set_calibration_rules(
        "cam-cal",
        [
            CalibrationExceptionRule(
                id="cal-pocket-1",
                camera_id="cam-cal",
                landmark="Карман у фонарного столба",
                legal_reason="Знак 3.27 действует только ДО кармана (п. 12.2 ПДД РК)",
                short_rule="Не фиксировать нарушение в кармане у фонарного столба.",
                polygon=[
                    NormalizedPoint(x=0.3, y=0.5),
                    NormalizedPoint(x=0.6, y=0.5),
                    NormalizedPoint(x=0.6, y=0.85),
                    NormalizedPoint(x=0.3, y=0.85),
                ],
            )
        ],
    )

    bbox = (260.0, 190.0, 340.0, 270.0)
    analyzer.analyze_frame("cam-cal", frame, [(7, bbox, "car", 0.95)], [zone], now_monotonic=1.0)
    res = analyzer.analyze_frame("cam-cal", frame, [(7, bbox, "car", 0.95)], [zone], now_monotonic=10.0)

    assert res[7].is_violation is False
    assert res[7].suppressed_by_rule_id == "cal-pocket-1"
    assert res[7].legal_status_note and "Не фиксировать" in res[7].legal_status_note


def test_auto_detect_yellow_line_and_learned_lane_without_zones() -> None:
    analyzer = PddKzAnalyzer(min_lawful_stop_seconds=2.0, auto_stationary_trigger_seconds=2.0)
    frame = np.full((360, 640, 3), 50, dtype=np.uint8)
    cv2.rectangle(frame, (150, 270), (500, 300), (0, 220, 250), cv2.FILLED)

    bbox = (220.0, 180.0, 340.0, 285.0)
    analyzer.analyze_frame("cam-auto", frame, [(1, bbox, "car", 0.90)], zones=[], now_monotonic=1.0)
    res = analyzer.analyze_frame("cam-auto", frame, [(1, bbox, "car", 0.90)], zones=[], now_monotonic=4.0)
    assert res[1].is_violation is True
    assert res[1].auto_detected is True
    assert res[1].violation_type == "auto_yellow_line_1_4"


@pytest.mark.asyncio
async def test_calibration_rules_rest_api_crud(tmp_path: Path) -> None:
    cfg = BackendSettings(
        database_path=tmp_path / "cal.sqlite3",
        evidence_dir=tmp_path / "ev",
        pbkdf2_iterations=100_000,
        bootstrap_admin_username="admin",
        bootstrap_admin_password="AdminPassword123!",
    )
    app = create_backend_app(settings=cfg)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "admin", "password": "AdminPassword123!"},
                )
            ).json()["access_token"]
            hdr = {"Authorization": f"Bearer {tok}"}

            c_res = await client.post(
                "/api/v1/cameras",
                headers=hdr,
                json={
                    "id": "cam-c1",
                    "name": "Тестовый пост",
                    "source": "rtsp://10.0.0.1/live",
                    "source_kind": "rtsp",
                    "enabled": True,
                    "start_stream": False,
                },
            )
            assert c_res.status_code == 201

            r_create = await client.post(
                "/api/v1/cameras/cam-c1/calibration-rules",
                headers=hdr,
                json={
                    "landmark": "Белые карманы у отбойника",
                    "legal_reason": "Парковка разрешена по разметке 1.1 (п. 12.2 ПДД РК)",
                    "short_rule": "Не фиксировать нарушение внутри белых карманов у отбойника.",
                    "polygon": [
                        {"x": 0.4, "y": 0.45},
                        {"x": 0.7, "y": 0.45},
                        {"x": 0.7, "y": 0.65},
                        {"x": 0.4, "y": 0.65},
                    ],
                },
            )
            assert r_create.status_code == 201
            rule_id = r_create.json()["id"]

            r_list = await client.get("/api/v1/cameras/cam-c1/calibration-rules", headers=hdr)
            assert r_list.status_code == 200
            assert len(r_list.json()) == 1

            r_del = await client.delete(f"/api/v1/cameras/cam-c1/calibration-rules/{rule_id}", headers=hdr)
            assert r_del.status_code == 204
            assert len((await client.get("/api/v1/cameras/cam-c1/calibration-rules", headers=hdr)).json()) == 0
    finally:
        app.state.coordinator.shutdown()
