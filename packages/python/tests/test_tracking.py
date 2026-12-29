from __future__ import annotations

import pytest

from scenelock.tracking import (
    BoundingBox,
    IoUTracker,
    PersonDetection,
    PersonTrackingPipeline,
    TrackLifecycle,
    intersection_over_union,
)


def detection(x: float, confidence: float = 0.9) -> PersonDetection:
    return PersonDetection(BoundingBox(x, 0, x + 20, 40), confidence)


def test_bbox_rejects_invalid_coordinates_and_iou_is_stable() -> None:
    with pytest.raises(ValueError):
        BoundingBox(2, 2, 1, 1)
    assert intersection_over_union(
        BoundingBox(0, 0, 10, 10), BoundingBox(5, 0, 15, 10)
    ) == pytest.approx(1 / 3)


def test_tracker_confirms_and_preserves_identity_across_frames() -> None:
    tracker = IoUTracker(min_hits=2)
    first = tracker.update([detection(0)], 1_000_000_000)
    second = tracker.update([detection(1)], 1_033_000_000)
    assert first[0].lifecycle == TrackLifecycle.TENTATIVE
    assert second[0].track_id == first[0].track_id
    assert second[0].confirmed
    assert second[0].hits == 2


def test_tracker_uses_low_confidence_detections_to_retain_existing_track() -> None:
    tracker = IoUTracker(high_confidence=0.6, low_confidence=0.1, min_hits=1)
    first = tracker.update([detection(0, 0.9)], 10)
    second = tracker.update([detection(1, 0.2)], 20)
    assert second[0].track_id == first[0].track_id
    assert second[0].confidence == 0.2


def test_tracker_marks_lost_then_expires_by_pts_not_frame_count() -> None:
    tracker = IoUTracker(min_hits=1, max_age_seconds=0.5)
    tracker.update([detection(0)], 0)
    lost = tracker.update([], 200_000_000)
    assert lost[0].lifecycle == TrackLifecycle.LOST
    assert lost[0].missed_frames == 1
    assert lost[0].age == 2
    expired = tracker.update([], 600_000_001)
    assert expired == []


def test_tracker_does_not_create_track_from_low_confidence_noise() -> None:
    tracker = IoUTracker(high_confidence=0.5, low_confidence=0.2)
    assert tracker.update([detection(0, 0.1)], 1) == []


def test_tracker_rejects_pts_regression_and_resets_epoch() -> None:
    tracker = IoUTracker()
    tracker.update([detection(0)], 100)
    with pytest.raises(ValueError):
        tracker.update([], 99)
    tracker.reset()
    restarted = tracker.update([detection(0)], 1)
    assert len(restarted) == 1
    assert restarted[0].track_id == 1
    assert restarted[0].pts_ns == 1


class FakeDetector:
    def detect(self, frame):
        return [detection(float(frame))]


def test_pipeline_connects_detector_to_tracker() -> None:
    pipeline = PersonTrackingPipeline(FakeDetector(), IoUTracker(min_hits=1))
    tracks = pipeline.process(3, 123)
    assert len(tracks) == 1
    assert tracks[0].bbox.x1 == 3


def test_tracker_rejects_non_person_detection_type() -> None:
    with pytest.raises(ValueError):
        PersonDetection(BoundingBox(0, 0, 10, 10), 0.9, class_id=2)


def test_high_and_low_confidence_passes_use_independent_detection_indexes() -> None:
    tracker = IoUTracker(high_confidence=0.6, low_confidence=0.1, min_hits=1)
    first = tracker.update([detection(0), detection(40)], 1)
    second = tracker.update([detection(0, 0.95), detection(40, 0.2)], 2)
    assert [item.track_id for item in second] == [item.track_id for item in first]
    assert [item.confidence for item in second] == [0.95, 0.2]


def test_bounding_box_rejects_non_numeric_coordinates() -> None:
    with pytest.raises(ValueError):
        BoundingBox("left", 0, 10, 10)
