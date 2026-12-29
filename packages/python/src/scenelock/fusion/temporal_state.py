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
from .identity_binding import IdentityStatus


class TemporalFusionError(ValueError):
    """Invalid or inconsistent multimodal observation."""


class AVSyncStatus(str, Enum):
    WITHIN_TOLERANCE = "within_tolerance"
    DRIFTED = "drifted"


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
        if self.person_id is not None and (not isinstance(self.person_id, str) or not self.person_id.strip()):
            raise TemporalFusionError("person_id must be a non-empty string when supplied")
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
        if isinstance(self.missed_frames, bool) or not isinstance(self.missed_frames, int) or self.missed_frames < 0:
            raise TemporalFusionError("missed_frames must be a non-negative integer")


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
        if isinstance(self.sample_count, bool) or not isinstance(self.sample_count, int) or self.sample_count < 1:
            raise TemporalFusionError("sample_count must be a positive integer")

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
    entity_id: str | None
    identity_status: IdentityStatus
    identity_confidence: float
    candidate_global_person_id: str | None
    candidate_entity_id: str | None
    second_best_identity_confidence: float | None
    identity_reason: str | None
    bbox_xyxy: tuple[float, float, float, float]
    detection_confidence: float
    tracking_confidence: float
    track_lifecycle: str
    missed_frames: int
    gaze: dict[str, Any] | None
    active_speaker: dict[str, Any] | None
    temporal_confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "person_id": self.person_id,
            "global_person_id": self.global_person_id,
            "entity_id": self.entity_id,
            "identity": {
                "status": self.identity_status.value,
                "confidence": self.identity_confidence,
                "candidate_global_person_id": self.candidate_global_person_id,
                "entity_id": self.entity_id if self.identity_status == IdentityStatus.CONFIRMED else None,
                "candidate_entity_id": self.candidate_entity_id,
                "second_best_confidence": self.second_best_identity_confidence,
                "reason": self.identity_reason,
            },
            "bbox_xyxy": list(self.bbox_xyxy),
            "detection_confidence": self.detection_confidence,
            "tracking_confidence": self.tracking_confidence,
            "track_lifecycle": self.track_lifecycle,
            "missed_frames": self.missed_frames,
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
    scene_cut: bool = False
    schema_version: str = "2.0.0"

    def to_dict(self) -> dict[str, Any]:
        result = {
            "schema_version": self.schema_version,
            "stream_id": self.stream_id,
            "pts_ns": self.pts_ns,
            "people": [person.to_dict() for person in self.people],
            "offscreen_speakers": list(self.offscreen_speakers),
            "av_sync": self.av_sync,
            "scene_cut": self.scene_cut,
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
    """Validate the H6 wire contract from source checkout or installed package."""
    package_schema = Path(__file__).resolve().parents[1] / "contracts" / "v1" / "v2" / "multimodal-observation.schema.json"
    repo_schema = Path(__file__).resolve().parents[5] / "contracts" / "v1" / "v2" / "multimodal-observation.schema.json"
    schema_path = repo_schema if repo_schema.is_file() else package_schema
    if not schema_path.is_file():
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
    track_ids: set[str] = set()
    for person in payload.get("people", []):
        track_id = person["track_id"]
        if track_id in track_ids:
            raise TemporalFusionError("Invalid MultimodalObservation: duplicate track_id")
        track_ids.add(track_id)
        x1, y1, x2, y2 = person["bbox_xyxy"]
        if not all(_finite(value) for value in (x1, y1, x2, y2)) or x2 <= x1 or y2 <= y1:
            raise TemporalFusionError("Invalid MultimodalObservation: invalid bbox_xyxy bounds")
        identity = person["identity"]
        if identity["status"] == IdentityStatus.CONFIRMED.value:
            if person["global_person_id"] is None or person["entity_id"] != identity["entity_id"]:
                raise TemporalFusionError("Invalid MultimodalObservation: confirmed identity fields disagree")
        elif person["global_person_id"] is not None or person["entity_id"] is not None:
            raise TemporalFusionError("Invalid MultimodalObservation: unconfirmed identity cannot bind a global person or entity")
        gaze = person.get("gaze")
        if gaze is not None and gaze.get("track_id") != track_id:
            raise TemporalFusionError("Invalid MultimodalObservation: gaze track_id mismatch")
        speaker = person.get("active_speaker")
        if speaker is not None and speaker["end_pts_ns"] <= speaker["start_pts_ns"]:
            raise TemporalFusionError("Invalid MultimodalObservation: invalid speaker interval")
