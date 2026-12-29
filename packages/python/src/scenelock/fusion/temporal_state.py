"""Versioned typed records for timestamp-aligned multimodal observations."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from ..gaze import GazeObservation
from ..audio.active_speaker import SpeakerAlignment
from .identity_binding import IdentityMatch, IdentityStatus


class TemporalFusionError(ValueError):
    """Invalid or inconsistent multimodal observation."""


class AVSyncStatus(str, Enum):
    WITHIN_TOLERANCE = "within_tolerance"
    DRIFTED = "drifted"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class TrackObservation:
    stream_id: str
    track_id: str
    pts_ns: int
    bbox_xyxy: tuple[float, float, float, float]
    detection_confidence: float
    tracking_confidence: float
    lifecycle: str = "confirmed"
    person_id: str | None = None
    missed_frames: int = 0

    def __post_init__(self) -> None:
        if not self.stream_id.strip() or not self.track_id.strip():
            raise TemporalFusionError("stream_id and track_id are required")
        _timestamp(self.pts_ns)
        if len(self.bbox_xyxy) != 4 or not all(_finite(v) for v in self.bbox_xyxy):
            raise TemporalFusionError("bbox_xyxy must contain four finite coordinates")
        x1, y1, x2, y2 = self.bbox_xyxy
        if x2 <= x1 or y2 <= y1:
            raise TemporalFusionError("bbox_xyxy must have positive width and height")
        _unit(self.detection_confidence, "detection_confidence")
        _unit(self.tracking_confidence, "tracking_confidence")
        if self.lifecycle not in {"tentative", "confirmed", "lost"}:
            raise TemporalFusionError("unsupported track lifecycle")
        if self.missed_frames < 0:
            raise TemporalFusionError("missed_frames must be non-negative")


@dataclass(frozen=True, slots=True)
class TimedGazeObservation:
    stream_id: str
    pts_ns: int
    observation: GazeObservation

    def __post_init__(self) -> None:
        if not self.stream_id.strip():
            raise TemporalFusionError("stream_id is required")
        _timestamp(self.pts_ns)
        if not self.observation.person_id or not self.observation.track_id:
            raise TemporalFusionError("gaze observation requires person_id and track_id")


@dataclass(frozen=True, slots=True)
class AVSyncObservation:
    stream_id: str
    video_pts_ns: int
    audio_pts_ns: int
    tolerance_ms: float = 50.0
    sample_count: int = 1

    def __post_init__(self) -> None:
        if not self.stream_id.strip():
            raise TemporalFusionError("stream_id is required")
        _timestamp(self.video_pts_ns)
        _timestamp(self.audio_pts_ns)
        if not _finite(self.tolerance_ms) or self.tolerance_ms < 0:
            raise TemporalFusionError("tolerance_ms must be finite and non-negative")
        if self.sample_count < 1:
            raise TemporalFusionError("sample_count must be positive")

    @property
    def offset_ns(self) -> int:
        return self.audio_pts_ns - self.video_pts_ns

    @property
    def status(self) -> AVSyncStatus:
        return (AVSyncStatus.WITHIN_TOLERANCE
                if abs(self.offset_ns) <= self.tolerance_ms * 1_000_000
                else AVSyncStatus.DRIFTED)


@dataclass(frozen=True, slots=True)
class PersonTemporalState:
    track_id: str
    person_id: str | None
    global_person_id: str | None
    identity_status: IdentityStatus
    identity_confidence: float
    bbox_xyxy: tuple[float, float, float, float]
    detection_confidence: float
    tracking_confidence: float
    track_lifecycle: str
    gaze: dict[str, Any] | None
    active_speaker: dict[str, Any] | None
    temporal_confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "person_id": self.person_id,
            "global_person_id": self.global_person_id,
            "identity": {"status": self.identity_status.value, "confidence": self.identity_confidence},
            "bbox_xyxy": list(self.bbox_xyxy),
            "detection_confidence": self.detection_confidence,
            "tracking_confidence": self.tracking_confidence,
            "track_lifecycle": self.track_lifecycle,
            "gaze": self.gaze,
            "active_speaker": self.active_speaker,
            "temporal_confidence": self.temporal_confidence,
        }


@dataclass(frozen=True, slots=True)
class MultimodalObservation:
    stream_id: str
    pts_ns: int
    people: tuple[PersonTemporalState, ...]
    offscreen_speakers: tuple[dict[str, Any], ...]
    av_sync: dict[str, Any] | None
    schema_version: str = "2.0.0"

    def to_dict(self) -> dict[str, Any]:
        result = {
            "schema_version": self.schema_version,
            "stream_id": self.stream_id,
            "pts_ns": self.pts_ns,
            "people": [person.to_dict() for person in self.people],
            "offscreen_speakers": list(self.offscreen_speakers),
            "av_sync": self.av_sync,
        }
        validate_multimodal_observation(result)
        return result


def _finite(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _unit(value: float, name: str) -> None:
    if not _finite(value) or not 0 <= value <= 1:
        raise TemporalFusionError(f"{name} must be finite and between 0 and 1")


def _timestamp(value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise TemporalFusionError("PTS must be a non-negative integer")


def validate_multimodal_observation(payload: dict[str, Any]) -> None:
    """Validate the H6 wire contract against the canonical v2 schema."""
    candidates = [
        Path(__file__).resolve().parents[5] / "contracts" / "v1" / "v2" / "multimodal-observation.schema.json",
        Path(__file__).resolve().parents[2] / "contracts" / "v1" / "v2" / "multimodal-observation.schema.json",
    ]
    schema_path = next((path for path in candidates if path.is_file()), None)
    if schema_path is None:
        raise TemporalFusionError("MultimodalObservation v2 schema is not installed")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors = sorted(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(payload),
                    key=lambda error: list(error.path))
    if errors:
        details = "; ".join(
            f"{'.'.join(map(str, error.path)) or '<root>'}: {error.message}"
            for error in errors
        )
        raise TemporalFusionError("Invalid MultimodalObservation: " + details)
