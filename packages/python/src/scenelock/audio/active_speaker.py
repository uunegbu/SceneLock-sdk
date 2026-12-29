"""Audio-visual active-speaker association using face tracks and mouth motion."""
from __future__ import annotations

import math
from dataclasses import dataclass
from collections.abc import Sequence
from typing import Any, Protocol

from .ingest import AudioChunk
from .vad import SpeechInterval


@dataclass(frozen=True, slots=True)
class FaceTrackSample:
    """An upstream face-track observation with a caller-owned person_id."""
    stream_id: str
    person_id: str
    track_id: str
    pts_ns: int
    mouth_features: tuple[float, ...]
    mouth_motion_score: float

    def __post_init__(self) -> None:
        if not self.stream_id or not self.person_id or not self.track_id or self.pts_ns < 0:
            raise ValueError("stream, face-track identity and non-negative PTS are required")
        if not self.mouth_features or not all(math.isfinite(v) for v in self.mouth_features):
            raise ValueError("mouth_features must be non-empty and finite")
        if not math.isfinite(self.mouth_motion_score) or not 0 <= self.mouth_motion_score <= 1:
            raise ValueError("mouth_motion_score must be between 0 and 1")


class ActiveSpeakerScorer(Protocol):
    def score(self, audio: AudioChunk, interval: SpeechInterval,
              face: FaceTrackSample) -> float: ...


class TalkNetAdapter:
    """Injected TalkNet-compatible scorer. Weights and inference remain local/BYOK."""

    def __init__(self, predictor: Any) -> None:
        if not callable(predictor):
            raise TypeError("predictor must be callable")
        self.predictor = predictor

    def score(self, audio: AudioChunk, interval: SpeechInterval,
              face: FaceTrackSample) -> float:
        value = float(self.predictor(
            audio.samples, audio.sample_rate, interval,
            face.mouth_features, face.mouth_motion_score,
        ))
        if not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("TalkNet scorer must return confidence between 0 and 1")
        return value


@dataclass(frozen=True, slots=True)
class SpeakerAlignment:
    stream_id: str
    start_pts_ns: int
    end_pts_ns: int
    person_id: str | None
    track_id: str | None
    confidence: float
    off_screen: bool
    diarized_speaker_id: str | None = None

    def __post_init__(self) -> None:
        if not self.stream_id or self.end_pts_ns <= self.start_pts_ns or self.start_pts_ns < 0:
            raise ValueError("invalid alignment interval")
        if not math.isfinite(self.confidence) or not 0 <= self.confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")
        if self.off_screen and (self.person_id is not None or self.track_id is not None):
            raise ValueError("off-screen speech must remain unbound")
        if (self.person_id is None) != (self.track_id is None):
            raise ValueError("person_id and track_id must both be set or both be null")


class AudioVisualSpeakerAligner:
    """Bind speech to a visible person only when audiovisual confidence is enough."""

    def __init__(self, scorer: ActiveSpeakerScorer, *, confidence_threshold: float = 0.65,
                 max_av_offset_ms: float = 100.0) -> None:
        if (not math.isfinite(confidence_threshold) or not 0 <= confidence_threshold <= 1
                or not math.isfinite(max_av_offset_ms) or max_av_offset_ms < 0):
            raise ValueError("invalid active-speaker thresholds")
        self.scorer = scorer
        self.confidence_threshold = confidence_threshold
        self.max_av_offset_ns = int(max_av_offset_ms * 1_000_000)

    def align(self, audio: AudioChunk, interval: SpeechInterval,
              faces: Sequence[FaceTrackSample], *,
              diarized_speaker_id: str | None = None) -> SpeakerAlignment:
        if interval.stream_id != audio.stream_id:
            raise ValueError("speech interval belongs to another stream")
        if interval.start_pts_ns < audio.pts_ns or interval.end_pts_ns > audio.end_pts_ns:
            raise ValueError("speech interval must be contained in the supplied audio chunk")
        midpoint = (interval.start_pts_ns + interval.end_pts_ns) // 2
        candidates = [
            face for face in faces
            if face.stream_id == audio.stream_id
            and abs(face.pts_ns - midpoint) <= self.max_av_offset_ns
        ]
        ranked = sorted(
            ((self.scorer.score(audio, interval, face), face) for face in candidates),
            key=lambda item: (-item[0], item[1].person_id, item[1].track_id),
        )
        if not ranked or ranked[0][0] < self.confidence_threshold:
            return SpeakerAlignment(audio.stream_id, interval.start_pts_ns, interval.end_pts_ns,
                                    None, None, ranked[0][0] if ranked else 0.0, True,
                                    diarized_speaker_id)
        confidence, face = ranked[0]
        return SpeakerAlignment(audio.stream_id, interval.start_pts_ns, interval.end_pts_ns,
                                face.person_id, face.track_id, confidence, False,
                                diarized_speaker_id)
