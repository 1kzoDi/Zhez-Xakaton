"""Virtual-clock unit tests for Yellow Line Guard Violation Engine (zero real sleeps)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from violation_engine import (
    AnchorMethod,
    Camera,
    CameraSettings,
    NormalizedPoint,
    SourceKind,
    VehicleObservation,
    ViolationEngine,
    ViolationStatus,
    ViolationStore,
    VirtualClock,
    Zone,
)


def _rect_zone(
    zone_id: str = "zone-yellow-1",
    camera_id: str = "cam-01",
    x1: float = 0.25,
    y1: float = 0.40,
    x2: float = 0.75,
    y2: float = 0.85,
) -> Zone:
    return Zone(
        id=zone_id,
        camera_id=camera_id,
        name="Yellow Line Main",
        polygon=[
            NormalizedPoint(x=x1, y=y1),
            NormalizedPoint(x=x2, y=y1),
            NormalizedPoint(x=x2, y=y2),
            NormalizedPoint(x=x1, y=y2),
        ],
    )


def _setup_engine(
    tmp_path: Path,
    zones: list[Zone] | None = None,
    settings: CameraSettings | None = None,
    source_kind: SourceKind = SourceKind.RTSP,
) -> tuple[ViolationEngine, VirtualClock]:
    clock = VirtualClock(
        initial_seconds=0.0,
        base_utc=datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc),
    )
    store = ViolationStore(evidence_dir=tmp_path / "evidence")
    engine = ViolationEngine(store=store, clock=clock)
    cam = Camera(
        id="cam-01",
        name="Crossroad #1",
        source="rtsp://127.0.0.1:8554/cam01",
        source_kind=source_kind,
        zones=zones if zones is not None else [_rect_zone()],
        settings=settings or CameraSettings(),
    )
    engine.register_camera(cam, mp4_fps=10.0)
    return engine, clock


def _obs(
    track_id: int = 1,
    bbox: tuple[float, float, float, float] = (450.0, 500.0, 550.0, 600.0),
    plate: str | None = "123 ABC 20",
    plate_conf: float | None = 0.94,
    camera_id: str = "cam-01",
    frame_width: int = 1000,
    frame_height: int = 1000,
) -> VehicleObservation:
    # Default bbox (450, 500, 550, 600) in 1000x1000 has bottom-center = (0.50, 0.60) -> inside [0.25..0.75, 0.40..0.85]
    return VehicleObservation(
        camera_id=camera_id,
        track_id=track_id,
        class_name="car",
        confidence=0.92,
        bbox=bbox,
        frame_width=frame_width,
        frame_height=frame_height,
        plate_number=plate,
        plate_confidence=plate_conf,
        raw_ocr_text=plate,
    )


def test_1_vehicle_drives_through_zone_not_violator(tmp_path: Path) -> None:
    """Scenario 1: Автомобиль проехал через зону — не считается нарушителем."""
    engine, clock = _setup_engine(tmp_path)

    # Vehicle moves steadily from x=200 to x=900 across 15 seconds (displacement >> 0.015 per step)
    for step in range(16):
        x1 = 200.0 + step * 45.0
        engine.process_frame("cam-01", [_obs(track_id=1, bbox=(x1, 500.0, x1 + 100.0, 600.0))])
        clock.advance(1.0)

    assert engine.store.list_violations() == []
    assert engine.store.list_notifications() == []


def test_2_vehicle_stops_outside_zone(tmp_path: Path) -> None:
    """Scenario 2: Остановка вне зоны (в течение 240 секунд) — нарушений нет."""
    engine, clock = _setup_engine(tmp_path)

    # Bottom-center = (0.10, 0.20), outside [0.25..0.75, 0.40..0.85]
    outside_bbox = (50.0, 100.0, 150.0, 200.0)
    for _ in range(25):
        engine.process_frame("cam-01", [_obs(track_id=2, bbox=outside_bbox)])
        clock.advance(10.0)

    assert engine.store.list_violations() == []


def test_3_vehicle_stops_for_90_seconds_then_leaves(tmp_path: Path) -> None:
    """Scenario 3: Остановка в зоне на 90 секунд (< 120с) и выезд — нарушений нет."""
    engine, clock = _setup_engine(tmp_path)

    for sec in range(0, 91, 10):
        clock.set_seconds(float(sec))
        engine.process_frame("cam-01", [_obs(track_id=3)])

    # Leaves zone at t=95s
    clock.set_seconds(95.0)
    engine.process_frame("cam-01", [_obs(track_id=3, bbox=(50.0, 100.0, 150.0, 200.0))])

    assert engine.store.list_violations() == []
    assert engine.store.list_notifications() == []


def test_4_detection_at_120_seconds_saves_first_evidence(tmp_path: Path) -> None:
    """Scenario 4: Непрерывная неподвижность 120 секунд -> статус DETECTED и 1-й доказательный кадр."""
    engine, clock = _setup_engine(tmp_path)
    dummy_frame = np.full((200, 300, 3), 180, dtype=np.uint8)

    for sec in (0, 30, 60, 90, 119):
        clock.set_seconds(float(sec))
        res = engine.process_frame("cam-01", [_obs(track_id=4)], frame_bgr=dummy_frame)
        assert res == []

    clock.set_seconds(120.0)
    res_120 = engine.process_frame("cam-01", [_obs(track_id=4)], frame_bgr=dummy_frame)
    assert len(res_120) == 1
    viol = res_120[0]
    assert viol.status == ViolationStatus.DETECTED
    assert viol.dwell_duration_seconds == 120.0
    assert viol.stationary_duration_seconds == 120.0
    assert viol.detected_at_utc == datetime(2026, 12, 1, 10, 2, 0, tzinfo=timezone.utc)
    assert viol.confirmed_at_utc is None
    assert len(viol.evidences) == 1
    assert viol.evidences[0].stage == "detected"
    assert viol.evidences[0].frame_path is not None
    assert Path(viol.evidences[0].frame_path).exists()
    assert viol.violation_card is None
    assert viol.notification_task_id is None


def test_5_resolved_at_150_seconds_without_penalty_materials(tmp_path: Path) -> None:
    """Scenario 5: Устранение на 150-й секунде -> RESOLVED, материалы для штрафа НЕ формируются."""
    engine, clock = _setup_engine(tmp_path)

    for sec in (0, 60, 120, 140):
        clock.set_seconds(float(sec))
        engine.process_frame("cam-01", [_obs(track_id=5)])

    # Confirmed exit outside zone at t=150s
    clock.set_seconds(150.0)
    updated = engine.process_frame(
        "cam-01",
        [_obs(track_id=5, bbox=(50.0, 50.0, 120.0, 120.0))],
    )
    assert len(updated) == 1
    viol = updated[0]
    assert viol.status == ViolationStatus.RESOLVED
    assert viol.dwell_duration_seconds == 150.0
    assert viol.departed_at_utc == datetime(2026, 12, 1, 10, 2, 30, tzinfo=timezone.utc)
    assert viol.resolved_at_utc == datetime(2026, 12, 1, 10, 2, 30, tzinfo=timezone.utc)
    assert viol.confirmed_at_utc is None
    assert len(viol.evidences) == 1
    assert viol.violation_card is None
    assert viol.notification_task_id is None
    assert engine.store.list_notifications() == []


def test_6_confirmed_at_180_seconds_with_second_evidence_card_and_notification(tmp_path: Path) -> None:
    """Scenario 6: Фиксация на 180-й секунде (120 + 60) -> CONFIRMED, 2-й кадр, карточка и уведомление."""
    engine, clock = _setup_engine(tmp_path)
    dummy_frame = np.full((240, 320, 3), 210, dtype=np.uint8)

    # Allow slight bbox jitter within threshold to verify smoothing as well
    for idx, sec in enumerate((0, 40, 80, 120, 150, 179)):
        clock.set_seconds(float(sec))
        jitter = (idx % 2) * 3.0  # 0.003 normalized jitter << 0.015 threshold
        engine.process_frame(
            "cam-01",
            [_obs(track_id=6, bbox=(450.0 + jitter, 500.0, 550.0 + jitter, 600.0))],
            frame_bgr=dummy_frame,
        )

    assert engine.store.list_violations()[0].status == ViolationStatus.DETECTED

    clock.set_seconds(180.0)
    confirmed_list = engine.process_frame("cam-01", [_obs(track_id=6)], frame_bgr=dummy_frame)
    assert len(confirmed_list) == 1
    viol = confirmed_list[0]
    assert viol.status == ViolationStatus.CONFIRMED
    assert viol.appeared_at_utc == datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    assert viol.detected_at_utc == datetime(2026, 12, 1, 10, 2, 0, tzinfo=timezone.utc)
    assert viol.confirmed_at_utc == datetime(2026, 12, 1, 10, 3, 0, tzinfo=timezone.utc)
    assert viol.dwell_duration_seconds == 180.0
    assert viol.plate_number == "123 ABC 20"
    assert viol.requires_manual_review is False

    # 2 evidences: detected + confirmed
    assert len(viol.evidences) == 2
    assert [e.stage for e in viol.evidences] == ["detected", "confirmed"]
    assert all(e.frame_path and Path(e.frame_path).exists() for e in viol.evidences)

    # Violation card & notification task created
    assert viol.violation_card is not None
    assert viol.violation_card.plate_number == "123 ABC 20"
    assert viol.notification_task_id is not None
    notifications = engine.store.list_notifications()
    assert len(notifications) == 1
    assert notifications[0].violation_id == viol.id

    # Vehicle finally departs at t=210s -> departed_at_utc & final dwell duration recorded
    clock.set_seconds(210.0)
    engine.process_frame("cam-01", [_obs(track_id=6, bbox=(20.0, 20.0, 80.0, 80.0))])
    final_viol = engine.store.get_violation(viol.id)
    assert final_viol is not None
    assert final_viol.status == ViolationStatus.CONFIRMED
    assert final_viol.departed_at_utc == datetime(2026, 12, 1, 10, 3, 30, tzinfo=timezone.utc)
    assert final_viol.dwell_duration_seconds == 210.0


def test_7_object_lost_does_not_confirm_by_timer_expiration(tmp_path: Path) -> None:
    """Scenario 7: Потеря объекта после DETECTED — НЕ подтверждать нарушение по истечению времени."""
    engine, clock = _setup_engine(tmp_path)

    for sec in (0, 60, 120):
        clock.set_seconds(float(sec))
        engine.process_frame("cam-01", [_obs(track_id=7)])

    assert engine.store.list_violations()[0].status == ViolationStatus.DETECTED

    # Track 7 vanishes; empty frames arrive at t=130s, 180s, 220s
    for sec in (130, 180, 220):
        clock.set_seconds(float(sec))
        engine.process_frame("cam-01", [])

    viols = engine.store.list_violations()
    assert len(viols) == 1
    assert viols[0].status == ViolationStatus.DETECTED
    assert viols[0].unconfirmed_reason == "object_lost"
    assert viols[0].violation_card is None
    assert engine.store.list_notifications() == []


def test_8_camera_disconnected_does_not_confirm_by_timer_expiration(tmp_path: Path) -> None:
    """Scenario 8: Отключение камеры после DETECTED — НЕ подтверждать нарушение по таймеру."""
    engine, clock = _setup_engine(tmp_path)

    for sec in (0, 60, 120):
        clock.set_seconds(float(sec))
        engine.process_frame("cam-01", [_obs(track_id=8)])

    clock.set_seconds(135.0)
    affected = engine.on_stream_disconnected("cam-01")
    assert len(affected) == 1
    assert affected[0].unconfirmed_reason == "stream_disconnected"

    # Advance virtual clock well past 180s
    clock.set_seconds(240.0)
    engine.process_frame("cam-01", [])

    viols = engine.store.list_violations()
    assert len(viols) == 1
    assert viols[0].status == ViolationStatus.DETECTED
    assert viols[0].confirmed_at_utc is None
    assert viols[0].violation_card is None
    assert engine.store.list_notifications() == []


def test_9_multiple_vehicles_and_unreadable_plate_manual_review(tmp_path: Path) -> None:
    """Scenario 9: Несколько автомобилей одновременно + нечитаемый номер помечается для ручной проверки."""
    zone_a = _rect_zone("zone-a", x1=0.10, y1=0.40, x2=0.45, y2=0.85)
    zone_b = _rect_zone("zone-b", x1=0.55, y1=0.40, x2=0.90, y2=0.85)
    engine, clock = _setup_engine(tmp_path, zones=[zone_a, zone_b])

    # Track 10: stops in zone_a with readable plate -> leaves at 150s (RESOLVED)
    # Track 20: stops in zone_b with UNREADABLE plate (None) -> stays to 180s (CONFIRMED + manual review)
    # Track 30: drives through zone_a -> ignored
    for sec in range(0, 181, 15):
        clock.set_seconds(float(sec))
        batch: list[VehicleObservation] = []
        if sec < 150:
            batch.append(_obs(track_id=10, bbox=(200.0, 500.0, 300.0, 600.0), plate="777 AAA 01"))
        elif sec == 150:
            batch.append(_obs(track_id=10, bbox=(20.0, 50.0, 80.0, 100.0), plate="777 AAA 01"))

        batch.append(_obs(track_id=20, bbox=(700.0, 500.0, 800.0, 600.0), plate=None, plate_conf=None))

        if sec <= 30:
            moving_x = 120.0 + sec * 12.0
            batch.append(_obs(track_id=30, bbox=(moving_x, 500.0, moving_x + 80.0, 600.0), plate="555 ZZ 02"))

        engine.process_frame("cam-01", batch)

    viols = {v.track_id: v for v in engine.store.list_violations()}
    assert set(viols.keys()) == {10, 20}

    assert viols[10].status == ViolationStatus.RESOLVED
    assert viols[10].zone_id == "zone-a"
    assert viols[10].violation_card is None

    assert viols[20].status == ViolationStatus.CONFIRMED
    assert viols[20].zone_id == "zone-b"
    assert viols[20].plate_number is None
    assert viols[20].requires_manual_review is True
    assert viols[20].manual_review_reason is not None
    assert viols[20].violation_card is not None
    assert viols[20].violation_card.requires_manual_review is True
    assert len(engine.store.list_notifications()) == 1
    assert engine.store.list_notifications()[0].requires_manual_review is True


def test_10_no_duplicate_events_for_single_continuous_stop(tmp_path: Path) -> None:
    """Scenario 10: Отсутствие дублирования событий для одной непрерывной стоянки (0..420 сек)."""
    engine, clock = _setup_engine(tmp_path)

    for sec in range(0, 421, 30):
        clock.set_seconds(float(sec))
        engine.process_frame("cam-01", [_obs(track_id=50)])

    viols = engine.store.list_violations()
    assert len(viols) == 1
    assert viols[0].status == ViolationStatus.CONFIRMED
    assert viols[0].dwell_duration_seconds == 420.0
    assert len(viols[0].evidences) == 2
    assert len(engine.store.list_notifications()) == 1


def test_mp4_timeline_uses_frame_index_not_wall_clock(tmp_path: Path) -> None:
    """Verify MP4 source calculates intervals strictly from video frame timeline (10 fps)."""
    settings = CameraSettings(
        detection_stationary_seconds=120.0,
        confirmation_grace_seconds=60.0,
        zone_anchor_method=AnchorMethod.BOTTOM_CENTER,
    )
    engine, clock = _setup_engine(tmp_path, settings=settings, source_kind=SourceKind.MP4)

    # Virtual wall clock stays at 0.0! Only MP4 frame_index advances (at 10 FPS: frame 1200 = 120s, frame 1800 = 180s)
    assert clock.monotonic() == 0.0
    for f_idx in (0, 600, 1200, 1800):
        engine.process_frame("cam-01", [_obs(track_id=99)], frame_index=f_idx)

    viols = engine.store.list_violations()
    assert len(viols) == 1
    assert viols[0].status == ViolationStatus.CONFIRMED
    assert viols[0].dwell_duration_seconds == 180.0
    assert viols[0].confirmed_at_utc - viols[0].appeared_at_utc == timedelta(seconds=180)
