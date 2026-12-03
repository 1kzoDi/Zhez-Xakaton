"""End-to-end independent PlateRecognitionService orchestrating detection, preprocessing, OCR, voting, and storage."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np

from plate_recognition.aggregator import MultiFramePlateAggregator
from plate_recognition.config import PlateRecognitionConfig
from plate_recognition.detector import (
    OpenImageModelsPlateDetector,
    PlateDetector,
    VehicleCropFallbackDetector,
)
from plate_recognition.normalizer import normalize_kz_plate
from plate_recognition.ocr import PaddlePlateOCR, PlateOCR
from plate_recognition.preprocessing import PlatePreprocessor, crop_region
from plate_recognition.schemas import (
    OCRCandidate,
    PlateRecognitionEvent,
    RecognitionStatus,
)
from plate_recognition.storage import PlateEventStore


class PlateRecognitionService:
    """Independent license plate recognition service for single images or tracked vehicle streams."""

    def __init__(
        self,
        config: PlateRecognitionConfig | None = None,
        detector: PlateDetector | None = None,
        ocr: PlateOCR | None = None,
        store: PlateEventStore | None = None,
    ) -> None:
        self._cfg = config or PlateRecognitionConfig()
        self._detector: PlateDetector = detector or OpenImageModelsPlateDetector(
            model_name=self._cfg.detector_model,
            conf_threshold=self._cfg.detector_conf_threshold,
            providers=self._cfg.detector_providers,
        )
        self._fallback_detector = VehicleCropFallbackDetector()
        self._ocr: PlateOCR = ocr or PaddlePlateOCR(
            lang=self._cfg.ocr_lang,
            device=self._cfg.ocr_device,
            min_segment_confidence=self._cfg.min_ocr_confidence,
        )
        self._preprocessor = PlatePreprocessor(self._cfg)
        self._aggregator = MultiFramePlateAggregator(
            ocr_frame_interval=self._cfg.ocr_frame_interval,
            min_votes_for_consensus=self._cfg.min_votes_for_consensus,
            max_history_per_track=self._cfg.max_history_per_track,
            early_lock_confidence=self._cfg.early_lock_confidence,
        )
        self._store = store or PlateEventStore(
            storage_dir=self._cfg.storage_dir,
            save_frames=self._cfg.save_frames,
        )

    @property
    def aggregator(self) -> MultiFramePlateAggregator:
        return self._aggregator

    @property
    def store(self) -> PlateEventStore:
        return self._store

    def recognize_image(
        self,
        image_bgr: np.ndarray,
        camera_id: str = "local-cam",
        vehicle_bbox: tuple[float, float, float, float] | None = None,
        track_id: int | None = None,
        frame_index: int = 1,
        timestamp: datetime | None = None,
        persist: bool = True,
    ) -> PlateRecognitionEvent:
        """Run plate detection + preprocessing + PaddleOCR + KZ normalization on a single image."""
        ts = timestamp or datetime.now(timezone.utc)
        date_str = ts.strftime("%Y-%m-%d")
        time_str = ts.strftime("%H:%M:%S")

        # 1. Crop vehicle ROI if vehicle_bbox is provided
        offset_x, offset_y = 0.0, 0.0
        if vehicle_bbox is not None:
            offset_x = max(0.0, float(vehicle_bbox[0]))
            offset_y = max(0.0, float(vehicle_bbox[1]))
            roi = crop_region(image_bgr, vehicle_bbox, padding_ratio=0.0)
        else:
            roi = image_bgr

        if roi is None or roi.size == 0:
            event = self._build_unrecognized_event(
                camera_id=camera_id,
                track_id=track_id,
                raw_ocr_text="",
                confidence=0.0,
                ts=ts,
                date_str=date_str,
                time_str=time_str,
                plate_bbox=None,
                backend=self._detector.backend_name,
            )
            return self._store.save(event, image_bgr) if persist else event

        # 2. Detect license plate inside ROI
        plate_boxes = self._detector.detect(roi)
        backend_used = self._detector.backend_name

        if not plate_boxes and self._cfg.allow_vehicle_crop_fallback:
            plate_boxes = self._fallback_detector.detect(roi)
            backend_used = self._fallback_detector.backend_name

        if not plate_boxes:
            if track_id is not None:
                self._aggregator.mark_ocr_attempted(camera_id, track_id, frame_index)
            event = self._build_unrecognized_event(
                camera_id=camera_id,
                track_id=track_id,
                raw_ocr_text="",
                confidence=0.0,
                ts=ts,
                date_str=date_str,
                time_str=time_str,
                plate_bbox=None,
                backend=backend_used,
            )
            return self._store.save(event, roi) if persist else event

        # 3. Evaluate top plate box(es): preprocess -> OCR -> normalize
        best_plate_box = plate_boxes[0]
        abs_plate_bbox = (
            round(best_plate_box.bbox[0] + offset_x, 2),
            round(best_plate_box.bbox[1] + offset_y, 2),
            round(best_plate_box.bbox[2] + offset_x, 2),
            round(best_plate_box.bbox[3] + offset_y, 2),
        )
        plate_crop = self._preprocessor.process(roi, plate_bbox=best_plate_box.bbox)
        raw_text, ocr_conf = self._ocr.recognize(plate_crop)

        # Do NOT guess characters with low confidence
        if not raw_text or ocr_conf < self._cfg.min_ocr_confidence:
            candidate = OCRCandidate(
                raw_text=raw_text,
                normalized_text=None,
                plate_format=None,
                confidence=ocr_conf,
                is_valid_kz=False,
            )
        else:
            norm = normalize_kz_plate(raw_text)
            candidate = OCRCandidate(
                raw_text=raw_text,
                normalized_text=norm.normalized,
                plate_format=norm.plate_format,
                confidence=ocr_conf,
                is_valid_kz=norm.is_valid_kz,
            )

        # 4. Multi-frame voting if track_id is present
        votes_used = 1
        final_candidate: OCRCandidate | None = candidate if candidate.is_valid_kz else None
        if track_id is not None:
            voted, votes_used = self._aggregator.add_observation(
                camera_id=camera_id,
                track_id=track_id,
                frame_index=frame_index,
                candidate=candidate,
            )
            final_candidate = voted

        if final_candidate is not None and final_candidate.normalized_text is not None:
            event = PlateRecognitionEvent(
                camera_id=camera_id,
                track_id=track_id,
                raw_ocr_text=final_candidate.raw_text,
                plate_number=final_candidate.normalized_text,
                plate_format=final_candidate.plate_format,
                confidence=final_candidate.confidence,
                status=RecognitionStatus.RECOGNIZED,
                date=date_str,
                time=time_str,
                timestamp=ts,
                plate_bbox=abs_plate_bbox,
                votes_used=votes_used,
                detector_backend=backend_used,
            )
        else:
            event = self._build_unrecognized_event(
                camera_id=camera_id,
                track_id=track_id,
                raw_ocr_text=raw_text,
                confidence=ocr_conf,
                ts=ts,
                date_str=date_str,
                time_str=time_str,
                plate_bbox=abs_plate_bbox,
                backend=backend_used,
            )

        return self._store.save(event, plate_crop if plate_crop.size > 0 else roi) if persist else event

    def process_vehicle_frame(
        self,
        frame_bgr: np.ndarray,
        camera_id: str,
        track_id: int,
        vehicle_bbox: tuple[float, float, float, float],
        frame_index: int,
        timestamp: datetime | None = None,
        persist: bool = True,
    ) -> PlateRecognitionEvent | None:
        """Process a tracked vehicle respecting `ocr_frame_interval`. Returns None when skipped."""
        if not self._aggregator.should_run_ocr(camera_id, track_id, frame_index):
            return None
        return self.recognize_image(
            image_bgr=frame_bgr,
            camera_id=camera_id,
            vehicle_bbox=vehicle_bbox,
            track_id=track_id,
            frame_index=frame_index,
            timestamp=timestamp,
            persist=persist,
        )

    @staticmethod
    def _build_unrecognized_event(
        camera_id: str,
        track_id: int | None,
        raw_ocr_text: str,
        confidence: float,
        ts: datetime,
        date_str: str,
        time_str: str,
        plate_bbox: tuple[float, float, float, float] | None,
        backend: str,
    ) -> PlateRecognitionEvent:
        return PlateRecognitionEvent(
            camera_id=camera_id,
            track_id=track_id,
            raw_ocr_text=raw_ocr_text,
            plate_number=None,
            plate_format=None,
            confidence=confidence,
            status=RecognitionStatus.UNRECOGNIZED,
            date=date_str,
            time=time_str,
            timestamp=ts,
            plate_bbox=plate_bbox,
            votes_used=0,
            detector_backend=backend,
        )
