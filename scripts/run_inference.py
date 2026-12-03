"""CLI script to run real YOLOX + ByteTrack vehicle detection on a local image or video.

Usage:
    python scripts/run_inference.py --source path/to/image.jpg --output out.jpg
    python scripts/run_inference.py --source path/to/video.mp4 --output out.mp4 --save-json detections.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2

# Ensure `src` is importable when running directly
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from vehicle_analytics.config import Settings  # noqa: E402
from vehicle_analytics.detection.yolox import YOLOXDetector  # noqa: E402
from vehicle_analytics.pipeline import VehicleAnalyticsPipeline  # noqa: E402
from vehicle_analytics.schemas import BackendType, SourceType, StreamDiagnostics, StreamStatus  # noqa: E402
from vehicle_analytics.video_engine.base import VideoFrame  # noqa: E402
from vehicle_analytics.video_engine.sources import create_video_source  # noqa: E402

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tiff", ".tif"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run pretrained YOLOX + ByteTrack vehicle detection on an image, video, webcam, or RTSP stream."
    )
    parser.add_argument(
        "--source",
        required=True,
        help="Path to local image/video, webcam index (e.g. 0), or RTSP URL.",
    )
    parser.add_argument(
        "--camera-id",
        default="local-cam-01",
        help="Camera identifier attached to each VehicleDetection.",
    )
    parser.add_argument(
        "--variant",
        default="yolox_s",
        choices=["yolox_nano", "yolox_tiny", "yolox_s", "yolox_m", "yolox_l", "yolox_x"],
        help="Official YOLOX ONNX model variant.",
    )
    parser.add_argument(
        "--models-dir",
        default="models",
        help="Directory where official YOLOX weights are stored/downloaded.",
    )
    parser.add_argument(
        "--device",
        default="auto",
        choices=["auto", "cuda", "cpu"],
        help="Execution device (auto selects NVIDIA CUDA when compatible, else CPU).",
    )
    parser.add_argument(
        "--backend",
        default="auto",
        choices=["auto", "opencv", "ffmpeg"],
        help="Video decoding backend for MP4/RTSP sources.",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=0.35,
        help="Minimum vehicle detection confidence threshold.",
    )
    parser.add_argument(
        "--nms",
        type=float,
        default=0.45,
        help="NMS IoU threshold.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Optional output path for annotated image or MP4 video.",
    )
    parser.add_argument(
        "--save-json",
        default=None,
        help="Optional path to save detections JSON report.",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=0,
        help="Stop after N frames (0 = process entire video).",
    )
    parser.add_argument(
        "--show",
        action="store_true",
        help="Display annotated frames in an OpenCV window (press 'q' to quit).",
    )
    return parser.parse_args()


def run_on_image(
    image_path: Path,
    pipeline: VehicleAnalyticsPipeline,
    camera_id: str,
    output_path: Path | None,
    json_path: Path | None,
    show: bool,
) -> int:
    if not image_path.exists():
        print(f"ERROR: Image file not found: {image_path}", file=sys.stderr)
        return 1

    image = cv2.imread(str(image_path))
    if image is None:
        print(f"ERROR: Failed to decode image: {image_path}", file=sys.stderr)
        return 1

    frame = VideoFrame(
        image=image,
        frame_index=1,
        timestamp=datetime.now(timezone.utc),
        capture_monotonic=time.monotonic(),
    )
    t0 = time.monotonic()
    annotated, detections, inf_ms, trk_ms = pipeline.process_frame(
        camera_id=camera_id,
        frame=frame,
        diagnostics=StreamDiagnostics(
            camera_id=camera_id,
            source_type=SourceType.MP4,
            backend="opencv-image",
            status=StreamStatus.RUNNING,
            device_active=pipeline.device_active,
            width=image.shape[1],
            height=image.shape[0],
        ),
    )
    total_ms = (time.monotonic() - t0) * 1000.0

    print(
        f"[IMAGE] {image_path.name} | device={pipeline.device_active} | "
        f"inference={inf_ms:.2f}ms | tracking={trk_ms:.2f}ms | total={total_ms:.2f}ms | "
        f"vehicles={len(detections)}"
    )
    for det in detections:
        print(f"  -> {det.model_dump_json()}")

    if output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(output_path), annotated)
        print(f"Saved annotated image to: {output_path}")

    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [d.model_dump(mode="json") for d in detections]
        json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"Saved detections JSON to: {json_path}")

    if show:
        cv2.imshow(f"Vehicle Detection - {camera_id}", annotated)
        cv2.waitKey(0)
        cv2.destroyAllWindows()

    return 0


def run_on_video(
    source_arg: str,
    pipeline: VehicleAnalyticsPipeline,
    camera_id: str,
    backend: BackendType,
    output_path: Path | None,
    json_path: Path | None,
    max_frames: int,
    show: bool,
) -> int:
    source = create_video_source(source=source_arg, backend=backend)
    if not source.open():
        print(f"ERROR: Could not open video source: {source_arg}", file=sys.stderr)
        return 1

    writer: cv2.VideoWriter | None = None
    all_records: list[dict] = []
    frame_count = 0
    t_start = time.monotonic()
    inf_total = 0.0
    trk_total = 0.0

    try:
        while True:
            ok, frame = source.read()
            if not ok or frame is None:
                break

            frame_count += 1
            elapsed_all = max(time.monotonic() - t_start, 1e-6)
            diag = StreamDiagnostics(
                camera_id=camera_id,
                source_type=source.source_type,
                backend=source.backend_name,
                status=StreamStatus.RUNNING,
                processing_fps=round(frame_count / elapsed_all, 2),
                inference_latency_ms=round(inf_total / max(frame_count - 1, 1), 2),
                total_latency_ms=round((elapsed_all / frame_count) * 1000.0, 2),
                frame_count=frame_count,
                width=frame.image.shape[1],
                height=frame.image.shape[0],
                device_active=pipeline.device_active,
            )

            annotated, detections, inf_ms, trk_ms = pipeline.process_frame(
                camera_id=camera_id,
                frame=frame,
                diagnostics=diag,
            )
            inf_total += inf_ms
            trk_total += trk_ms

            if output_path and writer is None:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                fps = source.metadata.fps if source.metadata.fps > 0 else 25.0
                h, w = annotated.shape[:2]
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(str(output_path), fourcc, fps, (w, h))

            if writer is not None:
                writer.write(annotated)

            if json_path is not None:
                all_records.append(
                    {
                        "frame_index": frame.frame_index,
                        "detections": [d.model_dump(mode="json") for d in detections],
                    }
                )

            if show:
                cv2.imshow(f"Vehicle Detection - {camera_id}", annotated)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

            if max_frames > 0 and frame_count >= max_frames:
                break
    finally:
        source.release()
        if writer is not None:
            writer.release()
        if show:
            cv2.destroyAllWindows()

    total_sec = max(time.monotonic() - t_start, 1e-6)
    avg_fps = frame_count / total_sec
    avg_inf = inf_total / max(frame_count, 1)
    avg_trk = trk_total / max(frame_count, 1)
    print(
        f"[VIDEO] source={source_arg} | backend={source.backend_name} | "
        f"device={pipeline.device_active} | frames={frame_count} | "
        f"avg_fps={avg_fps:.2f} | avg_inf={avg_inf:.2f}ms | avg_trk={avg_trk:.2f}ms"
    )
    if output_path:
        print(f"Saved annotated video to: {output_path}")
    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(all_records, indent=2), encoding="utf-8")
        print(f"Saved detections JSON to: {json_path}")

    return 0


def main() -> int:
    args = parse_args()
    settings = Settings(
        yolox_variant=args.variant,
        models_dir=Path(args.models_dir),
        device=args.device,
        confidence_threshold=args.conf,
        nms_threshold=args.nms,
    )
    detector = YOLOXDetector(
        variant=settings.yolox_variant,
        models_dir=settings.models_dir,
        device=settings.device,
        conf_threshold=settings.confidence_threshold,
        nms_threshold=settings.nms_threshold,
    )
    print(
        f"Loaded {settings.yolox_variant} from {detector.weights_path} "
        f"(license={detector.spec.license}, device={detector.device_active})"
    )
    if detector.fallback_reason:
        print(f"Device note: {detector.fallback_reason}")

    pipeline = VehicleAnalyticsPipeline(detector=detector, settings=settings)

    output_path = Path(args.output) if args.output else None
    json_path = Path(args.save_json) if args.save_json else None

    src_path = Path(args.source)
    if src_path.suffix.lower() in IMAGE_EXTENSIONS and not args.source.lower().startswith(("rtsp://", "rtsps://")):
        return run_on_image(src_path, pipeline, args.camera_id, output_path, json_path, args.show)

    return run_on_video(
        source_arg=args.source,
        pipeline=pipeline,
        camera_id=args.camera_id,
        backend=BackendType(args.backend),
        output_path=output_path,
        json_path=json_path,
        max_frames=args.max_frames,
        show=args.show,
    )


if __name__ == "__main__":
    raise SystemExit(main())
