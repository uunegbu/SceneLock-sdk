"""Explicit adapter from confirmed fusion evidence into ObservedState.

This returns a new ObservedState value. It never writes or changes WorldState,
ShotIntent, SceneContinuityBaseline, or any approved creative instruction.
"""
from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from typing import Any

from ..contracts import validate_contract
from .temporal_state import MultimodalObservation


def attach_to_observed_state(
    observed_state: dict[str, Any],
    observations: Sequence[MultimodalObservation],
) -> dict[str, Any]:
    """Return a validated copy enriched only by explicitly confirmed entity bindings."""
    validate_contract("ObservedState", observed_state)
    result = deepcopy(observed_state)
    by_entity: dict[str, list[dict[str, Any]]] = {}
    for observation in observations:
        for person in observation.people:
            if not person.entity_id or person.global_person_id is None:
                continue
            by_entity.setdefault(person.entity_id, []).append({
                "stream_id": observation.stream_id,
                "pts_ns": observation.pts_ns,
                "global_person_id": person.global_person_id,
                "track_id": person.track_id,
                "bbox_xyxy": list(person.bbox_xyxy),
                "detection_confidence": person.detection_confidence,
                "tracking_confidence": person.tracking_confidence,
                "temporal_confidence": person.temporal_confidence,
                "gaze": person.gaze,
                "active_speaker": person.active_speaker,
            })
    for item in result.get("entity_observations", []):
        samples = by_entity.get(item["entity_id"])
        if samples:
            item.setdefault("attributes", {})["multimodal_temporal_fusion"] = samples
    validate_contract("ObservedState", result)
    return result
