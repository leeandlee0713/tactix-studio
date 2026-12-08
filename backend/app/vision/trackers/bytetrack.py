"""ByteTrack two-stage IoU + velocity tracker adapter (MIT/BSD, SPEC 3.2)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from app.vision.detectors.base import Detection
from app.vision.trackers.base import BaseTracker, TrackedDetection


@dataclass
class _TrackState:
    track_id: int
    box: np.ndarray  # [x1, y1, x2, y2]
    vel: np.ndarray  # [dx, dy] per frame
    cls: str
    conf: float
    lost_frames: int = 0

    def predicted_box(self) -> np.ndarray:
        b = self.box.copy()
        b[0] += self.vel[0]
        b[2] += self.vel[0]
        b[1] += self.vel[1]
        b[3] += self.vel[1]
        return b


def _iou_matrix(boxes_a: np.ndarray, boxes_b: np.ndarray) -> np.ndarray:
    """Compute (M, N) pairwise IoU matrix."""
    if len(boxes_a) == 0 or len(boxes_b) == 0:
        return np.zeros((len(boxes_a), len(boxes_b)), dtype=np.float64)
    x1 = np.maximum(boxes_a[:, None, 0], boxes_b[None, :, 0])
    y1 = np.maximum(boxes_a[:, None, 1], boxes_b[None, :, 1])
    x2 = np.minimum(boxes_a[:, None, 2], boxes_b[None, :, 2])
    y2 = np.minimum(boxes_a[:, None, 3], boxes_b[None, :, 3])
    inter = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    area_a = np.maximum(0.0, boxes_a[:, 2] - boxes_a[:, 0]) * np.maximum(0.0, boxes_a[:, 3] - boxes_a[:, 1])
    area_b = np.maximum(0.0, boxes_b[:, 2] - boxes_b[:, 0]) * np.maximum(0.0, boxes_b[:, 3] - boxes_b[:, 1])
    union = area_a[:, None] + area_b[None, :] - inter
    return np.where(union > 1e-6, inter / union, 0.0)


class ByteTrackAdapter(BaseTracker):
    """
    Self-contained two-stage ByteTrack tracker (high-conf + low-conf association with
    constant-velocity prediction and Hungarian matching). Works regardless of supervision version.
    """

    name = "bytetrack"

    def __init__(
        self,
        track_activation_threshold: float = 0.25,
        lost_track_buffer: int = 30,
        minimum_matching_threshold: float = 0.8,
        frame_rate: int = 10,
    ) -> None:
        self.high_thresh = float(track_activation_threshold)
        self.low_thresh = 0.10
        self.lost_buffer = int(lost_track_buffer)
        self.max_cost = float(minimum_matching_threshold)
        self.frame_rate = int(frame_rate)
        self._tracks: list[_TrackState] = []
        self._next_id = 1

    def reset(self) -> None:
        self._tracks.clear()
        self._next_id = 1

    def _associate(
        self,
        tracks: list[_TrackState],
        dets: list[Detection],
        max_cost: float,
    ) -> tuple[list[tuple[int, int]], list[int], list[int]]:
        if not tracks or not dets:
            return [], list(range(len(tracks))), list(range(len(dets)))

        t_boxes = np.array([tr.predicted_box() for tr in tracks], dtype=np.float64)
        d_boxes = np.array([[d.x1, d.y1, d.x2, d.y2] for d in dets], dtype=np.float64)
        iou = _iou_matrix(t_boxes, d_boxes)

        # Combine IoU distance with normalized center distance for small/fast-moving players
        t_cx = (t_boxes[:, 0] + t_boxes[:, 2]) * 0.5
        t_cy = (t_boxes[:, 1] + t_boxes[:, 3]) * 0.5
        d_cx = (d_boxes[:, 0] + d_boxes[:, 2]) * 0.5
        d_cy = (d_boxes[:, 1] + d_boxes[:, 3]) * 0.5
        t_h = np.maximum(15.0, t_boxes[:, 3] - t_boxes[:, 1])
        dist = np.hypot(t_cx[:, None] - d_cx[None, :], t_cy[:, None] - d_cy[None, :]) / (t_h[:, None] * 2.5)
        cost = np.minimum(1.0 - iou, np.minimum(1.0, dist * 0.85))

        row_ind, col_ind = linear_sum_assignment(cost)
        matches: list[tuple[int, int]] = []
        matched_t: set[int] = set()
        matched_d: set[int] = set()
        for r, c in zip(row_ind, col_ind):
            if cost[r, c] <= max_cost:
                matches.append((int(r), int(c)))
                matched_t.add(int(r))
                matched_d.add(int(c))
        unmatched_t = [i for i in range(len(tracks)) if i not in matched_t]
        unmatched_d = [j for j in range(len(dets)) if j not in matched_d]
        return matches, unmatched_t, unmatched_d

    def update(self, detections: list[Detection]) -> list[TrackedDetection]:
        non_ball = [d for d in detections if d.cls != "ball"]
        high_dets = [d for d in non_ball if d.conf >= self.high_thresh]
        low_dets = [d for d in non_ball if self.low_thresh <= d.conf < self.high_thresh]

        # Stage 1: match high-confidence detections to all tracks
        matches1, unm_t1, unm_d1 = self._associate(self._tracks, high_dets, self.max_cost)
        matched_track_indices: set[int] = set()
        out: list[TrackedDetection] = []

        def _apply_match(tr: _TrackState, det: Detection) -> None:
            new_box = np.array([det.x1, det.y1, det.x2, det.y2], dtype=np.float64)
            old_c = np.array([(tr.box[0] + tr.box[2]) * 0.5, (tr.box[1] + tr.box[3]) * 0.5])
            new_c = np.array([(new_box[0] + new_box[2]) * 0.5, (new_box[1] + new_box[3]) * 0.5])
            tr.vel = 0.6 * tr.vel + 0.4 * (new_c - old_c)
            tr.box = new_box
            tr.conf = det.conf
            tr.cls = det.cls
            tr.lost_frames = 0
            out.append(TrackedDetection(track_id=tr.track_id, det=det))

        for ti, di in matches1:
            _apply_match(self._tracks[ti], high_dets[di])
            matched_track_indices.add(ti)

        # Stage 2: match low-confidence detections to remaining active tracks
        rem_tracks = [self._tracks[i] for i in unm_t1 if self._tracks[i].lost_frames == 0]
        rem_indices = [i for i in unm_t1 if self._tracks[i].lost_frames == 0]
        matches2, _, _ = self._associate(rem_tracks, low_dets, 0.75)
        for local_ti, di in matches2:
            global_ti = rem_indices[local_ti]
            _apply_match(self._tracks[global_ti], low_dets[di])
            matched_track_indices.add(global_ti)

        # Age unmatched tracks & prune expired
        kept_tracks: list[_TrackState] = []
        for idx, tr in enumerate(self._tracks):
            if idx not in matched_track_indices:
                tr.lost_frames += 1
                tr.box = tr.predicted_box()
                tr.vel *= 0.85
            if tr.lost_frames <= self.lost_buffer:
                kept_tracks.append(tr)

        # Spawn new tracks for unmatched high-confidence detections
        for di in unm_d1:
            det = high_dets[di]
            tid = self._next_id
            self._next_id += 1
            tr = _TrackState(
                track_id=tid,
                box=np.array([det.x1, det.y1, det.x2, det.y2], dtype=np.float64),
                vel=np.zeros(2, dtype=np.float64),
                cls=det.cls,
                conf=det.conf,
            )
            kept_tracks.append(tr)
            out.append(TrackedDetection(track_id=tid, det=det))

        self._tracks = kept_tracks
        return out
