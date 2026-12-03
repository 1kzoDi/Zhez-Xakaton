"""Accuracy evaluation tool for Plate Recognition against manually labeled ground-truth data.

Supported manifest formats:
1. CSV with headers: `image_path,expected_plate` (optional: `camera_id`)
2. JSON list of objects: `[{"image_path": "...", "expected_plate": "123 ABC 20"}]`

Usage:
    python scripts/evaluate_plate_accuracy.py --manifest dataset/labels.csv --report output/eval_report.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from plate_recognition.config import PlateRecognitionConfig  # noqa: E402
from plate_recognition.detector import VehicleCropFallbackDetector  # noqa: E402
from plate_recognition.normalizer import clean_plate_text  # noqa: E402
from plate_recognition.schemas import RecognitionStatus  # noqa: E402
from plate_recognition.service import PlateRecognitionService  # noqa: E402


@dataclass(slots=True)
class GroundTruthItem:
    image_path: Path
    expected_plate: str
    camera_id: str = "eval-cam"


def levenshtein_distance(a: str, b: str) -> int:
    """Compute Levenshtein edit distance between two strings."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        curr = [i]
        for j, ch_b in enumerate(b, start=1):
            cost = 0 if ch_a == ch_b else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def load_manifest(manifest_path: Path) -> list[GroundTruthItem]:
    """Load ground-truth labels from a CSV or JSON manifest."""
    base_dir = manifest_path.parent
    items: list[GroundTruthItem] = []

    if manifest_path.suffix.lower() == ".json":
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        for row in raw:
            img_p = Path(row["image_path"])
            if not img_p.is_absolute():
                img_p = base_dir / img_p
            items.append(
                GroundTruthItem(
                    image_path=img_p,
                    expected_plate=str(row["expected_plate"]).strip(),
                    camera_id=str(row.get("camera_id", "eval-cam")),
                )
            )
        return items

    with manifest_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            img_p = Path(row["image_path"].strip())
            if not img_p.is_absolute():
                img_p = base_dir / img_p
            items.append(
                GroundTruthItem(
                    image_path=img_p,
                    expected_plate=row["expected_plate"].strip(),
                    camera_id=(row.get("camera_id") or "eval-cam").strip(),
                )
            )
    return items


def evaluate_dataset(
    items: list[GroundTruthItem],
    service: PlateRecognitionService,
) -> dict[str, Any]:
    """Run PlateRecognitionService across all labeled items and compute accuracy metrics."""
    total = len(items)
    exact_matches = 0
    recognized_count = 0
    recognized_exact = 0
    unrecognized_count = 0
    missing_files = 0
    total_chars = 0
    total_edit_distance = 0
    per_sample: list[dict[str, Any]] = []

    for item in items:
        expected_compact = clean_plate_text(item.expected_plate)
        if not item.image_path.exists():
            missing_files += 1
            per_sample.append(
                {
                    "image_path": str(item.image_path),
                    "expected_plate": item.expected_plate,
                    "error": "file_not_found",
                    "exact_match": False,
                }
            )
            continue

        img = cv2.imread(str(item.image_path))
        if img is None:
            missing_files += 1
            per_sample.append(
                {
                    "image_path": str(item.image_path),
                    "expected_plate": item.expected_plate,
                    "error": "decode_failed",
                    "exact_match": False,
                }
            )
            continue

        event = service.recognize_image(
            image_bgr=img,
            camera_id=item.camera_id,
            persist=False,
        )
        predicted_compact = clean_plate_text(event.plate_number or "")
        is_exact = bool(expected_compact) and predicted_compact == expected_compact

        if event.status == RecognitionStatus.RECOGNIZED and event.plate_number is not None:
            recognized_count += 1
            if is_exact:
                recognized_exact += 1
        else:
            unrecognized_count += 1

        if is_exact:
            exact_matches += 1

        edit_dist = levenshtein_distance(expected_compact, predicted_compact)
        total_edit_distance += edit_dist
        total_chars += len(expected_compact)

        per_sample.append(
            {
                "image_path": str(item.image_path),
                "expected_plate": item.expected_plate,
                "predicted_plate": event.plate_number,
                "raw_ocr_text": event.raw_ocr_text,
                "confidence": event.confidence,
                "status": event.status.value,
                "exact_match": is_exact,
                "edit_distance": edit_dist,
            }
        )

    evaluated = total - missing_files
    exact_accuracy = round(exact_matches / evaluated, 4) if evaluated > 0 else 0.0
    precision_on_recognized = (
        round(recognized_exact / recognized_count, 4) if recognized_count > 0 else 0.0
    )
    unrecognized_rate = round(unrecognized_count / evaluated, 4) if evaluated > 0 else 0.0
    cer = round(total_edit_distance / total_chars, 4) if total_chars > 0 else 0.0

    return {
        "summary": {
            "total_items": total,
            "evaluated_items": evaluated,
            "missing_or_unreadable": missing_files,
            "recognized_count": recognized_count,
            "unrecognized_count": unrecognized_count,
            "exact_matches": exact_matches,
            "exact_match_accuracy": exact_accuracy,
            "precision_on_recognized": precision_on_recognized,
            "unrecognized_rate": unrecognized_rate,
            "character_error_rate": cer,
        },
        "samples": per_sample,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure Plate Recognition accuracy on manually labeled ground-truth images."
    )
    parser.add_argument("--manifest", required=True, help="Path to CSV or JSON ground-truth manifest.")
    parser.add_argument("--report", default=None, help="Optional path to write JSON evaluation report.")
    parser.add_argument("--min-conf", type=float, default=0.60, help="Minimum OCR confidence threshold.")
    parser.add_argument(
        "--skip-detector",
        action="store_true",
        help="Treat dataset images as already-cropped license plates.",
    )
    parser.add_argument(
        "--allow-vehicle-fallback",
        action="store_true",
        help="Allow vehicle crop fallback when no plate box is detected.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    manifest_path = Path(args.manifest)
    if not manifest_path.exists():
        print(f"ERROR: Manifest file not found: {manifest_path}", file=sys.stderr)
        return 1

    items = load_manifest(manifest_path)
    cfg = PlateRecognitionConfig(
        min_ocr_confidence=args.min_conf,
        allow_vehicle_crop_fallback=args.allow_vehicle_fallback,
        save_frames=False,
    )
    detector = VehicleCropFallbackDetector(lower_fraction=1.0) if args.skip_detector else None
    service = PlateRecognitionService(config=cfg, detector=detector)

    result = evaluate_dataset(items, service)
    print(json.dumps(result["summary"], indent=2, ensure_ascii=False))

    if args.report:
        out_path = Path(args.report)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Saved detailed evaluation report to: {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
