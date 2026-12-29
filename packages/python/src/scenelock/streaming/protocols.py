"""Interfaces for transport, decoding and downstream consumers."""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from .models import MediaPacket, StreamConfig


@runtime_checkable
class StreamSource(Protocol):
    async def connect(self, config: StreamConfig) -> None: ...
    def packets(self) -> AsyncIterator[MediaPacket]: ...
    async def close(self) -> None: ...

@runtime_checkable
class StreamSourceFactory(Protocol):
    def __call__(self, config: StreamConfig) -> StreamSource: ...

@runtime_checkable
class PacketConsumer(Protocol):
    async def consume(self, packet: MediaPacket) -> None: ...
