"""Multi-object tracker adapter interface (SPEC 3.2 — MIT/Apache only in bundle)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.vision.detectors.base import Detection


@dataclass
class TrackedDetection:
    track_id: int
    det: Detection


class BaseTracker(ABC):
    name: str = "base"

    @abstractmethod
    def update(self, detections: list[Detection]) -> list[TrackedDetection]:
        """Update tracker with detections for the current frame."""

    @abstractmethod
    def reset(self) -> None:
        """Reset tracker state (e.g. on scene cut)."""
