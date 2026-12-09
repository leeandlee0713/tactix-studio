"""Image helpers for Stage 2: video-frame grabs, 2D minimaps and multi-cut strips for Claude to inspect."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

F_COL = (168, 214, 98)    # mint  #62d6a8 (BGR) = analysed team
O_COL = (143, 93, 255)    # pink  #ff5d8f (BGR) = opponent
BALL_COL = (255, 255, 255)
TILE_W = 480


class FrameGrabber:
    def __init__(self):
        self.caps: dict[str, cv2.VideoCapture] = {}

    def get(self, video: str, t: float):
        if not video or not Path(video).exists():
            return None
        cap = self.caps.get(video)
        if cap is None:
            cap = cv2.VideoCapture(video)
            self.caps[video] = cap
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, float(t)) * 1000)
        ok, fr = cap.read()
        return fr if ok else None

    def close(self):
        for c in self.caps.values():
            c.release()


def _pitch(w=TILE_W):
    h = int(w * 68 / 105) + 8
    img = np.full((h, w, 3), (52, 92, 46), np.uint8)
    for i in range(0, 10, 2):
        img[:, int(i * w / 10):int((i + 1) * w / 10)] = (48, 86, 42)

    def P(x, y):  # team frame 0..100
        return int(4 + x / 100 * (w - 8)), int(4 + y / 100 * (h - 8))

    c = (225, 225, 225)
    cv2.rectangle(img, P(0, 0), P(100, 100), c, 1)
    cv2.line(img, P(50, 0), P(50, 100), c, 1)
    cv2.circle(img, P(50, 50), int(9.15 / 105 * (w - 8)), c, 1)
    for x0, x1 in ((0, 16.5 / 1.05), (100, 100 - 16.5 / 1.05)):
        cv2.rectangle(img, P(min(x0, x1), 50 - 20.16 / 0.68), P(max(x0, x1), 50 + 20.16 / 0.68), c, 1)
    for x in (100 / 3, 200 / 3):
        cv2.line(img, P(x, 0), P(x, 100), (90, 130, 80), 1, cv2.LINE_AA)
    return img, P


def minimap(F, O, ball=None, fov=None, title: str = "", highlight=None, trail=None, w=TILE_W):
    """F/O: lists of (x, y) or (tid, x, y) in the team frame (analysed team attacks to the right)."""
    img, P = _pitch(w)
    if fov:
        pts = np.array([P(x, y) for x, y in fov], np.int32)
        if len(pts) >= 3:
            ov = img.copy()
            cv2.fillPoly(ov, [pts], (70, 120, 64))
            img = cv2.addWeighted(ov, 0.35, img, 0.65, 0)
    if trail is not None and len(trail) >= 2:
        cv2.polylines(img, [np.array([P(x, y) for x, y in trail], np.int32)], False, (0, 215, 255), 2, cv2.LINE_AA)
    for pts, col in ((O, O_COL), (F, F_COL)):
        for p in pts:
            tid = p[0] if len(p) == 3 else None
            x, y = p[-2], p[-1]
            cv2.circle(img, P(x, y), 6, col, -1, cv2.LINE_AA)
            cv2.circle(img, P(x, y), 6, (20, 20, 20), 1, cv2.LINE_AA)
            if highlight is not None and tid == highlight:
                cv2.circle(img, P(x, y), 11, (0, 215, 255), 2, cv2.LINE_AA)
    if ball is not None:
        cv2.circle(img, P(*ball), 4, BALL_COL, -1, cv2.LINE_AA)
        cv2.circle(img, P(*ball), 4, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.arrowedLine(img, (w - 70, img.shape[0] - 12), (w - 14, img.shape[0] - 12), (255, 255, 255), 2, tipLength=0.3)
    if title:
        _label(img, title, (6, 16), 0.45)
    return img


def _label(img, text, org, scale=0.5):
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 1, cv2.LINE_AA)


def video_tile(frame, caption="", boxes=None, w=TILE_W, aspect=(16, 9)):
    if frame is None:
        h = int(w * aspect[1] / aspect[0])
        img = np.full((h, w, 3), 40, np.uint8)
        _label(img, "(no video frame)", (10, h // 2), 0.6)
    else:
        if boxes:
            frame = frame.copy()
            for (x1, y1, x2, y2), col in boxes:
                cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), col, 2)
        img = cv2.resize(frame, (w, int(w * frame.shape[0] / frame.shape[1])), interpolation=cv2.INTER_AREA)
    if caption:
        _label(img, caption, (8, 20), 0.55)
    return img


def compose(columns: list[list[np.ndarray]], header: str = "") -> np.ndarray:
    """columns[i] = [tile_top, tile_bottom, ...] stacked vertically, columns side by side."""
    cols = []
    hmax = 0
    for col in columns:
        wmax = max(t.shape[1] for t in col)
        col = [cv2.copyMakeBorder(t, 0, 0, 0, wmax - t.shape[1], cv2.BORDER_CONSTANT, value=(20, 20, 20)) for t in col]
        c = np.vstack(col)
        cols.append(c)
        hmax = max(hmax, c.shape[0])
    cols = [cv2.copyMakeBorder(c, 0, hmax - c.shape[0], 0, 4, cv2.BORDER_CONSTANT, value=(20, 20, 20)) for c in cols]
    img = np.hstack(cols)
    if header:
        bar = np.full((30, img.shape[1], 3), 24, np.uint8)
        _label(bar, header, (8, 21), 0.6)
        img = np.vstack([bar, img])
    return img


def tile_crops(paths: list[Path], caption: str, h=200) -> np.ndarray | None:
    tiles = []
    for p in paths:
        im = cv2.imread(str(p))
        if im is None:
            continue
        tiles.append(cv2.resize(im, (int(h * im.shape[1] / im.shape[0]), h), interpolation=cv2.INTER_CUBIC))
    if not tiles:
        return None
    img = np.hstack([cv2.copyMakeBorder(t, 0, 0, 0, 4, cv2.BORDER_CONSTANT, value=(20, 20, 20)) for t in tiles])
    bar = np.full((28, img.shape[1], 3), 24, np.uint8)
    _label(bar, caption, (6, 20), 0.55)
    return np.vstack([bar, img])


def save(path: Path, img) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return path.name
