"""RT-DETR ONNX Runtime detector adapter (Apache-2.0, non-ultralytics, SPEC 3.2)."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from app.vision.detectors.base import BaseDetector, Detection

CLASS_NAMES = {0: "player", 1: "goalkeeper", 2: "referee", 3: "ball"}


LINE_MIN_SPAN = 24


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
        # open first: scattered green specks in a crowd must not bridge the stands into the turf
        turf_open = cv2.morphologyEx(green, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
        turf_closed = cv2.morphologyEx(turf_open, cv2.MORPH_CLOSE, k_close)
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
        R = 3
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
        # Foreground = differs from the local turf colour (median background keeps mowing stripes and
        # shade). Unlike "not green" this keeps legs, socks and dark kits, so a box covers the whole
        # player down to the feet, which the camera model needs for scale and position.
        bg = cv2.medianBlur(work, 31)
        d = cv2.cvtColor(work, cv2.COLOR_BGR2Lab).astype(np.float32) - cv2.cvtColor(bg, cv2.COLOR_BGR2Lab).astype(np.float32)
        # colour change, or a strong lightness change (white kit, dark shorts); a shadow on the turf only
        # darkens it a little, so it stays background
        d_ab = np.sqrt(d[..., 1] ** 2 + d[..., 2] ** 2)
        # Saturated turf hue (lit or in shadow) is never a player: this keeps the shadow off the feet, so
        # the box bottom is the contact point and its height is the body height.
        turf_hue = (hsv[..., 0] >= 35) & (hsv[..., 0] <= 85) & (hsv[..., 1] >= 110) & (d_ab < 25.0)
        differs = (((d_ab > 10.0) | (np.abs(d[..., 0]) > 38.0)) & ~turf_hue).astype(np.uint8) * 255
        # only things standing on turf: the local background must be grass (drops score bugs, crowd)
        bg_green = cv2.inRange(cv2.cvtColor(bg, cv2.COLOR_BGR2HSV), np.array([25, 25, 25]), np.array([95, 255, 255]))
        fg = cv2.bitwise_and(cv2.bitwise_and(differs, bg_green), pitch_mask)
        # the soft edges of a marking are left over as thin strands that glue players to the line:
        # widen the removed stroke by a pixel and cut strands narrower than 3 px
        # A marking is long; the white shirt or socks of a small, distant player is a short patch that
        # passes the same "white with turf on both sides" test. Keep only long strokes.
        # Dashes of an aliased diagonal line are joined first so they count as one long stroke.
        joined = cv2.dilate(line_like, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
        n_l, lab_l, st_l, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
        if n_l > 1:
            span = np.maximum(st_l[:, cv2.CC_STAT_WIDTH], st_l[:, cv2.CC_STAT_HEIGHT])
            keep = span >= LINE_MIN_SPAN
            keep[0] = False
            line_like = cv2.bitwise_and(line_like, keep[lab_l].astype(np.uint8) * 255)
        line_like = cv2.dilate(line_like, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
        fg = cv2.bitwise_and(fg, cv2.bitwise_not(line_like))
        fg = cv2.bitwise_and(
            cv2.morphologyEx(fg, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 1))),
            cv2.morphologyEx(fg, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 3))),
        )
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
            # a player stands on turf: the strip under the feet is grass (crowd and stands are not)
            if y + bh + 1 < h_img:
                below = green[y + bh + 1 : min(h_img, y + bh + 4), x : x + bw]
                if below.size and float(np.count_nonzero(below)) / below.size < 0.3:
                    continue
            # Upright player silhouette on wide-angle tactical footage
            # a player fills a good part of the box; a piece of pitch line does not
            fill = float(np.count_nonzero(fg[y : y + bh, x : x + bw])) / float(area)
            # a shadow on the turf is just darker grass: no colour of its own
            m = fg[y : y + bh, x : x + bw] > 0
            # an all-white compact blob is the ball (its seam can split it into two upright halves),
            # not a player: a player in a white kit still shows skin, shorts, socks or boots
            if m.any() and float((white_lines[y : y + bh, x : x + bw] > 0)[m].mean()) > 0.7 and bh <= 16:
                continue
            if m.any() and float(d_ab[y : y + bh, x : x + bw][m].mean()) < 9.0 and float(d[y : y + bh, x : x + bw, 0][m].mean()) < -15.0:
                continue
            if 8 <= bh <= 90 and 0.45 <= aspect < 0.95 and fill >= 0.28 and bw >= 10:
                # two players side by side: split at the emptiest column near the middle
                cols = np.count_nonzero(fg[y : y + bh, x : x + bw], axis=0)
                lo, hi = int(bw * 0.3), max(int(bw * 0.3) + 1, int(bw * 0.7))
                cut = lo + int(np.argmin(cols[lo:hi]))
                for sx0, sx1 in ((x, x + cut), (x + cut, x + bw)):
                    sub = fg[y : y + bh, sx0:sx1]
                    rows = np.nonzero(sub.any(axis=1))[0]
                    cs = np.nonzero(sub.any(axis=0))[0]
                    if len(rows) < 8 or len(cs) < 3 or len(rows) < 1.2 * len(cs):
                        continue
                    dets.append(
                        Detection(
                            float((sx0 + cs[0]) * inv_s),
                            float((y + rows[0]) * inv_s),
                            float((sx0 + cs[-1] + 1) * inv_s),
                            float((y + rows[-1] + 1) * inv_s),
                            0.6,
                            "player",
                        )
                    )
                continue
            if 8 <= bh <= 90 and 3 <= bw <= 45 and 0.95 <= aspect <= 4.5 and fill >= 0.28:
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

        # A compact blob much shorter than the players around it is the ball (or a boot), not a player.
        hs = [d.y2 - d.y1 for d in dets]
        if len(hs) >= 5:
            med_h = float(np.median(hs))
            dets = [d for d in dets if not ((d.y2 - d.y1) < 0.55 * med_h and (d.y2 - d.y1) < 1.7 * (d.x2 - d.x1))]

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
            # white shorts, socks or a white shirt are not the ball: drop candidates on a player's body
            # above the feet (a ball at the feet sits in the lowest quarter of the box)
            cx, cy = (x + bw / 2.0) * inv_s, (y + bh / 2.0) * inv_s
            on_body = any(
                p.x1 - 1 <= cx <= p.x2 + 1 and p.y1 - 1 <= cy <= p.y2 - 0.25 * (p.y2 - p.y1)
                for p in dets
                if p.cls == "player"
            )
            if on_body:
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
