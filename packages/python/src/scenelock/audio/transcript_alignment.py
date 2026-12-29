"""Optional alignment of externally timestamped transcript words to speech intervals."""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Sequence

from .vad import SpeechInterval


@dataclass(frozen=True, slots=True)
class TranscriptWord:
    text: str
    start_pts_ns: int
    end_pts_ns: int
    confidence: float = 1.0

    def __post_init__(self) -> None:
        if not self.text.strip() or self.start_pts_ns < 0 or self.end_pts_ns <= self.start_pts_ns:
            raise ValueError("invalid transcript word")
        if not 0 <= self.confidence <= 1:
            raise ValueError("word confidence must be between 0 and 1")


@dataclass(frozen=True, slots=True)
class TranscriptSpeechMatch:
    speech_id: str | None
    start_pts_ns: int
    end_pts_ns: int
    text: str
    confidence: float


def align_transcript(words: Sequence[TranscriptWord],
                     intervals: Sequence[SpeechInterval]) -> list[TranscriptSpeechMatch]:
    """Attach timestamped words to overlapping VAD intervals; performs no ASR."""
    output: list[TranscriptSpeechMatch] = []
    for interval in intervals:
        matched = [word for word in words
                   if word.end_pts_ns > interval.start_pts_ns
                   and word.start_pts_ns < interval.end_pts_ns]
        if not matched:
            continue
        text = " ".join(word.text for word in sorted(matched, key=lambda item: item.start_pts_ns))
        confidence = sum(word.confidence for word in matched) / len(matched)
        output.append(TranscriptSpeechMatch(interval.speech_id, interval.start_pts_ns,
                                            interval.end_pts_ns, text, confidence))
    return output
