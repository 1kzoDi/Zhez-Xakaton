# CLAUDE.md — Project Guidelines

## Architecture Overview
This repository implements a modular **Video Engine & Vehicle Detection** system in Python (`src/vehicle_analytics`):

- `video_engine/`: Unified `VideoSource` abstraction (`RTSPVideoSource`, `MP4VideoSource`, `WebcamVideoSource`), OpenCV + FFmpeg backends, `DiagnosticsTracker` (FPS, latency, status), and `VideoStreamWorker` (auto-reconnect + graceful shutdown).
- `detection/`: Pretrained **YOLOX** ONNX detector using official `Megvii-BaseDetection/YOLOX` weights (**Apache-2.0**), NVIDIA CUDA Execution Provider with automatic CPU fallback, COCO vehicle class filtering (`car`, `truck`, `bus`, `motorcycle`), and `annotate_frame` visualizer.
- `tracking/`: **ByteTrack** multi-object tracker (constant-velocity Kalman filter + two-stage high/low confidence Hungarian association).
- `plate_recognition/`: Independent KZ license plate recognition module (`open-image-models` MIT plate detector + `PaddleOCR` Apache-2.0 CPU OCR + preprocessing + СТ РК 986 multi-format normalizer + multi-frame `track_id` voting).
- `violation_engine/`: Section 4 Yellow Line Guard Violation Engine (`Camera`, `Zone` in `[0..1]`, `CameraSettings`, `VehicleObservation`, `Violation`, `Evidence`, `ViolationCard`, `NotificationTask`, MP4 vs live monotonic+UTC clocks, REST API).
- `pipeline.py`: `VehicleAnalyticsPipeline` and multi-camera `StreamManager`.
- `api/`: FastAPI service with constant-time token authentication (`Bearer` / `X-API-Key`) and protected MJPEG streaming endpoint (`/api/v1/streams/{camera_id}/mjpeg`).
- `scripts/run_inference.py`: CLI tool for running real YOLOX + ByteTrack inference on local images, videos, webcams, or RTSP streams.

## Engineering Rules
1. **Never simulate or mock vehicle detection in real/production runtime.** Test stubs are permitted only inside `tests/` for isolated API/transport testing.
2. **Verified model weights only:** YOLOX weights must come from official `Megvii-BaseDetection/YOLOX` releases (Apache-2.0).
3. **Graceful resource cleanup:** Every `VideoSource` and `VideoStreamWorker` must cleanly terminate FFmpeg subprocesses and release OpenCV handles on shutdown or error.
4. **Protected streaming:** MJPEG and camera management endpoints must require authentication (`VA_API_TOKEN`).
5. **Pin actual dependency versions:** Keep `requirements.txt` synchronized with `pip freeze` of the active `.venv`.
6. **Verify with tests:** Run `.venv\Scripts\python.exe -m pytest -v` after changes and keep `TASKS.md` updated.
