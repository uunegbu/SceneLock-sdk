"""Optional GStreamer appsink bridge. GStreamer/GI are loaded lazily."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from .models import MediaPacket, StreamConfig


class GStreamerPipelineSource:
    """Consume decoded samples from reviewed, injected GStreamer pipelines.

    Pipelines must expose scenelock_video_sink and may expose
    scenelock_audio_sink. RTSP commonly uses rtspsrc, SRT uses srtsrc, and
    WebRTC uses webrtcbin after host-managed SDP/ICE signaling. The host owns
    signaling, camera credentials and pipeline construction.
    """

    _STOP = object()

    def __init__(self, pipeline_description: str, *, stream_id: str) -> None:
        if not pipeline_description.strip() or not stream_id.strip():
            raise ValueError("pipeline description and stream_id are required")
        self.pipeline_description = pipeline_description
        self.stream_id = stream_id
        self._pipeline: Any = None
        self._sinks: list[Any] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[Any] | None = None
        self._bus_task: asyncio.Task[None] | None = None
        self._gst: Any = None
        self._closed = False
        self._sequence = 0

    async def connect(self, config: StreamConfig) -> None:
        if config.stream_id != self.stream_id:
            raise ValueError("source stream_id does not match config")
        try:
            import gi

            gi.require_version("Gst", "1.0")
            from gi.repository import Gst
        except (ImportError, ValueError) as exc:
            raise RuntimeError(
                "Install system GStreamer, PyGObject and required protocol plugins"
            ) from exc
        Gst.init(None)
        self._gst = Gst
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue(maxsize=128)
        self._pipeline = Gst.parse_launch(self.pipeline_description)
        video_sink = self._pipeline.get_by_name("scenelock_video_sink")
        audio_sink = self._pipeline.get_by_name("scenelock_audio_sink")
        if video_sink is None:
            raise RuntimeError("pipeline must contain appsink named scenelock_video_sink")
        self._sinks = [video_sink] + ([audio_sink] if audio_sink is not None else [])
        for sink in self._sinks:
            sink.set_property("emit-signals", True)
            sink.set_property("sync", False)
            sink.connect(
                "new-sample",
                self._on_sample,
                "audio" if sink is audio_sink else "video",
            )
        self._closed = False
        self._pipeline.set_state(Gst.State.PLAYING)
        self._bus_task = asyncio.create_task(self._watch_bus(self._pipeline.get_bus()))

    async def _watch_bus(self, bus: Any) -> None:
        """Turn GStreamer ERROR/EOS messages into source failures for reconnect."""
        assert self._gst is not None
        assert self._loop is not None
        assert self._queue is not None
        message_types = self._gst.MessageType.ERROR | self._gst.MessageType.EOS
        while not self._closed:
            message = await asyncio.to_thread(
                bus.timed_pop_filtered,
                100_000_000,
                message_types,
            )
            if message is None:
                continue
            if message.type == self._gst.MessageType.ERROR:
                error, _debug = message.parse_error()
                failure: BaseException = RuntimeError(f"GStreamer stream error: {error}")
            else:
                failure = ConnectionError("GStreamer stream reached end-of-stream")
            if self._queue.full():
                self._queue.get_nowait()
                self._queue.task_done()
            self._queue.put_nowait(failure)
            return

    def _on_sample(self, sink: Any, media_kind: str) -> Any:
        sample = sink.emit("pull-sample")
        if sample is None:
            return 0
        buffer = sample.get_buffer()
        pts = int(buffer.pts)
        if pts < 0 or pts >= 2**64 - 1:
            return 0
        packet = MediaPacket(self.stream_id, media_kind, pts, sample, sequence=self._sequence)
        self._sequence += 1
        assert self._loop is not None and self._queue is not None

        def enqueue() -> None:
            if self._queue is None or self._closed:
                return
            if self._queue.full():
                queued = []
                while not self._queue.empty():
                    item = self._queue.get_nowait()
                    self._queue.task_done()
                    queued.append(item)
                remove_index = next(
                    (
                        index
                        for index, item in enumerate(queued)
                        if isinstance(item, MediaPacket) and item.media_kind == "video"
                    ),
                    None,
                )
                if remove_index is None:
                    if media_kind == "video":
                        for item in queued:
                            self._queue.put_nowait(item)
                        return
                    remove_index = 0
                queued.pop(remove_index)
                for item in queued:
                    self._queue.put_nowait(item)
            self._queue.put_nowait(packet)

        self._loop.call_soon_threadsafe(enqueue)
        return 0

    async def packets(self) -> AsyncIterator[MediaPacket]:
        if self._queue is None:
            raise RuntimeError("connect() must be called before packets()")
        while not self._closed:
            item = await self._queue.get()
            self._queue.task_done()
            if item is self._STOP:
                break
            if isinstance(item, BaseException):
                raise item
            yield item

    async def close(self) -> None:
        self._closed = True
        if self._pipeline is not None and self._gst is not None:
            self._pipeline.set_state(self._gst.State.NULL)
        if self._bus_task is not None:
            self._bus_task.cancel()
            await asyncio.gather(self._bus_task, return_exceptions=True)
            self._bus_task = None
        if self._queue is not None:
            try:
                self._queue.put_nowait(self._STOP)
            except asyncio.QueueFull:
                self._queue.get_nowait()
                self._queue.task_done()
                self._queue.put_nowait(self._STOP)
        self._pipeline = None
        self._sinks = []
