"""Optional GStreamer appsink bridge. GStreamer/GI are loaded lazily."""
from __future__ import annotations
import asyncio
from collections.abc import AsyncIterator
from typing import Any
from .models import MediaPacket, StreamConfig

class GStreamerPipelineSource:
    """Consume decoded samples from an injected, reviewed GStreamer pipeline.

    The pipeline must expose an appsink named scenelock_sink. RTSP pipelines
    typically use rtspsrc, SRT pipelines use srtsrc, and WebRTC uses webrtcbin
    after host-managed SDP/ICE signaling. The host owns signaling and secrets.
    """
    def __init__(self, pipeline_description: str, *, stream_id: str) -> None:
        if not pipeline_description.strip() or not stream_id.strip():
            raise ValueError("pipeline description and stream_id are required")
        self.pipeline_description, self.stream_id = pipeline_description, stream_id
        self._pipeline: Any = self._sink = self._loop = None
        self._closed = False

    async def connect(self, config: StreamConfig) -> None:
        if config.stream_id != self.stream_id:
            raise ValueError("source stream_id does not match config")
        try:
            import gi
            gi.require_version("Gst", "1.0")
            from gi.repository import Gst
        except (ImportError, ValueError) as exc:
            raise RuntimeError("Install system GStreamer, PyGObject and required protocol plugins") from exc
        Gst.init(None)
        self._loop = asyncio.get_running_loop()
        self._pipeline = Gst.parse_launch(self.pipeline_description)
        self._sink = self._pipeline.get_by_name("scenelock_sink")
        if self._sink is None:
            raise RuntimeError("pipeline must contain appsink named scenelock_sink")
        self._sink.set_property("emit-signals", True)
        self._sink.set_property("sync", False)
        self._pipeline.set_state(Gst.State.PLAYING)
        self._closed = False

    async def packets(self) -> AsyncIterator[MediaPacket]:
        if self._sink is None:
            raise RuntimeError("connect() must be called before packets()")
        queue: asyncio.Queue[MediaPacket] = asyncio.Queue(maxsize=64)
        sequence = 0
        def on_sample(sink: Any) -> Any:
            nonlocal sequence
            sample = sink.emit("pull-sample")
            if sample is None:
                return 0
            buffer = sample.get_buffer()
            pts = int(buffer.pts)
            if pts < 0 or pts >= 2**64 - 1:
                return 0
            caps = sample.get_caps().to_string()
            kind = "audio" if "audio/" in caps else "video"
            packet = MediaPacket(self.stream_id, kind, pts, sample, sequence=sequence)
            sequence += 1
            assert self._loop is not None
            def enqueue() -> None:
                if queue.full():
                    try:
                        old = queue.get_nowait()
                        queue.task_done()
                    except asyncio.QueueEmpty:
                        pass
                queue.put_nowait(packet)
            self._loop.call_soon_threadsafe(enqueue)
            return 0
        self._sink.connect("new-sample", on_sample)
        while not self._closed:
            packet = await queue.get()
            queue.task_done()
            yield packet

    async def close(self) -> None:
        self._closed = True
        if self._pipeline is not None:
            try:
                from gi.repository import Gst
                self._pipeline.set_state(Gst.State.NULL)
            finally:
                self._pipeline = self._sink = None
