"""Calibrated, provider-neutral 3D gaze projection and dwell analytics.

All gaze coordinates are evidence, not identity or intent. Person IDs are supplied by
the caller's tracking/association layer; this module never performs re-identification.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol


class GazeDataError(ValueError):
    """Raised when gaze, calibration, or geometry input is invalid."""


Vector3 = tuple[float, float, float]
Matrix3 = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise GazeDataError(f"{name} must be a finite number")
    return float(value)


def _vector3(value: Sequence[float], name: str) -> Vector3:
    if isinstance(value, (str, bytes)) or len(value) != 3:
        raise GazeDataError(f"{name} must contain exactly three numbers")
    return tuple(_finite(v, name) for v in value)  # type: ignore[return-value]


def _normalize(v: Vector3) -> Vector3:
    norm = math.sqrt(sum(x * x for x in v))
    if norm <= 1e-12:
        raise GazeDataError("gaze direction must not be zero")
    return (v[0] / norm, v[1] / norm, v[2] / norm)


def _mat_vec(matrix: Matrix3, vector: Vector3) -> Vector3:
    return tuple(sum(matrix[r][c] * vector[c] for c in range(3)) for r in range(3))  # type: ignore[return-value]


@dataclass(frozen=True)
class CameraCalibration:
    """Versioned pinhole camera calibration.

    rotation_camera_to_world and translation_camera_to_world define the camera
    pose in world coordinates: p_world = R * p_camera + t.
    Distortion coefficients are retained as metadata; callers must undistort
    pixels before deriving rays when coefficients are non-zero.
    """

    calibration_id: str
    version: str
    image_width: int
    image_height: int
    intrinsic: Matrix3
    rotation_camera_to_world: Matrix3
    translation_camera_to_world: Vector3
    distortion: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if not self.calibration_id.strip() or not self.version.strip():
            raise GazeDataError("calibration_id and version are required")
        if self.image_width < 1 or self.image_height < 1:
            raise GazeDataError("calibration image dimensions must be positive")
        for name, matrix in (("intrinsic", self.intrinsic), ("rotation", self.rotation_camera_to_world)):
            if len(matrix) != 3 or any(len(row) != 3 for row in matrix):
                raise GazeDataError(f"{name} must be a 3x3 matrix")
            for row in matrix:
                for value in row:
                    _finite(value, name)
        if abs(self.intrinsic[2][2]) < 1e-12 or abs(self.intrinsic[0][0]) < 1e-12 or abs(self.intrinsic[1][1]) < 1e-12:
            raise GazeDataError("intrinsic matrix has invalid focal lengths")
        # Rotation must be approximately orthonormal and right-handed.
        rows = self.rotation_camera_to_world
        for i in range(3):
            for j in range(3):
                dot = sum(rows[i][k] * rows[j][k] for k in range(3))
                if abs(dot - (1.0 if i == j else 0.0)) > 1e-3:
                    raise GazeDataError("rotation matrix must be orthonormal")
        det = (
            rows[0][0] * (rows[1][1] * rows[2][2] - rows[1][2] * rows[2][1])
            - rows[0][1] * (rows[1][0] * rows[2][2] - rows[1][2] * rows[2][0])
            + rows[0][2] * (rows[1][0] * rows[2][1] - rows[1][1] * rows[2][0])
        )
        if abs(det - 1.0) > 1e-3:
            raise GazeDataError("rotation matrix must be right-handed with determinant +1")
        _vector3(self.translation_camera_to_world, "translation")
        for value in self.distortion:
            _finite(value, "distortion")

    @property
    def camera_origin_world(self) -> Vector3:
        return self.translation_camera_to_world

    def pixel_ray_camera(self, pixel: tuple[float, float]) -> Vector3:
        """Return normalized camera ray for an already-undistorted pixel."""
        u, v = _finite(pixel[0], "pixel x"), _finite(pixel[1], "pixel y")
        if self.distortion and any(abs(value) > 1e-12 for value in self.distortion):
            raise GazeDataError("undistort pixels before ray projection when distortion is non-zero")
        k = self.intrinsic
        # General inverse for the upper-triangular pinhole K matrix.
        y = (v - k[1][2]) / k[1][1]
        x = (u - k[0][2] - k[0][1] * y) / k[0][0]
        return _normalize((x, y, 1.0))

    def camera_direction_to_world(self, direction: Vector3) -> Vector3:
        return _normalize(_mat_vec(self.rotation_camera_to_world, _normalize(direction)))


@dataclass(frozen=True)
class HeadObservation:
    """A head/eye crop already associated with an upstream scene-local person ID."""

    person_id: str
    track_id: str
    timestamp_seconds: float
    image_width: int
    image_height: int
    eye_center_px: tuple[float, float]
    crop: Any = field(compare=False, repr=False, default=None)

    def __post_init__(self) -> None:
        if not self.person_id.strip() or not self.track_id.strip():
            raise GazeDataError("person_id and track_id are required")
        if _finite(self.timestamp_seconds, "timestamp_seconds") < 0:
            raise GazeDataError("timestamp_seconds must be non-negative")
        if self.image_width < 1 or self.image_height < 1:
            raise GazeDataError("head observation dimensions must be positive")
        x, y = self.eye_center_px
        if not (0 <= _finite(x, "eye x") < self.image_width and 0 <= _finite(y, "eye y") < self.image_height):
            raise GazeDataError("eye center must be inside the source image")


class GazeEstimator(Protocol):
    """Plug-in interface for local or BYOK gaze models."""

    estimator_version: str

    def estimate(self, crop: Any) -> dict[str, float]:
        """Return yaw_rad, pitch_rad, and confidence for a head/eye crop."""


class L2CSNetAdapter:
    """Thin adapter for a caller-supplied L2CS-Net predictor and weights.

    No weights are downloaded and no inference service is called. The predictor
    is responsible for loading the user's local model/checkpoint and returning
    yaw/pitch in radians plus confidence.
    """

    estimator_version = "l2cs-net-adapter-v1"

    def __init__(self, predictor: Callable[[Any], dict[str, float]]) -> None:
        if not callable(predictor):
            raise GazeDataError("L2CS-Net predictor must be callable")
        self.predictor = predictor

    def estimate(self, crop: Any) -> dict[str, float]:
        result = self.predictor(crop)
        if not isinstance(result, dict):
            raise GazeDataError("gaze predictor must return an object")
        yaw = _finite(result.get("yaw_rad"), "yaw_rad")
        pitch = _finite(result.get("pitch_rad"), "pitch_rad")
        confidence = _finite(result.get("confidence"), "confidence")
        if not 0 <= confidence <= 1:
            raise GazeDataError("gaze confidence must be between 0 and 1")
        return {"yaw_rad": yaw, "pitch_rad": pitch, "confidence": confidence}


@dataclass(frozen=True)
class GazeTarget:
    """Axis-aligned world-space target volume (ROI or object proxy)."""

    target_id: str
    minimum: Vector3
    maximum: Vector3

    def __post_init__(self) -> None:
        if not isinstance(self.target_id, str) or not self.target_id.strip():
            raise GazeDataError("target_id is required")
        minimum = _vector3(self.minimum, "target minimum")
        maximum = _vector3(self.maximum, "target maximum")
        for axis in range(3):
            if minimum[axis] > maximum[axis]:
                raise GazeDataError("target minimum must not exceed maximum")


@dataclass(frozen=True)
class GazeObservation:
    schema_version: str
    timestamp_seconds: float
    person_id: str
    track_id: str
    calibration_id: str | None
    calibration_version: str | None
    valid: bool
    coordinate_frame: str
    origin: Vector3 | None
    direction: Vector3 | None
    gaze_target_id: str | None
    confidence: float
    dwell_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "timestamp_seconds": self.timestamp_seconds,
            "person_id": self.person_id,
            "track_id": self.track_id,
            "calibration": {
                "id": self.calibration_id, "version": self.calibration_version
            } if self.calibration_id else None,
            "valid": self.valid,
            "coordinate_frame": self.coordinate_frame,
            "origin": list(self.origin) if self.origin else None,
            "direction": list(self.direction) if self.direction else None,
            "gaze_target_id": self.gaze_target_id,
            "confidence": self.confidence,
            "dwell_ms": self.dwell_ms,
        }


def raycast_targets(origin: Vector3, direction: Vector3, targets: Sequence[GazeTarget]) -> str | None:
    """Return nearest positive ray/AABB hit; ties are stable by target_id."""
    d = _normalize(direction)
    hits: list[tuple[float, str]] = []
    for target in targets:
        t_min, t_max = 0.0, math.inf
        for axis in range(3):
            if abs(d[axis]) < 1e-12:
                if origin[axis] < target.minimum[axis] or origin[axis] > target.maximum[axis]:
                    t_min, t_max = math.inf, -math.inf
                    break
                continue
            a = (target.minimum[axis] - origin[axis]) / d[axis]
            b = (target.maximum[axis] - origin[axis]) / d[axis]
            t_min = max(t_min, min(a, b))
            t_max = min(t_max, max(a, b))
            if t_max < t_min:
                break
        if t_max >= max(t_min, 0.0) and math.isfinite(t_min):
            hits.append((max(t_min, 0.0), target.target_id))
    return min(hits)[1] if hits else None


class DwellTracker:
    """Accumulate target dwell per person with a configurable interruption grace."""

    def __init__(self, interruption_tolerance_ms: float = 150.0) -> None:
        tolerance = _finite(interruption_tolerance_ms, "interruption_tolerance_ms")
        if tolerance < 0:
            raise GazeDataError("interruption_tolerance_ms must be non-negative")
        self.interruption_tolerance_ms = tolerance
        # target, first-seen timestamp, last observation timestamp, accumulated dwell
        self._state: dict[str, tuple[str, float, float, float]] = {}

    def update(self, person_id: str, target_id: str | None, timestamp_seconds: float, valid: bool) -> float:
        if not isinstance(person_id, str) or not person_id.strip():
            raise GazeDataError("person_id is required")
        timestamp = _finite(timestamp_seconds, "timestamp_seconds")
        if timestamp < 0:
            raise GazeDataError("timestamp_seconds must be non-negative")
        previous = self._state.get(person_id)
        if previous and timestamp < previous[2]:
            raise GazeDataError("dwell timestamps must be monotonic per person")
        if not valid or target_id is None:
            if previous is None:
                return 0.0
            delta_ms = (timestamp - previous[2]) * 1000
            if delta_ms > self.interruption_tolerance_ms:
                self._state.pop(person_id, None)
                return 0.0
            dwell = previous[3] + delta_ms
            self._state[person_id] = (previous[0], previous[1], timestamp, dwell)
            return dwell
        if previous and previous[0] == target_id:
            delta_ms = (timestamp - previous[2]) * 1000
            if delta_ms <= self.interruption_tolerance_ms:
                dwell = previous[3] + delta_ms
                started = previous[1]
            else:
                dwell, started = 0.0, timestamp
        else:
            dwell, started = 0.0, timestamp
        self._state[person_id] = (target_id, started, timestamp, dwell)
        return dwell

    def reset(self, person_id: str | None = None) -> None:
        if person_id is None:
            self._state.clear()
        else:
            self._state.pop(person_id, None)


class CalibratedGazePipeline:
    """Associate head crops, estimate gaze, project to world, raycast and track dwell."""

    def __init__(self, estimator: GazeEstimator, *, min_confidence: float = 0.5,
                 dwell_tracker: DwellTracker | None = None) -> None:
        threshold = _finite(min_confidence, "min_confidence")
        if not 0 <= threshold <= 1:
            raise GazeDataError("min_confidence must be between 0 and 1")
        self.estimator = estimator
        self.min_confidence = threshold
        self.dwell = dwell_tracker or DwellTracker()

    def process(self, head: HeadObservation, calibration: CameraCalibration | None,
                targets: Sequence[GazeTarget] = ()) -> GazeObservation:
        estimate = self.estimator.estimate(head.crop)
        yaw = _finite(estimate.get("yaw_rad"), "yaw_rad")
        pitch = _finite(estimate.get("pitch_rad"), "pitch_rad")
        confidence = _finite(estimate.get("confidence"), "confidence")
        if not 0 <= confidence <= 1:
            raise GazeDataError("gaze confidence must be between 0 and 1")
        if calibration is None:
            self.dwell.update(head.person_id, None, head.timestamp_seconds, False)
            return GazeObservation("1.0", head.timestamp_seconds, head.person_id, head.track_id,
                                   None, None, False, "camera", None, None, None, confidence, 0.0)
        if (head.image_width, head.image_height) != (calibration.image_width, calibration.image_height):
            raise GazeDataError("head frame dimensions do not match calibration dimensions")
        # Camera convention: +X right, +Y down, +Z forward.
        camera_direction = _normalize((
            math.cos(pitch) * math.sin(yaw), math.sin(pitch),
            math.cos(pitch) * math.cos(yaw),
        ))
        world_direction = calibration.camera_direction_to_world(camera_direction)
        valid = confidence >= self.min_confidence
        target_id = raycast_targets(calibration.camera_origin_world, world_direction, targets) if valid else None
        dwell_ms = self.dwell.update(head.person_id, target_id, head.timestamp_seconds, valid and target_id is not None)
        return GazeObservation("1.0", head.timestamp_seconds, head.person_id, head.track_id,
                               calibration.calibration_id, calibration.version, valid, "world",
                               calibration.camera_origin_world, world_direction, target_id,
                               confidence, dwell_ms)
