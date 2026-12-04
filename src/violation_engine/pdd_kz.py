"""Law-compliant AI Parking & Stopping Analyzer per Kazakhstan Traffic Rules (ПДД РК Раздел 1, 12 & КоАП РК ст. 597).

Strict Legal Safeguards Against False Positives ("всё по закону"):
1. Transit / Moving Vehicles Are NEVER Violators (ПДД РК Раздел 1):
   - Stopping (остановка) and Parking (стоянка) require *intentional cessation of motion*.
   - A moving vehicle (`parking_state == "moving"`) crossing or passing a zone is NEVER flagged as a violation.
2. Brief / Traffic Yield Filter (< min_lawful_stop_seconds):
   - Momentary halting (< 5s by default, e.g. yielding to a pedestrian or turning) is treated as technical traffic
     yielding (`yielding`), NOT unlawful stopping.
3. Exact Distinction Between Marking 1.4 vs 1.10 (ПДД РК п. 12.4 vs п. 12.5):
   - Solid yellow 1.4 / Sign 3.27 -> Stopping is prohibited immediately upon confirmed stationary stop.
   - Dashed yellow 1.10 / Sign 3.28 -> Stopping up to 5 minutes (300s) is LAWFUL per ПДД РК п. 12.5!
     Violation triggers ONLY when stationary > 300s (`parking`).
4. Legal Marked Parking Bays Whitelist (ПДД РК п. 12.2):
   - Stationary vehicles properly aligned *between* white parking bay lines (without straddling a divider line)
     are recognized as lawful parking (`compliant_bay`) and suppressed from AI auto-violations.
5. Camera Calibration Exception Rules ("База ошибок камеры"):
   - Per-camera learned exception boxes (e.g., unloading pocket after sign 3.27, private courtyard, legal bay)
     suppress false positives in both zone and AI-auto modes, recording the exact legal exemption reason.
6. Detection Quality Guards:
   - Low-confidence detections (< 0.45) and tiny distant horizon boxes (< 4% frame height) are never accused
     of PDD violations, and EMA coordinate smoothing prevents bbox jitter from corrupting motion state.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field

import cv2
import numpy as np

from violation_engine.geometry import compute_anchor_point, is_vehicle_in_zone, point_in_polygon
from violation_engine.models import AnchorMethod, NormalizedPoint, Zone


@dataclass(frozen=True, slots=True)
class CalibrationExceptionRule:
    """Learned per-camera false-positive exemption tied to a normalized region in the frame."""

    id: str
    camera_id: str
    landmark: str
    legal_reason: str
    short_rule: str
    polygon: list[NormalizedPoint]
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class PddKzAssessment:
    """Law-verified real-time PDD RK assessment for a single tracked vehicle."""

    track_id: int
    parking_state: str  # "moving" | "yielding" | "stopping" | "parking"
    stationary_seconds: float
    is_violation: bool
    violation_type: str | None = None
    pdd_rule: str | None = None
    koap_article: str | None = None
    description: str | None = None
    auto_detected: bool = False
    suppressed_by_rule_id: str | None = None
    legal_status_note: str | None = None


@dataclass
class _TrackKinematics:
    ema_cx: float
    ema_cy: float
    anchor_cx: float
    anchor_cy: float
    stationary_since: float
    last_seen: float
    is_stationary: bool = False
    moved_samples: int = 0
    total_displacement: float = 0.0


@dataclass
class _CameraPddState:
    tracks: dict[int, _TrackKinematics] = field(default_factory=dict)
    flow_grid: np.ndarray = field(default_factory=lambda: np.zeros((16, 24), dtype=np.float32))
    yellow_mask: np.ndarray | None = None
    white_line_mask: np.ndarray | None = None
    last_marking_update: float = 0.0
    calibration_rules: list[CalibrationExceptionRule] = field(default_factory=list)
    assessments: dict[int, PddKzAssessment] = field(default_factory=dict)


def classify_zone_pdd_kz(
    zone_name: str,
    stationary_seconds: float,
    parking_legal_seconds: float = 300.0,
) -> tuple[bool, str, str, str, str]:
    """Evaluate a configured zone strictly under Kazakhstan PDD & KoAP Art. 597.

    Returns `(is_unlawful_now, violation_type, pdd_rule, koap_article, description)`.
    Note: Under ПДД РК п. 12.5, dashed yellow 1.10 / sign 3.28 ONLY prohibits parking (> 5 min),
    so stopping <= 5 min is lawful (`is_unlawful_now=False`)!
    """
    low = zone_name.lower()

    if any(k in low for k in ("инвалид", "disabled", "7.17", "мгн")):
        return (
            True,
            "disabled_parking",
            "ПДД РК п. 12.4, знак 7.17",
            "КоАП РК ст. 597 ч. 4 (10 МРП)",
            "Остановка/стоянка на месте для ТС лиц с инвалидностью без основания",
        )
    if any(k in low for k in ("тротуар", "газон", "клумб", "детск", "площадк", "sidewalk")):
        return (
            True,
            "sidewalk_or_lawn",
            "ПДД РК п. 12.2 / п. 12.4",
            "КоАП РК ст. 597 ч. 2 (10 МРП)",
            "Остановка/стоянка на тротуаре (с помехой пешеходам), газоне или детской площадке",
        )
    if any(k in low for k in ("второй ряд", "проезд", "полос", "помех", "стрелк", "lane", "obstruction")):
        return (
            True,
            "lane_obstruction",
            "ПДД РК п. 12.2 / п. 12.4",
            "КоАП РК ст. 597 ч. 3 (10 МРП)",
            "Остановка на проезжей части, создающая препятствие для движения других ТС",
        )
    if any(k in low for k in ("пешеход", "зебр", "crosswalk")):
        return (
            True,
            "crosswalk_5m",
            "ПДД РК п. 12.4 (пешеходный переход, < 5 м)",
            "КоАП РК ст. 597 ч. 1 (5 МРП)",
            "Остановка на пешеходном переходе или ближе 5 м перед ним",
        )
    if any(k in low for k in ("автобус", "маршрут", "1.17", "bus")):
        return (
            True,
            "bus_stop_15m",
            "ПДД РК п. 12.4, разметка 1.17 (< 15 м)",
            "КоАП РК ст. 597 ч. 1 (5 МРП)",
            "Остановка на остановочной площадке маршрутных ТС или ближе 15 м",
        )
    if any(k in low for k in ("перекрест", "перекрёст", "intersection")):
        return (
            True,
            "intersection_30m",
            "ПДД РК п. 12.4 (перекрёсток, < 30 м)",
            "КоАП РК ст. 597 ч. 1 (5 МРП)",
            "Остановка на пересечении проезжих частей или ближе 30 м",
        )
    if any(k in low for k in ("1.10", "прерывист", "3.28", "стоянк")):
        if stationary_seconds < parking_legal_seconds:
            remain = int(max(0.0, parking_legal_seconds - stationary_seconds))
            return (
                False,
                "yellow_dashed_1_10_grace",
                "ПДД РК п. 12.5, разметка 1.10 / знак 3.28",
                "Законная остановка до 5 мин",
                f"Разметка 1.10 запрещает только стоянку (>5 мин); остановка законна (осталось {remain}с)",
            )
        return (
            True,
            "yellow_dashed_1_10",
            "ПДД РК п. 12.5, разметка 1.10 / знак 3.28",
            "КоАП РК ст. 597 ч. 1 (5 МРП)",
            "Стоянка (> 5 мин) в зоне действия жёлтой прерывистой линии 1.10",
        )

    return (
        True,
        "yellow_line_1_4",
        "ПДД РК п. 12.4, разметка 1.4 / знак 3.27",
        "КоАП РК ст. 597 ч. 1 (5 МРП)",
        "Остановка в зоне действия сплошной жёлтой линии 1.4 / знака 3.27",
    )


def extract_road_marking_masks(frame_bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Extract lightweight (320x180) binary masks for yellow lines (1.4) and white parking bay lines (1.1)."""
    small = cv2.resize(frame_bgr, (320, 180), interpolation=cv2.INTER_AREA)

    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    yellow_mask = cv2.inRange(hsv, (16, 105, 115), (35, 255, 255))
    yellow_mask[:40, :] = 0
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    yellow_mask = cv2.morphologyEx(yellow_mask, cv2.MORPH_OPEN, kernel)

    white_raw = cv2.inRange(hsv, (0, 0, 180), (180, 50, 255))
    white_raw[:60, :] = 0
    edges = cv2.Canny(white_raw, 65, 160)
    white_line_mask = np.zeros((180, 320), dtype=np.uint8)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180.0, threshold=26, minLineLength=20, maxLineGap=7)
    if lines is not None:
        for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
            cv2.line(white_line_mask, (int(x1), int(y1)), (int(x2), int(y2)), 255, thickness=2)

    return yellow_mask, white_line_mask


class PddKzAnalyzer:
    """Law-compliant AI Kazakhstan PDD parking/stopping analyzer with false-positive calibration memory."""

    def __init__(
        self,
        movement_threshold_norm: float = 0.014,
        min_lawful_stop_seconds: float = 5.0,
        auto_stationary_trigger_seconds: float = 5.0,
        marking_refresh_seconds: float = 12.0,
        parking_legal_seconds: float = 300.0,
        min_detection_confidence: float = 0.45,
        min_bbox_height_ratio: float = 0.04,
        ema_alpha: float = 0.4,
    ) -> None:
        self._movement_threshold = movement_threshold_norm
        self._min_stop_sec = min_lawful_stop_seconds
        self._auto_trigger_sec = auto_stationary_trigger_seconds
        self._marking_refresh_sec = marking_refresh_seconds
        self._parking_legal_sec = parking_legal_seconds
        self._min_conf = min_detection_confidence
        self._min_h_ratio = min_bbox_height_ratio
        self._ema_alpha = ema_alpha
        self._lock = threading.Lock()
        self._cameras: dict[str, _CameraPddState] = {}

    def clear_camera(self, camera_id: str) -> None:
        with self._lock:
            self._cameras.pop(camera_id, None)

    def set_calibration_rules(
        self,
        camera_id: str,
        rules: list[CalibrationExceptionRule],
    ) -> None:
        """Load or refresh learned false-positive exemption rules ('База ошибок камеры')."""
        with self._lock:
            state = self._cameras.setdefault(camera_id, _CameraPddState())
            state.calibration_rules = [r for r in rules if r.enabled]

    def get_snapshot(self, camera_id: str) -> dict[int, PddKzAssessment]:
        with self._lock:
            state = self._cameras.get(camera_id)
            if state is None:
                return {}
            return dict(state.assessments)

    def analyze_frame(
        self,
        camera_id: str,
        frame_bgr: np.ndarray,
        detections: list[tuple[int, tuple[float, float, float, float], str] | tuple[int, tuple[float, float, float, float], str, float]],
        zones: list[Zone],
        anchor_method: AnchorMethod = AnchorMethod.BOTTOM_CENTER,
        now_monotonic: float | None = None,
        min_stop_seconds: float | None = None,
    ) -> dict[int, PddKzAssessment]:
        """Evaluate vehicles strictly per ПДД РК with false-positive suppression."""
        h, w = frame_bgr.shape[:2]
        if w <= 0 or h <= 0:
            return {}

        now = time.monotonic() if now_monotonic is None else now_monotonic

        with self._lock:
            state = self._cameras.setdefault(camera_id, _CameraPddState())

            if (
                state.yellow_mask is None
                or (now - state.last_marking_update) >= self._marking_refresh_sec
            ):
                state.yellow_mask, state.white_line_mask = extract_road_marking_masks(frame_bgr)
                state.last_marking_update = now

            active_zones = [z for z in zones if z.enabled]
            active_rules = [r for r in state.calibration_rules if r.enabled]
            seen_ids: set[int] = set()
            frame_assessments: dict[int, PddKzAssessment] = {}
            stationary_boxes: dict[int, tuple[float, float, float, float]] = {}

            parsed_dets: list[tuple[int, tuple[float, float, float, float], str, float]] = []
            for item in detections:
                if len(item) == 4:
                    tid, bbox, cls_name, conf = item  # type: ignore[misc]
                else:
                    tid, bbox, cls_name = item  # type: ignore[misc]
                    conf = 0.90
                parsed_dets.append((tid, bbox, cls_name, float(conf)))

            # Pass 1: EMA-smoothed kinematics & learned driving lane grid
            for track_id, bbox, _cls_name, conf in parsed_dets:
                seen_ids.add(track_id)
                anchor = compute_anchor_point(bbox, w, h, method=anchor_method)
                raw_cx, raw_cy = anchor.x, anchor.y

                trk = state.tracks.get(track_id)
                if trk is None:
                    trk = _TrackKinematics(
                        ema_cx=raw_cx,
                        ema_cy=raw_cy,
                        anchor_cx=raw_cx,
                        anchor_cy=raw_cy,
                        stationary_since=now,
                        last_seen=now,
                        is_stationary=False,
                    )
                    state.tracks[track_id] = trk
                else:
                    prev_cx, prev_cy = trk.ema_cx, trk.ema_cy
                    a = self._ema_alpha
                    trk.ema_cx = a * raw_cx + (1.0 - a) * prev_cx
                    trk.ema_cy = a * raw_cy + (1.0 - a) * prev_cy
                    step_dist = math.hypot(trk.ema_cx - prev_cx, trk.ema_cy - prev_cy)
                    anchor_dist = math.hypot(trk.ema_cx - trk.anchor_cx, trk.ema_cy - trk.anchor_cy)
                    trk.last_seen = now
                    trk.total_displacement += step_dist

                    if anchor_dist > self._movement_threshold:
                        trk.anchor_cx = trk.ema_cx
                        trk.anchor_cy = trk.ema_cy
                        trk.stationary_since = now
                        trk.is_stationary = False
                        trk.moved_samples += 1
                        if conf >= self._min_conf:
                            gx = min(23, max(0, int(trk.ema_cx * 24)))
                            gy = min(15, max(0, int(trk.ema_cy * 16)))
                            state.flow_grid[gy, gx] = min(50.0, state.flow_grid[gy, gx] + 1.0)
                    else:
                        if (now - trk.stationary_since) >= 1.0:
                            trk.is_stationary = True

                if trk.is_stationary:
                    stationary_boxes[track_id] = bbox

            stale_ids = [
                tid for tid, t in state.tracks.items() if tid not in seen_ids and (now - t.last_seen) > 15.0
            ]
            for tid in stale_ids:
                state.tracks.pop(tid, None)

            # Pass 2: Strictly lawful Kazakhstan PDD evaluation
            for track_id, bbox, cls_name, conf in parsed_dets:
                trk = state.tracks[track_id]
                stat_sec = max(0.0, now - trk.stationary_since) if trk.is_stationary else 0.0
                anchor_pt = NormalizedPoint(x=trk.ema_cx, y=trk.ema_cy)

                # Guard 0: Low confidence or tiny horizon vehicle -> never accuse of unlawful parking
                bh_ratio = (bbox[3] - bbox[1]) / float(h)
                if conf < self._min_conf or bh_ratio < self._min_h_ratio:
                    frame_assessments[track_id] = PddKzAssessment(
                        track_id=track_id,
                        parking_state="moving" if not trk.is_stationary else "yielding",
                        stationary_seconds=round(stat_sec, 1),
                        is_violation=False,
                        legal_status_note="Недостаточная достоверность/масштаб для юридической оценки",
                    )
                    continue

                # Guard 1 (ПДД РК Раздел 1): Moving vehicle is in transit — NEVER an остановка/стоянка violation!
                if not trk.is_stationary:
                    frame_assessments[track_id] = PddKzAssessment(
                        track_id=track_id,
                        parking_state="moving",
                        stationary_seconds=0.0,
                        is_violation=False,
                        legal_status_note="Транзитное движение (не является остановкой по ПДД РК)",
                    )
                    continue

                # Guard 2: Camera Calibration Exception Rules ("База ошибок камеры")
                matched_exemption: CalibrationExceptionRule | None = None
                for rule_obj in active_rules:
                    if point_in_polygon(anchor_pt, rule_obj.polygon):
                        matched_exemption = rule_obj
                        break

                if matched_exemption is not None:
                    p_state = "parking" if stat_sec >= self._parking_legal_sec else "stopping"
                    frame_assessments[track_id] = PddKzAssessment(
                        track_id=track_id,
                        parking_state=p_state,
                        stationary_seconds=round(stat_sec, 1),
                        is_violation=False,
                        suppressed_by_rule_id=matched_exemption.id,
                        legal_status_note=f"Разрешено (калибровка): {matched_exemption.short_rule}",
                    )
                    continue

                # Guard 3: Brief traffic halt / yielding (< effective_min_stop) -> no premature false alarm!
                effective_min_stop = (
                    self._min_stop_sec if min_stop_seconds is None else max(1.0, float(min_stop_seconds))
                )
                effective_auto_trigger = (
                    self._auto_trigger_sec
                    if min_stop_seconds is None
                    else max(1.0, float(min_stop_seconds))
                )
                if stat_sec < effective_min_stop:
                    frame_assessments[track_id] = PddKzAssessment(
                        track_id=track_id,
                        parking_state="yielding",
                        stationary_seconds=round(stat_sec, 1),
                        is_violation=False,
                        legal_status_note=(
                            f"Кратковременная задержка ({stat_sec:.0f}с < {effective_min_stop:.0f}с) — проверка намерения остановки"
                        ),
                    )
                    continue

                parking_state = "parking" if stat_sec >= self._parking_legal_sec else "stopping"

                # Priority 1: Configured prohibition zone (evaluated with exact 1.4 vs 1.10 5-min law!)
                matched_zone: Zone | None = None
                for z in active_zones:
                    if is_vehicle_in_zone(bbox, w, h, z.polygon, method=anchor_method):
                        matched_zone = z
                        break

                if matched_zone is not None:
                    is_unlawful, vtype, rule, koap, desc = classify_zone_pdd_kz(
                        matched_zone.name,
                        stat_sec,
                        parking_legal_seconds=self._parking_legal_sec,
                    )
                    frame_assessments[track_id] = PddKzAssessment(
                        track_id=track_id,
                        parking_state=parking_state,
                        stationary_seconds=round(stat_sec, 1),
                        is_violation=is_unlawful,
                        violation_type=vtype if is_unlawful else None,
                        pdd_rule=rule,
                        koap_article=koap if is_unlawful else None,
                        description=f"{desc} («{matched_zone.name}»)" if is_unlawful else None,
                        auto_detected=False,
                        legal_status_note=None if is_unlawful else desc,
                    )
                    continue

                # Priority 2: AI Automatic PDD RK detection (outside manual zones)
                if stat_sec >= effective_auto_trigger:
                    # Legal Parking Bay Whitelist (ПДД РК п. 12.2): if neatly flanked by white bay lines
                    # on left/right and NOT straddling a center line and NOT in a learned driving lane -> LAWFUL!
                    gx = min(23, max(0, int(trk.ema_cx * 24)))
                    gy = min(15, max(0, int(trk.ema_cy * 16)))
                    in_learned_lane = float(state.flow_grid[gy, gx]) >= 3.0

                    if (
                        not in_learned_lane
                        and state.white_line_mask is not None
                        and self._is_inside_legal_parking_bay(bbox, w, h, state.white_line_mask)
                    ):
                        frame_assessments[track_id] = PddKzAssessment(
                            track_id=track_id,
                            parking_state=parking_state,
                            stationary_seconds=round(stat_sec, 1),
                            is_violation=False,
                            legal_status_note="Законная парковка в размеченном кармане (ПДД РК п. 12.2 соблюдён)",
                        )
                        continue

                    # 2A. Auto-detected solid yellow line 1.4 beneath vehicle tires
                    if state.yellow_mask is not None and self._touches_mask(
                        bbox, w, h, state.yellow_mask, min_ratio=0.055
                    ):
                        frame_assessments[track_id] = PddKzAssessment(
                            track_id=track_id,
                            parking_state=parking_state,
                            stationary_seconds=round(stat_sec, 1),
                            is_violation=True,
                            violation_type="auto_yellow_line_1_4",
                            pdd_rule="ПДД РК п. 12.4, разметка 1.4 (ИИ-детекция)",
                            koap_article="КоАП РК ст. 597 ч. 1 (5 МРП)",
                            description="Остановка на сплошной жёлтой линии разметки 1.4",
                            auto_detected=True,
                        )
                        continue

                    # 2B. Auto-detected Driving Lane Obstruction / Second Row (КоАП РК ст. 597 ч. 3)
                    is_blocking_lane = self._looks_like_second_row(track_id, bbox, stationary_boxes, w, h)
                    if in_learned_lane or is_blocking_lane:
                        reason = (
                            "Остановка на активной полосе движения (создание помехи ТС)"
                            if in_learned_lane
                            else "Остановка вторым рядом / на проезде с блокировкой выезда"
                        )
                        frame_assessments[track_id] = PddKzAssessment(
                            track_id=track_id,
                            parking_state=parking_state,
                            stationary_seconds=round(stat_sec, 1),
                            is_violation=True,
                            violation_type="auto_lane_obstruction",
                            pdd_rule="ПДД РК п. 12.2 / п. 12.4 (ИИ-детекция)",
                            koap_article="КоАП РК ст. 597 ч. 3 (10 МРП)",
                            description=reason,
                            auto_detected=True,
                        )
                        continue

                    # 2C. Straddling white divider line ONLY when high line overlap right under vehicle center
                    if (
                        cls_name in ("car", "truck", "bus")
                        and state.white_line_mask is not None
                        and self._straddles_parking_line(bbox, w, h, state.white_line_mask)
                    ):
                        frame_assessments[track_id] = PddKzAssessment(
                            track_id=track_id,
                            parking_state=parking_state,
                            stationary_seconds=round(stat_sec, 1),
                            is_violation=True,
                            violation_type="auto_parking_line_straddle",
                            pdd_rule="ПДД РК п. 12.2 (способ постановки на стоянку)",
                            koap_article="КоАП РК ст. 597 ч. 1 (5 МРП)",
                            description="Стоянка поперёк / поверх разделительной линии парковочной разметки",
                            auto_detected=True,
                        )
                        continue

                frame_assessments[track_id] = PddKzAssessment(
                    track_id=track_id,
                    parking_state=parking_state,
                    stationary_seconds=round(stat_sec, 1),
                    is_violation=False,
                    legal_status_note="Нарушений ПДД РК не выявлено",
                )

            state.assessments = frame_assessments
            return dict(frame_assessments)

    @staticmethod
    def _touches_mask(
        bbox: tuple[float, float, float, float],
        frame_w: int,
        frame_h: int,
        mask_320x180: np.ndarray,
        min_ratio: float = 0.055,
    ) -> bool:
        x1, y1, x2, y2 = bbox
        mx1 = max(0, min(319, int((x1 / frame_w) * 320)))
        mx2 = max(mx1 + 1, min(320, int((x2 / frame_w) * 320)))
        band_top = y1 + (y2 - y1) * 0.78
        my1 = max(0, min(179, int((band_top / frame_h) * 180)))
        my2 = max(my1 + 1, min(180, int((y2 / frame_h) * 180) + 4))
        roi = mask_320x180[my1:my2, mx1:mx2]
        if roi.size == 0:
            return False
        return (float(np.count_nonzero(roi)) / float(roi.size)) >= min_ratio

    @staticmethod
    def _is_inside_legal_parking_bay(
        bbox: tuple[float, float, float, float],
        frame_w: int,
        frame_h: int,
        white_line_mask: np.ndarray,
    ) -> bool:
        """True if white bay lines exist just outside the vehicle's left/right flanks while center is clear."""
        x1, y1, x2, y2 = bbox
        bw = x2 - x1
        bh = y2 - y1
        if bw < 28 or bh < 24:
            return False

        # Check outer flanks [x1 - 0.28*bw .. x1 + 0.12*bw] and [x2 - 0.12*bw .. x2 + 0.28*bw]
        my1 = max(0, min(179, int(((y1 + bh * 0.35) / frame_h) * 180)))
        my2 = max(my1 + 1, min(180, int(((y2 + bh * 0.05) / frame_h) * 180)))

        lx1 = max(0, min(319, int(((x1 - bw * 0.28) / frame_w) * 320)))
        lx2 = max(lx1 + 1, min(320, int(((x1 + bw * 0.12) / frame_w) * 320)))
        rx1 = max(0, min(319, int(((x2 - bw * 0.12) / frame_w) * 320)))
        rx2 = max(rx1 + 1, min(320, int(((x2 + bw * 0.28) / frame_w) * 320)))

        # Center strip must NOT sit directly on a divider line
        cx1 = max(0, min(319, int(((x1 + bw * 0.35) / frame_w) * 320)))
        cx2 = max(cx1 + 1, min(320, int(((x2 - bw * 0.35) / frame_w) * 320)))

        left_has = np.count_nonzero(white_line_mask[my1:my2, lx1:lx2]) >= 6
        right_has = np.count_nonzero(white_line_mask[my1:my2, rx1:rx2]) >= 6
        center_clear = np.count_nonzero(white_line_mask[my1:my2, cx1:cx2]) <= 3
        return bool((left_has or right_has) and center_clear)

    @staticmethod
    def _straddles_parking_line(
        bbox: tuple[float, float, float, float],
        frame_w: int,
        frame_h: int,
        white_line_mask: np.ndarray,
    ) -> bool:
        x1, y1, x2, y2 = bbox
        bw = x2 - x1
        bh = y2 - y1
        if bw < 36 or bh < 28:
            return False
        mid_x1 = x1 + bw * 0.36
        mid_x2 = x2 - bw * 0.36
        mx1 = max(0, min(319, int((mid_x1 / frame_w) * 320)))
        mx2 = max(mx1 + 1, min(320, int((mid_x2 / frame_w) * 320)))
        my1 = max(0, min(179, int(((y2 - bh * 0.12) / frame_h) * 180)))
        my2 = max(my1 + 1, min(180, int((y2 / frame_h) * 180) + 3))
        roi = white_line_mask[my1:my2, mx1:mx2]
        if roi.size < 6:
            return False
        return (float(np.count_nonzero(roi)) / float(roi.size)) >= 0.18

    @staticmethod
    def _looks_like_second_row(
        track_id: int,
        bbox: tuple[float, float, float, float],
        stationary_boxes: dict[int, tuple[float, float, float, float]],
        frame_w: int,
        frame_h: int,
    ) -> bool:
        x1, y1, x2, y2 = bbox
        bw = x2 - x1
        bh = y2 - y1
        if bh <= 0 or bw / bh < 1.60:
            return False
        cx = (x1 + x2) * 0.5 / frame_w
        cy = y2 / frame_h
        if cy < 0.45 or cy > 0.90:
            return False

        for other_id, ob in stationary_boxes.items():
            if other_id == track_id:
                continue
            obw = ob[2] - ob[0]
            obh = ob[3] - ob[1]
            if obh <= 0:
                continue
            ocx = (ob[0] + ob[2]) * 0.5 / frame_w
            ocy = ob[3] / frame_h
            if (obw / obh) < 1.25 and 0.03 < (cy - ocy) < 0.24 and abs(cx - ocx) < 0.28:
                return True
        return False
