"""Vehicle detection package (YOLOX ONNX + annotator + official weight registry)."""

from vehicle_analytics.detection.annotator import CLASS_COLORS_BGR, annotate_frame
from vehicle_analytics.detection.weights import (
    OFFICIAL_LICENSE,
    YOLOX_MODEL_REGISTRY,
    YOLOXModelSpec,
    ensure_yolox_weights,
    get_model_spec,
)
from vehicle_analytics.detection.yolox import (
    VEHICLE_CLASS_MAP,
    YOLOXDetector,
    decode_yolox_outputs,
    postprocess_vehicle_detections,
    yolox_preprocess,
)

__all__ = [
    "CLASS_COLORS_BGR",
    "OFFICIAL_LICENSE",
    "VEHICLE_CLASS_MAP",
    "YOLOXDetector",
    "YOLOXModelSpec",
    "YOLOX_MODEL_REGISTRY",
    "annotate_frame",
    "decode_yolox_outputs",
    "ensure_yolox_weights",
    "get_model_spec",
    "postprocess_vehicle_detections",
    "yolox_preprocess",
]
