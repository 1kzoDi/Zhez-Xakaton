"""Official Megvii-BaseDetection/YOLOX ONNX weights registry and downloader.

License: Apache License 2.0 (https://github.com/Megvii-BaseDetection/YOLOX/blob/main/LICENSE)
Release: https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0
"""

from __future__ import annotations

import logging
import urllib.request
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

OFFICIAL_LICENSE = "Apache-2.0"
OFFICIAL_REPO = "https://github.com/Megvii-BaseDetection/YOLOX"
OFFICIAL_RELEASE_BASE = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0"


@dataclass(frozen=True, slots=True)
class YOLOXModelSpec:
    """Metadata for an official YOLOX ONNX model variant."""

    variant: str
    filename: str
    url: str
    input_size: tuple[int, int]  # (height, width)
    license: str = OFFICIAL_LICENSE
    repo: str = OFFICIAL_REPO


YOLOX_MODEL_REGISTRY: dict[str, YOLOXModelSpec] = {
    "yolox_nano": YOLOXModelSpec(
        variant="yolox_nano",
        filename="yolox_nano.onnx",
        url=f"{OFFICIAL_RELEASE_BASE}/yolox_nano.onnx",
        input_size=(416, 416),
    ),
    "yolox_tiny": YOLOXModelSpec(
        variant="yolox_tiny",
        filename="yolox_tiny.onnx",
        url=f"{OFFICIAL_RELEASE_BASE}/yolox_tiny.onnx",
        input_size=(416, 416),
    ),
    "yolox_s": YOLOXModelSpec(
        variant="yolox_s",
        filename="yolox_s.onnx",
        url=f"{OFFICIAL_RELEASE_BASE}/yolox_s.onnx",
        input_size=(640, 640),
    ),
    "yolox_m": YOLOXModelSpec(
        variant="yolox_m",
        filename="yolox_m.onnx",
        url=f"{OFFICIAL_RELEASE_BASE}/yolox_m.onnx",
        input_size=(640, 640),
    ),
    "yolox_l": YOLOXModelSpec(
        variant="yolox_l",
        filename="yolox_l.onnx",
        url=f"{OFFICIAL_RELEASE_BASE}/yolox_l.onnx",
        input_size=(640, 640),
    ),
    "yolox_x": YOLOXModelSpec(
        variant="yolox_x",
        filename="yolox_x.onnx",
        url=f"{OFFICIAL_RELEASE_BASE}/yolox_x.onnx",
        input_size=(640, 640),
    ),
}


def get_model_spec(variant: str) -> YOLOXModelSpec:
    """Return the official YOLOXModelSpec for a variant name."""
    if variant not in YOLOX_MODEL_REGISTRY:
        supported = ", ".join(sorted(YOLOX_MODEL_REGISTRY))
        raise ValueError(f"Unknown YOLOX variant {variant!r}. Supported: {supported}")
    return YOLOX_MODEL_REGISTRY[variant]


def ensure_yolox_weights(
    variant: str = "yolox_s",
    models_dir: str | Path = "models",
    allow_download: bool = True,
) -> Path:
    """Ensure the official YOLOX ONNX weight file exists locally, downloading if allowed."""
    spec = get_model_spec(variant)
    target_dir = Path(models_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / spec.filename

    if target_path.exists() and target_path.stat().st_size > 0:
        return target_path

    if not allow_download:
        raise FileNotFoundError(
            f"YOLOX weights not found at {target_path}. "
            f"Download from official source ({spec.license}): {spec.url}"
        )

    part_path = target_dir / f"{spec.filename}.part"
    logger.info("Downloading official YOLOX weights (%s, %s) from %s", spec.variant, spec.license, spec.url)
    try:
        req = urllib.request.Request(spec.url, headers={"User-Agent": "vehicle-analytics/0.1"})
        with urllib.request.urlopen(req, timeout=120) as resp, part_path.open("wb") as out:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
        part_path.replace(target_path)
    except Exception:
        if part_path.exists():
            part_path.unlink(missing_ok=True)
        raise

    logger.info("Saved YOLOX weights to %s (%d bytes)", target_path, target_path.stat().st_size)
    return target_path
