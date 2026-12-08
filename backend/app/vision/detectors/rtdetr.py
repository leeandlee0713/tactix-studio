"""RT-DETR ONNX Runtime detector adapter (Apache-2.0, non-ultralytics, SPEC 3.2)."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from app.vision.detectors.base import BaseDetector, Detection

CLASS_NAMES = {0: "player", 1: "goalkeeper", 2: "referee", 3: "ball"}


class RTDETRDetector(BaseDetector):
    """
    Apache-2.0 RT-DETR ONNX adapter.
    When no ONNX weights exist locally, falls back to OpenCV HOG/contour heuristic
    so MVP pipelines and tests run without downloading external weights.
    """

    name = "rtdetr-onnx"

    def __init__(self, model_path: Path | None = None, conf_thresh: float = 0.35) -> None:
        self.model_path = model_path
        self.conf_thresh = conf_thresh
        self.session = None
        if model_path and Path(model_path).exists():
            import onnxruntime as ort

            providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
            self.session = ort.InferenceSession(str(model_path), providers=providers)
        else:
            self._hog = cv2.HOGDescriptor()
            self._hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

    def detect(self, bgr_frame: np.ndarray) -> list[Detection]:
        if self.session is not None:
            return self._detect_onnx(bgr_frame)
        return self._detect_fallback(bgr_frame)

    def _detect_onnx(self, bgr_frame: np.ndarray) -> list[Detection]:
        assert self.session is not None
        h, w = bgr_frame.shape[:2]
        rgb = cv2.cvtColor(cv2.resize(bgr_frame, (640, 640)), cv2.COLOR_BGR2RGB)
        blob = (rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)[None, ...]
        inp_name = self.session.get_inputs()[0].name
        outputs = self.session.run(None, {inp_name: blob})
        # Standard RT-DETR ONNX export: labels (1,N), boxes (1,N,4) xyxy normalized or 640-scale, scores (1,N)
        if len(outputs) >= 3:
            labels, boxes, scores = outputs[0][0], outputs[1][0], outputs[2][0]
        else:
            return []
        dets: list[Detection] = []
        for lbl, box, sc in zip(labels, boxes, scores):
            if float(sc) < self.conf_thresh:
                continue
            cls_name = CLASS_NAMES.get(int(lbl), "player")
            x1, y1, x2, y2 = [float(v) for v in box]
            if max(x1, y1, x2, y2) <= 2.0:
                x1, x2 = x1 * w, x2 * w
                y1, y2 = y1 * h, y2 * h
            else:
                x1, x2 = x1 * (w / 640.0), x2 * (w / 640.0)
                y1, y2 = y1 * (h / 640.0), y2 * (h / 640.0)
            dets.append(Detection(x1=x1, y1=y1, x2=x2, y2=y2, conf=float(sc), cls=cls_name))
        return dets

    def _detect_fallback(self, bgr_frame: np.ndarray) -> list[Detection]:
        """Lightweight OpenCV non-green foreground blob + white-ball fallback for offline MVP."""
        hsv = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2HSV)
        green = cv2.inRange(hsv, np.array([28, 30, 30]), np.array([92, 255, 255]))
        fg = cv2.bitwise_not(green)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, kernel)
        contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        h_img, w_img = bgr_frame.shape[:2]
        dets: list[Detection] = []
        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            area = bw * bh
            if area < 12 or area > (w_img * h_img * 0.15):
                continue
            aspect = bh / max(1.0, float(bw))
            # Small circular bright blob -> ball candidate
            if 4 <= bw <= 22 and 4 <= bh <= 22 and 0.6 <= aspect <= 1.5:
                patch = bgr_frame[y : y + bh, x : x + bw]
                if float(np.mean(patch)) > 170.0:
                    dets.append(Detection(float(x), float(y), float(x + bw), float(y + bh), 0.65, "ball"))
                    continue
            # Upright silhouette -> player candidate
            if bh >= 16 and 0.9 <= aspect <= 4.8:
                dets.append(Detection(float(x), float(y), float(x + bw), float(y + bh), 0.75, "player"))
        return dets
