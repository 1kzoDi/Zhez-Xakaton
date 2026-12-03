"""Tests for the plate recognition accuracy benchmarking tool."""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from evaluate_plate_accuracy import (  # noqa: E402
    evaluate_dataset,
    levenshtein_distance,
    load_manifest,
)
from plate_recognition.config import PlateRecognitionConfig  # noqa: E402
from plate_recognition.detector import VehicleCropFallbackDetector  # noqa: E402
from plate_recognition.ocr import PlateOCR  # noqa: E402
from plate_recognition.service import PlateRecognitionService  # noqa: E402


class _MockEvalOCR(PlateOCR):
    def __init__(self, responses: list[tuple[str, float]]) -> None:
        self._responses = responses
        self._idx = 0

    def recognize(self, plate_bgr: np.ndarray) -> tuple[str, float]:
        r = self._responses[self._idx]
        self._idx += 1
        return r


def test_levenshtein_distance() -> None:
    assert levenshtein_distance("123ABC20", "123ABC20") == 0
    assert levenshtein_distance("123ABC20", "123ABD20") == 1
    assert levenshtein_distance("123ABC20", "") == 8


def test_evaluate_dataset_computes_exact_and_cer_metrics(tmp_path: Path) -> None:
    img1 = tmp_path / "p1.jpg"
    img2 = tmp_path / "p2.jpg"
    img3 = tmp_path / "p3.jpg"
    for p in (img1, img2, img3):
        cv2.imwrite(str(p), np.full((60, 200, 3), 220, dtype=np.uint8))

    manifest = tmp_path / "labels.csv"
    manifest.write_text(
        "image_path,expected_plate\n"
        "p1.jpg,123 ABC 20\n"
        "p2.jpg,456 AB 01\n"
        "p3.jpg,777 XYZ 02\n",
        encoding="utf-8",
    )

    items = load_manifest(manifest)
    assert len(items) == 3

    service = PlateRecognitionService(
        config=PlateRecognitionConfig(min_ocr_confidence=0.60, save_frames=False),
        detector=VehicleCropFallbackDetector(lower_fraction=1.0),
        ocr=_MockEvalOCR(
            [
                ("123 ABC 20", 0.95),  # exact match
                ("456 AC 01", 0.85),   # 1 char error
                ("", 0.0),             # unrecognized
            ]
        ),
    )

    report = evaluate_dataset(items, service)
    summary = report["summary"]
    assert summary["evaluated_items"] == 3
    assert summary["exact_matches"] == 1
    assert summary["recognized_count"] == 2
    assert summary["unrecognized_count"] == 1
    assert summary["exact_match_accuracy"] == round(1 / 3, 4)
    assert summary["precision_on_recognized"] == 0.5
    assert summary["character_error_rate"] > 0.0
