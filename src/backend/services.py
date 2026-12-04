"""Coordinator service bridging SQLite, ViolationEngine, and protected MJPEG StreamManager."""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np

from backend.config import BackendSettings
from backend.database import SQLiteDatabase
from backend.ocr_process import IsolatedPlateOCRWorker
from backend.telegram_notifier import TelegramNotifier, annotate_violation_photo_bytes
from plate_recognition.config import PlateRecognitionConfig
from plate_recognition.service import PlateRecognitionService
from vehicle_analytics.config import Settings as VideoSettings
from vehicle_analytics.pipeline import DetectorProtocol, StreamManager
from vehicle_analytics.schemas import SourceType as VideoSourceType
from vehicle_analytics.schemas import VehicleDetection
from vehicle_analytics.video_engine.base import VideoFrame
from violation_engine.clock import ClockProtocol
from violation_engine.engine import ViolationEngine
from violation_engine.geometry import is_vehicle_in_zone
from violation_engine.models import AnchorMethod, SourceKind, VehicleObservation, Violation, ViolationStatus
from violation_engine.pdd_kz import CalibrationExceptionRule, PddKzAnalyzer
from violation_engine.storage import ViolationStore

logger = logging.getLogger(__name__)


class YellowLineCoordinator:
    """Synchronizes SQLite configuration with live ViolationEngine, PlateRecognition, and VideoEngine workers."""

    def __init__(
        self,
        settings: BackendSettings,
        db: SQLiteDatabase,
        clock: ClockProtocol | None = None,
        detector: DetectorProtocol | None = None,
        telegram_notifier: TelegramNotifier | None = None,
        plate_service: PlateRecognitionService | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.settings.evidence_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.settings.evidence_dir, 0o700)
        except OSError:
            pass

        v_store = ViolationStore(evidence_dir=self.settings.evidence_dir)
        self.violation_engine = ViolationEngine(store=v_store, clock=clock)
        self.pdd_analyzer = PddKzAnalyzer()

        self._plate_service: PlateRecognitionService | None = plate_service
        self._plate_service_injected: bool = plate_service is not None
        self._isolated_ocr = IsolatedPlateOCRWorker(
            storage_dir=self.settings.database_path.parent / "plate_events"
        )
        self._ocr_last_submit: dict[tuple[str, int], float] = {}
        self._cal_rules_by_cam: dict[str, list[CalibrationExceptionRule]] = {}
        self._tg_pdd_lock = threading.Lock()
        self._tg_pdd_sent_tracks: dict[tuple[str, int], float] = {}
        self._tg_pdd_cam_last_sent: dict[str, float] = {}
        self._last_ui_activity_mono: float = 0.0

        video_cfg = VideoSettings(
            models_dir=settings.models_dir,
            yolox_variant=settings.yolox_variant,  # type: ignore[arg-type]
            mjpeg_max_fps=settings.mjpeg_max_fps,
            mjpeg_quality=settings.mjpeg_quality,
            detect_every_n_frames=settings.detect_every_n_frames,
        )
        self.stream_manager = StreamManager(
            settings=video_cfg,
            detector=detector,
            on_frame_processed=self._handle_live_stream_frame,
        )
        self.telegram_notifier = telegram_notifier or TelegramNotifier(settings=settings, db=db)

        self.reload_cameras_from_db()

    def mark_ui_active(self) -> None:
        """Record recent browser/UI activity so live Telegram alerts fire only while the site is open."""
        self._last_ui_activity_mono = time.monotonic()

    def is_ui_active(self, ttl_seconds: float = 10.0) -> bool:
        """Return True if a browser client interacted with the site within `ttl_seconds`."""
        last = self._last_ui_activity_mono
        return last > 0.0 and (time.monotonic() - last) <= ttl_seconds

    def _get_plate_service(self) -> PlateRecognitionService | None:
        if self._plate_service is not None:
            return self._plate_service
        if not self.settings.enable_live_plate_ocr:
            return None
        pr_cfg = PlateRecognitionConfig(
            storage_dir=self.settings.database_path.parent / "plate_events",
            save_frames=True,
        )
        self._plate_service = PlateRecognitionService(config=pr_cfg)
        return self._plate_service

    def _handle_live_stream_frame(
        self,
        camera_id: str,
        frame: VideoFrame,
        detections: list[VehicleDetection],
        source_fps: float,
    ) -> None:
        """Bridge live VideoStreamWorker frames -> PlateRecognition -> ViolationEngine -> SQLite."""
        h, w = frame.image.shape[:2]
        if w <= 0 or h <= 0:
            return

        # Keep MP4 timeline FPS synchronized with actual video file FPS
        cam_cfg = self.violation_engine.store.get_camera(camera_id)
        if cam_cfg is not None and cam_cfg.source_kind == SourceKind.MP4 and source_fps > 0:
            mp4_clk = self.violation_engine._mp4_clocks.get(camera_id)
            if mp4_clk is not None:
                mp4_clk._fps = source_fps

        use_async_ocr = (
            self.settings.enable_live_plate_ocr
            and self.settings.async_plate_ocr
            and not self._plate_service_injected
        )
        plate_svc = (
            self._plate_service
            if use_async_ocr
            else (self._get_plate_service() if detections else None)
        )
        active_zones = [z for z in (cam_cfg.zones if cam_cfg else []) if z.enabled]
        anchor_method = cam_cfg.settings.zone_anchor_method if cam_cfg else None
        now_mono = time.monotonic()
        observations: list[VehicleObservation] = []

        if use_async_ocr:
            self._isolated_ocr.poll_results()

        for det in detections:
            plate_num: str | None = None
            plate_conf: float | None = None
            raw_ocr: str | None = None

            if use_async_ocr:
                plate_num, plate_conf, raw_ocr, is_conf = self._isolated_ocr.get_cached(
                    camera_id, det.track_id
                )
                in_zone = any(
                    is_vehicle_in_zone(det.bbox, w, h, z.polygon, method=anchor_method)
                    if anchor_method is not None
                    else is_vehicle_in_zone(det.bbox, w, h, z.polygon)
                    for z in active_zones
                )
                if in_zone and not is_conf:
                    key = (camera_id, det.track_id)
                    last_t = self._ocr_last_submit.get(key, 0.0)
                    min_gap = max(1.5, self.settings.ocr_min_interval_seconds)
                    if now_mono - last_t >= min_gap:
                        self._ocr_last_submit[key] = now_mono
                        self._isolated_ocr.submit_crop(
                            camera_id=camera_id,
                            track_id=det.track_id,
                            frame_bgr=frame.image,
                            bbox=det.bbox,
                            frame_index=frame.frame_index,
                            timestamp=frame.timestamp,
                        )
            elif plate_svc is not None:
                try:
                    ev = plate_svc.process_vehicle_frame(
                        frame_bgr=frame.image,
                        camera_id=camera_id,
                        track_id=det.track_id,
                        vehicle_bbox=det.bbox,
                        frame_index=frame.frame_index,
                        timestamp=frame.timestamp,
                    )
                    if ev is not None:
                        plate_num = ev.plate_number
                        plate_conf = ev.confidence
                        raw_ocr = ev.raw_ocr_text
                    else:
                        best_cand, _ = plate_svc.aggregator.get_best(camera_id, det.track_id)
                        if best_cand is not None:
                            plate_num = best_cand.normalized_text
                            plate_conf = best_cand.confidence
                            raw_ocr = best_cand.raw_text
                except Exception as exc:
                    logger.warning("Live plate OCR skipped on %s track %d: %s", camera_id, det.track_id, exc)

            observations.append(
                VehicleObservation(
                    camera_id=camera_id,
                    track_id=det.track_id,
                    class_name=det.class_name,
                    confidence=det.confidence,
                    bbox=det.bbox,
                    frame_width=w,
                    frame_height=h,
                    utc_timestamp=frame.timestamp,
                    frame_index=frame.frame_index,
                    plate_number=plate_num,
                    plate_confidence=plate_conf,
                    raw_ocr_text=raw_ocr,
                )
            )

        # Filter out observations inside learned Camera Calibration Exception zones ("База ошибок камеры")
        # so exempted parking bays / unloading pockets never produce false ViolationEngine records either
        cal_rules = self._cal_rules_by_cam.get(camera_id, [])
        method_val = anchor_method if anchor_method is not None else AnchorMethod.BOTTOM_CENTER
        filtered_obs = [
            obs
            for obs in observations
            if not any(
                r.enabled and is_vehicle_in_zone(obs.bbox, w, h, r.polygon, method=method_val)
                for r in cal_rules
            )
        ]

        self.ingest_observations(
            camera_id=camera_id,
            observations=filtered_obs,
            frame_bgr=frame.image,
            utc_timestamp=frame.timestamp,
            frame_index=frame.frame_index,
        )

        # Law-compliant AI PDD RK parking/stopping analysis (with confidence, transit, 5-min 1.10,
        # legal bay, and calibration exception safeguards)
        try:
            assessments = self.pdd_analyzer.analyze_frame(
                camera_id=camera_id,
                frame_bgr=frame.image,
                detections=[(d.track_id, d.bbox, d.class_name, d.confidence) for d in detections],
                zones=active_zones,
                anchor_method=method_val,
                min_stop_seconds=cam_cfg.settings.yellow_line_violation_seconds if cam_cfg else None,
            )
            if assessments:
                self._maybe_dispatch_instant_pdd_telegram(
                    camera_id=camera_id,
                    camera_name=cam_cfg.name if cam_cfg else camera_id,
                    frame_bgr=frame.image,
                    utc_timestamp=frame.timestamp,
                    detections=detections,
                    observations=observations,
                    assessments=assessments,
                    now_mono=now_mono,
                )
        except Exception as exc:
            logger.debug("PDD RK analyzer skipped on %s: %s", camera_id, exc)

    def _maybe_dispatch_instant_pdd_telegram(
        self,
        *,
        camera_id: str,
        camera_name: str,
        frame_bgr: np.ndarray,
        utc_timestamp: datetime,
        detections: list[VehicleDetection],
        observations: list[VehicleObservation],
        assessments: dict[int, object],
        now_mono: float,
    ) -> None:
        """Fire a non-blocking Telegram photo alert immediately upon a newly confirmed AI PDD violation."""
        if not self.is_ui_active():
            return
        cooldown = float(self.settings.telegram_instant_alert_cooldown_seconds)
        obs_by_tid = {o.track_id: o for o in observations}
        det_by_tid = {d.track_id: d for d in detections}

        selected = None
        with self._tg_pdd_lock:
            # Prune expired track records (> 10 minutes old)
            for k, ts in list(self._tg_pdd_sent_tracks.items()):
                if now_mono - ts > 600.0:
                    self._tg_pdd_sent_tracks.pop(k, None)

            last_cam = self._tg_pdd_cam_last_sent.get(camera_id, 0.0)
            if now_mono - last_cam < cooldown:
                return

            for tid, assess in assessments.items():
                if not getattr(assess, "is_violation", False):
                    continue
                tkey = (camera_id, tid)
                if tkey in self._tg_pdd_sent_tracks:
                    continue
                self._tg_pdd_sent_tracks[tkey] = now_mono
                self._tg_pdd_cam_last_sent[camera_id] = now_mono
                selected = (tid, assess)
                break

        if selected is None:
            return

        tid, assess = selected
        frame_copy = frame_bgr.copy()
        det = det_by_tid.get(tid)
        obs = obs_by_tid.get(tid)
        bbox = det.bbox if det is not None else (obs.bbox if obs is not None else None)
        plate_num = obs.plate_number if obs is not None else None

        def _worker() -> None:
            pdd_rule = getattr(assess, "pdd_rule", None)
            koap_article = getattr(assess, "koap_article", None)
            description = getattr(assess, "description", None)
            dwell_sec = float(getattr(assess, "stationary_seconds", 0.0))

            # Save annotated snapshot into evidence_dir and record in Оповещения (Alerts tab)
            try:
                alert_id = f"alt-{uuid.uuid4().hex[:12]}"
                live_dir = self.settings.evidence_dir / "live_alerts"
                live_dir.mkdir(parents=True, exist_ok=True)
                photo_file = live_dir / f"{alert_id}.jpg"
                photo_bytes = annotate_violation_photo_bytes(
                    frame_bgr=frame_copy,
                    bbox=bbox,
                    camera_name=camera_name,
                    plate_number=plate_num,
                    utc_timestamp=utc_timestamp,
                    tz_name=self.settings.display_timezone,
                )
                saved_path: str | None = None
                if photo_bytes:
                    photo_file.write_bytes(photo_bytes)
                    saved_path = str(photo_file)
                self.db.create_live_pdd_alert(
                    alert_id=alert_id,
                    camera_id=camera_id,
                    camera_name=camera_name,
                    zone_name=pdd_rule or "Контроль ПДД РК",
                    plate_number=plate_num,
                    pdd_rule=pdd_rule,
                    koap_article=koap_article,
                    description=description,
                    dwell_seconds=dwell_sec,
                    photo_path=saved_path,
                    created_at_utc=utc_timestamp,
                )
            except Exception as exc:
                logger.warning("Failed to record live PDD alert in DB on %s: %s", camera_id, exc)

            if (
                self.settings.telegram_instant_pdd_photo_alerts
                and self.settings.telegram_send_photos
            ):
                try:
                    self.telegram_notifier.send_live_pdd_photo_alert(
                        camera_id=camera_id,
                        camera_name=camera_name,
                        track_id=tid,
                        frame_bgr=frame_copy,
                        bbox=bbox,
                        plate_number=plate_num,
                        pdd_rule=pdd_rule,
                        koap_article=koap_article,
                        description=description,
                        stationary_seconds=dwell_sec,
                        utc_timestamp=utc_timestamp,
                    )
                except Exception as exc:
                    logger.warning("Instant Telegram photo alert failed on %s: %s", camera_id, exc)

        threading.Thread(target=_worker, name=f"tg-alert-{camera_id}-{tid}", daemon=True).start()

    def sync_calibration_rules(self, camera_id: str) -> None:
        """Reload learned false-positive calibration rules for a camera from SQLite."""
        rows = self.db.list_calibration_rules(camera_id)
        if rows is None:
            self._cal_rules_by_cam.pop(camera_id, None)
            self.pdd_analyzer.set_calibration_rules(camera_id, [])
            return
        mapped = [
            CalibrationExceptionRule(
                id=r.id,
                camera_id=r.camera_id,
                landmark=r.landmark,
                legal_reason=r.legal_reason,
                short_rule=r.short_rule,
                polygon=list(r.polygon),
                enabled=r.enabled,
            )
            for r in rows
        ]
        self._cal_rules_by_cam[camera_id] = mapped
        self.pdd_analyzer.set_calibration_rules(camera_id, mapped)

    def reload_cameras_from_db(self) -> None:
        """Load all persisted SQLite cameras, zones, settings, and calibration rules."""
        for cam in self.db.list_violation_engine_cameras():
            self.violation_engine.register_camera(cam)
            self.sync_calibration_rules(cam.id)

    def sync_camera(self, camera_id: str) -> None:
        """Refresh a single camera's zones, settings & calibration rules after SQLite mutation."""
        cam = self.db.get_violation_engine_camera(camera_id)
        if cam is None:
            self.violation_engine.on_stream_disconnected(camera_id)
            self.violation_engine.store.delete_camera(camera_id)
            self.pdd_analyzer.clear_camera(camera_id)
            self._cal_rules_by_cam.pop(camera_id, None)
            self.stream_manager.remove_camera(camera_id)
        else:
            self.violation_engine.register_camera(cam)
            self.sync_calibration_rules(camera_id)
            if not cam.enabled:
                self.stream_manager.remove_camera(camera_id)

    def start_camera_stream(self, camera_id: str, loop_mp4: bool = True) -> bool:
        """Start background MJPEG worker using internal unredacted camera credentials."""
        creds = self.db.get_camera_internal_credentials(camera_id)
        if creds is None or not creds.enabled:
            return False
        existing = self.stream_manager.get_worker(camera_id)
        if existing is not None:
            if existing.is_running:
                return True
            self.stream_manager.remove_camera(camera_id)

        kind_map = {
            SourceKind.RTSP: VideoSourceType.RTSP,
            SourceKind.MP4: VideoSourceType.MP4,
            SourceKind.WEBCAM: VideoSourceType.WEBCAM,
        }
        source_val: str | int = (
            int(creds.connection_uri)
            if creds.source_kind == SourceKind.WEBCAM and creds.connection_uri.isdigit()
            else creds.connection_uri
        )
        self.stream_manager.add_camera(
            camera_id=camera_id,
            source=source_val,
            source_type=kind_map[creds.source_kind],
            loop=loop_mp4 if creds.source_kind == SourceKind.MP4 else False,
            target_fps=self.settings.mjpeg_max_fps,
        )
        return True

    def start_all_enabled_streams(self) -> int:
        """Start workers for all enabled cameras whose sources are ready."""
        started = 0
        for cam in self.db.list_cameras_public():
            if not cam.enabled:
                continue
            creds = self.db.get_camera_internal_credentials(cam.id)
            if creds is None:
                continue
            if creds.source_kind == SourceKind.MP4 and not Path(creds.connection_uri).is_file():
                continue
            try:
                if self.start_camera_stream(cam.id, loop_mp4=True):
                    started += 1
            except Exception as exc:
                logger.warning("Auto-start stream skipped for %s: %s", cam.id, exc)
        return started

    def sync_recordings_folder(self, auto_start: bool = True) -> list[str]:
        """Auto-register any video files in `recordings_dir` as MP4 cameras and start them."""
        rec_dir = self.settings.recordings_dir
        if not rec_dir.is_dir():
            return []

        video_exts = {".mp4", ".mkv", ".avi", ".mov", ".ts", ".m4v"}
        existing_paths: set[str] = set()
        existing_ids: set[str] = set()
        for pub_cam in self.db.list_cameras_public():
            existing_ids.add(pub_cam.id)
            creds = self.db.get_camera_internal_credentials(pub_cam.id)
            if creds is not None and creds.source_kind == SourceKind.MP4:
                try:
                    existing_paths.add(str(Path(creds.connection_uri).resolve()).lower())
                except OSError:
                    existing_paths.add(creds.connection_uri.lower())

        added_ids: list[str] = []
        import hashlib
        from violation_engine.models import CameraSettings

        for file_path in sorted(rec_dir.iterdir()):
            if not file_path.is_file() or file_path.suffix.lower() not in video_exts:
                continue
            resolved_str = str(file_path.resolve())
            if resolved_str.lower() in existing_paths:
                continue

            short_hash = hashlib.sha1(resolved_str.lower().encode("utf-8")).hexdigest()[:8]
            cam_id = f"rec-{short_hash}"
            if cam_id in existing_ids:
                continue

            cam_pub = self.db.create_camera(
                camera_id=cam_id,
                name=f"Видео: {file_path.stem}",
                raw_source=resolved_str,
                rtsp_username=None,
                rtsp_password=None,
                source_kind=SourceKind.MP4,
                enabled=True,
                settings=CameraSettings(),
                zones=[],
            )
            self.sync_camera(cam_pub.id)
            existing_paths.add(resolved_str.lower())
            existing_ids.add(cam_pub.id)
            added_ids.append(cam_pub.id)

        if auto_start:
            self.start_all_enabled_streams()
        return added_ids

    def stop_camera_stream(self, camera_id: str) -> bool:
        self.violation_engine.on_stream_disconnected(camera_id)
        return self.stream_manager.remove_camera(camera_id)

    def ingest_observations(
        self,
        camera_id: str,
        observations: list[VehicleObservation],
        frame_bgr: np.ndarray | None = None,
        elapsed_seconds: float | None = None,
        utc_timestamp: datetime | None = None,
        frame_index: int | None = None,
    ) -> list[Violation]:
        """Process observations through ViolationEngine and persist updates into SQLite."""
        touched = self.violation_engine.process_frame(
            camera_id=camera_id,
            observations=observations,
            frame_bgr=frame_bgr,
            elapsed_seconds=elapsed_seconds,
            utc_timestamp=utc_timestamp,
            frame_index=frame_index,
        )
        if not touched:
            return []

        cam = self.violation_engine.store.get_camera(camera_id)
        cam_name = cam.name if cam else camera_id
        zone_names = {z.id: z.name for z in (cam.zones if cam else [])}

        for viol in touched:
            self.db.sync_violation_from_engine(
                violation=viol,
                camera_name=cam_name,
                zone_name=zone_names.get(viol.zone_id, viol.zone_id),
            )
            if viol.status == ViolationStatus.CONFIRMED:
                card = self.db.get_violation_card(viol.id)
                if card is not None:
                    self.telegram_notifier.notify_violation(
                        card=card,
                        evidence_path_resolver=self.resolve_safe_evidence_path,
                    )
        return touched

    def resolve_safe_evidence_path(self, evidence_id: str) -> Path | None:
        """Resolve evidence file path ensuring strict confinement inside `evidence_dir`."""
        raw_path = self.db.get_evidence_internal_path(evidence_id)
        if not raw_path:
            return None
        root = self.settings.evidence_dir.resolve()
        candidate = Path(raw_path).resolve()
        if not candidate.is_relative_to(root):
            return None
        if not candidate.is_file():
            return None
        return candidate

    def shutdown(self) -> None:
        self._isolated_ocr.shutdown()
        self.stream_manager.shutdown()
        self.db.close()
