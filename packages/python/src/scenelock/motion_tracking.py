"""Motion-aware track continuity and short-term occlusion recovery.

This module maintains temporary scene-local track handles. It does not perform
face recognition, biometric matching, or cross-camera identity resolution.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from .tracking import BoundingBox, PersonDetection, PersonTrack, TrackLifecycle


@dataclass(slots=True)
class _MotionState:
    track_id: int
    bbox: BoundingBox
    confidence: float
    first_pts_ns: int
    last_observed_pts_ns: int
    last_update_pts_ns: int
    age: int = 1
    hits: int = 1
    missed_frames: int = 0
    lifecycle: TrackLifecycle = TrackLifecycle.TENTATIVE
    velocity_x: float = 0.0
    velocity_y: float = 0.0
    velocity_w: float = 0.0
    velocity_h: float = 0.0


def _center_size(box: BoundingBox) -> tuple[float, float, float, float]:
    return (
        (box.x1 + box.x2) / 2,
        (box.y1 + box.y2) / 2,
        box.x2 - box.x1,
        box.y2 - box.y1,
    )


def _box_from_center_size(cx: float, cy: float, width: float, height: float) -> BoundingBox:
    width, height = max(1.0, width), max(1.0, height)
    return BoundingBox(cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2)


def _iou(a: BoundingBox, b: BoundingBox) -> float:
    x1, y1 = max(a.x1, b.x1), max(a.y1, b.y1)
    x2, y2 = min(a.x2, b.x2), min(a.y2, b.y2)
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = a.area + b.area - intersection
    return intersection / union if union else 0.0


def _predicted(state: _MotionState, pts_ns: int) -> BoundingBox:
    dt = max(0.0, (pts_ns - state.last_observed_pts_ns) / 1_000_000_000)
    cx, cy, width, height = _center_size(state.bbox)
    return _box_from_center_size(
        cx + state.velocity_x * dt,
        cy + state.velocity_y * dt,
        width + state.velocity_w * dt,
        height + state.velocity_h * dt,
    )


class MotionAwareTracker:
    """Constant-velocity tracker with lost-track reactivation.

    Association combines predicted-box IoU and normalized center distance.
    Velocity is smoothed from observed displacement over source PTS, so dropped
    or variably sampled frames do not distort the motion estimate.
    """

    def __init__(
        self,
        *,
        min_hits: int = 2,
        max_age_seconds: float = 1.5,
        max_center_distance: float = 1.25,
        min_iou: float = 0.01,
        min_confidence: float = 0.1,
        velocity_smoothing: float = 0.65,
    ) -> None:
        numeric = (
            max_age_seconds,
            max_center_distance,
            min_iou,
            min_confidence,
            velocity_smoothing,
        )
        if (
            isinstance(min_hits, bool)
            or not isinstance(min_hits, int)
            or min_hits < 1
            or not all(
                isinstance(value, (int, float)) and math.isfinite(value)
                for value in numeric
            )
            or max_age_seconds <= 0
        ):
            raise ValueError("Invalid track lifecycle configuration")
        if max_center_distance <= 0 or not 0 <= min_iou <= 1:
            raise ValueError("Invalid motion association thresholds")
        if not 0 <= min_confidence <= 1 or not 0 <= velocity_smoothing < 1:
            raise ValueError("Invalid confidence or velocity smoothing")
        self.min_hits = min_hits
        self.max_age_ns = int(max_age_seconds * 1_000_000_000)
        self.max_center_distance = max_center_distance
        self.min_iou = min_iou
        self.min_confidence = min_confidence
        self.velocity_smoothing = velocity_smoothing
        self._tracks: dict[int, _MotionState] = {}
        self._next_id = 1
        self._last_pts_ns: int | None = None

    def reset(self) -> None:
        """Start a new stream epoch and clear all temporary track handles."""
        self._tracks.clear()
        self._next_id = 1
        self._last_pts_ns = None

    def _association_cost(
        self, state: _MotionState, detection: PersonDetection, pts_ns: int
    ) -> float | None:
        predicted = _predicted(state, pts_ns)
        pcx, pcy, pw, ph = _center_size(predicted)
        dcx, dcy, _, _ = _center_size(detection.bbox)
        diagonal = max(1.0, math.hypot(pw, ph))
        distance = math.hypot(dcx - pcx, dcy - pcy) / diagonal
        overlap = _iou(predicted, detection.bbox)
        if distance > self.max_center_distance and overlap < self.min_iou:
            return None
        normalized_distance = min(1.0, distance / self.max_center_distance)
        return 0.6 * (1.0 - overlap) + 0.4 * normalized_distance

    def _observe(self, state: _MotionState, detection: PersonDetection, pts_ns: int) -> None:
        old_cx, old_cy, old_w, old_h = _center_size(state.bbox)
        new_cx, new_cy, new_w, new_h = _center_size(detection.bbox)
        dt = (pts_ns - state.last_observed_pts_ns) / 1_000_000_000
        if dt > 0:
            alpha = self.velocity_smoothing
            measured = (
                (new_cx - old_cx) / dt,
                (new_cy - old_cy) / dt,
                (new_w - old_w) / dt,
                (new_h - old_h) / dt,
            )
            state.velocity_x = alpha * state.velocity_x + (1 - alpha) * measured[0]
            state.velocity_y = alpha * state.velocity_y + (1 - alpha) * measured[1]
            state.velocity_w = alpha * state.velocity_w + (1 - alpha) * measured[2]
            state.velocity_h = alpha * state.velocity_h + (1 - alpha) * measured[3]
        state.bbox = detection.bbox
        state.confidence = detection.confidence
        state.last_observed_pts_ns = pts_ns
        state.last_update_pts_ns = pts_ns
        state.age += 1
        state.hits += 1
        state.missed_frames = 0
        state.lifecycle = (
            TrackLifecycle.CONFIRMED
            if state.hits >= self.min_hits else TrackLifecycle.TENTATIVE
        )

    def update(
        self, detections: Sequence[PersonDetection], pts_ns: int
    ) -> list[PersonTrack]:
        if isinstance(pts_ns, bool) or not isinstance(pts_ns, int) or pts_ns < 0:
            raise ValueError("pts_ns must be a non-negative integer")
        if self._last_pts_ns is not None and pts_ns < self._last_pts_ns:
            raise ValueError("Presentation timestamps must not move backwards")
        self._last_pts_ns = pts_ns
        candidates = [
            detection for detection in detections
            if detection.class_id == 0 and detection.confidence >= self.min_confidence
        ]
        available = set(self._tracks)
        pairs = []
        for track_id, state in self._tracks.items():
            if pts_ns - state.last_observed_pts_ns > self.max_age_ns:
                continue
            for index, detection in enumerate(candidates):
                cost = self._association_cost(state, detection, pts_ns)
                if cost is not None:
                    pairs.append((cost, track_id, index))
        pairs.sort()
        matched_detections: set[int] = set()
        for _cost, track_id, index in pairs:
            if track_id not in available or index in matched_detections:
                continue
            self._observe(self._tracks[track_id], candidates[index], pts_ns)
            available.remove(track_id)
            matched_detections.add(index)

        for track_id in available:
            state = self._tracks[track_id]
            state.age += 1
            state.missed_frames += 1
            state.last_update_pts_ns = pts_ns
            state.lifecycle = TrackLifecycle.LOST

        expired = [
            track_id for track_id, state in self._tracks.items()
            if pts_ns - state.last_observed_pts_ns > self.max_age_ns
        ]
        for track_id in expired:
            del self._tracks[track_id]

        for index, detection in enumerate(candidates):
            if index in matched_detections:
                continue
            track_id = self._next_id
            self._next_id += 1
            self._tracks[track_id] = _MotionState(
                track_id=track_id,
                bbox=detection.bbox,
                confidence=detection.confidence,
                first_pts_ns=pts_ns,
                last_observed_pts_ns=pts_ns,
                last_update_pts_ns=pts_ns,
                lifecycle=(
                    TrackLifecycle.CONFIRMED
                    if self.min_hits == 1 else TrackLifecycle.TENTATIVE
                ),
            )

        return [
            PersonTrack(
                track_id=state.track_id,
                bbox=_predicted(state, pts_ns) if state.lifecycle == TrackLifecycle.LOST else state.bbox,
                confidence=state.confidence,
                pts_ns=pts_ns,
                age=state.age,
                hits=state.hits,
                missed_frames=state.missed_frames,
                lifecycle=state.lifecycle,
            )
            for state in sorted(self._tracks.values(), key=lambda item: item.track_id)
        ]
