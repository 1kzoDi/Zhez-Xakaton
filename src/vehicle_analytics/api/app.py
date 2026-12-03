"""FastAPI application with protected MJPEG streaming and camera diagnostics endpoints."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from vehicle_analytics import __version__
from vehicle_analytics.api.security import verify_stream_auth
from vehicle_analytics.config import Settings, get_settings
from vehicle_analytics.pipeline import DetectorProtocol, StreamManager
from vehicle_analytics.schemas import CameraCreateRequest, StreamDiagnostics, VehicleDetection
from violation_engine import ViolationEngine, create_violation_router


def create_app(
    settings: Settings | None = None,
    detector: DetectorProtocol | None = None,
    violation_engine: ViolationEngine | None = None,
) -> FastAPI:
    """Application factory for the Video Engine & Vehicle Detection API."""
    cfg = settings or get_settings()
    manager = StreamManager(settings=cfg, detector=detector)
    v_engine = violation_engine or ViolationEngine()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = cfg
        app.state.stream_manager = manager
        app.state.violation_engine = v_engine
        try:
            yield
        finally:
            manager.shutdown()

    app = FastAPI(
        title="Yellow Line Guard — Video & Violation Engine API",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.stream_manager = manager
    app.state.violation_engine = v_engine
    app.include_router(
        create_violation_router(
            prefix="/api/v1/ylg",
            dependencies=[Depends(verify_stream_auth)],
        )
    )

    def get_manager(request: Request) -> StreamManager:
        return request.app.state.stream_manager

    @app.get("/api/v1/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get(
        "/api/v1/cameras",
        response_model=list[StreamDiagnostics],
        dependencies=[Depends(verify_stream_auth)],
        tags=["cameras"],
    )
    def list_cameras(mgr: StreamManager = Depends(get_manager)) -> list[StreamDiagnostics]:
        return mgr.list_diagnostics()

    @app.post(
        "/api/v1/cameras",
        response_model=StreamDiagnostics,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(verify_stream_auth)],
        tags=["cameras"],
    )
    def register_camera(
        payload: CameraCreateRequest,
        mgr: StreamManager = Depends(get_manager),
    ) -> StreamDiagnostics:
        try:
            return mgr.add_camera(
                camera_id=payload.camera_id,
                source=payload.source,
                source_type=payload.source_type,
                backend=payload.backend,
                loop=payload.loop,
                target_fps=payload.target_fps,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @app.delete(
        "/api/v1/cameras/{camera_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=[Depends(verify_stream_auth)],
        tags=["cameras"],
    )
    def remove_camera(camera_id: str, mgr: StreamManager = Depends(get_manager)) -> None:
        if not mgr.remove_camera(camera_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")

    @app.get(
        "/api/v1/cameras/{camera_id}/diagnostics",
        response_model=StreamDiagnostics,
        dependencies=[Depends(verify_stream_auth)],
        tags=["cameras"],
    )
    def camera_diagnostics(
        camera_id: str,
        mgr: StreamManager = Depends(get_manager),
    ) -> StreamDiagnostics:
        worker = mgr.get_worker(camera_id)
        if worker is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return worker.get_diagnostics()

    @app.get(
        "/api/v1/cameras/{camera_id}/detections",
        response_model=list[VehicleDetection],
        dependencies=[Depends(verify_stream_auth)],
        tags=["cameras"],
    )
    def camera_detections(
        camera_id: str,
        mgr: StreamManager = Depends(get_manager),
    ) -> list[VehicleDetection]:
        worker = mgr.get_worker(camera_id)
        if worker is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return worker.get_latest_detections()

    @app.get(
        "/api/v1/streams/{camera_id}/mjpeg",
        dependencies=[Depends(verify_stream_auth)],
        tags=["streams"],
    )
    async def stream_mjpeg(
        camera_id: str,
        request: Request,
        max_frames: int | None = None,
        mgr: StreamManager = Depends(get_manager),
    ) -> StreamingResponse:
        worker = mgr.get_worker(camera_id)
        if worker is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")

        min_interval = 1.0 / max(cfg.mjpeg_max_fps, 1.0)

        async def frame_generator() -> AsyncIterator[bytes]:
            last_seq = 0
            sent = 0
            while True:
                if await request.is_disconnected():
                    break
                if max_frames is not None and sent >= max_frames:
                    break
                t0 = time.monotonic()
                seq, jpeg = await asyncio.to_thread(worker.wait_for_jpeg, last_seq, 1.0)
                if jpeg is None:
                    if not worker.is_running:
                        break
                    continue
                last_seq = seq
                sent += 1
                header = (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(jpeg)}\r\n\r\n".encode("ascii")
                )
                yield header + jpeg + b"\r\n"

                elapsed = time.monotonic() - t0
                if elapsed < min_interval:
                    await asyncio.sleep(min_interval - elapsed)

        return StreamingResponse(
            frame_generator(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "X-Content-Type-Options": "nosniff",
            },
        )

    return app


app = create_app()
