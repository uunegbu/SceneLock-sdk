"""Audio packet ingestion using source presentation timestamps (PTS).

The host decoder supplies PCM samples. This module does not open devices,
decode codecs, upload media, or reset video tracking state on reconnect.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..streaming.models import MediaPacket


@dataclass(frozen=True, slots=True)
class AudioChunk:
    stream_id: str
    pts_ns: int
    duration_ns: int
    sample_rate: int
    channels: int
    samples: Any = field(repr=False, compare=False)
    sequence: int = 0

    def __post_init__(self) -> None:
        if not self.stream_id:
            raise ValueError("stream_id is required")
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0
               for v in (self.pts_ns, self.duration_ns, self.sequence)):
            raise ValueError("PTS, duration and sequence must be non-negative integers")
        if self.duration_ns == 0:
            raise ValueError("audio duration must be positive")
        if self.sample_rate <= 0 or self.channels <= 0:
            raise ValueError("sample_rate and channels must be positive")

    @property
    def end_pts_ns(self) -> int:
        return self.pts_ns + self.duration_ns


class AudioPacketIngestor:
    """Convert decoded audio MediaPackets into validated PCM chunks.

    Payloads may be AudioChunk-compatible mappings containing samples,
    sample_rate and channels. Raw payloads require explicit format defaults.
    """

    def __init__(self, *, sample_rate: int | None = None, channels: int | None = None) -> None:
        if sample_rate is not None and sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if channels is not None and channels <= 0:
            raise ValueError("channels must be positive")
        self.sample_rate = sample_rate
        self.channels = channels
        self._last_pts: dict[str, int] = {}

    def ingest(self, packet: MediaPacket) -> AudioChunk:
        if packet.media_kind != "audio":
            raise ValueError("AudioPacketIngestor accepts audio packets only")
        payload = packet.payload
        if isinstance(payload, dict):
            samples = payload.get("samples", payload.get("pcm"))
            rate = payload.get("sample_rate", self.sample_rate)
            channels = payload.get("channels", self.channels)
            duration = payload.get("duration_ns", packet.duration_ns)
        else:
            samples, rate, channels, duration = payload, self.sample_rate, self.channels, packet.duration_ns
        if samples is None or rate is None or channels is None or duration is None:
            raise ValueError("decoded PCM samples, sample_rate, channels and duration_ns are required")
        previous = self._last_pts.get(packet.stream_id)
        if previous is not None and packet.pts_ns < previous:
            raise ValueError("audio PTS moved backwards; start a new stream epoch")
        chunk = AudioChunk(packet.stream_id, packet.pts_ns, int(duration), int(rate),
                           int(channels), samples, packet.sequence)
        self._last_pts[packet.stream_id] = packet.pts_ns
        return chunk

    def reset(self, stream_id: str | None = None) -> None:
        """Reset only audio clock validation; callers own video-track lifecycle."""
        if stream_id is None:
            self._last_pts.clear()
        else:
            self._last_pts.pop(stream_id, None)
