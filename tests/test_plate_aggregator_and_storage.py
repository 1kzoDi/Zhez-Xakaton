"""Tests for multi-frame track_id voting, OCR interval throttling, and event storage."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from plate_recognition.config import PlateRecognitionConfig
from plate_recognition.detector import PlateDetector
from plate_recognition.ocr import PlateOCR
from plate_recognition.schemas import PlateBox, RecognitionStatus
from plate_recognition.service import PlateRecognitionService
from plate_recognition.storage import PlateEventStore


class _FixedPlateDetector(PlateDetector):
    def __init__(self, should_detect: bool = True) -> None:
        self._should_detect = should_detect

    @property
    def backend_name(self) -> str:
        return "test-plate-detector"

    def detect(self, image_bgr: np.ndarray) -> list[PlateBox]:
        if not self._should_detect:
            return []
        return [PlateBox(bbox=(10.0, 10.0, 150.0, 50.0), confidence=0.95, source=self.backend_name)]


class _SequenceOCR(PlateOCR):
    def __init__(self, outputs: list[tuple[str, float]]) -> None:
        self._outputs = list(outputs)
        self.calls = 0

    def recognize(self, plate_bgr: np.ndarray) -> tuple[str, float]:
        idx = min(self.calls, len(self._outputs) - 1)
        self.calls += 1
        return self._outputs[idx]


def test_multiframe_voting_and_interval_throttling(tmp_path: Path) -> None:
    ocr = _SequenceOCR(
        [
            ("123 ABD 20", 0.70),  # noisy first frame
            ("123 ABC 20", 0.91),  # clean second OCR frame
            ("123 ABC 20", 0.93),  # clean third OCR frame -> wins vote
        ]
    )
    cfg = PlateRecognitionConfig(
        ocr_frame_interval=5,
        min_votes_for_consensus=2,
        early_lock_confidence=0.98,
        storage_dir=tmp_path / "events",
        save_frames=True,
    )
    service = PlateRecognitionService(
        config=cfg,
        detector=_FixedPlateDetector(True),
        ocr=ocr,
        store=PlateEventStore(storage_dir=cfg.storage_dir, save_frames=True),
    )

    frame = np.full((240, 320, 3), 200, dtype=np.uint8)
    ts = datetime(2026, 12, 1, 15, 30, 0, tzinfo=timezone.utc)

    # Frame 1 -> OCR runs (call 1)
    ev1 = service.process_vehicle_frame(frame, "cam-20", track_id=7, vehicle_bbox=(0, 0, 200, 100), frame_index=1, timestamp=ts)
    assert ev1 is not None
    assert ocr.calls == 1

    # Frames 2..5 -> throttled (interval=5), OCR must NOT run
    for f_idx in (2, 3, 4, 5):
        skipped = service.process_vehicle_frame(frame, "cam-20", track_id=7, vehicle_bbox=(0, 0, 200, 100), frame_index=f_idx, timestamp=ts)
        assert skipped is None
    assert ocr.calls == 1

    # Frame 6 -> OCR runs (call 2)
    ev2 = service.process_vehicle_frame(frame, "cam-20", track_id=7, vehicle_bbox=(0, 0, 200, 100), frame_index=6, timestamp=ts)
    assert ev2 is not None
    assert ocr.calls == 2

    # Frame 11 -> OCR runs (call 3), multi-frame voting selects "123 ABC 20" with 2 votes
    ev3 = service.process_vehicle_frame(frame, "cam-20", track_id=7, vehicle_bbox=(0, 0, 200, 100), frame_index=11, timestamp=ts)
    assert ev3 is not None
    assert ev3.plate_number == "123 ABC 20"
    assert ev3.plate_format == "kz_individual_2012"
    assert ev3.status == RecognitionStatus.RECOGNIZED
    assert ev3.track_id == 7
    assert ev3.camera_id == "cam-20"
    assert ev3.date == "2026-12-01"
    assert ev3.time == "15:30:00"
    assert ev3.votes_used == 2
    assert ev3.frame_path is not None and Path(ev3.frame_path).exists()

    saved = service.store.load_events()
    assert len(saved) == 3
    assert saved[-1].plate_number == "123 ABC 20"


def test_unrecognized_and_low_confidence_persisted_with_null_plate(tmp_path: Path) -> None:
    # Low confidence must NOT be guessed — must store plate_number=None and status "Номер не распознан"
    ocr_low = _SequenceOCR([("123 ABC 20", 0.35)])
    cfg = PlateRecognitionConfig(
        min_ocr_confidence=0.60,
        storage_dir=tmp_path / "unrec",
        save_frames=True,
    )
    service = PlateRecognitionService(
        config=cfg,
        detector=_FixedPlateDetector(True),
        ocr=ocr_low,
        store=PlateEventStore(storage_dir=cfg.storage_dir, save_frames=True),
    )

    frame = np.full((200, 300, 3), 180, dtype=np.uint8)
    ev = service.recognize_image(frame, camera_id="cam-01", track_id=99)
    assert ev.plate_number is None
    assert ev.status == RecognitionStatus.UNRECOGNIZED
    assert ev.status.value == "Номер не распознан"
    assert ev.raw_ocr_text == "123 ABC 20"
    assert ev.camera_id == "cam-01"
    assert ev.track_id == 99

    # Also test when no plate is detected at all
    service_no_det = PlateRecognitionService(
        config=cfg,
        detector=_FixedPlateDetector(False),
        ocr=ocr_low,
        store=PlateEventStore(storage_dir=cfg.storage_dir, save_frames=False),
    )
    ev2 = service_no_det.recognize_image(frame, camera_id="cam-01", track_id=100)
    assert ev2.plate_number is None
    assert ev2.status == RecognitionStatus.UNRECOGNIZED
