"""ByteTrack tracker adapter via supervision (MIT license, SPEC 3.2)."""
from __future__ import annotations

import numpy as np
import supervision as sv

from app.vision.detectors.base import Detection
from app.vision.trackers.base import BaseTracker, TrackedDetection

CLS_TO_ID = {"player": 0, "goalkeeper": 1, "referee": 2, "ball": 3}
ID_TO_CLS = {v: k for k, v in CLS_TO_ID.items()}


class ByteTrackAdapter(BaseTracker):
    name = "bytetrack-supervision"

    def __init__(
        self,
        track_activation_threshold: float = 0.25,
        lost_track_buffer: int = 30,
        minimum_matching_threshold: float = 0.8,
        frame_rate: int = 10,
    ) -> None:
        self._kwargs = {
            "track_activation_threshold": track_activation_threshold,
            "lost_track_buffer": lost_track_buffer,
            "minimum_matching_threshold": minimum_matching_threshold,
            "frame_rate": frame_rate,
        }
        self._tracker = sv.ByteTrack(**self._kwargs)

    def reset(self) -> None:
        self._tracker = sv.ByteTrack(**self._kwargs)

    def update(self, detections: list[Detection]) -> list[TrackedDetection]:
        # Track non-ball detections with ByteTrack; ball is tracked by ball.py
        non_ball = [d for d in detections if d.cls != "ball"]
        if not non_ball:
            empty = sv.Detections.empty()
            self._tracker.update_with_detections(empty)
            return []

        xyxy = np.array([[d.x1, d.y1, d.x2, d.y2] for d in non_ball], dtype=np.float32)
        confs = np.array([d.conf for d in non_ball], dtype=np.float32)
        cids = np.array([CLS_TO_ID.get(d.cls, 0) for d in non_ball], dtype=int)

        sv_det = sv.Detections(xyxy=xyxy, confidence=confs, class_id=cids)
        tracked = self._tracker.update_with_detections(sv_det)

        out: list[TrackedDetection] = []
        if tracked.tracker_id is None:
            return out
        for i in range(len(tracked)):
            tid = int(tracked.tracker_id[i])
            x1, y1, x2, y2 = [float(v) for v in tracked.xyxy[i]]
            conf = float(tracked.confidence[i]) if tracked.confidence is not None else 0.5
            cid = int(tracked.class_id[i]) if tracked.class_id is not None else 0
            out.append(
                TrackedDetection(
                    track_id=tid,
                    det=Detection(x1=x1, y1=y1, x2=x2, y2=y2, conf=conf, cls=ID_TO_CLS.get(cid, "player")),
                )
            )
        return out
