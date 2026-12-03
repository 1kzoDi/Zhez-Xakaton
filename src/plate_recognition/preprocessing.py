"""License plate image preprocessing: cropping, upscaling, contrast enhancement, and deskewing."""

from __future__ import annotations

import math

import cv2
import numpy as np

from plate_recognition.config import PlateRecognitionConfig


def crop_region(
    image_bgr: np.ndarray,
    bbox: tuple[float, float, float, float],
    padding_ratio: float = 0.08,
) -> np.ndarray:
    """Crop a bounding box (x1, y1, x2, y2) from image_bgr with optional relative padding."""
    h, w = image_bgr.shape[:2]
    x1, y1, x2, y2 = bbox
    bw = max(x2 - x1, 1.0)
    bh = max(y2 - y1, 1.0)
    pad_x = bw * padding_ratio
    pad_y = bh * padding_ratio

    ix1 = max(0, int(math.floor(x1 - pad_x)))
    iy1 = max(0, int(math.floor(y1 - pad_y)))
    ix2 = min(w, int(math.ceil(x2 + pad_x)))
    iy2 = min(h, int(math.ceil(y2 + pad_y)))

    if ix2 <= ix1 or iy2 <= iy1:
        return np.empty((0, 0, 3), dtype=np.uint8)
    return image_bgr[iy1:iy2, ix1:ix2].copy()


def upscale_if_needed(
    plate_bgr: np.ndarray,
    min_height: int = 48,
    max_height: int = 160,
) -> np.ndarray:
    """Resize plate crop if height is below min_height (upscale) or above max_height."""
    if plate_bgr.size == 0:
        return plate_bgr
    h, w = plate_bgr.shape[:2]
    if h < min_height:
        scale = min_height / float(h)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        return cv2.resize(plate_bgr, (new_w, new_h), interpolation=cv2.INTER_CUBIC)
    if h > max_height:
        scale = max_height / float(h)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        return cv2.resize(plate_bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)
    return plate_bgr


def enhance_contrast(plate_bgr: np.ndarray, clip_limit: float = 2.0) -> np.ndarray:
    """Apply CLAHE on the LAB lightness channel to improve character contrast."""
    if plate_bgr.size == 0:
        return plate_bgr
    lab = cv2.cvtColor(plate_bgr, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(8, 8))
    l_enhanced = clahe.apply(l_ch)
    merged = cv2.merge((l_enhanced, a_ch, b_ch))
    return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)


def estimate_skew_angle(plate_bgr: np.ndarray, max_angle_deg: float = 20.0) -> float:
    """Estimate dominant horizontal skew angle in degrees using Canny + probabilistic Hough lines."""
    if plate_bgr.size == 0:
        return 0.0
    gray = cv2.cvtColor(plate_bgr, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(blurred, 50, 150)

    h, w = edges.shape[:2]
    min_line_len = max(15, int(w * 0.25))
    lines = cv2.HoughLinesP(
        edges,
        rho=1.0,
        theta=np.pi / 180.0,
        threshold=max(15, int(w * 0.12)),
        minLineLength=min_line_len,
        maxLineGap=max(5, int(w * 0.05)),
    )
    if lines is None or len(lines) == 0:
        return 0.0

    angles: list[float] = []
    for line in np.asarray(lines).reshape(-1, 4):
        x1, y1, x2, y2 = line.tolist()
        dx = x2 - x1
        dy = y2 - y1
        if dx == 0:
            continue
        angle = math.degrees(math.atan2(dy, dx))
        if abs(angle) <= max_angle_deg:
            angles.append(angle)

    if not angles:
        return 0.0
    return float(np.median(angles))


def deskew_plate(plate_bgr: np.ndarray, max_angle_deg: float = 20.0) -> tuple[np.ndarray, float]:
    """Rotate plate image to correct skew when |angle| > 1.0 deg. Returns (image, applied_angle)."""
    angle = estimate_skew_angle(plate_bgr, max_angle_deg=max_angle_deg)
    if abs(angle) < 1.0:
        return plate_bgr, 0.0

    h, w = plate_bgr.shape[:2]
    center = (w * 0.5, h * 0.5)
    rot_mat = cv2.getRotationMatrix2D(center, angle, 1.0)
    rotated = cv2.warpAffine(
        plate_bgr,
        rot_mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return rotated, angle


class PlatePreprocessor:
    """Configurable preprocessing pipeline for license plate crops."""

    def __init__(self, config: PlateRecognitionConfig | None = None) -> None:
        self._cfg = config or PlateRecognitionConfig()

    def process(
        self,
        image_bgr: np.ndarray,
        plate_bbox: tuple[float, float, float, float] | None = None,
    ) -> np.ndarray:
        """Crop (if bbox given), upscale if small, enhance contrast, and deskew."""
        img = (
            crop_region(image_bgr, plate_bbox, padding_ratio=self._cfg.crop_padding_ratio)
            if plate_bbox is not None
            else image_bgr.copy()
        )
        if img.size == 0:
            return img

        img = upscale_if_needed(
            img,
            min_height=self._cfg.min_plate_height,
            max_height=self._cfg.max_plate_height,
        )
        if self._cfg.enable_contrast_enhancement:
            img = enhance_contrast(img, clip_limit=self._cfg.clahe_clip_limit)
        if self._cfg.enable_deskew:
            img, _ = deskew_plate(img, max_angle_deg=self._cfg.max_deskew_angle_deg)
        return img
