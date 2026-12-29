"""Speech activity intervals with an injected, local VAD backend."""
from __future__ import annotations

import math
from dataclasses import dataclass
from collections.abc import Sequence
from typing import Any, Protocol

from .ingest import AudioChunk


@dataclass(frozen=True, slots=True)
class SpeechInterval:
    stream_id: str
    start_pts_ns: int
    end_pts_ns: int
    confidence: float
    speech_id: str | None = None

    def __post_init__(self) -> None:
        if not self.stream_id or self.start_pts_ns < 0 or self.end_pts_ns <= self.start_pts_ns:
            raise ValueError("invalid speech interval")
        if not math.isfinite(self.confidence) or not 0 <= self.confidence <= 1:
            raise ValueError("speech confidence must be between 0 and 1")


class VoiceActivityDetector(Protocol):
    def detect(self, chunk: AudioChunk) -> Sequence[SpeechInterval]: ...


class SileroVADAdapter:
    """Thin adapter around a caller-supplied Silero-compatible local predictor.

    predictor(samples, sample_rate) returns (start_seconds, end_seconds,
    confidence) tuples relative to the supplied chunk. No weights are fetched.
    """

    def __init__(self, predictor: Any, *, min_confidence: float = 0.5) -> None:
        if not callable(predictor):
            raise TypeError("predictor must be callable")
        if not 0 <= min_confidence <= 1:
            raise ValueError("min_confidence must be between 0 and 1")
        self.predictor = predictor
        self.min_confidence = min_confidence

    def detect(self, chunk: AudioChunk) -> list[SpeechInterval]:
        output = self.predictor(chunk.samples, chunk.sample_rate)
        intervals: list[SpeechInterval] = []
        for item in output:
            if len(item) != 3:
                raise ValueError("VAD predictions must contain start, end and confidence")
            start_s, end_s, confidence = map(float, item)
            if not all(math.isfinite(v) for v in (start_s, end_s, confidence)):
                raise ValueError("VAD predictions must be finite")
            if not 0 <= confidence <= 1 or end_s <= start_s:
                continue
            start = chunk.pts_ns + max(0, int(start_s * 1_000_000_000))
            end = min(chunk.end_pts_ns, chunk.pts_ns + int(end_s * 1_000_000_000))
            if confidence >= self.min_confidence and end > start:
                intervals.append(SpeechInterval(chunk.stream_id, start, end, confidence))
        return intervals
