"""Typed media-stream records. PTS values are expressed in nanoseconds."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class StreamProtocol(str, Enum):
    RTSP = "rtsp"
    WEBRTC = "webrtc"
    SRT = "srt"

class StreamStatus(str, Enum):
    STOPPED = "stopped"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    FAILED = "failed"

@dataclass(frozen=True, slots=True)
class StreamConfig:
    stream_id: str
    uri: str = field(repr=False)
    protocol: StreamProtocol
    reconnect_initial_seconds: float = 0.5
    reconnect_max_seconds: float = 15.0
    jitter_buffer_ms: int = 100
    max_buffer_items: int = 120

    def __post_init__(self) -> None:
        if not self.stream_id.strip() or not self.uri.strip():
            raise ValueError("stream_id and URI must not be empty")
        if self.reconnect_initial_seconds <= 0:
            raise ValueError("initial reconnect delay must be positive")
        if self.reconnect_max_seconds < self.reconnect_initial_seconds:
            raise ValueError("maximum reconnect delay must be >= initial delay")
        if self.jitter_buffer_ms < 0 or self.max_buffer_items < 1:
            raise ValueError("invalid jitter buffer configuration")

@dataclass(frozen=True, slots=True)
class MediaPacket:
    stream_id: str
    media_kind: str
    pts_ns: int
    payload: Any = field(repr=False, compare=False)
    sequence: int = 0
    duration_ns: int | None = None
    captured_at: datetime | None = None
    keyframe: bool = False

    def __post_init__(self) -> None:
        if not self.stream_id:
            raise ValueError("stream_id must not be empty")
        if self.media_kind not in {"video", "audio"}:
            raise ValueError("media_kind must be video or audio")
        if self.pts_ns < 0 or self.sequence < 0:
            raise ValueError("PTS and sequence must be non-negative")
        if self.duration_ns is not None and self.duration_ns < 0:
            raise ValueError("duration_ns must be non-negative")

@dataclass(frozen=True, slots=True)
class StreamHealth:
    stream_id: str
    status: StreamStatus
    reconnect_attempt: int = 0
    received_packets: int = 0
    dropped_packets: int = 0
    last_pts_ns: int | None = None
    last_error: str | None = None
