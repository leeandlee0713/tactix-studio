"""Detector adapter interface (SPEC 3.2 & 8.1.3 — zero AGPL)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass
class Detection:
    x1: float
    y1: float
    x2: float
    y2: float
    conf: float
    cls: str  # 'player' | 'goalkeeper' | 'referee' | 'ball'

    @property
    def bottom_center(self) -> tuple[float, float]:
        return ((self.x1 + self.x2) * 0.5, self.y2)

    @property
    def center(self) -> tuple[float, float]:
        return ((self.x1 + self.x2) * 0.5, (self.y1 + self.y2) * 0.5)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)


class BaseDetector(ABC):
    name: str = "base"

    @abstractmethod
    def detect(self, bgr_frame: np.ndarray) -> list[Detection]:
        """Detect players, goalkeepers, referees, and ball in a BGR image."""
