"""PaddleOCR integration (CPU mode by default, Apache-2.0 License)."""

from __future__ import annotations

import inspect
import logging
import os
from abc import ABC, abstractmethod

import numpy as np

logger = logging.getLogger(__name__)


class PlateOCR(ABC):
    """Abstract interface for license plate OCR engines."""

    @abstractmethod
    def recognize(self, plate_bgr: np.ndarray) -> tuple[str, float]:
        """Recognize text on a preprocessed plate image. Returns (raw_text, confidence)."""


class PaddlePlateOCR(PlateOCR):
    """PaddleOCR wrapper configured for CPU execution by default to avoid GPU conflicts."""

    def __init__(
        self,
        lang: str = "en",
        device: str = "cpu",
        min_segment_confidence: float = 0.60,
    ) -> None:
        self._lang = lang
        self._device = device
        self._min_segment_confidence = min_segment_confidence
        self._ocr = None

    def _ensure_loaded(self) -> None:
        if self._ocr is not None:
            return
        # Python 3.13 / PaddleOCR 3.x environment guards
        os.environ.setdefault("HUB_DATASET_ENDPOINT", "https://modelscope.cn/api/v1/datasets")
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

        from paddleocr import PaddleOCR

        sig = inspect.signature(PaddleOCR.__init__)
        params = set(sig.parameters.keys())
        has_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )

        if "device" in params or has_var_kw:
            # PaddleOCR 3.x API (disable heavy document models & buggy Windows oneDNN PIR)
            kwargs: dict[str, object] = {
                "lang": self._lang,
                "device": self._device,
                "cpu_threads": 2,
                "enable_mkldnn": False,
                "use_doc_orientation_classify": False,
                "use_doc_unwarping": False,
                "use_textline_orientation": False,
            }
            try:
                self._ocr = PaddleOCR(**kwargs)
            except TypeError:
                self._ocr = PaddleOCR(lang=self._lang)
        else:
            # PaddleOCR 2.x API
            kwargs = {"lang": self._lang}
            if "use_gpu" in params:
                kwargs["use_gpu"] = self._device == "gpu"
            if "use_angle_cls" in params:
                kwargs["use_angle_cls"] = False
            if "enable_mkldnn" in params:
                kwargs["enable_mkldnn"] = False
            if "show_log" in params:
                kwargs["show_log"] = False
            self._ocr = PaddleOCR(**kwargs)

        logger.info("Initialized PaddleOCR (lang=%s, device=%s, mkldnn=False)", self._lang, self._device)

    def recognize(self, plate_bgr: np.ndarray) -> tuple[str, float]:
        """Run PaddleOCR on a plate crop and return (raw_text, confidence).

        Segments below `min_segment_confidence` are NOT guessed or accepted.
        """
        if plate_bgr is None or plate_bgr.size == 0:
            return "", 0.0

        self._ensure_loaded()
        assert self._ocr is not None

        segments: list[tuple[float, float, str, float]] = []

        if hasattr(self._ocr, "predict"):
            # PaddleOCR 3.x predict API
            results = self._ocr.predict(plate_bgr)
            for res in results or []:
                rec_texts = res.get("rec_texts", []) if isinstance(res, dict) else getattr(res, "rec_texts", [])
                rec_scores = res.get("rec_scores", []) if isinstance(res, dict) else getattr(res, "rec_scores", [])
                rec_polys = res.get("rec_polys", []) if isinstance(res, dict) else getattr(res, "rec_polys", [])
                for idx, (text, score) in enumerate(zip(rec_texts, rec_scores)):
                    score_f = float(score)
                    if not text or score_f < self._min_segment_confidence:
                        continue
                    x_pos, y_pos = float(idx), 0.0
                    if idx < len(rec_polys) and len(rec_polys[idx]) > 0:
                        poly = np.asarray(rec_polys[idx], dtype=np.float64)
                        x_pos = float(poly[:, 0].mean())
                        y_pos = float(poly[:, 1].mean())
                    segments.append((y_pos, x_pos, str(text), score_f))
        else:
            # PaddleOCR 2.x ocr API
            results = self._ocr.ocr(plate_bgr, cls=False)
            for page in results or []:
                if not page:
                    continue
                for line in page:
                    poly, (text, score) = line
                    score_f = float(score)
                    if not text or score_f < self._min_segment_confidence:
                        continue
                    pts = np.asarray(poly, dtype=np.float64)
                    segments.append((float(pts[:, 1].mean()), float(pts[:, 0].mean()), str(text), score_f))

        if not segments:
            return "", 0.0

        # Order segments: group roughly by line (y bucket = 18px) then left-to-right
        segments.sort(key=lambda s: (int(s[0] // 18.0), s[1]))
        raw_text = " ".join(s[2].strip() for s in segments if s[2].strip())
        avg_conf = sum(s[3] for s in segments) / len(segments)
        return raw_text, round(float(avg_conf), 4)
