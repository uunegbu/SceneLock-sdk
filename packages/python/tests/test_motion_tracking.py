from __future__ import annotations

import pytest

from scenelock.motion_tracking import MotionAwareTracker
from scenelock.tracking import BoundingBox, PersonDetection, TrackLifecycle


def person(x: float, confidence: float = 0.9) -> PersonDetection:
    return PersonDetection(BoundingBox(x, 0, x + 20, 40), confidence)


def test_motion_prediction_reactivates_track_after_short_occlusion() -> None:
    tracker = MotionAwareTracker(min_hits=2, max_age_seconds=1.0)
    first = tracker.update([person(0)], 0)
    second = tracker.update([person(10)], 100_000_000)
    assert second[0].track_id == first[0].track_id
    assert second[0].lifecycle == TrackLifecycle.CONFIRMED

    lost = tracker.update([], 200_000_000)
    assert lost[0].lifecycle == TrackLifecycle.LOST
    assert lost[0].bbox.x1 > second[0].bbox.x1

    recovered = tracker.update([person(40)], 400_000_000)
    assert len(recovered) == 1
    assert recovered[0].track_id == first[0].track_id
    assert recovered[0].lifecycle == TrackLifecycle.CONFIRMED
    assert recovered[0].missed_frames == 0


def test_expired_track_is_not_reused_after_max_age() -> None:
    tracker = MotionAwareTracker(min_hits=1, max_age_seconds=0.25)
    old = tracker.update([person(0)], 0)[0]
    new = tracker.update([person(100)], 300_000_000)[0]
    assert new.track_id != old.track_id


def test_two_people_keep_separate_tracks_during_motion() -> None:
    tracker = MotionAwareTracker(min_hits=1)
    first = tracker.update([person(0), person(100)], 0)
    second = tracker.update([person(10), person(90)], 100_000_000)
    assert [track.track_id for track in second] == [track.track_id for track in first]


def test_tracker_rejects_pts_regression_and_resets_stream_epoch() -> None:
    tracker = MotionAwareTracker(min_hits=1)
    tracker.update([person(0)], 100)
    with pytest.raises(ValueError):
        tracker.update([], 99)
    tracker.reset()
    restarted = tracker.update([person(0)], 1)
    assert restarted[0].track_id == 1


def test_low_confidence_noise_does_not_create_motion_track() -> None:
    tracker = MotionAwareTracker(min_confidence=0.5)
    assert tracker.update([person(0, 0.2)], 1) == []


def test_motion_tracker_validates_configuration() -> None:
    with pytest.raises(ValueError):
        MotionAwareTracker(max_center_distance=0)


def test_distant_detection_does_not_reactivate_occluded_track() -> None:
    tracker = MotionAwareTracker(min_hits=1, max_age_seconds=1.0)
    original = tracker.update([person(0)], 0)[0]
    current = tracker.update([person(300)], 100_000_000)
    assert len(current) == 2
    assert any(
        item.track_id != original.track_id and item.lifecycle == TrackLifecycle.CONFIRMED
        for item in current
    )
    assert any(
        item.track_id == original.track_id and item.lifecycle == TrackLifecycle.LOST
        for item in current
    )


def test_tracker_rejects_non_finite_configuration() -> None:
    with pytest.raises(ValueError):
        MotionAwareTracker(max_age_seconds=float("nan"))
    with pytest.raises(ValueError):
        MotionAwareTracker(velocity_smoothing=float("inf"))
    with pytest.raises(ValueError):
        MotionAwareTracker(min_iou=0)
