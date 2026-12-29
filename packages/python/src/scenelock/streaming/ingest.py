"""Reconnect supervisor for asynchronous stream sources."""
from __future__ import annotations
import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from .models import MediaPacket, StreamConfig, StreamHealth, StreamStatus
from .protocols import StreamSourceFactory

class StreamIngestor:
    """Reconnect a source without owning or resetting tracking/identity state."""
    def __init__(self, config: StreamConfig, source_factory: StreamSourceFactory,
                 *, on_health: Callable[[StreamHealth], Awaitable[None] | None] | None = None) -> None:
        self.config, self.source_factory, self.on_health = config, source_factory, on_health
        self._stop = asyncio.Event()
        self._health = StreamHealth(config.stream_id, StreamStatus.STOPPED)
        self._received = 0
        self._dropped = 0

    @property
    def health(self) -> StreamHealth:
        return self._health

    async def _publish(self, health: StreamHealth) -> None:
        self._health = health
        if self.on_health:
            result = self.on_health(health)
            if asyncio.iscoroutine(result):
                await result

    async def packets(self) -> AsyncIterator[MediaPacket]:
        attempt = 0
        while not self._stop.is_set():
            source = self.source_factory(self.config)
            await self._publish(StreamHealth(self.config.stream_id,
                StreamStatus.CONNECTING if attempt == 0 else StreamStatus.RECONNECTING,
                reconnect_attempt=attempt, received_packets=self._received,
                dropped_packets=self._dropped))
            try:
                await source.connect(self.config)
                attempt = 0
                await self._publish(StreamHealth(self.config.stream_id, StreamStatus.CONNECTED,
                    received_packets=self._received, dropped_packets=self._dropped))
                async for packet in source.packets():
                    if self._stop.is_set():
                        break
                    if packet.stream_id != self.config.stream_id:
                        raise ValueError("source emitted packet for a different stream")
                    self._received += 1
                    yield packet
                if not self._stop.is_set():
                    raise ConnectionError("stream ended unexpectedly")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                attempt += 1
                await self._publish(StreamHealth(self.config.stream_id, StreamStatus.RECONNECTING,
                    reconnect_attempt=attempt, received_packets=self._received,
                    dropped_packets=self._dropped, last_error=type(exc).__name__))
            finally:
                await source.close()
            if not self._stop.is_set():
                delay = min(self.config.reconnect_initial_seconds * (2 ** max(attempt - 1, 0)),
                            self.config.reconnect_max_seconds)
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=delay)
                except TimeoutError:
                    pass
        await self._publish(replace(self._health, status=StreamStatus.STOPPED,
            received_packets=self._received, dropped_packets=self._dropped))

    def stop(self) -> None:
        self._stop.set()
