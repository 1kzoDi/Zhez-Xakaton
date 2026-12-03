"""Persistence store for plate recognition events and captured frames."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import cv2
import numpy as np

from plate_recognition.schemas import PlateRecognitionEvent


class PlateEventStore:
    """Thread-safe JSONL + JPEG event store for recognized and unrecognized plate events."""

    def __init__(self, storage_dir: str | Path = "data/plate_events", save_frames: bool = True) -> None:
        self._dir = Path(storage_dir)
        self._frames_dir = self._dir / "frames"
        self._events_file = self._dir / "events.jsonl"
        self._save_frames = save_frames
        self._lock = threading.Lock()
        self._seq = 0

    @property
    def events_file(self) -> Path:
        return self._events_file

    def save(
        self,
        event: PlateRecognitionEvent,
        frame_bgr: np.ndarray | None = None,
    ) -> PlateRecognitionEvent:
        """Persist event metadata to events.jsonl and optionally save the frame image."""
        with self._lock:
            self._dir.mkdir(parents=True, exist_ok=True)
            self._seq += 1

            saved_path = event.frame_path
            if self._save_frames and frame_bgr is not None and frame_bgr.size > 0:
                self._frames_dir.mkdir(parents=True, exist_ok=True)
                track_part = f"t{event.track_id}" if event.track_id is not None else "single"
                safe_cam = "".join(c if c.isalnum() or c in "-_" else "_" for c in event.camera_id)
                time_part = event.time.replace(":", "")
                filename = f"{event.date}_{time_part}_{safe_cam}_{track_part}_{self._seq:05d}.jpg"
                out_path = self._frames_dir / filename
                cv2.imwrite(str(out_path), frame_bgr)
                saved_path = str(out_path)

            persisted = event.model_copy(update={"frame_path": saved_path})
            with self._events_file.open("a", encoding="utf-8") as fh:
                fh.write(persisted.model_dump_json() + "\n")
            return persisted

    def load_events(self) -> list[PlateRecognitionEvent]:
        """Read all persisted PlateRecognitionEvent records from events.jsonl."""
        if not self._events_file.exists():
            return []
        events: list[PlateRecognitionEvent] = []
        with self._events_file.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                events.append(PlateRecognitionEvent.model_validate(json.loads(line)))
        return events
