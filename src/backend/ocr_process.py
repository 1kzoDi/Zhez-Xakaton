"""Isolated OS subprocess worker for live PlateRecognitionService (PaddleOCR).

Running PaddleOCR in a separate `spawn` process guarantees its own Python GIL and
below-normal OS scheduling priority so the 30 FPS CUDA YOLOX + MJPEG video stream
never experiences frame freezes or jitter.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import os
import queue
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)


def _lower_process_priority() -> None:
    """Lower child OCR process priority so real-time 30 FPS video always wins CPU scheduling."""
    if sys.platform.startswith("win"):
        try:
            import ctypes

            BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            ctypes.windll.kernel32.SetPriorityClass(handle, BELOW_NORMAL_PRIORITY_CLASS)
        except Exception:
            pass
    else:
        try:
            os.nice(10)
        except Exception:
            pass


def _ocr_process_entry(
    storage_dir_str: str,
    req_queue: Any,
    res_queue: Any,
) -> None:
    """Subprocess entrypoint that owns PlateRecognitionService in an isolated Python GIL."""
    _lower_process_priority()
    os.environ.setdefault("OMP_NUM_THREADS", "2")
    os.environ.setdefault("MKL_NUM_THREADS", "2")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

    from plate_recognition.config import PlateRecognitionConfig
    from plate_recognition.service import PlateRecognitionService

    plate_svc: PlateRecognitionService | None = None
    consecutive_errors = 0

    while True:
        try:
            item = req_queue.get(timeout=0.5)
        except queue.Empty:
            continue
        except (EOFError, OSError):
            break

        if item is None:
            break

        camera_id, track_id, crop_bgr, local_bbox, frame_index, ts_iso = item
        try:
            if plate_svc is None:
                pr_cfg = PlateRecognitionConfig(
                    storage_dir=Path(storage_dir_str),
                    save_frames=False,
                    ocr_frame_interval=1,
                )
                plate_svc = PlateRecognitionService(config=pr_cfg)

            ts = datetime.fromisoformat(ts_iso)
            ev = plate_svc.process_vehicle_frame(
                frame_bgr=crop_bgr,
                camera_id=camera_id,
                track_id=track_id,
                vehicle_bbox=local_bbox,
                frame_index=frame_index,
                timestamp=ts,
            )
            best_cand, is_conf = plate_svc.aggregator.get_best(camera_id, track_id)
            plate_num = ev.plate_number if ev is not None else (best_cand.normalized_text if best_cand else None)
            plate_conf = ev.confidence if ev is not None else (best_cand.confidence if best_cand else None)
            raw_ocr = ev.raw_ocr_text if ev is not None else (best_cand.raw_text if best_cand else None)
            consecutive_errors = 0

            if plate_num is not None or raw_ocr is not None:
                try:
                    res_queue.put_nowait((camera_id, track_id, plate_num, plate_conf, raw_ocr, bool(is_conf)))
                except queue.Full:
                    pass
        except Exception as exc:
            consecutive_errors += 1
            logger.warning("Isolated OCR process error #%d: %s", consecutive_errors, exc)
            if consecutive_errors >= 5:
                break


class IsolatedPlateOCRWorker:
    """Non-blocking multiprocess bridge for live Kazakhstan license plate OCR."""

    def __init__(self, storage_dir: Path) -> None:
        self._storage_dir = storage_dir
        self._ctx = mp.get_context("spawn")
        self._req_queue: Any = None
        self._res_queue: Any = None
        self._proc: mp.Process | None = None
        self._cache: dict[tuple[str, int], tuple[str | None, float | None, str | None, bool]] = {}
        self._attempts: dict[tuple[str, int], int] = {}

    def _ensure_started(self) -> None:
        if self._proc is not None and self._proc.is_alive():
            return
        self._req_queue = self._ctx.Queue(maxsize=2)
        self._res_queue = self._ctx.Queue(maxsize=64)
        self._proc = self._ctx.Process(
            target=_ocr_process_entry,
            args=(str(self._storage_dir), self._req_queue, self._res_queue),
            name="ylg-plate-ocr-proc",
            daemon=True,
        )
        self._proc.start()

    def poll_results(self) -> None:
        """Drain completed OCR results without blocking (<0.05ms)."""
        if self._res_queue is None:
            return
        for _ in range(32):
            try:
                camera_id, track_id, plate_num, plate_conf, raw_ocr, is_conf = self._res_queue.get_nowait()
                self._cache[(camera_id, track_id)] = (plate_num, plate_conf, raw_ocr, is_conf)
            except queue.Empty:
                break
            except (EOFError, OSError):
                break

    def get_cached(self, camera_id: str, track_id: int) -> tuple[str | None, float | None, str | None, bool]:
        return self._cache.get((camera_id, track_id), (None, None, None, False))

    def submit_crop(
        self,
        camera_id: str,
        track_id: int,
        frame_bgr: np.ndarray,
        bbox: tuple[float, float, float, float],
        frame_index: int,
        timestamp: datetime,
        max_attempts: int = 6,
    ) -> bool:
        """Crop the vehicle ROI and enqueue it for isolated OCR without blocking."""
        key = (camera_id, track_id)
        if self._attempts.get(key, 0) >= max_attempts:
            return False

        h, w = frame_bgr.shape[:2]
        x1, y1, x2, y2 = bbox
        pad_x = max(8.0, (x2 - x1) * 0.1)
        pad_y = max(8.0, (y2 - y1) * 0.1)
        cx1 = max(0, int(x1 - pad_x))
        cy1 = max(0, int(y1 - pad_y))
        cx2 = min(w, int(x2 + pad_x))
        cy2 = min(h, int(y2 + pad_y))
        if cx2 - cx1 < 24 or cy2 - cy1 < 16:
            return False

        crop = np.ascontiguousarray(frame_bgr[cy1:cy2, cx1:cx2])
        local_bbox = (
            max(0.0, x1 - cx1),
            max(0.0, y1 - cy1),
            min(float(cx2 - cx1), x2 - cx1),
            min(float(cy2 - cy1), y2 - cy1),
        )

        self._ensure_started()
        assert self._req_queue is not None
        payload = (camera_id, track_id, crop, local_bbox, frame_index, timestamp.isoformat())
        try:
            self._req_queue.put_nowait(payload)
            self._attempts[key] = self._attempts.get(key, 0) + 1
            return True
        except queue.Full:
            return False

    def shutdown(self) -> None:
        if self._req_queue is not None:
            try:
                self._req_queue.put_nowait(None)
            except Exception:
                pass
        if self._proc is not None and self._proc.is_alive():
            self._proc.join(timeout=2.0)
            if self._proc.is_alive():
                self._proc.terminate()
        self._proc = None
