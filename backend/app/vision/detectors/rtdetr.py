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
        """Lightweight OpenCV pitch-masked foreground blob + white-ball fallback for wide-angle broadcasts."""
        h_orig, w_orig = bgr_frame.shape[:2]
        scale = 1.0
        work = bgr_frame
        if w_orig > 960:
            scale = 960.0 / float(w_orig)
            work = cv2.resize(bgr_frame, (960, max(1, int(round(h_orig * scale)))))
        hsv = cv2.cvtColor(work, cv2.COLOR_BGR2HSV)
        green = cv2.inRange(hsv, np.array([25, 25, 25]), np.array([95, 255, 255]))

        # Restrict detections to the main pitch turf convex hull so stadium crowds/stands are excluded
        k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
        turf_closed = cv2.morphologyEx(green, cv2.MORPH_CLOSE, k_close)
        g_cnts, _ = cv2.findContours(turf_closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        pitch_mask = np.zeros_like(green)
        if g_cnts:
            largest = max(g_cnts, key=cv2.contourArea)
            if cv2.contourArea(largest) > (green.size * 0.12):
                hull = cv2.convexHull(largest)
                cv2.drawContours(pitch_mask, [hull], -1, 255, thickness=-1)
                # Erode slightly to drop ad boards at perimeter
                pitch_mask = cv2.erode(pitch_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
        if not np.any(pitch_mask):
            pitch_mask[:] = 255

        # Exclude pitch markings from the foreground, but only thin white strokes with turf on both
        # sides of them. Removing every white pixel cuts players in white shirts or shorts in half.
        white_lines = cv2.inRange(hsv, np.array([0, 0, 185]), np.array([180, 55, 255]))
        g = green > 0
        R = 2
        gp = np.pad(g, R)
        hh, ww = g.shape
        up = np.zeros_like(g)
        dn = np.zeros_like(g)
        lf = np.zeros_like(g)
        rt = np.zeros_like(g)
        for d in range(1, R + 1):
            up |= gp[R - d : R - d + hh, R : R + ww]
            dn |= gp[R + d : R + d + hh, R : R + ww]
            lf |= gp[R : R + hh, R - d : R - d + ww]
            rt |= gp[R : R + hh, R + d : R + d + ww]
        line_like = ((white_lines > 0) & ((up & dn) | (lf & rt))).astype(np.uint8) * 255
        fg = cv2.bitwise_and(cv2.bitwise_not(green), pitch_mask)
        fg = cv2.bitwise_and(fg, cv2.bitwise_not(line_like))
        # Join head, shirt, shorts and legs of one player (they can be split by thin turf gaps)
        fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 5)))
        contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = [list(cv2.boundingRect(c)) for c in contours]
        boxes = [b for b in boxes if b[2] * b[3] >= 6]
        boxes = _merge_stacked(boxes)

        h_img, w_img = work.shape[:2]
        inv_s = 1.0 / scale
        dets: list[Detection] = []
        for x, y, bw, bh in boxes:
            area = bw * bh
            if area < 16 or area > (w_img * h_img * 0.05):
                continue
            aspect = bh / max(1.0, float(bw))
            # Upright player silhouette on wide-angle tactical footage
            if 7 <= bh <= 90 and 3 <= bw <= 45 and 0.8 <= aspect <= 4.5:
                dets.append(
                    Detection(
                        float(x * inv_s),
                        float(y * inv_s),
                        float((x + bw) * inv_s),
                        float((y + bh) * inv_s),
                        0.75,
                        "player",
                    )
                )

        # Ball candidates: small compact bright blobs inside the pitch hull. A ball stands alone on the
        # turf; pieces of pitch lines, ad boards and socks have more white right next to them.
        ball_fg = cv2.bitwise_and(white_lines, pitch_mask)
        white_b = white_lines > 0
        b_cnts, _ = cv2.findContours(ball_fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in b_cnts:
            x, y, bw, bh = cv2.boundingRect(cnt)
            if not (3 <= bw <= 14 and 3 <= bh <= 14 and 0.6 <= (bh / max(1.0, float(bw))) <= 1.6):
                continue
            pad = max(4, max(bw, bh) // 2 + 3)
            blob_white = int(white_b[y : y + bh, x : x + bw].sum())
            near_white = int(white_b[max(0, y - pad) : y + bh + pad, max(0, x - pad) : x + bw + pad].sum())
            if blob_white == 0 or near_white / blob_white > 1.35:
                continue
            ring = g[max(0, y - 3) : y + bh + 3, max(0, x - 3) : x + bw + 3]
            ring_ratio = float(ring.mean()) if ring.size else 0.0
            if ring_ratio < 0.45:
                continue
            dets.append(
                Detection(
                    float(x * inv_s),
                    float(y * inv_s),
                    float((x + bw) * inv_s),
                    float((y + bh) * inv_s),
                    round(min(0.9, 0.4 + 0.5 * ring_ratio), 3),
                    "ball",
                )
            )
        return dets


def _merge_stacked(boxes: list[list[int]]) -> list[list[int]]:
    """Merge fragments stacked on top of each other (x-overlap, small vertical gap) into one box."""
    changed = True
    while changed:
        changed = False
        out: list[list[int]] = []
        for b in sorted(boxes, key=lambda r: r[1]):
            for o in out:
                ox = min(o[0] + o[2], b[0] + b[2]) - max(o[0], b[0])
                gap = b[1] - (o[1] + o[3])
                hmax = max(o[3], b[3])
                if ox >= 0.5 * min(o[2], b[2]) and gap <= max(2, 0.35 * hmax) and max(o[2], b[2]) < 1.6 * min(o[2], b[2]) + 6:
                    x1, y1 = min(o[0], b[0]), min(o[1], b[1])
                    x2, y2 = max(o[0] + o[2], b[0] + b[2]), max(o[1] + o[3], b[1] + b[3])
                    if (y2 - y1) <= 4.5 * (x2 - x1):
                        o[:] = [x1, y1, x2 - x1, y2 - y1]
                        changed = True
                        break
            else:
                out.append(list(b))
        boxes = out
    return boxes
