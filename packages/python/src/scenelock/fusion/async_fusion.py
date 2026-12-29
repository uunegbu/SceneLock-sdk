"""Bounded asyncio hand-off for frame-level multimodal fusion."""
from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable

from .multimodal_fusion import MultimodalFrameInput, MultimodalFusion
from .temporal_state import MultimodalObservation

_STOP = object()


class AsyncMultimodalFusion:
    """Bounded frame queue around the deterministic fusion engine.

    submit() never blocks the media ingest task. When full, it drops the incoming
    video-frame context and increments dropped_frames; upstream audio packets
    remain owned by the H1/H5 audio path and are not discarded by this queue.
    """

    def __init__(self, fusion: MultimodalFusion | None = None, *, max_queue: int = 64) -> None:
        if max_queue < 1:
            raise ValueError("max_queue must be positive")
        self.fusion = fusion or MultimodalFusion()
        self._queue: asyncio.Queue[MultimodalFrameInput | object] = asyncio.Queue(maxsize=max_queue)
        self._closed = False
        self.dropped_frames = 0

    async def submit(self, frame: MultimodalFrameInput) -> bool:
        if self._closed:
            raise RuntimeError("fusion queue is closed")
        try:
            self._queue.put_nowait(frame)
            return True
        except asyncio.QueueFull:
            self.dropped_frames += 1
            return False

    async def receive(self) -> MultimodalObservation | None:
        item = await self._queue.get()
        try:
            if item is _STOP:
                return None
            return self.fusion.fuse(item)  # type: ignore[arg-type]
        finally:
            self._queue.task_done()

    async def run(
        self,
        consumer: Callable[[MultimodalObservation], object | Awaitable[object]],
    ) -> None:
        """Consume observations until close(); consumer may be sync or async."""
        while True:
            observation = await self.receive()
            if observation is None:
                return
            result = consumer(observation)
            if inspect.isawaitable(result):
                await result

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        await self._queue.put(_STOP)
