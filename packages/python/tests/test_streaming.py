from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from scenelock.streaming import (
    AdaptiveFrameRouter,
    AVSynchronizer,
    JitterBuffer,
    MediaPacket,
    StreamConfig,
    StreamIngestor,
    StreamProtocol,
    StreamStatus,
)


def packet(kind: str, pts: int, seq: int = 0) -> MediaPacket:
    return MediaPacket("cam-1", kind, pts, payload={"seq": seq}, sequence=seq)

@pytest.mark.asyncio
async def test_jitter_buffer_orders_by_pts_and_rejects_late_packets() -> None:
    buffer = JitterBuffer(latency_ms=0, max_items=8)
    for value in (30, 10, 20):
        await buffer.put(packet("video", value, value))
    assert [(await buffer.get()).pts_ns for _ in range(3)] == [10, 20, 30]
    assert await buffer.put(packet("video", 15)) is False
    assert buffer.dropped_late == 1

@pytest.mark.asyncio
async def test_jitter_buffer_is_bounded() -> None:
    buffer = JitterBuffer(latency_ms=1000, max_items=2)
    await buffer.put(packet("video", 10))
    await buffer.put(packet("video", 20))
    await buffer.put(packet("video", 30))
    assert buffer.size == 2
    assert buffer.dropped_overflow == 1

def test_av_sync_uses_pts_and_reports_signed_offset() -> None:
    sync = AVSynchronizer(tolerance_ms=10)
    sync.add_audio(packet("audio", 1_005_000_000))
    sync.add_audio(packet("audio", 990_000_000))
    result = sync.add_video(packet("video", 1_000_000_000))
    assert len(result.audio) == 2
    assert result.synchronized
    assert result.audio_video_offset_ns == -2_500_000

def test_av_sync_discards_old_audio_and_rejects_video_clock_regression() -> None:
    sync = AVSynchronizer(tolerance_ms=5)
    sync.add_audio(packet("audio", 1))
    sync.add_video(packet("video", 20_000_000))
    assert sync.dropped_audio == 1
    with pytest.raises(ValueError):
        sync.add_video(packet("video", 10))

def test_router_stride_and_video_first_overload_policy() -> None:
    router = AdaptiveFrameRouter(maxsize=2, video_stride=2)
    assert router.route(packet("video", 1, 1))
    assert not router.route(packet("video", 2, 2))
    assert router.route(packet("audio", 3, 3))
    assert router.route(packet("video", 4, 4))
    assert router.stats.dropped_video == 2
    assert router.queue.qsize() == 2

class FlakySource:
    def __init__(self) -> None:
        self.closed = False
    async def connect(self, config: StreamConfig) -> None:
        return None
    async def packets(self) -> AsyncIterator[MediaPacket]:
        yield packet("video", 1)
        raise ConnectionError("simulated disconnect")
    async def close(self) -> None:
        self.closed = True

@pytest.mark.asyncio
async def test_ingestor_reconnects_without_losing_stream_identity() -> None:
    config = StreamConfig("cam-1", "rtsp://camera.invalid/live", StreamProtocol.RTSP,
                          reconnect_initial_seconds=0.001, reconnect_max_seconds=0.002)
    sources: list[FlakySource] = []
    def factory(_: StreamConfig) -> FlakySource:
        source = FlakySource()
        sources.append(source)
        return source
    ingestor = StreamIngestor(config, factory)
    iterator = ingestor.packets()
    assert (await anext(iterator)).pts_ns == 1
    assert (await anext(iterator)).pts_ns == 1
    ingestor.stop()
    with pytest.raises(StopAsyncIteration):
        await anext(iterator)
    assert len(sources) >= 2
    assert all(source.closed for source in sources)
    assert ingestor.health.status is StreamStatus.STOPPED

def test_stream_config_rejects_invalid_backoff() -> None:
    with pytest.raises(ValueError):
        StreamConfig("", "rtsp://camera.invalid", StreamProtocol.RTSP)
    with pytest.raises(ValueError):
        StreamConfig("cam", "rtsp://camera.invalid", StreamProtocol.RTSP,
                     reconnect_initial_seconds=2, reconnect_max_seconds=1)


class BlockingSource:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.closed = False

    async def connect(self, config: StreamConfig) -> None:
        return None

    async def packets(self) -> AsyncIterator[MediaPacket]:
        self.started.set()
        await asyncio.Future()
        if False:
            yield packet("video", 1)

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_ingestor_stop_interrupts_a_blocked_source_read() -> None:
    config = StreamConfig("cam-1", "rtsp://camera.invalid/live", StreamProtocol.RTSP)
    source = BlockingSource()
    ingestor = StreamIngestor(config, lambda _: source)
    iterator = ingestor.packets()

    async def read_next() -> MediaPacket | None:
        try:
            return await anext(iterator)
        except StopAsyncIteration:
            return None

    pending = asyncio.create_task(read_next())
    await asyncio.wait_for(source.started.wait(), timeout=0.2)
    ingestor.stop()
    assert await asyncio.wait_for(pending, timeout=0.2) is None
    assert source.closed
    assert ingestor.health.status is StreamStatus.STOPPED


def test_stream_config_redacts_uri_from_repr() -> None:
    uri = "rtsp://camera-user:camera-secret@camera.invalid/live"
    config = StreamConfig("cam-1", uri, StreamProtocol.RTSP)
    assert uri not in repr(config)
    assert "camera-secret" not in repr(config)


def test_router_adapts_video_stride_to_gpu_load_with_hysteresis() -> None:
    router = AdaptiveFrameRouter()
    assert router.adapt_to_gpu_load(0.96) == 4
    assert router.adapt_to_gpu_load(0.85) == 2
    assert router.adapt_to_gpu_load(0.75) == 2
    assert router.adapt_to_gpu_load(0.65) == 1
    with pytest.raises(ValueError):
        router.adapt_to_gpu_load(1.1)
