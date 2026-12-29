import pytest

from scenelock.gaze import (
    CalibratedGazePipeline,
    CameraCalibration,
    DwellTracker,
    GazeDataError,
    GazeTarget,
    HeadObservation,
    L2CSNetAdapter,
    raycast_targets,
)


def calibration(**overrides):
    values = {
        "calibration_id": "cam-a", "version": "2026-01", "image_width": 640, "image_height": 480,
        "intrinsic": ((500.0, 0.0, 320.0), (0.0, 500.0, 240.0), (0.0, 0.0, 1.0)),
        "rotation_camera_to_world": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        "translation_camera_to_world": (0.0, 0.0, 0.0),
    }
    values.update(overrides)
    return CameraCalibration(**values)


def head(t=0.0, person="person-1", crop=None):
    return HeadObservation(person, "track-1", t, 640, 480, (320.0, 240.0), crop)


class FixedEstimator:
    estimator_version = "test"

    def __init__(self, yaw=0.0, pitch=0.0, confidence=0.95):
        self.values = {"yaw_rad": yaw, "pitch_rad": pitch, "confidence": confidence}

    def estimate(self, crop):
        return self.values


def test_calibrated_forward_gaze_hits_nearest_target():
    near = GazeTarget("near", (-1, -1, 3), (1, 1, 4))
    far = GazeTarget("far", (-1, -1, 6), (1, 1, 7))
    result = CalibratedGazePipeline(FixedEstimator()).process(head(), calibration(), [far, near])
    assert result.valid is True
    assert result.coordinate_frame == "world"
    assert result.gaze_target_id == "near"
    assert result.calibration_version == "2026-01"
    assert result.direction == pytest.approx((0, 0, 1))


def test_missing_calibration_never_fabricates_world_gaze():
    result = CalibratedGazePipeline(FixedEstimator()).process(head(), None, [
        GazeTarget("target", (-1, -1, 1), (1, 1, 2))
    ])
    assert result.valid is False
    assert result.coordinate_frame == "camera"
    assert result.origin is None and result.direction is None
    assert result.gaze_target_id is None
    assert result.calibration_id is None


def test_confidence_below_threshold_is_not_valid_or_targeted():
    target = GazeTarget("target", (-1, -1, 1), (1, 1, 2))
    result = CalibratedGazePipeline(FixedEstimator(confidence=0.2)).process(head(), calibration(), [target])
    assert result.valid is False
    assert result.gaze_target_id is None


def test_camera_rotation_transforms_direction():
    rotation = ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (-1.0, 0.0, 0.0))
    cam = calibration(rotation_camera_to_world=rotation, translation_camera_to_world=(10, 2, 3))
    result = CalibratedGazePipeline(FixedEstimator()).process(head(), cam)
    assert result.direction == pytest.approx((1, 0, 0))
    assert result.origin == (10, 2, 3)


def test_dimension_mismatch_is_rejected():
    h = HeadObservation("p", "t", 0, 320, 240, (100, 100))
    with pytest.raises(GazeDataError, match="dimensions"):
        CalibratedGazePipeline(FixedEstimator()).process(h, calibration())


def test_nonzero_distortion_requires_undistorted_input():
    cam = calibration(distortion=(0.1, -0.02, 0, 0, 0))
    with pytest.raises(GazeDataError, match="undistort"):
        cam.pixel_ray_camera((320, 240))


def test_invalid_rotation_rejected():
    with pytest.raises(GazeDataError, match="orthonormal"):
        calibration(rotation_camera_to_world=((2, 0, 0), (0, 1, 0), (0, 0, 1)))


def test_ray_box_intersection_respects_nearest_and_misses():
    box = GazeTarget("box", (1, -1, 2), (2, 1, 3))
    assert raycast_targets((0, 0, 0), (0, 0, 1), [box]) is None
    assert raycast_targets((0, 0, 0), (1, 0, 2), [box]) == "box"


def test_dwell_accumulates_and_resets_on_target_change():
    dwell = DwellTracker(interruption_tolerance_ms=100)
    assert dwell.update("p", "a", 0.0, True) == 0
    assert dwell.update("p", "a", 0.1, True) == pytest.approx(100)
    assert dwell.update("p", "a", 0.15, True) == pytest.approx(150)
    assert dwell.update("p", "b", 0.2, True) == 0
    assert dwell.update("p", "b", 0.3, True) == pytest.approx(100)


def test_dwell_tolerates_short_invalid_gap_but_not_long_gap():
    dwell = DwellTracker(interruption_tolerance_ms=150)
    dwell.update("p", "a", 0, True)
    assert dwell.update("p", None, 0.1, False) == pytest.approx(100)
    assert dwell.update("p", "a", 0.2, True) == pytest.approx(200)
    dwell.update("p", None, 0.25, False)
    assert dwell.update("p", "a", 0.5, True) == 0


def test_dwell_timestamps_must_be_monotonic():
    dwell = DwellTracker()
    dwell.update("p", "a", 1, True)
    with pytest.raises(GazeDataError, match="monotonic"):
        dwell.update("p", "a", 0.5, True)


def test_l2cs_adapter_uses_injected_predictor_without_model_download():
    adapter = L2CSNetAdapter(lambda crop: {"yaw_rad": 0.1, "pitch_rad": -0.2, "confidence": 0.8})
    assert adapter.estimate(object()) == {"yaw_rad": 0.1, "pitch_rad": -0.2, "confidence": 0.8}


def test_l2cs_adapter_rejects_invalid_confidence():
    adapter = L2CSNetAdapter(lambda crop: {"yaw_rad": 0, "pitch_rad": 0, "confidence": 2})
    with pytest.raises(GazeDataError):
        adapter.estimate(None)


def test_output_serialization_is_versioned_and_explicit():
    target = GazeTarget("roi", (-1, -1, 1), (1, 1, 2))
    payload = CalibratedGazePipeline(FixedEstimator()).process(head(), calibration(), [target]).to_dict()
    assert payload["schema_version"] == "1.0"
    assert payload["calibration"] == {"id": "cam-a", "version": "2026-01"}
    assert payload["gaze_target_id"] == "roi"
    assert payload["coordinate_frame"] == "world"

def test_dwell_is_independent_per_person_and_counts_short_invalid_gap():
    dwell = DwellTracker(interruption_tolerance_ms=150)
    assert dwell.update("p1", "a", 0.0, True) == 0
    assert dwell.update("p2", "a", 0.0, True) == 0
    assert dwell.update("p1", None, 0.1, False) == pytest.approx(100)
    assert dwell.update("p1", "a", 0.2, True) == pytest.approx(200)
    assert dwell.update("p2", "a", 0.1, True) == pytest.approx(100)


def test_invalid_dwell_gap_longer_than_tolerance_resets_immediately():
    dwell = DwellTracker(interruption_tolerance_ms=100)
    dwell.update("p", "a", 0.0, True)
    assert dwell.update("p", None, 0.2, False) == 0
    assert dwell.update("p", "a", 0.25, True) == 0


def test_target_geometry_rejects_non_finite_and_inverted_bounds():
    with pytest.raises(GazeDataError):
        GazeTarget("bad", (0, 0, 0), (float("nan"), 1, 1))
    with pytest.raises(GazeDataError):
        GazeTarget("bad", (2, 0, 0), (1, 1, 1))
