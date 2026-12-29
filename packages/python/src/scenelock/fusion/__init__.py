"""Multimodal temporal fusion primitives."""
from .async_fusion import AsyncMultimodalFusion
from .event_emitter import FusionEvent, FusionEventEmitter
from .identity_binding import IdentityGallery, IdentityMatch, IdentityStatus
from .multimodal_fusion import MultimodalFrameInput, MultimodalFusion
from .observed_state import attach_to_observed_state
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
    "AVSyncObservation", "AVSyncStatus", "AsyncMultimodalFusion", "FusionEvent",
    "FusionEventEmitter", "IdentityGallery", "IdentityMatch", "IdentityStatus",
    "MultimodalFrameInput", "MultimodalFusion", "MultimodalObservation",
    "PersonTemporalState", "TemporalFusionError", "TimedGazeObservation",
    "TrackObservation", "attach_to_observed_state", "validate_multimodal_observation",
]
