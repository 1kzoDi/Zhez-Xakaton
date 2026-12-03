"""REST API router and standalone FastAPI factory for Yellow Line Guard Violation Engine."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, status

from violation_engine.engine import ViolationEngine
from violation_engine.models import (
    Camera,
    CameraCreateRequest,
    CameraSettings,
    CameraSettingsPatch,
    NotificationTask,
    Violation,
    ViolationStatus,
    Zone,
    ZoneCreateUpdate,
)


def create_violation_router(
    prefix: str = "/api/v1/ylg",
    dependencies: Sequence[Any] | None = None,
) -> APIRouter:
    """Create FastAPI APIRouter for managing cameras, zones, settings, and violations."""
    router = APIRouter(prefix=prefix, dependencies=list(dependencies or []), tags=["violation-engine"])

    def get_engine(request: Request) -> ViolationEngine:
        return request.app.state.violation_engine

    # --- Cameras ---

    @router.post("/cameras", response_model=Camera, status_code=status.HTTP_201_CREATED)
    def create_camera(
        payload: CameraCreateRequest,
        engine: ViolationEngine = Depends(get_engine),
    ) -> Camera:
        if engine.store.get_camera(payload.id) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Camera {payload.id!r} already exists.",
            )
        zones: list[Zone] = []
        seen_ids: set[str] = set()
        for zp in payload.zones:
            z_kwargs: dict[str, object] = {
                "camera_id": payload.id,
                "name": zp.name,
                "polygon": zp.polygon,
                "enabled": zp.enabled,
                "zone_type": zp.zone_type,
            }
            if zp.id:
                if zp.id in seen_ids:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Duplicate zone ID {zp.id!r}.",
                    )
                seen_ids.add(zp.id)
                z_kwargs["id"] = zp.id
            zones.append(Zone(**z_kwargs))  # type: ignore[arg-type]

        cam = Camera(
            id=payload.id,
            name=payload.name,
            source=payload.source,
            source_kind=payload.source_kind,
            enabled=payload.enabled,
            zones=zones,
            settings=payload.settings,
        )
        return engine.register_camera(cam)

    @router.get("/cameras", response_model=list[Camera])
    def list_cameras(engine: ViolationEngine = Depends(get_engine)) -> list[Camera]:
        return engine.store.list_cameras()

    @router.get("/cameras/{camera_id}", response_model=Camera)
    def get_camera(camera_id: str, engine: ViolationEngine = Depends(get_engine)) -> Camera:
        cam = engine.store.get_camera(camera_id)
        if cam is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return cam

    @router.delete("/cameras/{camera_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_camera(camera_id: str, engine: ViolationEngine = Depends(get_engine)) -> None:
        engine.on_stream_disconnected(camera_id)
        if not engine.store.delete_camera(camera_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")

    # --- CameraSettings ---

    @router.get("/cameras/{camera_id}/settings", response_model=CameraSettings)
    def get_camera_settings(
        camera_id: str,
        engine: ViolationEngine = Depends(get_engine),
    ) -> CameraSettings:
        cam = engine.store.get_camera(camera_id)
        if cam is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return cam.settings

    @router.put("/cameras/{camera_id}/settings", response_model=CameraSettings)
    def replace_camera_settings(
        camera_id: str,
        settings: CameraSettings,
        engine: ViolationEngine = Depends(get_engine),
    ) -> CameraSettings:
        updated = engine.store.update_camera_settings(camera_id, settings)
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return updated

    @router.patch("/cameras/{camera_id}/settings", response_model=CameraSettings)
    def patch_camera_settings(
        camera_id: str,
        patch: CameraSettingsPatch,
        engine: ViolationEngine = Depends(get_engine),
    ) -> CameraSettings:
        updated = engine.store.update_camera_settings(camera_id, patch)
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return updated

    # --- Polygonal Prohibition Zones (Normalized [0..1]) ---

    @router.get("/cameras/{camera_id}/zones", response_model=list[Zone])
    def list_zones(camera_id: str, engine: ViolationEngine = Depends(get_engine)) -> list[Zone]:
        cam = engine.store.get_camera(camera_id)
        if cam is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return cam.zones

    @router.post(
        "/cameras/{camera_id}/zones",
        response_model=Zone,
        status_code=status.HTTP_201_CREATED,
    )
    def create_zone(
        camera_id: str,
        payload: ZoneCreateUpdate,
        engine: ViolationEngine = Depends(get_engine),
    ) -> Zone:
        try:
            zone = engine.store.add_zone(camera_id, payload)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if zone is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found.")
        return zone

    @router.put("/cameras/{camera_id}/zones/{zone_id}", response_model=Zone)
    def update_zone(
        camera_id: str,
        zone_id: str,
        payload: ZoneCreateUpdate,
        engine: ViolationEngine = Depends(get_engine),
    ) -> Zone:
        zone = engine.store.update_zone(camera_id, zone_id, payload)
        if zone is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera or zone not found.")
        return zone

    @router.delete("/cameras/{camera_id}/zones/{zone_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_zone(
        camera_id: str,
        zone_id: str,
        engine: ViolationEngine = Depends(get_engine),
    ) -> None:
        if not engine.store.delete_zone(camera_id, zone_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera or zone not found.")

    # --- Violations & Notification Tasks ---

    @router.get("/violations", response_model=list[Violation])
    def list_violations(
        camera_id: str | None = None,
        zone_id: str | None = None,
        violation_status: ViolationStatus | None = None,
        requires_manual_review: bool | None = None,
        engine: ViolationEngine = Depends(get_engine),
    ) -> list[Violation]:
        return engine.store.list_violations(
            camera_id=camera_id,
            zone_id=zone_id,
            status=violation_status,
            requires_manual_review=requires_manual_review,
        )

    @router.get("/violations/{violation_id}", response_model=Violation)
    def get_violation(
        violation_id: str,
        engine: ViolationEngine = Depends(get_engine),
    ) -> Violation:
        viol = engine.store.get_violation(violation_id)
        if viol is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Violation not found.")
        return viol

    @router.get("/notifications", response_model=list[NotificationTask])
    def list_notifications(engine: ViolationEngine = Depends(get_engine)) -> list[NotificationTask]:
        return engine.store.list_notifications()

    return router


def create_violation_app(engine: ViolationEngine | None = None) -> FastAPI:
    """Create a standalone FastAPI app hosting the Violation Engine REST API."""
    eng = engine or ViolationEngine()
    app = FastAPI(title="Yellow Line Guard — Violation Engine API", version="0.1.0")
    app.state.violation_engine = eng
    app.include_router(create_violation_router())
    return app
