"""Pair audio and video using source presentation timestamps."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .models import MediaPacket


@dataclass(frozen=True, slots=True)
class SynchronizedMedia:
    video: MediaPacket
    audio: tuple[MediaPacket, ...]
    audio_video_offset_ns: int | None
    synchronized: bool

class AVSynchronizer:
    """Associate audio packets with frames inside a configurable PTS tolerance."""
    def __init__(self, *, tolerance_ms: int = 50, max_audio_packets: int = 512) -> None:
        if tolerance_ms < 0 or max_audio_packets < 1:
            raise ValueError("invalid synchronization limits")
        self.tolerance_ns = tolerance_ms * 1_000_000
        self.max_audio_packets = max_audio_packets
        self._audio: deque[MediaPacket] = deque()
        self._last_video_pts = -1
        self.dropped_audio = 0

    def add_audio(self, packet: MediaPacket) -> None:
        if packet.media_kind != "audio":
            raise ValueError("add_audio requires an audio packet")
        if self._audio and packet.pts_ns < self._audio[-1].pts_ns:
            values = sorted([*self._audio, packet], key=lambda p: (p.pts_ns, p.sequence))
            self._audio = deque(values)
        else:
            self._audio.append(packet)
        while len(self._audio) > self.max_audio_packets:
            self._audio.popleft()
            self.dropped_audio += 1

    def add_video(self, packet: MediaPacket) -> SynchronizedMedia:
        if packet.media_kind != "video":
            raise ValueError("add_video requires a video packet")
        if packet.pts_ns < self._last_video_pts:
            raise ValueError("video PTS moved backwards; reset on clock discontinuity")
        self._last_video_pts = packet.pts_ns
        lower, upper = packet.pts_ns - self.tolerance_ns, packet.pts_ns + self.tolerance_ns
        matched, retained = [], deque()
        while self._audio:
            item = self._audio.popleft()
            if lower <= item.pts_ns <= upper:
                matched.append(item)
            elif item.pts_ns > upper:
                retained.append(item)
            else:
                self.dropped_audio += 1
        self._audio = retained
        offsets = [item.pts_ns - packet.pts_ns for item in matched]
        offset = round(sum(offsets) / len(offsets)) if offsets else None
        return SynchronizedMedia(packet, tuple(matched), offset,
                                 bool(matched) and abs(offset or 0) <= self.tolerance_ns)

    def reset(self) -> None:
        self._audio.clear()
        self._last_video_pts = -1
