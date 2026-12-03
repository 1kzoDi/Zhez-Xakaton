"""Tests for ByteTrack multi-object vehicle tracking."""

from __future__ import annotations

from vehicle_analytics.tracking import ByteTracker, RawDetection


def test_bytetrack_preserves_id_across_motion() -> None:
    tracker = ByteTracker(
        track_high_thresh=0.5,
        track_low_thresh=0.1,
        new_track_thresh=0.6,
        track_buffer=15,
        match_thresh=0.8,
    )

    track_ids: list[int] = []
    for step in range(8):
        x1 = 100.0 + step * 8.0
        det = RawDetection(
            bbox=(x1, 200.0, x1 + 120.0, 280.0),
            confidence=0.88,
            class_id=2,
            class_name="car",
        )
        tracks = tracker.update([det])
        assert len(tracks) == 1
        assert tracks[0].class_name == "car"
        track_ids.append(tracks[0].track_id)

    assert len(set(track_ids)) == 1


def test_bytetrack_low_confidence_second_stage_association() -> None:
    tracker = ByteTracker(
        track_high_thresh=0.5,
        track_low_thresh=0.1,
        new_track_thresh=0.6,
        track_buffer=15,
        match_thresh=0.8,
    )

    # Frame 1 & 2: high confidence
    t1 = tracker.update([RawDetection((50.0, 50.0, 170.0, 140.0), 0.9, 7, "truck")])
    assert len(t1) == 1
    tid = t1[0].track_id

    t2 = tracker.update([RawDetection((55.0, 50.0, 175.0, 140.0), 0.85, 7, "truck")])
    assert len(t2) == 1 and t2[0].track_id == tid

    # Frame 3 & 4: confidence drops into BYTE low-score range (0.2)
    t3 = tracker.update([RawDetection((60.0, 50.0, 180.0, 140.0), 0.22, 7, "truck")])
    assert len(t3) == 1 and t3[0].track_id == tid

    t4 = tracker.update([RawDetection((65.0, 50.0, 185.0, 140.0), 0.20, 7, "truck")])
    assert len(t4) == 1 and t4[0].track_id == tid


def test_bytetrack_recovers_after_short_occlusion_and_tracks_multiple_classes() -> None:
    tracker = ByteTracker(track_buffer=10)

    car = RawDetection((20.0, 100.0, 120.0, 180.0), 0.9, 2, "car")
    bus = RawDetection((300.0, 100.0, 480.0, 220.0), 0.85, 5, "bus")
    moto = RawDetection((520.0, 140.0, 580.0, 210.0), 0.8, 3, "motorcycle")

    out1 = tracker.update([car, bus, moto])
    assert len(out1) == 3
    ids_by_class = {o.class_name: o.track_id for o in out1}
    assert set(ids_by_class.keys()) == {"car", "bus", "motorcycle"}

    # Occlude the car for 2 frames
    tracker.update([bus, moto])
    tracker.update([bus, moto])

    # Car reappears slightly shifted
    car_reappeared = RawDetection((28.0, 100.0, 128.0, 180.0), 0.88, 2, "car")
    out4 = tracker.update([car_reappeared, bus, moto])
    reappeared_by_class = {o.class_name: o.track_id for o in out4}
    assert reappeared_by_class["car"] == ids_by_class["car"]
    assert reappeared_by_class["bus"] == ids_by_class["bus"]
    assert reappeared_by_class["motorcycle"] == ids_by_class["motorcycle"]
