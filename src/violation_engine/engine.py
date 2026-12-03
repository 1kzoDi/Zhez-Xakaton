"""Core Yellow Line Guard Violation Engine (Section 4 specification)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime

import numpy as np

from violation_engine.clock import ClockProtocol, MP4VideoClock, SystemClock
from violation_engine.geometry import is_vehicle_in_zone
from violation_engine.models import (
    Camera,
    NotificationTask,
    SourceKind,
    VehicleObservation,
    Violation,
    ViolationCard,
    ViolationStatus,
    Zone,
)
from violation_engine.motion import StationaryTracker
from violation_engine.storage import ViolationStore

MANUAL_REVIEW_PLATE_REASON = "Номер не распознан — требуется ручная проверка"


@dataclass
class _ZoneTrackSession:
    camera_id: str
    zone_id: str
    track_id: int
    vehicle_class: str
    appeared_elapsed: float
    appeared_utc: datetime
    last_seen_in_zone_elapsed: float
    last_seen_in_zone_utc: datetime
    motion: StationaryTracker
    outside_streak: int = 0
    violation_id: str | None = None
    detected_elapsed: float | None = None
    continuity_broken: bool = False
    plate_number: str | None = None
    plate_confidence: float | None = None
    raw_ocr_text: str | None = None


class ViolationEngine:
    """Stateful violation engine evaluating polygonal prohibition zones per camera."""

    def __init__(
        self,
        store: ViolationStore | None = None,
        clock: ClockProtocol | None = None,
    ) -> None:
        self._store = store or ViolationStore()
        self._clock: ClockProtocol = clock or SystemClock()
        self._mp4_clocks: dict[str, MP4VideoClock] = {}
        self._sessions: dict[tuple[str, str, int], _ZoneTrackSession] = {}
        self._lock = threading.RLock()

    @property
    def store(self) -> ViolationStore:
        return self._store

    def get_active_sessions_snapshot(self, camera_id: str) -> list[dict[str, object]]:
        """Return live dwell/stationary timer state for active vehicles in zones on `camera_id`."""
        with self._lock:
            now_el = self._clock.monotonic()
            items: list[dict[str, object]] = []
            for (cid, zid, tid), sess in self._sessions.items():
                if cid != camera_id:
                    continue
                ref_el = max(now_el, sess.last_seen_in_zone_elapsed)
                dwell = round(max(0.0, ref_el - sess.appeared_elapsed), 1)
                status_str = "MONITORING"
                if sess.violation_id is not None:
                    v = self._store.get_violation(sess.violation_id)
                    if v is not None:
                        status_str = v.status.value
                items.append(
                    {
                        "zone_id": zid,
                        "track_id": tid,
                        "vehicle_class": sess.vehicle_class,
                        "dwell_seconds": dwell,
                        "plate_number": sess.plate_number,
                        "stage": status_str,
                    }
                )
            return items

    def register_camera(self, camera: Camera, mp4_fps: float = 25.0) -> Camera:
        with self._lock:
            saved = self._store.upsert_camera(camera)
            if camera.source_kind == SourceKind.MP4:
                self._mp4_clocks[camera.id] = MP4VideoClock(fps=mp4_fps, start_utc=self._clock.utc_now())
            return saved

    def on_stream_disconnected(
        self,
        camera_id: str,
        utc_timestamp: datetime | None = None,
    ) -> list[Violation]:
        """Handle video stream loss: never confirm violations by timer expiration alone."""
        affected: list[Violation] = []
        with self._lock:
            keys_to_remove = [k for k in self._sessions if k[0] == camera_id]
            for key in keys_to_remove:
                session = self._sessions.pop(key)
                session.continuity_broken = True
                if session.violation_id is not None:
                    viol = self._store.get_violation(session.violation_id)
                    if viol is not None and viol.status == ViolationStatus.DETECTED:
                        viol.unconfirmed_reason = "stream_disconnected"
                        self._store.save_violation(viol)
                        affected.append(viol.model_copy(deep=True))
        return affected

    def process_frame(
        self,
        camera_id: str,
        observations: list[VehicleObservation],
        frame_bgr: np.ndarray | None = None,
        elapsed_seconds: float | None = None,
        utc_timestamp: datetime | None = None,
        frame_index: int | None = None,
    ) -> list[Violation]:
        """Evaluate all vehicle observations for a single frame of `camera_id`.

        Returns any Violation records created or updated during this frame.
        """
        with self._lock:
            camera = self._store.get_camera(camera_id)
            if camera is None or not camera.enabled:
                return []

            frame_elapsed, frame_utc = self._resolve_frame_time(
                camera=camera,
                observations=observations,
                elapsed_seconds=elapsed_seconds,
                utc_timestamp=utc_timestamp,
                frame_index=frame_index,
            )

            touched_violations: dict[str, Violation] = {}
            settings = camera.settings
            enabled_zones = [z for z in camera.zones if z.enabled]

            # 1. Check active sessions for missing / lost tracks on this camera
            observed_track_ids = {obs.track_id for obs in observations}
            lost_keys: list[tuple[str, str, int]] = []
            for key, session in self._sessions.items():
                if key[0] != camera_id:
                    continue
                if session.track_id in observed_track_ids:
                    continue
                gap = frame_elapsed - session.last_seen_in_zone_elapsed
                if gap > settings.max_missing_track_seconds:
                    session.continuity_broken = True
                    lost_keys.append(key)
                    if session.violation_id is not None:
                        viol = self._store.get_violation(session.violation_id)
                        if viol is not None and viol.status == ViolationStatus.DETECTED:
                            viol.unconfirmed_reason = "object_lost"
                            self._store.save_violation(viol)
                            touched_violations[viol.id] = viol

            for key in lost_keys:
                self._sessions.pop(key, None)

            # 2. Evaluate each enabled zone for each observed vehicle
            for zone in enabled_zones:
                for obs in observations:
                    obs_elapsed = (
                        obs.elapsed_seconds if obs.elapsed_seconds is not None else frame_elapsed
                    )
                    obs_utc = obs.utc_timestamp if obs.utc_timestamp is not None else frame_utc

                    in_zone, anchor_norm = is_vehicle_in_zone(
                        bbox=obs.bbox,
                        frame_width=obs.frame_width,
                        frame_height=obs.frame_height,
                        polygon=zone.polygon,
                        method=settings.zone_anchor_method,
                    )
                    key = (camera_id, zone.id, obs.track_id)

                    if in_zone:
                        viol = self._handle_in_zone(
                            camera=camera,
                            zone=zone,
                            obs=obs,
                            anchor_norm=anchor_norm,
                            obs_elapsed=obs_elapsed,
                            obs_utc=obs_utc,
                            frame_bgr=frame_bgr,
                        )
                        if viol is not None:
                            touched_violations[viol.id] = viol
                    else:
                        viol = self._handle_out_of_zone(
                            camera=camera,
                            key=key,
                            obs_elapsed=obs_elapsed,
                            obs_utc=obs_utc,
                        )
                        if viol is not None:
                            touched_violations[viol.id] = viol

            return [v.model_copy(deep=True) for v in touched_violations.values()]

    def _resolve_frame_time(
        self,
        camera: Camera,
        observations: list[VehicleObservation],
        elapsed_seconds: float | None,
        utc_timestamp: datetime | None,
        frame_index: int | None,
    ) -> tuple[float, datetime]:
        if elapsed_seconds is not None:
            el = float(elapsed_seconds)
            utc = utc_timestamp or self._clock.utc_now()
            return el, utc

        for obs in observations:
            if obs.elapsed_seconds is not None:
                return float(obs.elapsed_seconds), obs.utc_timestamp or utc_timestamp or self._clock.utc_now()

        if camera.source_kind == SourceKind.MP4 and frame_index is not None:
            mp4_clock = self._mp4_clocks.setdefault(
                camera.id,
                MP4VideoClock(fps=25.0, start_utc=self._clock.utc_now()),
            )
            el, calc_utc = mp4_clock.update_from_frame(frame_index=frame_index)
            return el, utc_timestamp or calc_utc

        return self._clock.monotonic(), utc_timestamp or self._clock.utc_now()

    def _update_session_plate(self, session: _ZoneTrackSession, obs: VehicleObservation) -> None:
        if obs.raw_ocr_text and not session.raw_ocr_text:
            session.raw_ocr_text = obs.raw_ocr_text
        if obs.plate_number:
            new_conf = obs.plate_confidence if obs.plate_confidence is not None else 1.0
            cur_conf = session.plate_confidence if session.plate_confidence is not None else -1.0
            if session.plate_number is None or new_conf >= cur_conf:
                session.plate_number = obs.plate_number
                session.plate_confidence = new_conf
                if obs.raw_ocr_text:
                    session.raw_ocr_text = obs.raw_ocr_text

    def _sync_violation_plate(self, violation: Violation, session: _ZoneTrackSession) -> None:
        if session.raw_ocr_text:
            violation.raw_ocr_text = session.raw_ocr_text
        if session.plate_number:
            violation.plate_number = session.plate_number
            violation.plate_confidence = session.plate_confidence
            violation.requires_manual_review = False
            violation.manual_review_reason = None
        else:
            violation.plate_number = None
            violation.requires_manual_review = True
            violation.manual_review_reason = MANUAL_REVIEW_PLATE_REASON

    def _handle_in_zone(
        self,
        camera: Camera,
        zone: Zone,
        obs: VehicleObservation,
        anchor_norm,
        obs_elapsed: float,
        obs_utc: datetime,
        frame_bgr: np.ndarray | None,
    ) -> Violation | None:
        settings = camera.settings
        key = (camera.id, zone.id, obs.track_id)
        session = self._sessions.get(key)

        if session is None:
            session = _ZoneTrackSession(
                camera_id=camera.id,
                zone_id=zone.id,
                track_id=obs.track_id,
                vehicle_class=obs.class_name,
                appeared_elapsed=obs_elapsed,
                appeared_utc=obs_utc,
                last_seen_in_zone_elapsed=obs_elapsed,
                last_seen_in_zone_utc=obs_utc,
                motion=StationaryTracker(smoothing_window_size=settings.smoothing_window_size),
            )
            self._sessions[key] = session

        session.outside_streak = 0
        session.last_seen_in_zone_elapsed = obs_elapsed
        session.last_seen_in_zone_utc = obs_utc
        self._update_session_plate(session, obs)

        dwell_duration = max(0.0, obs_elapsed - session.appeared_elapsed)
        stationary_duration, samples, smoothed_anchor = session.motion.update(
            raw_point=anchor_norm,
            elapsed_seconds=obs_elapsed,
            settings=settings,
        )

        # Stage 1: Not yet DETECTED
        if session.violation_id is None:
            if (
                samples >= settings.stationary_min_samples
                and stationary_duration >= settings.detection_stationary_seconds
            ):
                violation = Violation(
                    camera_id=camera.id,
                    zone_id=zone.id,
                    track_id=obs.track_id,
                    vehicle_class=obs.class_name,
                    status=ViolationStatus.DETECTED,
                    appeared_at_utc=session.appeared_utc,
                    detected_at_utc=obs_utc,
                    dwell_duration_seconds=round(dwell_duration, 2),
                    stationary_duration_seconds=round(stationary_duration, 2),
                )
                self._sync_violation_plate(violation, session)

                first_ev = self._store.save_evidence(
                    violation_id=violation.id,
                    stage="detected",
                    captured_at_utc=obs_utc,
                    timeline_seconds=obs_elapsed,
                    bbox=obs.bbox,
                    anchor_norm=smoothed_anchor,
                    frame_bgr=frame_bgr,
                )
                violation.evidences.append(first_ev)
                self._store.save_violation(violation)

                session.violation_id = violation.id
                session.detected_elapsed = obs_elapsed
                return violation
            return None

        # Stage 2: Already DETECTED or CONFIRMED in this continuous stop
        violation = self._store.get_violation(session.violation_id)
        if violation is None:
            return None

        violation.dwell_duration_seconds = round(dwell_duration, 2)
        violation.stationary_duration_seconds = round(stationary_duration, 2)
        self._sync_violation_plate(violation, session)

        if (
            violation.status == ViolationStatus.DETECTED
            and not session.continuity_broken
            and session.detected_elapsed is not None
        ):
            after_detect = obs_elapsed - session.detected_elapsed
            if (
                after_detect >= settings.confirmation_grace_seconds
                and stationary_duration >= settings.detection_stationary_seconds
            ):
                violation.status = ViolationStatus.CONFIRMED
                violation.confirmed_at_utc = obs_utc

                second_ev = self._store.save_evidence(
                    violation_id=violation.id,
                    stage="confirmed",
                    captured_at_utc=obs_utc,
                    timeline_seconds=obs_elapsed,
                    bbox=obs.bbox,
                    anchor_norm=smoothed_anchor,
                    frame_bgr=frame_bgr,
                )
                violation.evidences.append(second_ev)

                first_ev = violation.evidences[0]
                card = ViolationCard(
                    violation_id=violation.id,
                    camera_id=camera.id,
                    camera_name=camera.name,
                    zone_id=zone.id,
                    zone_name=zone.name,
                    track_id=obs.track_id,
                    vehicle_class=violation.vehicle_class,
                    plate_number=violation.plate_number,
                    plate_confidence=violation.plate_confidence,
                    raw_ocr_text=violation.raw_ocr_text,
                    requires_manual_review=violation.requires_manual_review,
                    manual_review_reason=violation.manual_review_reason,
                    appeared_at_utc=violation.appeared_at_utc,
                    detected_at_utc=violation.detected_at_utc,
                    confirmed_at_utc=obs_utc,
                    dwell_duration_seconds=violation.dwell_duration_seconds,
                    detected_evidence_id=first_ev.id,
                    confirmed_evidence_id=second_ev.id,
                    detected_frame_path=first_ev.frame_path,
                    confirmed_frame_path=second_ev.frame_path,
                    created_at_utc=obs_utc,
                )
                violation.violation_card = card

                ntf = NotificationTask(
                    violation_id=violation.id,
                    card_id=card.card_id,
                    camera_id=camera.id,
                    zone_id=zone.id,
                    plate_number=violation.plate_number,
                    requires_manual_review=violation.requires_manual_review,
                    created_at_utc=obs_utc,
                )
                self._store.save_notification(ntf)
                violation.notification_task_id = ntf.task_id

        self._store.save_violation(violation)
        return violation

    def _handle_out_of_zone(
        self,
        camera: Camera,
        key: tuple[str, str, int],
        obs_elapsed: float,
        obs_utc: datetime,
    ) -> Violation | None:
        session = self._sessions.get(key)
        if session is None:
            return None

        session.outside_streak += 1
        if session.outside_streak < camera.settings.exit_confirmation_frames:
            return None

        # Confirmed vehicle exit from zone
        self._sessions.pop(key, None)
        if session.violation_id is None:
            return None

        violation = self._store.get_violation(session.violation_id)
        if violation is None:
            return None

        dwell_duration = max(0.0, obs_elapsed - session.appeared_elapsed)
        violation.departed_at_utc = obs_utc
        violation.dwell_duration_seconds = round(dwell_duration, 2)

        if violation.status == ViolationStatus.DETECTED:
            violation.status = ViolationStatus.RESOLVED
            violation.resolved_at_utc = obs_utc
            # Explicitly ensure no penalty materials exist for RESOLVED
            violation.violation_card = None
            violation.notification_task_id = None

        self._store.save_violation(violation)
        return violation
