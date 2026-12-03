"""CLI script to test license plate recognition on a local image.

Usage:
    python scripts/run_plate_recognition.py --image path/to/car.jpg
    python scripts/run_plate_recognition.py --image path/to/plate_crop.jpg --skip-detector
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from plate_recognition.config import PlateRecognitionConfig  # noqa: E402
from plate_recognition.detector import VehicleCropFallbackDetector  # noqa: E402
from plate_recognition.service import PlateRecognitionService  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run local license plate detection (open-image-models, MIT) + PaddleOCR (CPU) on an image."
    )
    parser.add_argument("--image", required=True, help="Path to local image containing a vehicle or plate.")
    parser.add_argument("--camera-id", default="local-plate-test", help="Camera ID stored in the event.")
    parser.add_argument("--track-id", type=int, default=None, help="Optional vehicle track_id.")
    parser.add_argument(
        "--min-conf",
        type=float,
        default=0.60,
        help="Minimum OCR confidence threshold (characters below this are not guessed).",
    )
    parser.add_argument(
        "--skip-detector",
        action="store_true",
        help="Treat input image as an already-cropped plate (bypass plate detector).",
    )
    parser.add_argument(
        "--allow-vehicle-fallback",
        action="store_true",
        help="If plate detector finds no plate box, fall back to running OCR on the vehicle crop.",
    )
    parser.add_argument(
        "--storage-dir",
        default="data/plate_events",
        help="Directory to persist recognition event JSONL and frame.",
    )
    parser.add_argument(
        "--no-persist",
        action="store_true",
        help="Do not write event to disk.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Optional path to save annotated image with detected plate box and recognized text.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    img_path = Path(args.image)
    if not img_path.exists():
        print(f"ERROR: Image file not found: {img_path}", file=sys.stderr)
        return 1

    image = cv2.imread(str(img_path))
    if image is None:
        print(f"ERROR: Failed to read image: {img_path}", file=sys.stderr)
        return 1

    cfg = PlateRecognitionConfig(
        min_ocr_confidence=args.min_conf,
        allow_vehicle_crop_fallback=args.allow_vehicle_fallback,
        storage_dir=Path(args.storage_dir),
    )
    detector = VehicleCropFallbackDetector(lower_fraction=1.0) if args.skip_detector else None
    service = PlateRecognitionService(config=cfg, detector=detector)

    event = service.recognize_image(
        image_bgr=image,
        camera_id=args.camera_id,
        track_id=args.track_id,
        persist=not args.no_persist,
    )
    print(event.model_dump_json(indent=2))

    if args.output:
        annotated = image.copy()
        if event.plate_bbox is not None:
            x1, y1, x2, y2 = [int(round(v)) for v in event.plate_bbox]
            color = (60, 210, 60) if event.plate_number else (40, 80, 230)
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2, cv2.LINE_AA)
            label = f"{event.plate_number or 'UNRECOGNIZED'} ({event.confidence:.2f})"
            cv2.putText(
                annotated,
                label,
                (max(0, x1), max(20, y1 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                color,
                2,
                cv2.LINE_AA,
            )
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out_path), annotated)
        print(f"Saved annotated image to: {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
