"""Optional OpenCV frame sampling for local, evidence-backed vision adapters.

This module does not infer emotion or sentiment. Filmmaker intent is canonical;
a configured FrameAnalyzer supplies observed expression/delivery labels and
confidence. The continuity evaluator compares those labels with explicit constraints.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Protocol

from .project import ProjectDataError


class FrameAnalyzer(Protocol):
    """A model-backed detector that returns normalized observations for one frame."""

    evaluator_version: str

    def analyze(
        self, frame: Any, timestamp_seconds: float, shot: dict[str, Any]
    ) -> dict[str, Any]:
        """Return frame-level entity observations and evidence metadata."""


class OpenCVVisionProvider:
    """Sample local video frames with OpenCV and delegate detection to a model adapter.

    asset_resolver maps an AssetReference URI to a local video path.
    state_builder merges frame-level detections into the canonical ObservedState.
    No default emotion classifier is bundled: sentiment and emotional intent are
    never guessed from facial geometry.
    """

    def __init__(
        self,
        asset_resolver: Callable[[dict[str, Any]], str | Path],
        analyzer: FrameAnalyzer,
        state_builder: Callable[
            [dict[str, Any], dict[str, Any], list[dict[str, Any]]], dict[str, Any]
        ],
        *,
        sample_interval_seconds: float = 1.0,
        max_frames: int = 300,
    ) -> None:
        if sample_interval_seconds <= 0 or max_frames < 1:
            raise ValueError("Invalid vision sampling configuration")
        self.asset_resolver = asset_resolver
        self.analyzer = analyzer
        self.state_builder = state_builder
        self.sample_interval_seconds = sample_interval_seconds
        self.max_frames = max_frames
        self.evaluator_version = analyzer.evaluator_version

    async def observe(
        self, shot: dict[str, Any], source_asset: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            import cv2
        except ImportError as exc:
            raise ProjectDataError(
                "OpenCV is optional; install scenelock-sdk[vision] to inspect video frames"
            ) from exc

        path = Path(self.asset_resolver(source_asset))
        if not path.is_file():
            raise ProjectDataError(f"Resolved video asset does not exist: {path}")
        capture = cv2.VideoCapture(str(path))
        if not capture.isOpened():
            raise ProjectDataError(f"OpenCV could not open video asset: {path}")
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fps <= 0 or frame_count <= 0:
            capture.release()
            raise ProjectDataError("Video has no usable frame-rate or frame-count metadata")

        interval = max(1, int(round(fps * self.sample_interval_seconds)))
        frame_results: list[dict[str, Any]] = []
        frame_index = 0
        try:
            while frame_index < frame_count and len(frame_results) < self.max_frames:
                capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
                ok, frame = capture.read()
                if not ok:
                    break
                timestamp = frame_index / fps
                result = self.analyzer.analyze(frame, timestamp, shot)
                if not isinstance(result, dict):
                    raise ProjectDataError("FrameAnalyzer must return an object for every sampled frame")
                frame_results.append(result)
                frame_index += interval
        finally:
            capture.release()

        if not frame_results:
            raise ProjectDataError("No video frames could be sampled")
        observed = self.state_builder(shot, source_asset, frame_results)
        if not isinstance(observed, dict):
            raise ProjectDataError("Vision state_builder must return an ObservedState object")
        if observed.get("evaluator_version") != self.evaluator_version:
            raise ProjectDataError("Vision ObservedState evaluator_version must match analyzer")
        evidence: list[dict[str, Any]] = []
        for result in frame_results:
            evidence.extend(result.get("evidence", []))
        return {"observed_state": observed, "evidence": evidence}
