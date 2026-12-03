# LICENSES.md — Third-Party Models, Weights, and Libraries

Все используемые модели, веса и ключевые библиотеки проверены на предмет лицензии кода и весов. Модели с неподтверждённой или ограничительной (GPL/AGPL) лицензией весов в проекте **не используются**.

## 1. Модели и предобученные веса

| Компонент | Модель / Артефакт | Источник | Лицензия кода | Лицензия весов | Статус проверки |
|---|---|---|---|---|---|
| Vehicle Detection | **YOLOX-s ONNX** (`yolox_s.onnx`) | [Megvii-BaseDetection/YOLOX v0.1.1rc0](https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0) | Apache-2.0 | Apache-2.0 | Подтверждена |
| Vehicle Tracking | **ByteTrack** (алгоритм в `src/vehicle_analytics/tracking/`) | [ifzhang/ByteTrack](https://github.com/ifzhang/ByteTrack) (Zhang et al., ECCV 2022) | MIT | N/A (без весов) | Подтверждена |
| License Plate Detection | **open-image-models** (`yolo-v9-t-384-license-plate-end2end`) | [ankandrew/open-image-models](https://github.com/ankandrew/open-image-models) | MIT | MIT | Подтверждена |
| License Plate OCR | **PaddleOCR / PP-OCR** (CPU) | [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | Apache-2.0 | Apache-2.0 | Подтверждена |

## 2. Основные программные библиотеки

| Библиотека | Назначение | Лицензия |
|---|---|---|
| `onnxruntime-gpu` | Инференс ONNX моделей (CUDA + CPU fallback) | MIT |
| `paddlepaddle` | Фреймворк инференса PaddleOCR (CPU) | Apache-2.0 |
| `paddleocr` | Распознавание текста на номерных знаках | Apache-2.0 |
| `open-image-models` | Локальный ONNX детектор номерных знаков | MIT |
| `opencv-python` | Захват, декодирование и обработка изображений/видео | Apache-2.0 |
| `imageio-ffmpeg` | Поставка бинарного FFmpeg для декодирования видеопотоков | BSD-2-Clause (обёртка) / LGPL-2.1+ (сборка FFmpeg) |
| `numpy`, `scipy` | Матричные вычисления, фильтр Калмана, Венгерский алгоритм | BSD-3-Clause |
| `fastapi`, `uvicorn`, `pydantic` | REST API и защищённый MJPEG-стриминг | MIT / BSD-3-Clause |
| `pytest`, `httpx` | Автоматизированное тестирование | MIT / BSD-3-Clause |
