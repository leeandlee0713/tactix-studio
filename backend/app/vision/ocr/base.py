"""Jersey number OCR adapter interface (SPEC 8.1.6)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass
class OCRReading:
    number: int
    confidence: float


class BaseJerseyOCR(ABC):
    name: str = "base"

    @abstractmethod
    def read_crop(self, torso_bgr: np.ndarray) -> OCRReading | None:
        """Return OCRReading(number 1..99, confidence 0..1) or None if unreadable."""
