from __future__ import annotations

import json
from pathlib import Path

import pytest

from scenelock.audio.active_speaker import SpeakerAlignment
from scenelock.fusion import (
    AVSyncObservation,
    AsyncMultimodalFusion,
    FusionEventEmitter,
    IdentityGallery,
    IdentityStatus,
    MultimodalFrameInput,
    MultimodalFusion,
    TemporalFusionError,
    TimedGazeObservation,
    TrackObservation,
    attach_to_observed_state,
)
from scenelock.gaze import GazeObservation


ENTITY_ID = "0f8fad5b-d9cb-469f-a165-708677289501"


def track(pts: int = 1_000_000_000, *, track_id: str = "track-1",
          person_id: str = "local-person-1", lifecycle: str = "confirmed",
          missed_frames: int = 0) -> TrackObservation:
    return TrackObservation(
        "camera-1", track_id, pts, (10.0, 20.0, 80.0, 160.0),
        0.94, 0.91, lifecycle, person_id, missed_frames,
    )


def gaze(pts_seconds: float = 1.0, *, track_id: str = "track-1",
         person_id: str = "local-person-1", target: str | None = "prop-1") -> GazeObservation:
    return GazeObservation(
        "1.0", pts_seconds, person_id, track_id, "cal-1", "v1",
        True, "world", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0),
        target, 0.88, 350.0,
    )


def speaker(*, track_id: str | None = "track-1", person_id: str | None = "local-person-1",
            off_screen: bool = False, start: int = 990_000_000,
            end: int = 1_020_000_000, confidence: float = 0.93) -> SpeakerAlignment:
    return SpeakerAlignment(
        "camera-1", start, end, person_id if track_id else None, track_id,
        confidence, off_screen, "speaker-1",
    )


def frame(pts: int = 1_000_000_000, **kwargs) -> MultimodalFrameInput:
    return MultimodalFrameInput("camera-1", pts, (track(pts),), **kwargs)


def test_gallery_candidate_requires_explicit_confirmation_and_persists(tmp_path: Path) -> None:
    database = tmp_path / "private" / "identity.sqlite"
    with IdentityGallery(database) as gallery:
        gallery.enroll("global-1", (1.0, 0.0, 0.0), approved_by="editor",
                       entity_id=ENTITY_ID)
        candidate = gallery.match("camera-1", "track-1", 100, (0.99, 0.01, 0.0))
        assert candidate.status == IdentityStatus.CANDIDATE
        assert candidate.global_person_id is None
        assert candidate.candidate_global_person_id == "global-1"
        confirmed = gallery.confirm(candidate, approved_by="editor")
        assert confirmed.status == IdentityStatus.CONFIRMED
        assert confirmed.global_person_id == "global-1"
        assert confirmed.entity_id == ENTITY_ID
        assert gallery.match("camera-1", "track-1", 200, (0.0, 1.0, 0.0)).status == IdentityStatus.CONFIRMED

    with IdentityGallery(database) as reopened:
        assert reopened.match("camera-1", "track-1", 300, (0.0, 1.0, 0.0)).global_person_id == "global-1"


def test_gallery_returns_unknown_ambiguous_and_expires_entries() -> None:
    now = [10_000_000_000]
    gallery = IdentityGallery(ttl_seconds=1, match_threshold=0.8,
                              ambiguity_margin=0.05, clock_ns=lambda: now[0])
    gallery.enroll("one", (1.0, 0.0), approved_by="reviewer")
    assert gallery.match("cam", "t1", 1, (0.0, 1.0)).status == IdentityStatus.UNKNOWN
    gallery.enroll("two", (0.999, 0.04), approved_by="reviewer")
    assert gallery.match("cam", "t2", 2, (1.0, 0.0)).status == IdentityStatus.AMBIGUOUS
    now[0] += 2_000_000_000
    assert gallery.match("cam", "t3", 3, (1.0, 0.0)).status == IdentityStatus.UNKNOWN
    gallery.close()


def test_gallery_reset_stream_retains_gallery_but_drops_track_binding() -> None:
    gallery = IdentityGallery()
    gallery.enroll("global-1", (1.0, 0.0), approved_by="reviewer")
    candidate = gallery.match("cam", "track", 1, (1.0, 0.0))
    gallery.confirm(candidate, approved_by="reviewer")
    gallery.reset_stream("cam")
    assert gallery.match("cam", "track", 2, (1.0, 0.0)).status == IdentityStatus.CANDIDATE
    gallery.forget_identity("global-1")
    assert gallery.match("cam", "track", 3, (1.0, 0.0)).status == IdentityStatus.UNKNOWN
    gallery.close()


def test_gallery_rejects_invalid_embedding_and_non_candidate_confirmation() -> None:
    gallery = IdentityGallery()
    with pytest.raises(ValueError):
        gallery.enroll("x", (True, 0.0), approved_by="reviewer")
    with pytest.raises(ValueError):
        gallery.confirm(
            gallery.match("cam", "track", 1, (1.0, 0.0)),
            approved_by="reviewer",
        )
    gallery.close()


def test_fusion_joins_identity_gaze_speech_and_sync_by_pts() -> None:
    confirmed = IdentityGallery()
    confirmed.enroll("global-1", (1.0, 0.0), approved_by="reviewer",
                     entity_id=ENTITY_ID)
    candidate = confirmed.match("camera-1", "track-1", 1_000_000_000, (1.0, 0.0))
    match = confirmed.confirm(candidate, approved_by="reviewer")
    observation = MultimodalFusion().fuse(frame(
        identities=(match,),
        gazes=(TimedGazeObservation("camera-1", 1_010_000_000, gaze(1.01)),),
        speakers=(speaker(),),
        av_sync=AVSyncObservation("camera-1", 1_000_000_000, 1_020_000_000),
    ))
    payload = observation.to_dict()
    person = payload["people"][0]
    assert person["global_person_id"] == "global-1"
    assert person["entity_id"] == ENTITY_ID
    assert person["identity"]["status"] == "confirmed"
    assert person["gaze"]["gaze_target_id"] == "prop-1"
    assert person["active_speaker"]["diarized_speaker_id"] == "speaker-1"
    assert payload["av_sync"]["offset_ns"] == 20_000_000
    assert payload["av_sync"]["status"] == "within_tolerance"
    confirmed.close()


def test_candidate_identity_is_not_promoted_to_global_person() -> None:
    candidate = IdentityGallery()
    candidate.enroll("global-1", (1.0, 0.0), approved_by="reviewer")
    match = candidate.match("camera-1", "track-1", 1_000_000_000, (1.0, 0.0))
    result = MultimodalFusion().fuse(frame(identities=(match,))).to_dict()["people"][0]
    assert result["identity"]["status"] == "candidate"
    assert result["identity"]["candidate_global_person_id"] == "global-1"
    assert result["global_person_id"] is None
    candidate.close()


def test_fusion_keeps_offscreen_speech_and_ignores_stale_gaze() -> None:
    offscreen = speaker(track_id=None, person_id=None, off_screen=True)
    stale = TimedGazeObservation("camera-1", 2_000_000_000, gaze(2.0))
    result = MultimodalFusion(gaze_tolerance_ms=50).fuse(frame(
        gazes=(stale,), speakers=(offscreen,),
    )).to_dict()
    assert result["people"][0]["gaze"] is None
    assert result["people"][0]["active_speaker"] is None
    assert len(result["offscreen_speakers"]) == 1


def test_fusion_ignores_gaze_for_a_different_person_on_same_track() -> None:
    wrong_person = TimedGazeObservation(
        "camera-1", 1_000_000_000, gaze(person_id="some-other-person")
    )
    result = MultimodalFusion().fuse(frame(gazes=(wrong_person,))).to_dict()
    assert result["people"][0]["gaze"] is None


def test_fusion_rejects_cross_stream_inputs_and_duplicate_track_matches() -> None:
    with pytest.raises(TemporalFusionError, match="another stream"):
        MultimodalFusion().fuse(frame(
            gazes=(TimedGazeObservation("camera-2", 1_000_000_000, gaze()),)
        ))
    candidate = IdentityGallery()
    candidate.enroll("global-1", (1.0, 0.0), approved_by="reviewer")
    match = candidate.match("camera-1", "track-1", 1_000_000_000, (1.0, 0.0))
    with pytest.raises(TemporalFusionError, match="duplicate"):
        MultimodalFusion().fuse(frame(identities=(match, match)))
    candidate.close()


def test_fusion_rejects_pts_regression_until_stream_reset() -> None:
    fusion = MultimodalFusion()
    fusion.fuse(frame(2_000_000_000))
    with pytest.raises(TemporalFusionError, match="backwards"):
        fusion.fuse(frame(1_000_000_000))
    fusion.reset_stream("camera-1")
    assert fusion.fuse(frame(1_000_000_000)).pts_ns == 1_000_000_000


def test_event_emitter_reports_identity_gaze_speaker_and_sync_transitions() -> None:
    gallery = IdentityGallery()
    gallery.enroll("global-1", (1.0, 0.0), approved_by="reviewer")
    candidate = gallery.match("camera-1", "track-1", 1_000_000_000, (1.0, 0.0))
    fused = MultimodalFusion().fuse(frame(
        identities=(candidate,),
        gazes=(TimedGazeObservation("camera-1", 1_000_000_000, gaze()),),
        speakers=(speaker(),),
        av_sync=AVSyncObservation("camera-1", 1_000_000_000, 1_100_000_000),
    ))
    emitter = FusionEventEmitter()
    types = {event.event_type for event in emitter.emit(fused)}
    assert {"person.entered", "identity.candidate", "gaze.target_changed",
            "speaker.started", "av_sync.drifted"}.issubset(types)
    gallery.close()


def test_event_emitter_delays_leave_until_lost_track_threshold() -> None:
    emitter = FusionEventEmitter(lost_after_frames=2)
    fusion = MultimodalFusion()
    emitter.emit(fusion.fuse(frame()))
    first_lost = fusion.fuse(MultimodalFrameInput(
        "camera-1", 1_033_333_333,
        (track(1_033_333_333, lifecycle="lost", missed_frames=1),),
    ))
    assert "person.left" not in {event.event_type for event in emitter.emit(first_lost)}
    second_lost = fusion.fuse(MultimodalFrameInput(
        "camera-1", 1_066_666_666,
        (track(1_066_666_666, lifecycle="lost", missed_frames=2),),
    ))
    assert "person.left" in {event.event_type for event in emitter.emit(second_lost)}


@pytest.mark.asyncio
async def test_async_fusion_queue_is_bounded_and_closes_cleanly() -> None:
    queue = AsyncMultimodalFusion(max_queue=1)
    assert await queue.submit(frame())
    assert not await queue.submit(frame(1_033_333_333))
    assert queue.dropped_frames == 1
    assert (await queue.receive()).pts_ns == 1_000_000_000
    await queue.close()
    assert await queue.receive() is None
    with pytest.raises(RuntimeError, match="closed"):
        await queue.submit(frame())


def test_observed_state_enrichment_is_explicit_confirmed_only_and_non_mutating() -> None:
    observed = {
        "id": "0f8fad5b-d9cb-469f-a165-708677289501",
        "shot_id": "0f8fad5b-d9cb-469f-a165-708677289502",
        "observed_at": "2026-01-01T10:00:00Z",
        "entity_observations": [
            {"entity_id": ENTITY_ID, "attributes": {}, "confidence": 0.9}
        ],
        "interaction_state": {"participants": [], "intentional_axis_crossing": False},
        "source_asset": {
            "id": "0f8fad5b-d9cb-469f-a165-708677289505",
            "kind": "image", "uri": "file:///assets/reference.png",
        },
        "evaluator_version": "0.1.0",
    }
    gallery = IdentityGallery()
    gallery.enroll("global-1", (1.0, 0.0), approved_by="reviewer",
                   entity_id=ENTITY_ID)
    match = gallery.confirm(
        gallery.match("camera-1", "track-1", 1_000_000_000, (1.0, 0.0)),
        approved_by="reviewer",
    )
    confirmed = MultimodalFusion().fuse(frame(identities=(match,)))
    enriched = attach_to_observed_state(observed, (confirmed,))
    assert "multimodal_temporal_fusion" in enriched["entity_observations"][0]["attributes"]
    assert "multimodal_temporal_fusion" not in observed["entity_observations"][0]["attributes"]
    gallery.close()


def test_candidate_observations_never_enrich_a_character_entity() -> None:
    observed = {
        "id": "0f8fad5b-d9cb-469f-a165-708677289501",
        "shot_id": "0f8fad5b-d9cb-469f-a165-708677289502",
        "observed_at": "2026-01-01T10:00:00Z",
        "entity_observations": [
            {"entity_id": ENTITY_ID, "attributes": {}, "confidence": 0.9}
        ],
        "source_asset": {
            "id": "0f8fad5b-d9cb-469f-a165-708677289505",
            "kind": "image", "uri": "file:///assets/reference.png",
        },
        "evaluator_version": "0.1.0",
    }
    gallery = IdentityGallery()
    gallery.enroll("global-1", (1.0, 0.0), approved_by="reviewer",
                   entity_id=ENTITY_ID)
    match = gallery.match("camera-1", "track-1", 1_000_000_000, (1.0, 0.0))
    candidate = MultimodalFusion().fuse(frame(identities=(match,)))
    enriched = attach_to_observed_state(observed, (candidate,))
    assert "multimodal_temporal_fusion" not in enriched["entity_observations"][0]["attributes"]
    gallery.close()


def test_wire_schema_rejects_unconfirmed_global_identity() -> None:
    payload = MultimodalFusion().fuse(frame()).to_dict()
    payload["people"][0]["global_person_id"] = "guessed-identity"
    from scenelock.fusion import validate_multimodal_observation
    with pytest.raises(TemporalFusionError):
        validate_multimodal_observation(payload)



def test_event_emitter_graces_missing_frames_from_adaptive_frame_drops() -> None:
    emitter = FusionEventEmitter(lost_after_frames=2)
    fusion = MultimodalFusion()
    emitter.emit(fusion.fuse(frame()))
    empty_one = fusion.fuse(MultimodalFrameInput("camera-1", 1_033_333_333, ()))
    assert "person.left" not in {event.event_type for event in emitter.emit(empty_one)}
    empty_two = fusion.fuse(MultimodalFrameInput("camera-1", 1_066_666_666, ()))
    assert "person.left" in {event.event_type for event in emitter.emit(empty_two)}



def test_gallery_applies_configurable_confidence_decay() -> None:
    now = [0]
    gallery = IdentityGallery(
        ttl_seconds=100,
        match_threshold=0.4,
        decay_half_life_seconds=10,
        clock_ns=lambda: now[0],
    )
    gallery.enroll("global-1", (1.0, 0.0), approved_by="reviewer")
    at_start = gallery.match("cam", "t1", 1, (1.0, 0.0))
    assert at_start.status == IdentityStatus.CANDIDATE
    now[0] = 10_000_000_000
    at_half_life = gallery.match("cam", "t2", 2, (1.0, 0.0))
    assert at_half_life.status == IdentityStatus.CANDIDATE
    assert at_half_life.confidence == pytest.approx(0.5)
    now[0] = 20_000_000_000
    after_two_half_lives = gallery.match("cam", "t3", 3, (1.0, 0.0))
    assert after_two_half_lives.status == IdentityStatus.UNKNOWN
    gallery.close()



def test_scene_cut_emits_boundary_and_closes_previous_tracks() -> None:
    emitter = FusionEventEmitter()
    fusion = MultimodalFusion()
    emitter.emit(fusion.fuse(frame()))
    cut_frame = MultimodalFrameInput(
        "camera-1", 1_033_333_333, (track(1_033_333_333),), scene_cut=True,
    )
    events = emitter.emit(fusion.fuse(cut_frame))
    types = [event.event_type for event in events]
    assert "scene.cut" in types
    assert types.count("person.left") == 1
    assert types.count("person.entered") == 1


def test_checked_in_v2_contract_fixtures() -> None:
    root = Path(__file__).resolve().parents[3]
    valid = json.loads((root / "fixtures/contracts/v1/v2/multimodal-observation.valid.json").read_text())
    invalid = json.loads((root / "fixtures/contracts/v1/v2/multimodal-observation.invalid.json").read_text())
    from scenelock.fusion import validate_multimodal_observation
    validate_multimodal_observation(valid)
    with pytest.raises(TemporalFusionError):
        validate_multimodal_observation(invalid)



def test_unmatched_speaker_is_preserved_as_unbound_not_misassigned() -> None:
    untracked_speaker = speaker(track_id="track-missing", person_id="local-person-1")
    result = MultimodalFusion().fuse(frame(speakers=(untracked_speaker,))).to_dict()
    assert result["people"][0]["active_speaker"] is None
    assert result["offscreen_speakers"][0]["reason"] == "track_not_in_frame"


def test_event_emitter_reports_unbound_speech_transitions() -> None:
    emitter = FusionEventEmitter()
    fusion = MultimodalFusion()
    unbound = speaker(track_id=None, person_id=None, off_screen=True)
    first = fusion.fuse(frame(speakers=(unbound,)))
    assert "speaker.unbound.started" in {
        event.event_type for event in emitter.emit(first)
    }
    second = fusion.fuse(frame(1_033_333_333))
    assert "speaker.unbound.ended" in {
        event.event_type for event in emitter.emit(second)
    }
