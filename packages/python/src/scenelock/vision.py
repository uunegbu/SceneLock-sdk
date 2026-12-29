"""Frame sampling and model-backed visual continuity analysis.

The model reports observable evidence only. Emotional intent remains filmmaker-authored.
A deterministic policy flags explicit contradictions such as an angry character smiling.
"""
from __future__ import annotations

import asyncio
import base64
import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from .project import ProjectDataError


class FrameAnalyzer(Protocol):
    """A model-backed detector that returns normalized observations for one frame."""

    evaluator_version: str

    def analyze(
        self, frame: Any, timestamp_seconds: float, shot: dict[str, Any]
    ) -> dict[str, Any]:
        """Return frame-level entity observations and evidence metadata."""


class OpenAICompatibleFrameAnalyzer:
    """Vision-language model adapter using an OpenAI-compatible chat-completions API.

    Configure SCENELOCK_VISION_API_KEY, SCENELOCK_VISION_BASE_URL and
    SCENELOCK_VISION_MODEL. It sends sampled JPEG frames and explicit shot direction.
    It never asks the model to infer sentiment, personality, intent, or identity from
    biometrics. It asks for observable expression, screen position and blocking evidence.
    """

    evaluator_version = "scenelock-vlm-1.1"

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        model: str | None = None,
        entity_catalog: dict[str, dict[str, Any]] | None = None,
        timeout_seconds: float = 60,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("SCENELOCK_VISION_API_KEY")
        if not self.api_key or not self.api_key.strip():
            raise ValueError("SCENELOCK_VISION_API_KEY is required")
        raw_base_url = base_url if base_url is not None else os.getenv("SCENELOCK_VISION_BASE_URL", "https://api.openai.com/v1")
        parsed_base = urllib.parse.urlsplit(raw_base_url.rstrip("/"))
        if (parsed_base.scheme != "https" or not parsed_base.hostname or parsed_base.username or parsed_base.password or parsed_base.query or parsed_base.fragment):
            raise ValueError("SCENELOCK_VISION_BASE_URL must be an HTTPS API URL without credentials, query, or fragment")
        self.base_url = raw_base_url.rstrip("/")
        self.model = model if model is not None else os.getenv("SCENELOCK_VISION_MODEL", "gpt-4.1-mini")
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("SCENELOCK_VISION_MODEL must not be empty")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("Vision model timeout_seconds must be a positive finite number")
        self.entity_catalog = entity_catalog or {}
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _content_text(response: dict[str, Any]) -> str:
        choices = response.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProjectDataError("Vision model response has no choices")
        if not isinstance(choices[0], dict):
            raise ProjectDataError("Vision model response choice must be an object")
        message = choices[0].get("message", {})
        if not isinstance(message, dict):
            raise ProjectDataError("Vision model response message must be an object")
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        raise ProjectDataError("Vision model response has no textual JSON content")

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                value = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ProjectDataError(f"Vision model HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise ProjectDataError(f"Vision model connection failed: {exc.reason}") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProjectDataError("Vision model returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise ProjectDataError("Vision model response must be a JSON object")
        return value

    def analyze(
        self, frame: Any, timestamp_seconds: float, shot: dict[str, Any]
    ) -> dict[str, Any]:
        if not math.isfinite(timestamp_seconds) or timestamp_seconds < 0:
            raise ProjectDataError("Frame timestamp must be a finite non-negative number")
        try:
            import cv2
        except ImportError as exc:
            raise ProjectDataError("Install scenelock-sdk[vision] to encode video frames") from exc
        ok, encoded = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
        if not ok:
            raise ProjectDataError("Could not encode sampled video frame")
        image = base64.b64encode(encoded.tobytes()).decode("ascii")
        intent = shot.get("intent") or {}
        entity_ids = list(shot.get("entity_ids") or [])
        catalog = {
            key: self.entity_catalog[key]
            for key in entity_ids if key in self.entity_catalog
        }
        performance = [
            item for item in intent.get("entity_performance", [])
            if item.get("entity_id") in entity_ids
        ]
        blocking = [
            item for item in intent.get("blocking", [])
            if item.get("entity_id") in entity_ids
        ]
        context = {
            "shot_id": shot.get("id"),
            "expected_entity_ids": entity_ids,
            "entity_visual_reference": catalog,
            "filmmaker_performance_direction": performance,
            "filmmaker_blocking": blocking,
            "dialogue": intent.get("dialogue", []),
            "action": intent.get("action"),
        }
        system = (
            "You are a frame-evidence observer for a film continuity system. "
            "Report only what is visibly supported by this single frame. "
            "Do not infer emotion, sentiment, personality, intention, relationships, "
            "or identity from facial biometrics. Match a known entity only using the "
            "provided visual reference and visible non-sensitive continuity cues. "
            "If uncertain, return null and low confidence. Do not invent positions, "
            "dialogue, vocal delivery, or off-camera events. A filmmaker's instructions "
            "are expected constraints, not proof of what the frame contains. "
            "Return one JSON object with keys entities and unregistered_entities. "
            "For each expected entity return entity_id, present (true/false/null), "
            "confidence (0..1), observed_facial_expression (observable labels such as "
            "smiling, laughing, frowning, mouth_open, neutral, eyes_closed, obscured, null), "
            "identity_match (true/false/null), appearance_match (true/false/null), "
            "blocking_match (true/false/null), gaze_match (true/false/null), "
            "screen_position (far_left/left/center/right/far_right/off_screen/null), "
            "body_orientation, head_orientation, and a short evidence_description. "
            "Compare only the supplied blocking and visual references. "
            "For unregistered people use a stable track_id within this shot, confidence, "
            "screen_position and evidence_description. Do not assign known entity IDs "
            "to unknown people. Do not return markdown or extra prose."
        )
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": [
                    {"type": "text", "text": json.dumps({
                        "timestamp_seconds": timestamp_seconds,
                        "filmmaker_context": context,
                    }, ensure_ascii=False)},
                    {"type": "image_url", "image_url": {
                        "url": f"data:image/jpeg;base64,{image}", "detail": "high"
                    }},
                ]},
            ],
        }
        response = self._request(payload)
        try:
            result = json.loads(self._content_text(response))
        except json.JSONDecodeError as exc:
            raise ProjectDataError("Vision model did not return valid JSON") from exc
        if not isinstance(result, dict):
            raise ProjectDataError("Vision model output must be a JSON object")
        if not isinstance(result.get("entities", []), list) or not isinstance(result.get("unregistered_entities", []), list):
            raise ProjectDataError("Vision model entities and unregistered_entities must be arrays")
        expected = set(entity_ids)
        entities = []
        seen_entities: set[str] = set()
        for item in result.get("entities", []):
            if not isinstance(item, dict) or not isinstance(item.get("entity_id"), str) or item.get("entity_id") not in expected:
                continue
            entity_id = item["entity_id"]
            if entity_id in seen_entities:
                continue
            seen_entities.add(entity_id)
            confidence = item.get("confidence", 0)
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
                confidence = 0.0
            expression = item.get("observed_facial_expression")
            if isinstance(expression, str):
                normalized = expression.strip().lower().replace("-", "_").replace(" ", "_")
                expression = {"smile": "smiling", "grin": "smiling", "grinning": "smiling", "laugh": "laughing", "frown": "frowning", "open_mouth": "mouth_open"}.get(normalized, normalized)
                if expression not in {"smiling", "laughing", "frowning", "mouth_open", "neutral", "eyes_closed", "obscured"}:
                    expression = None
            else:
                expression = None
            def tri_state(value: Any) -> bool | None:
                return value if isinstance(value, bool) else None
            position = item.get("screen_position")
            if not isinstance(position, str) or position not in {"far_left", "left", "center", "right", "far_right", "off_screen"}:
                position = None
            attributes = {
                "observed_facial_expression": expression,
                "identity_match": tri_state(item.get("identity_match")),
                "appearance_match": tri_state(item.get("appearance_match")),
                "blocking_match": tri_state(item.get("blocking_match")),
                "gaze_match": tri_state(item.get("gaze_match")),
                "screen_position": position,
                "body_orientation": item.get("body_orientation") if isinstance(item.get("body_orientation"), str) else None,
                "head_orientation": item.get("head_orientation") if isinstance(item.get("head_orientation"), str) else None,
            }
            description = item.get("evidence_description")
            entities.append({
                "entity_id": entity_id, "present": tri_state(item.get("present")),
                "confidence": float(confidence), "attributes": attributes,
                "evidence_description": description[:500] if isinstance(description, str) else "Frame inspected; no additional visual detail supplied.",
            })
        unregistered = []
        seen_tracks: set[str] = set()
        for item in result.get("unregistered_entities", []):
            if not isinstance(item, dict) or not isinstance(item.get("track_id"), str) or not item["track_id"].strip():
                continue
            track_id = item["track_id"][:128]
            if track_id in seen_tracks:
                continue
            seen_tracks.add(track_id)
            confidence = item.get("confidence", 0)
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
                confidence = 0.0
            position = item.get("screen_position")
            if not isinstance(position, str) or position not in {"far_left", "left", "center", "right", "far_right", "off_screen"}:
                position = None
            description = item.get("evidence_description")
            unregistered.append({
                "track_id": track_id, "confidence": float(confidence), "screen_position": position,
                "evidence_description": description[:500] if isinstance(description, str) else "Unregistered person detected.",
            })
        return {
            "timestamp_seconds": float(timestamp_seconds),
            "entities": entities,
            "unregistered_entities": unregistered,
        }


def build_observed_state(
    shot: dict[str, Any],
    source_asset: dict[str, Any],
    frame_results: list[dict[str, Any]],
    evaluator_version: str,
) -> dict[str, Any]:
    """Aggregate frame detections into a canonical ObservedState without inventing 3D data."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    unregistered: dict[str, list[dict[str, Any]]] = {}
    evidence: list[dict[str, Any]] = []
    for frame in frame_results:
        timestamp = float(frame.get("timestamp_seconds", 0))
        for item in frame.get("entities", []):
            if item.get("present") is False or not isinstance(item.get("entity_id"), str):
                continue
            confidence = item.get("confidence", 0)
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence):
                confidence = 0.0
            confidence = min(1.0, max(0.0, float(confidence)))
            grouped.setdefault(item["entity_id"], []).append({**item, "confidence": confidence, "_timestamp": timestamp})
            description = item.get("evidence_description")
            if description:
                evidence.append({
                    "id": str(uuid.uuid4()), "dimension": "expression",
                    "asset_id": source_asset["id"],
                    "frame_timestamp_seconds": timestamp,
                    "description": str(description),
                    "confidence": float(item.get("confidence", 0)),
                    "evaluator_version": evaluator_version,
                })
        for item in frame.get("unregistered_entities", []):
            if not isinstance(item.get("track_id"), str) or not item["track_id"]:
                continue
            key = item["track_id"]
            unregistered.setdefault(key, []).append({**item, "_timestamp": timestamp})
            evidence.append({
                "id": str(uuid.uuid4()), "dimension": "background",
                "asset_id": source_asset["id"],
                "frame_timestamp_seconds": timestamp,
                "description": str(item.get("evidence_description") or "Unregistered person detected."),
                "confidence": float(item.get("confidence", 0)),
                "evaluator_version": evaluator_version,
            })

    observations = []
    for entity_id, samples in grouped.items():
        best = max(samples, key=lambda item: item.get("confidence", 0))
        attributes = dict(best.get("attributes") or {})
        expressions = [
            item.get("attributes", {}).get("observed_facial_expression")
            for item in samples
            if item.get("attributes", {}).get("observed_facial_expression")
        ]
        if expressions:
            attributes["observed_facial_expression"] = max(dict.fromkeys(expressions), key=expressions.count)
            attributes["expression_samples"] = [
                {"timestamp_seconds": item["_timestamp"],
                 "expression": item.get("attributes", {}).get("observed_facial_expression"),
                 "confidence": item.get("confidence", 0)}
                for item in samples
                if item.get("attributes", {}).get("observed_facial_expression")
            ]
        performance = next(
            (item for item in (shot.get("intent") or {}).get("entity_performance", [])
             if item.get("entity_id") == entity_id), {}
        )
        emotion = str(performance.get("emotional_intent") or "").strip().lower()
        forbidden = set(performance.get("forbidden_expressions") or [])
        expected_expression = performance.get("facial_expression")
        reliable_expressions = [
            item.get("attributes", {}).get("observed_facial_expression")
            for item in samples
            if item.get("confidence", 0) >= 0.65
            and item.get("attributes", {}).get("observed_facial_expression")
        ]
        expression_conflict = (
            emotion == "angry" and any(value in {"smiling", "laughing", "grinning"} for value in reliable_expressions)
        ) or any(value in forbidden for value in reliable_expressions) or (
            bool(expected_expression) and any(value != expected_expression for value in reliable_expressions)
        )
        attributes["performance_consistency_match"] = False if expression_conflict else None
        for flag in ("identity_match", "appearance_match", "gaze_match"):
            values = [item.get("attributes", {}).get(flag) for item in samples]
            attributes[flag] = (
                False if any(value is False for value in values)
                else True if values and all(value is True for value in values)
                else None
            )
        attributes["blocking_match"] = (
            False if any(item.get("attributes", {}).get("blocking_match") is False for item in samples)
            else True if samples and all(item.get("attributes", {}).get("blocking_match") is True for item in samples)
            else None
        )
        observations.append({
            "entity_id": entity_id,
            "attributes": attributes,
            "confidence": sum(float(item.get("confidence", 0)) for item in samples) / len(samples),
        })

    # Stable shot-local IDs let the evaluator flag unregistered extras without facial recognition.
    namespace = uuid.UUID(source_asset["id"])
    for track_id, samples in unregistered.items():
        best = max(samples, key=lambda item: item.get("confidence", 0))
        observations.append({
            "entity_id": str(uuid.uuid5(namespace, track_id)),
            "attributes": {
                "unregistered_track_id": track_id,
                "screen_position": best.get("screen_position"),
            },
            "confidence": sum(float(item.get("confidence", 0)) for item in samples) / len(samples),
        })

    observed = {
        "id": str(uuid.uuid4()),
        "shot_id": shot["id"],
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "entity_observations": observations,
        "source_asset": source_asset,
        "evaluator_version": evaluator_version,
    }
    return {"observed_state": observed, "evidence": evidence}


class OpenCVVisionProvider:
    """Sample imported footage and run a configured model-backed frame analyzer.

    OpenCV decodes/samples the source. The injected analyzer performs visual inference.
    The default state builder aggregates frame observations and preserves timestamps.
    """

    def __init__(
        self,
        asset_resolver: Callable[[dict[str, Any]], str | Path],
        analyzer: FrameAnalyzer,
        state_builder: Callable[
            [dict[str, Any], dict[str, Any], list[dict[str, Any]]], dict[str, Any]
        ] | None = None,
        *,
        sample_interval_seconds: float = 1.0,
        max_frames: int = 300,
    ) -> None:
        if sample_interval_seconds <= 0 or max_frames < 1:
            raise ValueError("Invalid vision sampling configuration")
        self.asset_resolver = asset_resolver
        self.analyzer = analyzer
        self.state_builder = state_builder or (
            lambda shot, asset, frames: build_observed_state(
                shot, asset, frames, analyzer.evaluator_version
            )
        )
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
        interval = max(1, round(fps * self.sample_interval_seconds))
        frame_results: list[dict[str, Any]] = []
        frame_index = 0
        try:
            while frame_index < frame_count and len(frame_results) < self.max_frames:
                capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
                ok, frame = capture.read()
                if not ok:
                    break
                timestamp = frame_index / fps
                result = await asyncio.to_thread(self.analyzer.analyze, frame, timestamp, shot)
                if not isinstance(result, dict):
                    raise ProjectDataError("FrameAnalyzer must return an object for every sampled frame")
                frame_results.append(result)
                frame_index += interval
        finally:
            capture.release()
        if not frame_results:
            raise ProjectDataError("No video frames could be sampled")
        result = self.state_builder(shot, source_asset, frame_results)
        if not isinstance(result, dict) or not isinstance(result.get("observed_state"), dict):
            raise ProjectDataError("Vision state_builder must return observed_state and evidence")
        if result["observed_state"].get("evaluator_version") != self.evaluator_version:
            raise ProjectDataError("Vision ObservedState evaluator_version must match analyzer")
        return result
