"""PARSeq ONNX adapter + sharpness/size gate & track-level weighted voting (SPEC 8.1.6)."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from app.vision.ocr.base import BaseJerseyOCR, OCRReading


def laplacian_sharpness(img_bgr: np.ndarray) -> float:
    if img_bgr.size == 0:
        return 0.0
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


class ParseqJerseyOCR(BaseJerseyOCR):
    """
    Apache-2.0 PARSeq ONNX jersey OCR adapter.
    Filters crops by bbox height >= 80px and Laplacian variance sharpness >= threshold.
    """

    name = "parseq-onnx"

    def __init__(
        self,
        model_path: Path | None = None,
        min_box_height: float = 80.0,
        min_sharpness: float = 40.0,
        min_conf: float = 0.5,
    ) -> None:
        self.model_path = model_path
        self.min_box_height = min_box_height
        self.min_sharpness = min_sharpness
        self.min_conf = min_conf
        self.session = None
        if model_path and Path(model_path).exists():
            import onnxruntime as ort

            self.session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])

    def is_eligible(self, bbox_height: float, torso_bgr: np.ndarray) -> bool:
        if bbox_height < self.min_box_height or torso_bgr.size == 0:
            return False
        return laplacian_sharpness(torso_bgr) >= self.min_sharpness

    def read_crop(self, torso_bgr: np.ndarray) -> OCRReading | None:
        if self.session is None or torso_bgr.size == 0:
            return None
        img = cv2.resize(torso_bgr, (128, 32))
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        blob = ((rgb - 0.5) / 0.5).transpose(2, 0, 1)[None, ...]
        inp = self.session.get_inputs()[0].name
        logits = self.session.run(None, {inp: blob})[0][0]
        probs = np.exp(logits - np.max(logits, axis=-1, keepdims=True))
        probs /= np.sum(probs, axis=-1, keepdims=True)
        # PARSeq standard vocab: 0=EOS, 1..10='0'..'9'
        chars = []
        confs = []
        for step in probs:
            idx = int(np.argmax(step))
            if idx == 0:
                break
            if 1 <= idx <= 10:
                chars.append(str(idx - 1))
                confs.append(float(step[idx]))
        if not chars:
            return None
        num = int("".join(chars[:2]))
        conf = float(np.mean(confs))
        if not (1 <= num <= 99) or conf < self.min_conf:
            return None
        return OCRReading(number=num, confidence=round(conf, 4))


class TrackJerseyVoter:
    """
    Confidence-weighted voting per track_id with duplicate-number conflict resolution (SPEC 8.1.6).
    """

    def __init__(self, min_vote_conf: float = 0.5) -> None:
        self.min_vote_conf = min_vote_conf
        self._votes: dict[tuple[str, int], dict[int, float]] = defaultdict(lambda: defaultdict(float))
        self._counts: dict[tuple[str, int], dict[int, int]] = defaultdict(lambda: defaultdict(int))

    def add_observation(self, team: str, track_id: int, reading: OCRReading) -> None:
        if reading.confidence < self.min_vote_conf:
            return
        key = (team, int(track_id))
        self._votes[key][reading.number] += float(reading.confidence)
        self._counts[key][reading.number] += 1

    def resolve_all(self) -> dict[tuple[str, int], tuple[int, float]]:
        """
        Return {(team, track_id): (jersey_num, avg_conf)}.
        If two tracks on the same team claim the same number, hold (drop) the lower-score one.
        """
        best_per_track: dict[tuple[str, int], tuple[int, float, float]] = {}
        for key, num_scores in self._votes.items():
            if not num_scores:
                continue
            best_num, total_w = max(num_scores.items(), key=lambda kv: kv[1])
            cnt = self._counts[key][best_num]
            avg_c = min(1.0, total_w / max(1, cnt))
            best_per_track[key] = (best_num, avg_c, total_w)

        # Conflict check within same team
        by_team_num: dict[tuple[str, int], list[tuple[tuple[str, int], float, float]]] = defaultdict(list)
        for key, (num, avg_c, total_w) in best_per_track.items():
            by_team_num[(key[0], num)].append((key, avg_c, total_w))

        resolved: dict[tuple[str, int], tuple[int, float]] = {}
        for (team, num), cands in by_team_num.items():
            cands.sort(key=lambda item: item[2], reverse=True)
            winner_key, winner_conf, _ = cands[0]
            resolved[winner_key] = (num, round(winner_conf, 4))
        return resolved
