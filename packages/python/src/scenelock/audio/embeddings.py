"""Ephemeral speaker-segment embeddings using an injected local WavLM encoder."""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from .ingest import AudioChunk
from .vad import SpeechInterval


@dataclass(frozen=True, slots=True)
class SpeakerEmbedding:
    segment_id: str
    start_pts_ns: int
    end_pts_ns: int
    vector: tuple[float, ...]

    def __post_init__(self) -> None:
        if not self.segment_id or self.start_pts_ns < 0 or self.end_pts_ns <= self.start_pts_ns:
            raise ValueError("invalid speaker embedding segment")
        if not self.vector or not all(math.isfinite(v) for v in self.vector):
            raise ValueError("embedding vector must be non-empty and finite")


class SpeakerEmbeddingEncoder(Protocol):
    def encode(self, chunk: AudioChunk, interval: SpeechInterval) -> Sequence[float]: ...


class WavLMAdapter:
    """Adapter for a caller-managed WavLM encoder/checkpoint; no model downloads."""

    def __init__(self, encoder: Any) -> None:
        if not callable(encoder):
            raise TypeError("encoder must be callable")
        self.encoder = encoder

    def encode(self, chunk: AudioChunk, interval: SpeechInterval) -> tuple[float, ...]:
        if interval.stream_id != chunk.stream_id:
            raise ValueError("speech interval belongs to another stream")
        if interval.start_pts_ns < chunk.pts_ns or interval.end_pts_ns > chunk.end_pts_ns:
            raise ValueError("speech interval must be contained in the audio chunk")
        vector = tuple(float(value) for value in self.encoder(chunk.samples, chunk.sample_rate, interval))
        if not vector or not all(math.isfinite(value) for value in vector):
            raise ValueError("encoder returned an invalid embedding")
        return vector
