"""Bounded asynchronous packet router with overload accounting."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from .models import MediaPacket


@dataclass(frozen=True, slots=True)
class RouterStats:
    accepted: int
    dropped_video: int
    dropped_audio: int
    queue_depth: int


class AdaptiveFrameRouter:
    """Drop stale video first; never reset downstream tracking state."""

    def __init__(self, *, maxsize: int = 90, video_stride: int = 1) -> None:
        if maxsize < 2 or video_stride < 1:
            raise ValueError("maxsize must be >= 2 and stride >= 1")
        self.queue: asyncio.Queue[MediaPacket] = asyncio.Queue(maxsize=maxsize)
        self.video_stride = video_stride
        self._video_seen = 0
        self.accepted = self.dropped_video = self.dropped_audio = 0

    def set_video_stride(self, stride: int) -> None:
        if stride < 1:
            raise ValueError("video stride must be >= 1")
        self.video_stride = stride

    def route(self, packet: MediaPacket) -> bool:
        if packet.media_kind == "video":
            self._video_seen += 1
            if (self._video_seen - 1) % self.video_stride:
                self.dropped_video += 1
                return False
        if self.queue.full():
            retained, evicted = [], False
            while not self.queue.empty():
                item = self.queue.get_nowait()
                if not evicted and item.media_kind == "video":
                    self.queue.task_done()
                    self.dropped_video += 1
                    evicted = True
                    break
                retained.append(item)
            for item in retained:
                self.queue.put_nowait(item)
            if not evicted:
                if packet.media_kind == "video":
                    self.dropped_video += 1
                else:
                    self.dropped_audio += 1
                return False
        self.queue.put_nowait(packet)
        self.accepted += 1
        return True

    async def get(self) -> MediaPacket:
        return await self.queue.get()

    def task_done(self) -> None:
        self.queue.task_done()

    @property
    def stats(self) -> RouterStats:
        return RouterStats(self.accepted, self.dropped_video, self.dropped_audio, self.queue.qsize())
