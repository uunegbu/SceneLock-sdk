from __future__ import annotations

import asyncio
import time

import pytest

from scenelock.fusion.identity_binding import IdentityGallery, IdentityStatus
from scenelock.motion_tracking import MotionAwareTracker
from scenelock.streaming import (
    AVSynchronizer,
    MediaPacket,
    StreamConfig,
    StreamIngestor,
    StreamProtocol,
)
from scenelock.tracking import BoundingBox, PersonDetection


def test_confirmed_identity_survives_normal_transport_reconnect() -> None:
    gallery = IdentityGallery(ttl_seconds=300)
    gallery.enroll("person-global-1", (0.1, 0.2, 0.3), approved_by="acceptance-reviewer")
    candidate = gallery.match("camera-1", "track-7", 1_000_000_000, (0.1, 0.2, 0.3))
    confirmed = gallery.confirm(candidate, approved_by="acceptance-reviewer")
    assert confirmed.status is IdentityStatus.CONFIRMED

    # A transport reconnect does not imply a new scene epoch. The ingest layer
    # must not clear the gallery or stream-local binding during ordinary retry.
    after_reconnect = gallery.match(
        "camera-1", "track-7", 2_000_000_000, (0.1, 0.2, 0.3)
    )
    assert after_reconnect.status is IdentityStatus.CONFIRMED
    assert after_reconnect.global_person_id == "person-global-1"
    gallery.close()


def test_motion_track_survives_dropped_frames_without_identity_reset() -> None:
    tracker = MotionAwareTracker(min_hits=1, max_age_seconds=2.0)
    detection = PersonDetection(BoundingBox(10, 10, 50, 90), 0.98)

    first = tracker.update([detection], 1_000_000_000)
    # Simulate several dropped frames: PTS advances, but no tracker reset occurs.
    recovered = tracker.update([detection], 1_200_000_000)

    assert first[0].track_id == recovered[0].track_id
    assert recovered[0].missed_frames == 0
    assert recovered[0].lifecycle.value == "confirmed"


def test_gallery_does_not_auto_confirm_similar_appearance() -> None:
    gallery = IdentityGallery(match_threshold=0.8)
    gallery.enroll("person-global-1", (1.0, 0.0, 0.0), approved_by="reviewer")
    match = gallery.match("camera-1", "track-1", 1, (0.99, 0.01, 0.0))
    assert match.status is IdentityStatus.CANDIDATE
    assert match.global_person_id is None
    assert match.candidate_global_person_id == "person-global-1"
    gallery.close()


@pytest.mark.asyncio
async def test_recoverable_stream_interruption_recovers_within_five_seconds() -> None:
    config = StreamConfig(
        "camera-1",
        "rtsp://camera-user:camera-secret@camera.invalid/live",
        StreamProtocol.RTSP,
        reconnect_initial_seconds=0.01,
        reconnect_max_seconds=0.02,
    )
    attempts = 0

    class RecoveringSource:
        async def connect(self, _config: StreamConfig) -> None:
            return None

        async def packets(self):
            if attempts == 1:
                yield MediaPacket("camera-1", "video", 1_000_000_000, payload=b"first")
                raise ConnectionError("simulated interruption")
            yield MediaPacket("camera-1", "video", 2_000_000_000, payload=b"recovered")
            await asyncio.Future()

        async def close(self) -> None:
            return None

    def factory(_config: StreamConfig) -> RecoveringSource:
        nonlocal attempts
        attempts += 1
        return RecoveringSource()

    ingestor = StreamIngestor(config, factory)
    iterator = ingestor.packets()
    started = time.monotonic()
    first = await asyncio.wait_for(anext(iterator), timeout=1)
    recovered = await asyncio.wait_for(anext(iterator), timeout=5)
    recovery_seconds = time.monotonic() - started
    ingestor.stop()
    with pytest.raises(StopAsyncIteration):
        await asyncio.wait_for(anext(iterator), timeout=1)

    assert first.payload == b"first"
    assert recovered.payload == b"recovered"
    assert recovery_seconds <= 5
    assert attempts == 2


def test_camera_credentials_are_not_exposed_in_stream_config_repr() -> None:
    uri = "rtsp://camera-user:camera-secret@camera.invalid/live"
    config = StreamConfig("camera-1", uri, StreamProtocol.RTSP)
    assert uri not in repr(config)
    assert "camera-secret" not in repr(config)


def test_audio_video_sync_p95_stays_below_fifty_milliseconds() -> None:
    synchronizer = AVSynchronizer(tolerance_ms=50)
    absolute_offsets: list[int] = []
    for index in range(100):
        video_pts = index * 33_333_333
        audio_pts = video_pts + 20_000_000 + (index % 10) * 1_000_000
        synchronizer.add_audio(MediaPacket(
            "camera-1", "audio", audio_pts, payload=b"audio", sequence=index
        ))
        result = synchronizer.add_video(MediaPacket(
            "camera-1", "video", video_pts, payload=b"video", sequence=index
        ))
        assert result.synchronized
        assert result.audio_video_offset_ns is not None
        absolute_offsets.append(abs(result.audio_video_offset_ns))

    p95_offset_ns = sorted(absolute_offsets)[94]
    assert p95_offset_ns < 50_000_000
