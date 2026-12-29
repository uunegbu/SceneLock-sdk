"""Multimodal temporal fusion primitives."""
from .event_emitter import FusionEvent, FusionEventEmitter
from .identity_binding import IdentityGallery, IdentityMatch, IdentityStatus
from .multimodal_fusion import MultimodalFrameInput, MultimodalFusion
from .temporal_state import (
    AVSyncObservation,
    AVSyncStatus,
    MultimodalObservation,
    PersonTemporalState,
    TemporalFusionError,
    TimedGazeObservation,
    TrackObservation,
    validate_multimodal_observation,
)

__all__ = [
    "AVSyncObservation", "AVSyncStatus", "FusionEvent", "FusionEventEmitter",
    "IdentityGallery", "IdentityMatch", "IdentityStatus", "MultimodalFrameInput",
    "MultimodalFusion", "MultimodalObservation", "PersonTemporalState",
    "TemporalFusionError", "TimedGazeObservation", "TrackObservation",
    "validate_multimodal_observation",
]
