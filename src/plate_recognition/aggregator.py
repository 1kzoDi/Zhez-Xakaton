"""Multi-frame OCR voting and per-track_id interval throttling."""

from __future__ import annotations

import threading
from collections import defaultdict, deque
from dataclasses import dataclass, field

from plate_recognition.schemas import OCRCandidate


@dataclass
class _TrackOCRState:
    last_ocr_frame: int = -10**9
    observations: deque[OCRCandidate] = field(default_factory=deque)
    locked_candidate: OCRCandidate | None = None
    locked_votes: int = 0


class MultiFramePlateAggregator:
    """Associates OCR observations with (camera_id, track_id) and votes across frames."""

    def __init__(
        self,
        ocr_frame_interval: int = 5,
        min_votes_for_consensus: int = 2,
        max_history_per_track: int = 15,
        early_lock_confidence: float = 0.95,
    ) -> None:
        self._interval = max(1, ocr_frame_interval)
        self._min_votes = max(1, min_votes_for_consensus)
        self._max_history = max(1, max_history_per_track)
        self._early_lock_conf = early_lock_confidence
        self._lock = threading.Lock()
        self._tracks: dict[tuple[str, int], _TrackOCRState] = {}

    def should_run_ocr(self, camera_id: str, track_id: int, frame_index: int) -> bool:
        """Return True if OCR should run on this frame for (camera_id, track_id)."""
        key = (camera_id, track_id)
        with self._lock:
            state = self._tracks.get(key)
            if state is None:
                return True
            if state.locked_candidate is not None:
                return False
            return (frame_index - state.last_ocr_frame) >= self._interval

    def mark_ocr_attempted(self, camera_id: str, track_id: int, frame_index: int) -> None:
        key = (camera_id, track_id)
        with self._lock:
            state = self._tracks.setdefault(
                key,
                _TrackOCRState(observations=deque(maxlen=self._max_history)),
            )
            state.last_ocr_frame = frame_index

    def add_observation(
        self,
        camera_id: str,
        track_id: int,
        frame_index: int,
        candidate: OCRCandidate,
    ) -> tuple[OCRCandidate | None, int]:
        """Record a single-frame OCR candidate and return the best voted consensus + vote count."""
        key = (camera_id, track_id)
        with self._lock:
            state = self._tracks.setdefault(
                key,
                _TrackOCRState(observations=deque(maxlen=self._max_history)),
            )
            state.last_ocr_frame = frame_index
            state.observations.append(candidate)

            if state.locked_candidate is not None:
                return state.locked_candidate, state.locked_votes

            best_candidate, best_votes = self._vote(state.observations)
            if best_candidate is not None:
                if best_votes >= self._min_votes and best_candidate.confidence >= self._early_lock_conf:
                    state.locked_candidate = best_candidate
                    state.locked_votes = best_votes
            return best_candidate, best_votes

    def get_best(self, camera_id: str, track_id: int) -> tuple[OCRCandidate | None, int]:
        key = (camera_id, track_id)
        with self._lock:
            state = self._tracks.get(key)
            if state is None:
                return None, 0
            if state.locked_candidate is not None:
                return state.locked_candidate, state.locked_votes
            return self._vote(state.observations)

    def clear_track(self, camera_id: str, track_id: int) -> None:
        with self._lock:
            self._tracks.pop((camera_id, track_id), None)

    def _vote(self, observations: deque[OCRCandidate]) -> tuple[OCRCandidate | None, int]:
        valid = [obs for obs in observations if obs.is_valid_kz and obs.normalized_text]
        if not valid:
            return None, 0

        grouped: dict[str, list[OCRCandidate]] = defaultdict(list)
        for obs in valid:
            assert obs.normalized_text is not None
            grouped[obs.normalized_text].append(obs)

        # Rank by weighted confidence sum, breaking ties by vote count and peak confidence
        ranked = sorted(
            grouped.items(),
            key=lambda kv: (
                sum(o.confidence for o in kv[1]),
                len(kv[1]),
                max(o.confidence for o in kv[1]),
            ),
            reverse=True,
        )
        best_plate, group = ranked[0]
        votes = len(group)
        avg_conf = round(sum(o.confidence for o in group) / votes, 4)
        best_obs = max(group, key=lambda o: o.confidence)

        return (
            OCRCandidate(
                raw_text=best_obs.raw_text,
                normalized_text=best_plate,
                plate_format=best_obs.plate_format,
                confidence=avg_conf,
                is_valid_kz=True,
            ),
            votes,
        )
