"""Local-first person detection and timestamp-aware multi-object tracking.

Tracking IDs are temporary scene/stream track handles, not biometric identities.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class BoundingBox:
    """Pixel-space XYXY bounding box."""

    x1: float
    y1: float
    x2: float
    y2: float

    def __post_init__(self) -> None:
        values = (self.x1, self.y1, self.x2, self.y2)
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in values):
            raise ValueError("Bounding-box coordinates must be finite")
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("Bounding box must have positive width and height")

    @property
    def area(self) -> float:
        return (self.x2 - self.x1) * (self.y2 - self.y1)


@dataclass(frozen=True, slots=True)
class PersonDetection:
    """A person-class detection from a local or customer-selected detector."""

    bbox: BoundingBox
    confidence: float
    class_id: int = 0

    def __post_init__(self) -> None:
        if isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float)) or not math.isfinite(self.confidence):
            raise ValueError("Detection confidence must be finite")
        if not 0 <= self.confidence <= 1:
            raise ValueError("Detection confidence must be between 0 and 1")
        if self.class_id != 0:
            raise ValueError("Only the person class (class_id=0) is supported")


class TrackLifecycle(str, Enum):
    TENTATIVE = "tentative"
    CONFIRMED = "confirmed"
    LOST = "lost"


@dataclass(frozen=True, slots=True)
class PersonTrack:
    track_id: int
    bbox: BoundingBox
    confidence: float
    pts_ns: int
    age: int
    hits: int
    missed_frames: int
    lifecycle: TrackLifecycle

    @property
    def confirmed(self) -> bool:
        return self.lifecycle == TrackLifecycle.CONFIRMED


class PersonDetector(Protocol):
    def detect(self, frame: Any) -> Sequence[PersonDetection]:
        """Return person detections in pixel coordinates."""


class PersonTracker(Protocol):
    def update(
        self, detections: Sequence[PersonDetection], pts_ns: int
    ) -> list[PersonTrack]:
        """Associate detections with tracks using source presentation timestamps."""


def intersection_over_union(a: BoundingBox, b: BoundingBox) -> float:
    x1, y1 = max(a.x1, b.x1), max(a.y1, b.y1)
    x2, y2 = min(a.x2, b.x2), min(a.y2, b.y2)
    width, height = max(0.0, x2 - x1), max(0.0, y2 - y1)
    intersection = width * height
    union = a.area + b.area - intersection
    return intersection / union if union > 0 else 0.0


@dataclass(slots=True)
class _TrackState:
    track_id: int
    bbox: BoundingBox
    confidence: float
    first_pts_ns: int
    last_pts_ns: int
    age: int = 1
    hits: int = 1
    missed_frames: int = 0
    lifecycle: TrackLifecycle = TrackLifecycle.TENTATIVE


class IoUTracker:
    """Small dependency-free tracker with high/low confidence association.

    This is a deterministic fallback, not a claim of full ByteTrack/BoT-SORT
    equivalence. Use UltralyticsPersonTracker for those production backends.
    """

    def __init__(
        self,
        *,
        high_confidence: float = 0.5,
        low_confidence: float = 0.1,
        match_iou: float = 0.3,
        min_hits: int = 2,
        max_age_seconds: float = 1.0,
    ) -> None:
        if not 0 <= low_confidence <= high_confidence <= 1:
            raise ValueError("Confidence thresholds must satisfy 0 <= low <= high <= 1")
        if not 0 < match_iou <= 1 or min_hits < 1 or max_age_seconds <= 0:
            raise ValueError("Invalid tracker configuration")
        self.high_confidence = high_confidence
        self.low_confidence = low_confidence
        self.match_iou = match_iou
        self.min_hits = min_hits
        self.max_age_ns = int(max_age_seconds * 1_000_000_000)
        self._tracks: dict[int, _TrackState] = {}
        self._next_id = 1
        self._last_pts_ns: int | None = None

    def reset(self) -> None:
        self._tracks.clear()
        self._next_id = 1
        self._last_pts_ns = None

    def update(
        self, detections: Sequence[PersonDetection], pts_ns: int
    ) -> list[PersonTrack]:
        if isinstance(pts_ns, bool) or not isinstance(pts_ns, int) or pts_ns < 0:
            raise ValueError("pts_ns must be a non-negative integer")
        if self._last_pts_ns is not None and pts_ns < self._last_pts_ns:
            raise ValueError("Presentation timestamps must not move backwards")
        self._last_pts_ns = pts_ns

        valid = [d for d in detections if d.class_id == 0 and d.confidence >= self.low_confidence]
        high = [d for d in valid if d.confidence >= self.high_confidence]
        low = [d for d in valid if d.confidence < self.high_confidence]
        unmatched_tracks = set(self._tracks)

        def associate(candidates: Sequence[PersonDetection]) -> set[int]:
            matched: set[int] = set()
            pairs = sorted(
                (
                    (intersection_over_union(self._tracks[tid].bbox, det.bbox), tid, idx)
                    for tid in unmatched_tracks
                    for idx, det in enumerate(candidates)
                    if idx not in matched
                ),
                reverse=True,
            )
            for overlap, tid, idx in pairs:
                if overlap < self.match_iou or tid not in unmatched_tracks or idx in matched:
                    continue
                det = candidates[idx]
                state = self._tracks[tid]
                state.bbox = det.bbox
                state.confidence = det.confidence
                state.last_pts_ns = pts_ns
                state.age += 1
                state.hits += 1
                state.missed_frames = 0
                state.lifecycle = (
                    TrackLifecycle.CONFIRMED
                    if state.hits >= self.min_hits else TrackLifecycle.TENTATIVE
                )
                unmatched_tracks.remove(tid)
                matched.add(idx)
            return matched

        matched_high = associate(high)
        associate(low)

        for idx, det in enumerate(high):
            if idx in matched_high:
                continue
            tid = self._next_id
            self._next_id += 1
            self._tracks[tid] = _TrackState(
                track_id=tid, bbox=det.bbox, confidence=det.confidence,
                first_pts_ns=pts_ns, last_pts_ns=pts_ns,
                lifecycle=TrackLifecycle.CONFIRMED if self.min_hits == 1 else TrackLifecycle.TENTATIVE,
            )

        expired: list[int] = []
        for tid in unmatched_tracks:
            state = self._tracks[tid]
            state.age += 1
            state.missed_frames += 1
            state.lifecycle = TrackLifecycle.LOST
            if pts_ns - state.last_pts_ns > self.max_age_ns:
                expired.append(tid)
        for tid in expired:
            del self._tracks[tid]

        return [
            PersonTrack(
                track_id=s.track_id, bbox=s.bbox, confidence=s.confidence,
                pts_ns=pts_ns, age=s.age, hits=s.hits,
                missed_frames=s.missed_frames, lifecycle=s.lifecycle,
            )
            for s in sorted(self._tracks.values(), key=lambda item: item.track_id)
        ]


class UltralyticsPersonTracker:
    """Optional local YOLO tracker using BoT-SORT or ByteTrack.

    The model weights path is supplied by the application. No model is downloaded
    implicitly and no footage or credentials are sent to a hosted service.
    """

    def __init__(
        self,
        weights_path: str,
        *,
        tracker: str = "botsort",
        confidence: float = 0.25,
        iou: float = 0.5,
        device: str | None = None,
    ) -> None:
        from pathlib import Path

        if tracker not in {"botsort", "bytetrack"}:
            raise ValueError("tracker must be 'botsort' or 'bytetrack'")
        if not weights_path or not Path(weights_path).is_file():
            raise ValueError("weights_path must point to an existing local model file")
        if not 0 <= confidence <= 1 or not 0 < iou <= 1:
            raise ValueError("Invalid YOLO confidence or IoU threshold")
        try:
            from ultralytics import YOLO
        except ImportError as exc:
            raise RuntimeError(
                "Install the optional 'vision-yolo' dependencies to use YOLO tracking"
            ) from exc
        self._model = YOLO(weights_path)
        self.tracker = tracker
        self.confidence = confidence
        self.iou = iou
        self.device = device
        self._last_pts_ns: int | None = None

    def reset(self) -> None:
        predictor = getattr(self._model, "predictor", None)
        trackers = getattr(predictor, "trackers", None)
        if trackers:
            for tracker in trackers:
                reset = getattr(tracker, "reset", None)
                if callable(reset):
                    reset()
        self._last_pts_ns = None

    def update_frame(self, frame: Any, pts_ns: int) -> list[PersonTrack]:
        if isinstance(pts_ns, bool) or not isinstance(pts_ns, int) or pts_ns < 0:
            raise ValueError("pts_ns must be a non-negative integer")
        if self._last_pts_ns is not None and pts_ns < self._last_pts_ns:
            raise ValueError("Presentation timestamps must not move backwards")
        self._last_pts_ns = pts_ns
        results = self._model.track(
            source=frame, persist=True, tracker=f"{self.tracker}.yaml",
            classes=[0], conf=self.confidence, iou=self.iou,
            device=self.device, verbose=False,
        )
        output: list[PersonTrack] = []
        for result in results or []:
            boxes = getattr(result, "boxes", None)
            if boxes is None:
                continue
            xyxy = getattr(boxes, "xyxy", None)
            confs = getattr(boxes, "conf", None)
            ids = getattr(boxes, "id", None)
            if xyxy is None or confs is None or ids is None:
                continue
            coords = xyxy.cpu().tolist()
            scores = confs.cpu().tolist()
            track_ids = ids.int().cpu().tolist()
            for raw_box, score, track_id in zip(coords, scores, track_ids):
                if len(raw_box) != 4 or not math.isfinite(float(score)):
                    continue
                bbox = BoundingBox(*(float(v) for v in raw_box))
                output.append(PersonTrack(
                    track_id=int(track_id), bbox=bbox, confidence=float(score),
                    pts_ns=pts_ns, age=1, hits=1, missed_frames=0,
                    lifecycle=TrackLifecycle.CONFIRMED,
                ))
        return output


class PersonTrackingPipeline:
    """Connect a frame detector and tracker without owning stream lifecycle."""

    def __init__(self, detector: PersonDetector, tracker: PersonTracker) -> None:
        self.detector = detector
        self.tracker = tracker

    def process(self, frame: Any, pts_ns: int) -> list[PersonTrack]:
        detections = self.detector.detect(frame)
        if not isinstance(detections, Sequence):
            raise TypeError("PersonDetector.detect must return a sequence")
        return self.tracker.update(detections, pts_ns)
