"""Bounded PTS-ordered audio buffering and synchronization diagnostics."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

from .ingest import AudioChunk


@dataclass(frozen=True, slots=True)
class AudioBufferStats:
    buffered_chunks: int
    dropped_overflow: int
    dropped_late: int


class AudioBuffer:
    """A bounded, single-stream reorder buffer ordered by source PTS."""

    def __init__(self, *, max_chunks: int = 512, reorder_window_ms: int = 100) -> None:
        if max_chunks < 1 or reorder_window_ms < 0:
            raise ValueError("invalid audio buffer limits")
        self.max_chunks = max_chunks
        self.reorder_window_ns = reorder_window_ms * 1_000_000
        self._chunks: list[AudioChunk] = []
        self._latest_pts = -1
        self._stream_id: str | None = None
        self.dropped_overflow = 0
        self.dropped_late = 0

    def add(self, chunk: AudioChunk) -> bool:
        if self._stream_id is not None and chunk.stream_id != self._stream_id:
            raise ValueError("AudioBuffer accepts one stream; reset before changing stream epoch")
        self._stream_id = chunk.stream_id
        if self._latest_pts >= 0 and chunk.pts_ns < self._latest_pts - self.reorder_window_ns:
            self.dropped_late += 1
            return False
        keys = [(item.pts_ns, item.sequence) for item in self._chunks]
        index = bisect_right(keys, (chunk.pts_ns, chunk.sequence))
        self._chunks.insert(index, chunk)
        self._latest_pts = max(self._latest_pts, chunk.pts_ns)
        while len(self._chunks) > self.max_chunks:
            self._chunks.pop(0)
            self.dropped_overflow += 1
        return True

    def window(self, start_pts_ns: int, end_pts_ns: int) -> tuple[AudioChunk, ...]:
        if start_pts_ns < 0 or end_pts_ns < start_pts_ns:
            raise ValueError("invalid audio window")
        return tuple(item for item in self._chunks
                     if item.end_pts_ns >= start_pts_ns and item.pts_ns <= end_pts_ns)

    def discard_before(self, pts_ns: int) -> int:
        if pts_ns < 0:
            raise ValueError("pts_ns must be non-negative")
        before = len(self._chunks)
        self._chunks = [item for item in self._chunks if item.end_pts_ns >= pts_ns]
        return before - len(self._chunks)

    def reset(self) -> None:
        """Clear buffered audio at a source clock discontinuity/new epoch."""
        self._chunks.clear()
        self._latest_pts = -1
        self._stream_id = None

    @property
    def stats(self) -> AudioBufferStats:
        return AudioBufferStats(len(self._chunks), self.dropped_overflow, self.dropped_late)


@dataclass(frozen=True, slots=True)
class SyncDrift:
    offset_ns: int
    absolute_offset_ms: float
    within_tolerance: bool


class AudioVideoSyncMonitor:
    """Measure audio-to-video PTS offsets and flag clock drift."""

    def __init__(self, *, tolerance_ms: float = 50.0, history_size: int = 256) -> None:
        if tolerance_ms < 0 or history_size < 1:
            raise ValueError("invalid sync monitor limits")
        self.tolerance_ms = tolerance_ms
        self.history_size = history_size
        self._offsets: list[int] = []

    def observe(self, audio_pts_ns: int, video_pts_ns: int) -> SyncDrift:
        if (isinstance(audio_pts_ns, bool) or not isinstance(audio_pts_ns, int)
                or isinstance(video_pts_ns, bool) or not isinstance(video_pts_ns, int)
                or min(audio_pts_ns, video_pts_ns) < 0):
            raise ValueError("PTS values must be non-negative integers")
        offset = audio_pts_ns - video_pts_ns
        self._offsets.append(offset)
        self._offsets = self._offsets[-self.history_size:]
        absolute_ms = abs(offset) / 1_000_000
        return SyncDrift(offset, absolute_ms, absolute_ms <= self.tolerance_ms)

    @property
    def p95_absolute_offset_ms(self) -> float | None:
        if not self._offsets:
            return None
        values = sorted(abs(value) for value in self._offsets)
        index = max(0, int(0.95 * len(values) + 0.999999) - 1)
        return values[index] / 1_000_000

    @property
    def drifted(self) -> bool:
        value = self.p95_absolute_offset_ms
        return value is not None and value > self.tolerance_ms

    def reset(self) -> None:
        self._offsets.clear()
