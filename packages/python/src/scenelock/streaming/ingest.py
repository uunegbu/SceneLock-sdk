"""Reconnect supervisor for asynchronous stream sources."""
from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import AsyncIterator, Awaitable, Callable

from .models import MediaPacket, StreamConfig, StreamHealth, StreamStatus
from .protocols import StreamSource, StreamSourceFactory


class StreamIngestor:
    """Reconnect a source without owning or resetting tracking/identity state."""

    def __init__(
        self,
        config: StreamConfig,
        source_factory: StreamSourceFactory,
        *,
        on_health: Callable[[StreamHealth], Awaitable[None] | None] | None = None,
    ) -> None:
        self.config = config
        self.source_factory = source_factory
        self.on_health = on_health
        self._stop = asyncio.Event()
        self._health = StreamHealth(config.stream_id, StreamStatus.STOPPED)
        self._received = 0
        self._dropped = 0
        self._last_pts_ns: int | None = None

    @property
    def health(self) -> StreamHealth:
        return self._health

    async def _publish(self, health: StreamHealth) -> None:
        self._health = health
        if self.on_health:
            result = self.on_health(health)
            if inspect.isawaitable(result):
                await result

    async def _read_source(self, source: StreamSource) -> AsyncIterator[MediaPacket]:
        """Race each source read against stop so shutdown cannot hang on a quiet socket."""
        iterator = source.packets().__aiter__()

        async def read_next() -> MediaPacket | None:
            try:
                return await anext(iterator)
            except StopAsyncIteration:
                return None

        stop_task = asyncio.create_task(self._stop.wait())
        try:
            while not self._stop.is_set():
                read_task = asyncio.create_task(read_next())
                done, _ = await asyncio.wait(
                    {read_task, stop_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if stop_task in done and self._stop.is_set():
                    read_task.cancel()
                    await asyncio.gather(read_task, return_exceptions=True)
                    break
                packet = read_task.result()
                if packet is None:
                    break
                yield packet
        finally:
            stop_task.cancel()
            await asyncio.gather(stop_task, return_exceptions=True)

    async def packets(self) -> AsyncIterator[MediaPacket]:
        attempt = 0
        while not self._stop.is_set():
            source = self.source_factory(self.config)
            await self._publish(
                StreamHealth(
                    self.config.stream_id,
                    StreamStatus.CONNECTING if attempt == 0 else StreamStatus.RECONNECTING,
                    reconnect_attempt=attempt,
                    received_packets=self._received,
                    dropped_packets=self._dropped,
                    last_pts_ns=self._last_pts_ns,
                )
            )
            try:
                connected_at = time.monotonic()
                await source.connect(self.config)
                await self._publish(
                    StreamHealth(
                        self.config.stream_id,
                        StreamStatus.CONNECTED,
                        received_packets=self._received,
                        dropped_packets=self._dropped,
                        last_pts_ns=self._last_pts_ns,
                    )
                )
                async for packet in self._read_source(source):
                    if self._stop.is_set():
                        break
                    if packet.stream_id != self.config.stream_id:
                        raise ValueError("source emitted packet for a different stream")
                    self._received += 1
                    self._last_pts_ns = packet.pts_ns
                    yield packet
                if not self._stop.is_set():
                    if time.monotonic() - connected_at >= 30.0:
                        attempt = 0
                    raise ConnectionError("stream ended unexpectedly")
            except asyncio.CancelledError:
                raise
            except (ConnectionError, OSError, RuntimeError, asyncio.TimeoutError) as exc:
                attempt += 1
                await self._publish(
                    StreamHealth(
                        self.config.stream_id,
                        StreamStatus.RECONNECTING,
                        reconnect_attempt=attempt,
                        received_packets=self._received,
                        dropped_packets=self._dropped,
                        last_pts_ns=self._last_pts_ns,
                        last_error=type(exc).__name__,
                    )
                )
            finally:
                await source.close()

            if not self._stop.is_set():
                delay = min(
                    self.config.reconnect_initial_seconds * (2 ** max(attempt - 1, 0)),
                    self.config.reconnect_max_seconds,
                )
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    pass

        await self._publish(
            StreamHealth(
                self._health.stream_id,
                StreamStatus.STOPPED,
                reconnect_attempt=attempt,
                received_packets=self._received,
                dropped_packets=self._dropped,
                last_pts_ns=self._last_pts_ns,
            )
        )

    def stop(self) -> None:
        self._stop.set()
