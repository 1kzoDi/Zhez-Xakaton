"""Independent Plate Recognition module for Yellow Line Guard."""

from plate_recognition.aggregator import MultiFramePlateAggregator
from plate_recognition.config import PlateRecognitionConfig
from plate_recognition.detector import (
    OpenImageModelsPlateDetector,
    PlateDetector,
    VehicleCropFallbackDetector,
)
from plate_recognition.normalizer import (
    VALID_KZ_REGIONS,
    NormalizedPlate,
    clean_plate_text,
    normalize_kz_plate,
)
from plate_recognition.ocr import PaddlePlateOCR, PlateOCR
from plate_recognition.preprocessing import (
    PlatePreprocessor,
    crop_region,
    deskew_plate,
    enhance_contrast,
    estimate_skew_angle,
    upscale_if_needed,
)
from plate_recognition.schemas import (
    OCRCandidate,
    PlateBox,
    PlateRecognitionEvent,
    RecognitionStatus,
)
from plate_recognition.service import PlateRecognitionService
from plate_recognition.storage import PlateEventStore

__version__ = "0.1.0"

__all__ = [
    "MultiFramePlateAggregator",
    "NormalizedPlate",
    "OCRCandidate",
    "OpenImageModelsPlateDetector",
    "PaddlePlateOCR",
    "PlateBox",
    "PlateDetector",
    "PlateEventStore",
    "PlateOCR",
    "PlatePreprocessor",
    "PlateRecognitionConfig",
    "PlateRecognitionEvent",
    "PlateRecognitionService",
    "RecognitionStatus",
    "VALID_KZ_REGIONS",
    "VehicleCropFallbackDetector",
    "clean_plate_text",
    "crop_region",
    "deskew_plate",
    "enhance_contrast",
    "estimate_skew_angle",
    "normalize_kz_plate",
    "upscale_if_needed",
]
