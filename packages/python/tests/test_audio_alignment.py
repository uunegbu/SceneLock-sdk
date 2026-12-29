from __future__ import annotations

import pytest

from scenelock.audio import (
    AudioBuffer,
    AudioChunk,
    AudioPacketIngestor,
    AudioVideoSyncMonitor,
    AudioVisualSpeakerAligner,
    FaceTrackSample,
    SessionDiarizer,
    SileroVADAdapter,
    SpeakerEmbedding,
    SpeechInterval,
    TalkNetAdapter,
    TranscriptWord,
    WavLMAdapter,
    align_transcript,
)
from scenelock.streaming import MediaPacket



def chunk(pts: int = 1_000_000_000, samples=None, stream_id: str = "stream-1") -> AudioChunk:
    return AudioChunk(stream_id, pts, 1_000_000_000, 16_000, 1,
                      samples if samples is not None else [0.0] * 16000)


def interval(start: int = 1_100_000_000, end: int = 1_500_000_000,
             stream_id: str = "stream-1") -> SpeechInterval:
    return SpeechInterval(stream_id, start, end, 0.95, "speech-1")


def face(person_id: str, pts: int = 1_300_000_000,
         stream_id: str = "stream-1") -> FaceTrackSample:
    return FaceTrackSample(stream_id, person_id, "track-7", pts, (0.1, 0.2, 0.3), 0.9)


def test_audio_ingest_uses_source_pts_and_validates_payload() -> None:
    ingest = AudioPacketIngestor()
    payload = {"samples": [0.0], "sample_rate": 16000, "channels": 1, "duration_ns": 20}
    result = ingest.ingest(MediaPacket("stream-1", "audio", 10, payload, sequence=1))
    assert result.pts_ns == 10 and result.end_pts_ns == 30
    with pytest.raises(ValueError):
        ingest.ingest(MediaPacket("stream-1", "audio", 9, payload))
    ingest.reset("stream-1")
    assert ingest.ingest(MediaPacket("stream-1", "audio", 1, payload)).pts_ns == 1


def test_audio_buffer_is_bounded_pts_ordered_and_windowed() -> None:
    buffer = AudioBuffer(max_chunks=2, reorder_window_ms=1000)
    assert buffer.add(chunk(pts=30))
    assert buffer.add(chunk(pts=10))
    assert buffer.add(chunk(pts=20))
    assert buffer.stats.dropped_overflow == 1
    assert [item.pts_ns for item in buffer.window(0, 2_000_000_000)] == [20, 30]
    assert buffer.discard_before(2_000_000_030) == 2
    with pytest.raises(ValueError):
        buffer.add(chunk(stream_id="another-stream"))


def test_audio_buffer_rejects_late_chunks() -> None:
    buffer = AudioBuffer(reorder_window_ms=1)
    buffer.add(chunk(pts=2_000_000))
    assert not buffer.add(chunk(pts=0))
    assert buffer.stats.dropped_late == 1


def test_sync_monitor_measures_p95_and_flags_drift() -> None:
    monitor = AudioVideoSyncMonitor(tolerance_ms=50)
    for offset_ms in (5, 10, 15, 20, 25, 30, 35, 40, 45, 49):
        result = monitor.observe(1_000_000_000 + offset_ms * 1_000_000, 1_000_000_000)
        assert result.within_tolerance
    assert monitor.p95_absolute_offset_ms == 49
    assert not monitor.drifted
    monitor.observe(1_100_000_000, 1_000_000_000)
    assert monitor.drifted


def test_silero_adapter_clips_predictions_to_chunk_and_gates_confidence() -> None:
    vad = SileroVADAdapter(lambda *_args: [(-0.1, 0.5, 0.9), (0.6, 0.8, 0.2)])
    result = vad.detect(chunk())
    assert len(result) == 1
    assert result[0].start_pts_ns == chunk().pts_ns
    assert result[0].end_pts_ns == 1_500_000_000


def test_wavlm_adapter_validates_interval_and_embedding() -> None:
    adapter = WavLMAdapter(lambda *_args: [0.1, 0.2, 0.3])
    assert adapter.encode(chunk(), interval()) == (0.1, 0.2, 0.3)
    with pytest.raises(ValueError):
        adapter.encode(chunk(), SpeechInterval("stream-1", 0, 10, 0.9))


def test_session_diarizer_assigns_temporary_labels_and_resets() -> None:
    diarizer = SessionDiarizer(similarity_threshold=0.8)
    first = diarizer.assign(SpeakerEmbedding("a", 0, 10, (1.0, 0.0)))
    second = diarizer.assign(SpeakerEmbedding("b", 20, 30, (0.99, 0.01)))
    third = diarizer.assign(SpeakerEmbedding("c", 40, 50, (0.0, 1.0)))
    assert first.speaker_id == second.speaker_id
    assert third.speaker_id != first.speaker_id
    diarizer.reset()
    assert diarizer.assign(SpeakerEmbedding("d", 0, 10, (1.0, 0.0))).speaker_id == "speaker-1"


def test_active_speaker_binds_to_upstream_person_id_when_confident() -> None:
    aligner = AudioVisualSpeakerAligner(TalkNetAdapter(lambda *_args: 0.92))
    result = aligner.align(chunk(), interval(), [face("person-42")])
    assert result.person_id == "person-42"
    assert result.track_id == "track-7"
    assert not result.off_screen


def test_offscreen_and_low_confidence_speech_remain_unbound() -> None:
    aligner = AudioVisualSpeakerAligner(TalkNetAdapter(lambda *_args: 0.2))
    result = aligner.align(chunk(), interval(), [face("person-42")])
    assert result.off_screen
    assert result.person_id is None and result.track_id is None
    no_face = AudioVisualSpeakerAligner(TalkNetAdapter(lambda *_args: 0.99))
    assert no_face.align(chunk(), interval(), []).off_screen


def test_active_speaker_ignores_faces_outside_pts_window_and_other_streams() -> None:
    aligner = AudioVisualSpeakerAligner(TalkNetAdapter(lambda *_args: 0.99),
                                        max_av_offset_ms=20)
    assert aligner.align(chunk(), interval(), [face("person-42", pts=0)]).off_screen
    assert aligner.align(chunk(), interval(), [face("person-42", stream_id="other-camera")]).off_screen


def test_transcript_alignment_uses_timestamps_without_running_asr() -> None:
    words = [
        TranscriptWord("Hello", 1_100_000_000, 1_200_000_000),
        TranscriptWord("there", 1_250_000_000, 1_400_000_000),
        TranscriptWord("later", 1_600_000_000, 1_700_000_000),
    ]
    matches = align_transcript(words, [interval()])
    assert len(matches) == 1 and matches[0].text == "Hello there"
