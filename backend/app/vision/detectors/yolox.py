"""YOLOX ONNX Runtime detector adapter (Apache-2.0, SPEC 3.2)."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from app.vision.detectors.base import BaseDetector, Detection
from app.vision.detectors.rtdetr import CLASS_NAMES, RTDETRDetector


class YOLOXDetector(BaseDetector):
    """Apache-2.0 YOLOX ONNX Runtime adapter with OpenCV fallback."""

    name = "yolox-onnx"

    def __init__(self, model_path: Path | None = None, conf_thresh: float = 0.35) -> None:
        self.model_path = model_path
        self.conf_thresh = conf_thresh
        self._fallback = RTDETRDetector(model_path=None, conf_thresh=conf_thresh)
        self.session = None
        if model_path and Path(model_path).exists():
            import onnxruntime as ort

            self.session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])

    def detect(self, bgr_frame: np.ndarray) -> list[Detection]:
        if self.session is None:
            return self._fallback.detect(bgr_frame)
        h, w = bgr_frame.shape[:2]
        img = cv2.resize(bgr_frame, (640, 640)).astype(np.float32)
        blob = img.transpose(2, 0, 1)[None, ...]
        inp = self.session.get_inputs()[0].name
        out = self.session.run(None, {inp: blob})[0]
        dets: list[Detection] = []
        if out.ndim >= 2:
            for row in out.reshape(-1, out.shape[-1]):
                if len(row) < 6:
                    continue
                x1, y1, x2, y2, sc, cls_id = row[:6]
                if float(sc) < self.conf_thresh:
                    continue
                dets.append(
                    Detection(
                        float(x1 * w / 640.0),
                        float(y1 * h / 640.0),
                        float(x2 * w / 640.0),
                        float(y2 * h / 640.0),
                        float(sc),
                        CLASS_NAMES.get(int(cls_id), "player"),
                    )
                )
        return dets
