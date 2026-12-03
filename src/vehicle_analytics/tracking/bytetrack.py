"""ByteTrack multi-object vehicle tracker (Zhang et al., ECCV 2022, MIT License)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import numpy as np
from scipy.optimize import linear_sum_assignment

from vehicle_analytics.tracking.kalman import KalmanFilter


class TrackState(IntEnum):
    """Lifecycle state of an individual STrack."""

    NEW = 0
    TRACKED = 1
    LOST = 2
    REMOVED = 3


@dataclass(slots=True)
class RawDetection:
    """Single detector output prior to tracking."""

    bbox: tuple[float, float, float, float]  # (x1, y1, x2, y2)
    confidence: float
    class_id: int
    class_name: str


@dataclass(slots=True)
class TrackedObject:
    """Tracked vehicle state returned by ByteTracker."""

    track_id: int
    bbox: tuple[float, float, float, float]  # (x1, y1, x2, y2)
    confidence: float
    class_id: int
    class_name: str


def tlbr_to_tlwh(tlbr: np.ndarray) -> np.ndarray:
    ret = tlbr.astype(np.float64).copy()
    ret[2] = max(ret[2] - ret[0], 1e-3)
    ret[3] = max(ret[3] - ret[1], 1e-3)
    return ret


def tlwh_to_xyah(tlwh: np.ndarray) -> np.ndarray:
    cx = tlwh[0] + tlwh[2] * 0.5
    cy = tlwh[1] + tlwh[3] * 0.5
    a = tlwh[2] / max(tlwh[3], 1e-6)
    h = tlwh[3]
    return np.array([cx, cy, a, h], dtype=np.float64)


def compute_iou_matrix(boxes_a: np.ndarray, boxes_b: np.ndarray) -> np.ndarray:
    """Compute pairwise IoU between two (N, 4) and (M, 4) arrays of [x1, y1, x2, y2]."""
    if len(boxes_a) == 0 or len(boxes_b) == 0:
        return np.zeros((len(boxes_a), len(boxes_b)), dtype=np.float64)

    a = boxes_a[:, None, :]  # (N, 1, 4)
    b = boxes_b[None, :, :]  # (1, M, 4)

    inter_x1 = np.maximum(a[..., 0], b[..., 0])
    inter_y1 = np.maximum(a[..., 1], b[..., 1])
    inter_x2 = np.minimum(a[..., 2], b[..., 2])
    inter_y2 = np.minimum(a[..., 3], b[..., 3])

    inter_w = np.maximum(0.0, inter_x2 - inter_x1)
    inter_h = np.maximum(0.0, inter_y2 - inter_y1)
    inter_area = inter_w * inter_h

    area_a = np.maximum(0.0, a[..., 2] - a[..., 0]) * np.maximum(0.0, a[..., 3] - a[..., 1])
    area_b = np.maximum(0.0, b[..., 2] - b[..., 0]) * np.maximum(0.0, b[..., 3] - b[..., 1])
    union = area_a + area_b - inter_area
    return np.where(union > 0.0, inter_area / union, 0.0)


def linear_assignment(
    cost_matrix: np.ndarray,
    thresh: float,
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Solve linear assignment via Hungarian algorithm with a cost threshold."""
    if cost_matrix.size == 0:
        return [], list(range(cost_matrix.shape[0])), list(range(cost_matrix.shape[1]))

    row_ind, col_ind = linear_sum_assignment(cost_matrix)
    matches: list[tuple[int, int]] = []
    matched_rows: set[int] = set()
    matched_cols: set[int] = set()

    for r, c in zip(row_ind.tolist(), col_ind.tolist()):
        if cost_matrix[r, c] <= thresh:
            matches.append((r, c))
            matched_rows.add(r)
            matched_cols.add(c)

    unmatched_rows = [r for r in range(cost_matrix.shape[0]) if r not in matched_rows]
    unmatched_cols = [c for c in range(cost_matrix.shape[1]) if c not in matched_cols]
    return matches, unmatched_rows, unmatched_cols


class STrack:
    """Single tracked object with Kalman filter state."""

    def __init__(
        self,
        tlbr: np.ndarray,
        score: float,
        class_id: int,
        class_name: str,
    ) -> None:
        self._tlwh = tlbr_to_tlwh(tlbr)
        self.score = float(score)
        self.class_id = int(class_id)
        self.class_name = class_name

        self.kalman_filter: KalmanFilter | None = None
        self.mean: np.ndarray | None = None
        self.covariance: np.ndarray | None = None
        self.is_activated = False
        self.state = TrackState.NEW
        self.track_id = 0
        self.frame_id = 0
        self.start_frame = 0
        self.tracklet_len = 0

    def predict(self) -> None:
        if self.kalman_filter is None or self.mean is None or self.covariance is None:
            return
        mean_state = self.mean.copy()
        if self.state != TrackState.TRACKED:
            mean_state[7] = 0.0
        self.mean, self.covariance = self.kalman_filter.predict(mean_state, self.covariance)

    def activate(self, kalman_filter: KalmanFilter, frame_id: int, track_id: int) -> None:
        self.kalman_filter = kalman_filter
        self.track_id = track_id
        self.mean, self.covariance = kalman_filter.initiate(tlwh_to_xyah(self._tlwh))
        self.tracklet_len = 0
        self.state = TrackState.TRACKED
        self.is_activated = frame_id == 1
        self.frame_id = frame_id
        self.start_frame = frame_id

    def re_activate(self, new_track: STrack, frame_id: int) -> None:
        assert self.kalman_filter is not None and self.mean is not None and self.covariance is not None
        self.mean, self.covariance = self.kalman_filter.update(
            self.mean,
            self.covariance,
            tlwh_to_xyah(new_track.tlwh),
        )
        self.tracklet_len = 0
        self.state = TrackState.TRACKED
        self.is_activated = True
        self.frame_id = frame_id
        self.score = new_track.score
        self.class_id = new_track.class_id
        self.class_name = new_track.class_name

    def update(self, new_track: STrack, frame_id: int) -> None:
        assert self.kalman_filter is not None and self.mean is not None and self.covariance is not None
        self.frame_id = frame_id
        self.tracklet_len += 1
        self.mean, self.covariance = self.kalman_filter.update(
            self.mean,
            self.covariance,
            tlwh_to_xyah(new_track.tlwh),
        )
        self.state = TrackState.TRACKED
        self.is_activated = True
        self.score = new_track.score
        self.class_id = new_track.class_id
        self.class_name = new_track.class_name

    @property
    def tlwh(self) -> np.ndarray:
        if self.mean is None:
            return self._tlwh.copy()
        ret = self.mean[:4].copy()
        ret[2] = max(ret[2], 1e-3) * max(ret[3], 1e-3)
        ret[3] = max(ret[3], 1e-3)
        ret[0] -= ret[2] * 0.5
        ret[1] -= ret[3] * 0.5
        return ret

    @property
    def tlbr(self) -> np.ndarray:
        tlwh = self.tlwh
        return np.array(
            [tlwh[0], tlwh[1], tlwh[0] + tlwh[2], tlwh[1] + tlwh[3]],
            dtype=np.float64,
        )


def _iou_distance(tracks_a: list[STrack], tracks_b: list[STrack]) -> np.ndarray:
    if not tracks_a or not tracks_b:
        return np.empty((len(tracks_a), len(tracks_b)), dtype=np.float64)
    boxes_a = np.asarray([t.tlbr for t in tracks_a], dtype=np.float64)
    boxes_b = np.asarray([t.tlbr for t in tracks_b], dtype=np.float64)
    return 1.0 - compute_iou_matrix(boxes_a, boxes_b)


def _fuse_score(cost_matrix: np.ndarray, detections: list[STrack]) -> np.ndarray:
    if cost_matrix.size == 0:
        return cost_matrix
    iou_sim = 1.0 - cost_matrix
    det_scores = np.asarray([d.score for d in detections], dtype=np.float64)[None, :]
    return 1.0 - iou_sim * det_scores


def _join_stracks(list_a: list[STrack], list_b: list[STrack]) -> list[STrack]:
    seen = {t.track_id for t in list_a}
    out = list(list_a)
    for t in list_b:
        if t.track_id not in seen:
            seen.add(t.track_id)
            out.append(t)
    return out


def _sub_stracks(list_a: list[STrack], list_b: list[STrack]) -> list[STrack]:
    remove_ids = {t.track_id for t in list_b}
    return [t for t in list_a if t.track_id not in remove_ids]


class ByteTracker:
    """Two-stage ByteTrack multi-object tracker per camera stream."""

    def __init__(
        self,
        track_high_thresh: float = 0.5,
        track_low_thresh: float = 0.1,
        new_track_thresh: float = 0.6,
        track_buffer: int = 30,
        match_thresh: float = 0.8,
        fuse_score: bool = True,
    ) -> None:
        self.track_high_thresh = track_high_thresh
        self.track_low_thresh = track_low_thresh
        self.new_track_thresh = new_track_thresh
        self.track_buffer = track_buffer
        self.match_thresh = match_thresh
        self.fuse_score = fuse_score

        self._kalman = KalmanFilter()
        self._frame_id = 0
        self._next_id = 1
        self._tracked_stracks: list[STrack] = []
        self._lost_stracks: list[STrack] = []
        self._removed_stracks: list[STrack] = []

    def _allocate_id(self) -> int:
        tid = self._next_id
        self._next_id += 1
        return tid

    def reset(self) -> None:
        self._frame_id = 0
        self._next_id = 1
        self._tracked_stracks.clear()
        self._lost_stracks.clear()
        self._removed_stracks.clear()

    def predict_only(self) -> list[TrackedObject]:
        """Advance Kalman state for one intermediate frame without running detector association."""
        self._frame_id += 1
        output: list[TrackedObject] = []
        for track in self._tracked_stracks:
            if not track.is_activated:
                continue
            track.predict()
            x1, y1, x2, y2 = track.tlbr.tolist()
            output.append(
                TrackedObject(
                    track_id=track.track_id,
                    bbox=(round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)),
                    confidence=round(track.score, 4),
                    class_id=track.class_id,
                    class_name=track.class_name,
                )
            )
        return output

    def update(self, detections: list[RawDetection]) -> list[TrackedObject]:
        """Advance tracker by one frame and return active tracked objects."""
        self._frame_id += 1
        activated_stracks: list[STrack] = []
        refind_stracks: list[STrack] = []
        lost_stracks: list[STrack] = []
        removed_stracks: list[STrack] = []

        high_dets: list[STrack] = []
        low_dets: list[STrack] = []
        for det in detections:
            tlbr = np.asarray(det.bbox, dtype=np.float64)
            if det.confidence >= self.track_high_thresh:
                high_dets.append(STrack(tlbr, det.confidence, det.class_id, det.class_name))
            elif det.confidence >= self.track_low_thresh:
                low_dets.append(STrack(tlbr, det.confidence, det.class_id, det.class_name))

        unconfirmed: list[STrack] = []
        tracked_stracks: list[STrack] = []
        for track in self._tracked_stracks:
            if not track.is_activated:
                unconfirmed.append(track)
            else:
                tracked_stracks.append(track)

        # Predict step for all active + lost tracks
        strack_pool = _join_stracks(tracked_stracks, self._lost_stracks)
        for track in strack_pool:
            track.predict()

        # Stage 1: Associate high-confidence detections with active + lost tracks
        dists = _iou_distance(strack_pool, high_dets)
        if self.fuse_score:
            dists = _fuse_score(dists, high_dets)
        matches, u_track, u_detection = linear_assignment(dists, thresh=self.match_thresh)

        for itracked, idet in matches:
            track = strack_pool[itracked]
            det = high_dets[idet]
            if track.state == TrackState.TRACKED:
                track.update(det, self._frame_id)
                activated_stracks.append(track)
            else:
                track.re_activate(det, self._frame_id)
                refind_stracks.append(track)

        # Stage 2 (BYTE): Associate low-confidence detections with remaining tracked tracks
        r_tracked_stracks = [
            strack_pool[i] for i in u_track if strack_pool[i].state == TrackState.TRACKED
        ]
        dists_low = _iou_distance(r_tracked_stracks, low_dets)
        matches_low, u_track_low, _ = linear_assignment(dists_low, thresh=0.5)

        for itracked, idet in matches_low:
            track = r_tracked_stracks[itracked]
            det = low_dets[idet]
            if track.state == TrackState.TRACKED:
                track.update(det, self._frame_id)
                activated_stracks.append(track)
            else:
                track.re_activate(det, self._frame_id)
                refind_stracks.append(track)

        for idx in u_track_low:
            track = r_tracked_stracks[idx]
            if track.state != TrackState.LOST:
                track.state = TrackState.LOST
                lost_stracks.append(track)

        # Stage 3: Match unconfirmed tracks with remaining high-confidence detections
        remaining_high = [high_dets[i] for i in u_detection]
        dists_unconf = _iou_distance(unconfirmed, remaining_high)
        if self.fuse_score:
            dists_unconf = _fuse_score(dists_unconf, remaining_high)
        matches_unconf, u_unconf, u_det_final = linear_assignment(dists_unconf, thresh=0.7)

        for itracked, idet in matches_unconf:
            unconfirmed[itracked].update(remaining_high[idet], self._frame_id)
            activated_stracks.append(unconfirmed[itracked])

        for idx in u_unconf:
            track = unconfirmed[idx]
            track.state = TrackState.REMOVED
            removed_stracks.append(track)

        # Initialize new tracks for remaining unmatched high-confidence detections
        for idx in u_det_final:
            det = remaining_high[idx]
            if det.score < self.new_track_thresh:
                continue
            det.activate(self._kalman, self._frame_id, self._allocate_id())
            activated_stracks.append(det)

        # Expire old lost tracks
        for track in self._lost_stracks:
            if self._frame_id - track.frame_id > self.track_buffer:
                track.state = TrackState.REMOVED
                removed_stracks.append(track)

        self._tracked_stracks = [t for t in self._tracked_stracks if t.state == TrackState.TRACKED]
        self._tracked_stracks = _join_stracks(self._tracked_stracks, activated_stracks)
        self._tracked_stracks = _join_stracks(self._tracked_stracks, refind_stracks)

        self._lost_stracks = _sub_stracks(self._lost_stracks, self._tracked_stracks)
        self._lost_stracks.extend(lost_stracks)
        self._lost_stracks = _sub_stracks(self._lost_stracks, removed_stracks)
        self._removed_stracks.extend(removed_stracks)

        output: list[TrackedObject] = []
        for track in self._tracked_stracks:
            if not track.is_activated:
                continue
            x1, y1, x2, y2 = track.tlbr.tolist()
            output.append(
                TrackedObject(
                    track_id=track.track_id,
                    bbox=(round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)),
                    confidence=round(track.score, 4),
                    class_id=track.class_id,
                    class_name=track.class_name,
                )
            )
        return output
