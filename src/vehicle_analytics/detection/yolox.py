"""Pretrained YOLOX ONNX Runtime vehicle detector with NVIDIA CUDA + CPU fallback."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any, Literal

import cv2
import numpy as np
import onnxruntime as ort

from vehicle_analytics.detection.weights import ensure_yolox_weights, get_model_spec
from vehicle_analytics.tracking.bytetrack import RawDetection

logger = logging.getLogger(__name__)

_CUDA_DLLS_PRELOADED = False
_DLL_DIR_HANDLES: list[Any] = []
_GRID_CACHE: dict[tuple[tuple[int, int], bool], tuple[np.ndarray, np.ndarray]] = {}


def preload_cuda_runtime_dlls() -> None:
    """Preload NVIDIA CUDA 12/13 & cuDNN 9 DLLs from pip wheels (`nvidia/*`) on Windows/Linux."""
    global _CUDA_DLLS_PRELOADED
    if _CUDA_DLLS_PRELOADED:
        return
    _CUDA_DLLS_PRELOADED = True

    if sys.platform.startswith("win"):
        try:
            ort_pkg_dir = Path(ort.__file__).resolve().parent
            nvidia_root = ort_pkg_dir.parent / "nvidia"
            if nvidia_root.is_dir():
                for bin_dir in nvidia_root.glob("**/bin*"):
                    if bin_dir.is_dir():
                        try:
                            _DLL_DIR_HANDLES.append(os.add_dll_directory(str(bin_dir)))
                        except OSError:
                            pass
                        # Also add architecture subfolder (e.g. bin/x86_64 in CUDA 13 wheels)
                        for sub_dir in bin_dir.iterdir():
                            if sub_dir.is_dir():
                                try:
                                    _DLL_DIR_HANDLES.append(os.add_dll_directory(str(sub_dir)))
                                except OSError:
                                    pass
        except Exception as exc:
            logger.debug("NVIDIA DLL directory scan skipped: %s", exc)

    preload_fn = getattr(ort, "preload_dlls", None)
    if callable(preload_fn):
        try:
            preload_fn(cuda=True, cudnn=True, msvc=True)
        except Exception as exc:
            logger.debug("onnxruntime.preload_dlls skipped: %s", exc)

# Official COCO 80-class indices for target vehicle categories
VEHICLE_CLASS_MAP: dict[int, str] = {
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
}


def yolox_preprocess(
    image_bgr: np.ndarray,
    input_size: tuple[int, int],
) -> tuple[np.ndarray, float]:
    """Official YOLOX letterbox preprocessing (BGR, float32 [0..255], pad=114)."""
    in_h, in_w = input_size
    img_h, img_w = image_bgr.shape[:2]
    ratio = min(in_h / img_h, in_w / img_w)
    resized_w = int(img_w * ratio)
    resized_h = int(img_h * ratio)

    resized = cv2.resize(
        image_bgr,
        (resized_w, resized_h),
        interpolation=cv2.INTER_LINEAR,
    )
    padded = np.full((in_h, in_w, 3), 114.0, dtype=np.float32)
    padded[:resized_h, :resized_w, :] = resized.astype(np.float32)

    chw = np.transpose(padded, (2, 0, 1))
    batch = np.ascontiguousarray(chw[None, ...], dtype=np.float32)
    return batch, ratio


def decode_yolox_outputs(
    outputs: np.ndarray,
    input_size: tuple[int, int],
    p6: bool = False,
) -> np.ndarray:
    """Decode raw YOLOX ONNX output grid offsets into pixel-space [cx, cy, w, h, obj, cls...]."""
    cache_key = (input_size, p6)
    cached = _GRID_CACHE.get(cache_key)
    if cached is None:
        strides = [8, 16, 32, 64] if p6 else [8, 16, 32]
        hsizes = [input_size[0] // s for s in strides]
        wsizes = [input_size[1] // s for s in strides]

        grids: list[np.ndarray] = []
        expanded_strides: list[np.ndarray] = []
        for hsize, wsize, stride in zip(hsizes, wsizes, strides):
            xv, yv = np.meshgrid(np.arange(wsize), np.arange(hsize))
            grid = np.stack((xv, yv), axis=2).reshape(1, -1, 2)
            grids.append(grid)
            expanded_strides.append(np.full((*grid.shape[:2], 1), stride, dtype=np.float32))

        grids_cat = np.concatenate(grids, axis=1).astype(np.float32)
        strides_cat = np.concatenate(expanded_strides, axis=1).astype(np.float32)
        cached = (grids_cat, strides_cat)
        _GRID_CACHE[cache_key] = cached
    else:
        grids_cat, strides_cat = cached

    decoded = outputs.copy()
    decoded[..., :2] = (decoded[..., :2] + grids_cat) * strides_cat
    decoded[..., 2:4] = np.exp(decoded[..., 2:4]) * strides_cat
    return decoded


def nms_boxes(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float) -> list[int]:
    """Greedy Non-Maximum Suppression for [x1, y1, x2, y2] boxes."""
    if len(boxes) == 0:
        return []
    x1 = boxes[:, 0]
    y1 = boxes[:, 1]
    x2 = boxes[:, 2]
    y2 = boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]

    keep: list[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])

        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        union = areas[i] + areas[order[1:]] - inter
        iou = np.where(union > 0.0, inter / union, 0.0)
        inds = np.where(iou <= iou_threshold)[0]
        order = order[inds + 1]
    return keep


def postprocess_vehicle_detections(
    raw_output: np.ndarray,
    input_size: tuple[int, int],
    ratio: float,
    orig_shape: tuple[int, int],
    conf_threshold: float = 0.35,
    nms_threshold: float = 0.45,
    p6: bool = False,
) -> list[RawDetection]:
    """Decode YOLOX output, filter to vehicle classes (car, truck, bus, motorcycle), and run NMS."""
    decoded = decode_yolox_outputs(raw_output, input_size, p6=p6)[0]  # (N, 85)
    boxes_xywh = decoded[:, :4]
    obj_conf = decoded[:, 4:5]
    cls_scores = decoded[:, 5:] * obj_conf  # (N, 80)

    # Extract only vehicle columns
    vehicle_ids = sorted(VEHICLE_CLASS_MAP.keys())
    vehicle_scores = cls_scores[:, vehicle_ids]  # (N, 4)
    best_local_idx = np.argmax(vehicle_scores, axis=1)
    best_scores = vehicle_scores[np.arange(len(vehicle_scores)), best_local_idx]

    mask = best_scores >= conf_threshold
    if not np.any(mask):
        return []

    filtered_xywh = boxes_xywh[mask]
    filtered_scores = best_scores[mask]
    filtered_cls_ids = np.asarray([vehicle_ids[i] for i in best_local_idx[mask]], dtype=np.int32)

    # Convert cx, cy, w, h -> x1, y1, x2, y2 in original image coordinates
    orig_h, orig_w = orig_shape
    boxes_xyxy = np.empty_like(filtered_xywh, dtype=np.float32)
    boxes_xyxy[:, 0] = np.clip((filtered_xywh[:, 0] - filtered_xywh[:, 2] * 0.5) / ratio, 0.0, orig_w)
    boxes_xyxy[:, 1] = np.clip((filtered_xywh[:, 1] - filtered_xywh[:, 3] * 0.5) / ratio, 0.0, orig_h)
    boxes_xyxy[:, 2] = np.clip((filtered_xywh[:, 0] + filtered_xywh[:, 2] * 0.5) / ratio, 0.0, orig_w)
    boxes_xyxy[:, 3] = np.clip((filtered_xywh[:, 1] + filtered_xywh[:, 3] * 0.5) / ratio, 0.0, orig_h)

    detections: list[RawDetection] = []
    for cls_id in vehicle_ids:
        cls_mask = filtered_cls_ids == cls_id
        if not np.any(cls_mask):
            continue
        cls_boxes = boxes_xyxy[cls_mask]
        cls_conf = filtered_scores[cls_mask]
        keep = nms_boxes(cls_boxes, cls_conf, nms_threshold)
        cls_name = VEHICLE_CLASS_MAP[cls_id]
        for k in keep:
            x1, y1, x2, y2 = cls_boxes[k].tolist()
            if x2 - x1 < 2.0 or y2 - y1 < 2.0:
                continue
            detections.append(
                RawDetection(
                    bbox=(float(x1), float(y1), float(x2), float(y2)),
                    confidence=float(cls_conf[k]),
                    class_id=cls_id,
                    class_name=cls_name,
                )
            )
    return detections


class YOLOXDetector:
    """Pretrained YOLOX ONNX detector with automatic NVIDIA GPU selection and CPU fallback."""

    def __init__(
        self,
        variant: str = "yolox_s",
        weights_path: str | Path | None = None,
        models_dir: str | Path = "models",
        device: Literal["auto", "cuda", "cpu"] = "auto",
        conf_threshold: float = 0.35,
        nms_threshold: float = 0.45,
        allow_download: bool = True,
    ) -> None:
        self.spec = get_model_spec(variant)
        self.weights_path = (
            Path(weights_path)
            if weights_path is not None
            else ensure_yolox_weights(variant=variant, models_dir=models_dir, allow_download=allow_download)
        )
        self.device_requested = device
        self.conf_threshold = conf_threshold
        self.nms_threshold = nms_threshold
        self.device_active: str = "cpu"
        self.fallback_reason: str | None = None

        self._session = self._create_session(self.weights_path, device)
        self._input_name = self._session.get_inputs()[0].name
        self._output_name = self._session.get_outputs()[0].name

        input_shape = self._session.get_inputs()[0].shape
        if (
            len(input_shape) == 4
            and isinstance(input_shape[2], int)
            and isinstance(input_shape[3], int)
        ):
            self.input_size = (int(input_shape[2]), int(input_shape[3]))
        else:
            self.input_size = self.spec.input_size

    def _create_session(self, model_path: Path, device: str) -> ort.InferenceSession:
        wants_cuda = device in ("auto", "cuda")
        if wants_cuda:
            preload_cuda_runtime_dlls()

        sess_opts = ort.SessionOptions()
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess_opts.intra_op_num_threads = min(4, os.cpu_count() or 4)

        available = ort.get_available_providers()

        if wants_cuda and "CUDAExecutionProvider" in available:
            try:
                cuda_provider = (
                    "CUDAExecutionProvider",
                    {"cudnn_conv_algo_search": "HEURISTIC"},
                )
                session = ort.InferenceSession(
                    str(model_path),
                    sess_options=sess_opts,
                    providers=[cuda_provider, "CPUExecutionProvider"],
                )
                active_providers = session.get_providers()
                if "CUDAExecutionProvider" in active_providers:
                    self.device_active = "cuda"
                    self.fallback_reason = None
                    logger.info("YOLOX loaded on NVIDIA CUDAExecutionProvider (%s)", model_path.name)
                    return session
                self.fallback_reason = (
                    "CUDAExecutionProvider unavailable at runtime (missing CUDA/cuDNN libraries); "
                    "fell back to CPUExecutionProvider"
                )
                logger.warning(self.fallback_reason)
                self.device_active = "cpu"
                return session
            except Exception as exc:
                self.fallback_reason = f"CUDA initialization failed ({exc}); fell back to CPU"
                logger.warning(self.fallback_reason)
        elif wants_cuda:
            self.fallback_reason = (
                f"CUDAExecutionProvider not in available providers {available}; using CPU"
            )
            logger.info(self.fallback_reason)

        self.device_active = "cpu"
        session = ort.InferenceSession(
            str(model_path),
            sess_options=sess_opts,
            providers=["CPUExecutionProvider"],
        )
        logger.info("YOLOX loaded on CPUExecutionProvider (%s)", model_path.name)
        return session

    def detect(
        self,
        image_bgr: np.ndarray,
        conf_threshold: float | None = None,
    ) -> list[RawDetection]:
        """Run YOLOX inference on a BGR image and return vehicle detections."""
        if image_bgr is None or image_bgr.size == 0:
            return []

        thresh = self.conf_threshold if conf_threshold is None else conf_threshold
        blob, ratio = yolox_preprocess(image_bgr, self.input_size)
        outputs = self._session.run([self._output_name], {self._input_name: blob})[0]
        return postprocess_vehicle_detections(
            raw_output=outputs,
            input_size=self.input_size,
            ratio=ratio,
            orig_shape=image_bgr.shape[:2],
            conf_threshold=thresh,
            nms_threshold=self.nms_threshold,
        )
