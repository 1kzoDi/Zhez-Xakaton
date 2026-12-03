"""License plate detection backends with verified open licenses.

Primary detector:
- `ankandrew/open-image-models` (`yolo-v9-t-384-license-plate-end2end`)
- License (both code and pre-trained ONNX weights): MIT License
- Repository: https://github.com/ankandrew/open-image-models
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

import numpy as np

from plate_recognition.schemas import PlateBox

logger = logging.getLogger(__name__)


class PlateDetector(ABC):
    """Abstract interface for license plate bounding-box detectors."""

    @property
    @abstractmethod
    def backend_name(self) -> str:
        """Return detector backend identifier."""

    @abstractmethod
    def detect(self, image_bgr: np.ndarray) -> list[PlateBox]:
        """Detect license plates in a BGR image and return PlateBox list sorted by confidence."""


class OpenImageModelsPlateDetector(PlateDetector):
    """Local ONNX license plate detector powered by `open-image-models` (MIT License)."""

    def __init__(
        self,
        model_name: str = "yolo-v9-t-384-license-plate-end2end",
        conf_threshold: float = 0.35,
        providers: list[str] | None = None,
    ) -> None:
        self._model_name = model_name
        self._conf_threshold = conf_threshold
        self._providers = providers or ["CPUExecutionProvider"]
        self._detector = None

    @property
    def backend_name(self) -> str:
        return f"open-image-models:{self._model_name}"

    def _ensure_loaded(self) -> None:
        if self._detector is not None:
            return
        from open_image_models import LicensePlateDetector

        self._detector = LicensePlateDetector(
            detection_model=self._model_name,
            conf_thresh=self._conf_threshold,
            providers=self._providers,
        )
        logger.info(
            "Loaded MIT-licensed plate detector %s on providers=%s",
            self._model_name,
            self._providers,
        )

    def detect(self, image_bgr: np.ndarray) -> list[PlateBox]:
        if image_bgr is None or image_bgr.size == 0:
            return []
        self._ensure_loaded()
        assert self._detector is not None
        raw_preds = self._detector.predict(image_bgr)
        boxes: list[PlateBox] = []
        for pred in raw_preds:
            bb = pred.bounding_box
            boxes.append(
                PlateBox(
                    bbox=(float(bb.x1), float(bb.y1), float(bb.x2), float(bb.y2)),
                    confidence=float(pred.confidence),
                    source=self.backend_name,
                )
            )
        boxes.sort(key=lambda b: b.confidence, reverse=True)
        return boxes


class VehicleCropFallbackDetector(PlateDetector):
    """Temporary fallback that returns the lower/full vehicle crop when no plate detector is available."""

    def __init__(self, lower_fraction: float = 0.65) -> None:
        self._lower_fraction = lower_fraction

    @property
    def backend_name(self) -> str:
        return "vehicle-crop-fallback"

    def detect(self, image_bgr: np.ndarray) -> list[PlateBox]:
        if image_bgr is None or image_bgr.size == 0:
            return []
        h, w = image_bgr.shape[:2]
        y1 = max(0.0, float(h) * (1.0 - self._lower_fraction))
        return [
            PlateBox(
                bbox=(0.0, y1, float(w), float(h)),
                confidence=1.0,
                source=self.backend_name,
            )
        ]
