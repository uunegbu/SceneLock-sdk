"""Bounded PTS-ordered jitter buffer."""
from __future__ import annotations

import asyncio
import heapq
import time
from dataclasses import dataclass, field
from typing import Generic, TypeVar

from .models import MediaPacket

T = TypeVar("T", bound=MediaPacket)

@dataclass(order=True)
class _Entry(Generic[T]):
    pts_ns: int
    sequence: int
    inserted_at: float
    packet: T = field(compare=False)

class JitterBuffer(Generic[T]):
    """Reorders within a bounded latency window and rejects late packets."""
    def __init__(self, *, latency_ms: int = 100, max_items: int = 120) -> None:
        if latency_ms < 0 or max_items < 1:
            raise ValueError("invalid jitter buffer limits")
        self.latency_seconds = latency_ms / 1000
        self.max_items = max_items
        self._heap: list[_Entry[T]] = []
        self._watermark_ns = -1
        self.dropped_late = 0
        self.dropped_overflow = 0
        self._condition = asyncio.Condition()

    async def put(self, packet: T) -> bool:
        async with self._condition:
            if packet.pts_ns < self._watermark_ns:
                self.dropped_late += 1
                return False
            if len(self._heap) >= self.max_items:
                heapq.heappop(self._heap)
                self.dropped_overflow += 1
            heapq.heappush(self._heap, _Entry(packet.pts_ns, packet.sequence, time.monotonic(), packet))
            self._condition.notify_all()
            return True

    async def get(self, *, force: bool = False) -> T:
        async with self._condition:
            while not self._heap:
                await self._condition.wait()
            while True:
                entry = self._heap[0]
                aged = time.monotonic() - entry.inserted_at >= self.latency_seconds
                if force or aged or len(self._heap) >= self.max_items:
                    heapq.heappop(self._heap)
                    self._watermark_ns = max(self._watermark_ns, entry.pts_ns)
                    return entry.packet
                remaining = self.latency_seconds - (time.monotonic() - entry.inserted_at)
                try:
                    await asyncio.wait_for(self._condition.wait(), timeout=max(remaining, 0.001))
                except asyncio.TimeoutError:
                    pass

    async def flush(self) -> list[T]:
        async with self._condition:
            entries = [heapq.heappop(self._heap).packet for _ in range(len(self._heap))]
            for packet in entries:
                self._watermark_ns = max(self._watermark_ns, packet.pts_ns)
            return entries

    @property
    def size(self) -> int:
        return len(self._heap)
