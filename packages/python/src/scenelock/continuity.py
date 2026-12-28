"""Local-first scene population baselines and observed continuity evaluation."""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from .contracts import validate_contract
from .project import Project, ProjectDataError, _atomic_write, _json_read, _project_lock


def _now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _position(value: Any) -> tuple[float, float, float] | None:
    if not isinstance(value, dict) or not all(k in value for k in ("x", "y", "z")):
        return None
    try:
        return float(value["x"]), float(value["y"]), float(value["z"])
    except (TypeError, ValueError):
        return None


class ObservationProvider(Protocol):
    """Adapter for a CV or multimodal observer; it owns decoding and inference."""

    evaluator_version: str

    async def observe(
        self, shot: dict[str, Any], source_asset: dict[str, Any]
    ) -> dict[str, Any]:
        """Return a canonical ObservedState."""


class ContinuityPipeline:
    """Scene population baselines, observation ingestion, and continuity reports."""

    def __init__(self, project: Project):
        self.project = project
        self.root: Path = project.metadata_path
        self.baselines = self.root / "continuity" / "baselines"
        self.observations = self.root / "observed-states"
        self.reports = self.root / "continuity" / "reports"

    def create_baseline(
        self,
        scene_id: str,
        establishing_shot_id: str,
        interaction_state: dict[str, Any],
        approved_by: str,
    ) -> dict[str, Any]:
        """Freeze every establishing-shot participant and its spatial anchor."""
        self.project.get_scene(scene_id)
        shot = self.project.get_shot(establishing_shot_id)
        if shot["scene_id"] != scene_id:
            raise ProjectDataError("Establishing shot belongs to another scene")
        world = self.project.get_world_state(shot["world_state_id"])
        if world["status"] != "approved":
            raise ProjectDataError("Baseline requires an approved WorldState")
        if not isinstance(approved_by, str) or not approved_by.strip():
            raise ProjectDataError("approved_by is required")
        validate_contract("SceneInteractionState", interaction_state)
        people = interaction_state["participants"]
        ids = [x["entity_id"] for x in people]
        if len(ids) != len(set(ids)):
            raise ProjectDataError("Baseline participants must be unique")
        if not set(ids).issubset(set(shot["entity_ids"])):
            raise ProjectDataError(
                "Every baseline participant must be in establishing shot entity_ids"
            )
        states = {x["entity_id"]: x for x in world["entity_states"]}
        snapshots = []
        for person in people:
            eid = person["entity_id"]
            if eid not in states:
                raise ProjectDataError(
                    f"Baseline participant {eid} is absent from WorldState"
                )
            pos = _position(person.get("world_position"))
            if pos is None:
                raise ProjectDataError(
                    f"Baseline participant {eid} requires world_position"
                )
            entity, state = self.project.get_entity(eid), states[eid]
            snapshots.append(
                {
                    "entity_id": eid,
                    "entity_type": entity["entity_type"],
                    "name": entity["name"],
                    "visual_traits": entity["visual_traits"],
                    "outfit_id": state.get(
                        "outfit_id", entity.get("default_outfit_id")
                    ),
                    "state": state.get("state", {}),
                    "world_position": {"x": pos[0], "y": pos[1], "z": pos[2]},
                }
            )
        baseline = {
            "id": str(uuid.uuid4()),
            "project_id": self.project.state["id"],
            "scene_id": scene_id,
            "establishing_shot_id": establishing_shot_id,
            "world_state_id": world["id"],
            "created_at": _now(),
            "approved_by": approved_by.strip(),
            "interaction_state": interaction_state,
            "entity_snapshots": snapshots,
            "scene_snapshot": self.project.get_scene(scene_id),
        }
        validate_contract("SceneContinuityBaseline", baseline)
        path = self.baselines / f"{scene_id}.json"
        with _project_lock(self.root):
            if path.exists():
                raise ProjectDataError(
                    "Scene continuity baselines are immutable once created"
                )
            _atomic_write(path, baseline)
        return baseline

    def get_baseline(self, scene_id: str) -> dict[str, Any]:
        item = _json_read(self.baselines / f"{scene_id}.json")
        validate_contract("SceneContinuityBaseline", item)
        if (
            item["scene_id"] != scene_id
            or item["project_id"] != self.project.state["id"]
        ):
            raise ProjectDataError("Scene continuity baseline identity mismatch")
        return item

    def list_baselines(self) -> list[dict[str, Any]]:
        if not self.baselines.exists():
            return []
        return [
            self.get_baseline(p.stem) for p in sorted(self.baselines.glob("*.json"))
        ]

    def record_observed_state(self, observed: dict[str, Any]) -> dict[str, Any]:
        """Persist normalized observations from a human or observer adapter."""
        validate_contract("ObservedState", observed)
        shot = self.project.get_shot(observed["shot_id"])
        imported = shot.get("imported_asset")
        if (
            not isinstance(imported, dict)
            or imported.get("id") != observed["source_asset"]["id"]
        ):
            raise ProjectDataError(
                "ObservedState source_asset must match shot.imported_asset"
            )
        if observed.get("interaction_state") is not None:
            validate_contract("SceneInteractionState", observed["interaction_state"])
        path = self.observations / f"{observed['id']}.json"
        with _project_lock(self.root):
            if path.exists():
                raise ProjectDataError(
                    "ObservedState IDs are immutable and cannot be reused"
                )
            _atomic_write(path, observed)
        return observed

    def get_observed_state(self, observed_state_id: str) -> dict[str, Any]:
        item = _json_read(self.observations / f"{observed_state_id}.json")
        validate_contract("ObservedState", item)
        if item["id"] != observed_state_id:
            raise ProjectDataError("ObservedState identity mismatch")
        return item

    def list_observed_states(self, shot_id: str | None = None) -> list[dict[str, Any]]:
        if not self.observations.exists():
            return []
        items = [
            self.get_observed_state(p.stem)
            for p in sorted(self.observations.glob("*.json"))
        ]
        return [x for x in items if shot_id is None or x["shot_id"] == shot_id]

    async def inspect(
        self, shot_id: str, provider: ObservationProvider
    ) -> dict[str, Any]:
        """Run a supplied observer, persist its output, and evaluate it."""
        shot = self.project.get_shot(shot_id)
        asset = shot.get("imported_asset")
        if not isinstance(asset, dict):
            raise ProjectDataError("Shot has no imported_asset to inspect")
        result = await provider.observe(shot, asset)
        if not isinstance(result, dict):
            raise ProjectDataError("ObservationProvider must return an object")
        observed = result.get("observed_state")
        if (
            not isinstance(observed, dict)
            or observed.get("evaluator_version") != provider.evaluator_version
        ):
            raise ProjectDataError(
                "Observer must return observed_state with its declared evaluator_version"
            )
        saved = self.record_observed_state(observed)
        return self.evaluate(shot_id, saved["id"], evidence=result.get("evidence", []))

    def evaluate(
        self,
        shot_id: str,
        observed_state_id: str,
        *,
        position_tolerance: float = 0.25,
        minimum_confidence: float = 0.60,
        evidence: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Compare scene population, identity, outfit, and spatial anchors."""
        if position_tolerance < 0 or not 0 <= minimum_confidence <= 1:
            raise ValueError("Invalid continuity evaluation thresholds")
        shot = self.project.get_shot(shot_id)
        observed = self.get_observed_state(observed_state_id)
        if observed["shot_id"] != shot_id:
            raise ProjectDataError("ObservedState belongs to another shot")
        baseline = self.get_baseline(shot["scene_id"])
        world = self.project.get_world_state(shot["world_state_id"])
        if world["status"] != "approved":
            raise ProjectDataError("Evaluation requires an approved WorldState")
        base = {x["entity_id"]: x for x in baseline["entity_snapshots"]}
        current = {x["entity_id"]: x for x in world["entity_states"]}
        items = observed.get("entity_observations", [])
        counts: dict[str, int] = {}
        for item in items:
            counts[item["entity_id"]] = counts.get(item["entity_id"], 0) + 1
        actual = {x["entity_id"]: x for x in items}
        interaction = observed.get("interaction_state") or {}
        spatial_participants = interaction.get("participants", [])
        spatial_ids = [x["entity_id"] for x in spatial_participants]
        positions = {
            x["entity_id"]: _position(x.get("world_position"))
            for x in spatial_participants
        }
        violations: list[dict[str, Any]] = []
        penalties: dict[str, list[float]] = {
            "scene_population": [],
            "identity": [],
            "spatial": [],
            "outfit": [],
            "confidence": [],
            "props": [],
            "gaze": [],
            "dialogue": [],
            "action": [],
            "performance": [],
            "blocking": [],
        }
        performance_intent = {
            item["entity_id"]: item
            for item in (shot.get("intent") or {}).get("entity_performance", [])
        }
        blocking_intent = {
            item["entity_id"]: item
            for item in (shot.get("intent") or {}).get("blocking", [])
        }
        policy = shot.get("continuity_policy") or {}
        gates = set(
            policy.get(
                "hard_gates",
                [
                    "missing_expected_entity",
                    "unregistered_scene_entity",
                    "duplicate_entity",
                    "duplicate_spatial_track",
                    "unexpected_entity",
                    "spatial_position_drift",
                    "identity_mismatch",
                    "outfit_mismatch",
                    "prop_state_mismatch",
                    "camera_axis_crossing",
                    "scene_environment_drift",
                    "facial_expression_mismatch",
                    "vocal_delivery_mismatch",
                    "blocking_mismatch",
                    "emotional_expression_conflict",
                ],
            )
        )
        weights = {
            "info": 0.0,
            "low": 0.05,
            "medium": 0.10,
            "high": 0.20,
            "critical": 0.35,
        }

        def add(code: str, dimension: str, severity: str, message: str) -> None:
            hard = code in gates
            final = "critical" if hard else severity
            violations.append(
                {
                    "code": code,
                    "dimension": dimension,
                    "severity": final,
                    "message": message,
                    "hard_gate": hard,
                }
            )
            penalties.setdefault(dimension, []).append(weights[final])

        required = set(shot["entity_ids"])
        for eid in sorted(required):
            if eid not in base:
                add(
                    "unregistered_scene_entity",
                    "scene_population",
                    "high",
                    f"Shot entity {eid} is not in the approved scene population.",
                )
            elif eid not in actual:
                add(
                    "missing_expected_entity",
                    "scene_population",
                    "high",
                    f"Expected entity {base[eid]['name']} is missing from the observed shot.",
                )
        for eid, count in counts.items():
            if count > 1:
                add(
                    "duplicate_entity",
                    "identity",
                    "high",
                    f"Entity {eid} was detected {count} times.",
                )
            if eid not in base:
                add(
                    "unexpected_entity",
                    "scene_population",
                    "medium",
                    f"Observed entity {eid} is not registered in the scene baseline.",
                )
        if not observed.get("interaction_state"):
            add(
                "interaction_state_missing",
                "spatial",
                "medium",
                "No participant positions were supplied; spatial continuity cannot be verified.",
            )
        if len(spatial_ids) != len(set(spatial_ids)):
            add(
                "duplicate_spatial_track",
                "spatial",
                "high",
                "An entity has more than one observed spatial track in this shot.",
            )
        baseline_camera = baseline["interaction_state"]
        observed_camera = observed.get("interaction_state") or {}
        if (
            observed_camera.get("camera_side") == "crossing"
            and not observed_camera.get("intentional_axis_crossing", False)
            or (
                baseline_camera.get("camera_side") in {"A", "B"}
                and observed_camera.get("camera_side") in {"A", "B"}
                and baseline_camera["camera_side"] != observed_camera["camera_side"]
                and not observed_camera.get("intentional_axis_crossing", False)
            )
        ):
            add(
                "camera_axis_crossing",
                "spatial",
                "high",
                "Camera crossed the established scene axis without an explicit intentional crossing.",
            )
        expected_scene = {
            **baseline["scene_snapshot"],
            **(world.get("scene_state") or {}),
        }
        actual_scene = observed.get("scene_state")
        if actual_scene is None and any(
            k in expected_scene
            for k in (
                "location_entity_id",
                "time_of_day",
                "weather",
                "lighting",
                "environment",
            )
        ):
            add(
                "scene_environment_unverified",
                "environment",
                "medium",
                "Observed scene environment was not supplied.",
            )
        elif actual_scene is not None:
            for key in (
                "location_entity_id",
                "time_of_day",
                "weather",
                "lighting",
                "environment",
            ):
                if key in expected_scene and key not in actual_scene:
                    add(
                        "scene_environment_unverified",
                        "environment",
                        "medium",
                        f"Observer did not provide scene {key}.",
                    )
                elif key in expected_scene and expected_scene.get(
                    key
                ) != actual_scene.get(key):
                    add(
                        "scene_environment_drift",
                        "environment",
                        "high",
                        f"Observed scene {key} differs from approved scene state.",
                    )
        for eid, item in actual.items():
            expected = base.get(eid)
            if expected is None:
                continue
            attributes = item.get("attributes", {})
            if (
                attributes.get("identity_match") is False
                or attributes.get("appearance_match") is False
            ):
                add(
                    "identity_mismatch",
                    "identity",
                    "high",
                    f"Observed appearance does not match registered identity for {expected['name']}.",
                )
            if attributes.get("prop_state_match") is False:
                add(
                    "prop_state_mismatch",
                    "props",
                    "high",
                    f"Observed prop state differs from the approved state for {expected['name']}.",
                )
            if attributes.get("gaze_match") is False:
                add(
                    "gaze_mismatch",
                    "gaze",
                    "medium",
                    f"Gaze direction differs from the shot intent for {expected['name']}.",
                )
            if attributes.get("dialogue_match") is False:
                add(
                    "dialogue_mismatch",
                    "dialogue",
                    "high",
                    f"Observed dialogue attribution or delivery differs for {expected['name']}.",
                )
            if attributes.get("action_match") is False:
                add(
                    "action_mismatch",
                    "action",
                    "medium",
                    f"Observed action differs from the shot intent for {expected['name']}.",
                )
            intent = performance_intent.get(eid, {})
            observed_expression = attributes.get("observed_facial_expression")
            expected_expression = intent.get("facial_expression")
            forbidden_expressions = set(intent.get("forbidden_expressions") or [])
            emotional_intent = str(intent.get("emotional_intent") or "").strip().lower()
            if attributes.get("performance_consistency_match") is False or (
                emotional_intent == "angry"
                and observed_expression in {"smiling", "laughing", "grinning"}
            ):
                add(
                    "emotional_expression_conflict", "performance", "high",
                    f"Observed expression for {expected['name']} conflicts with the filmmaker's explicit emotional direction.",
                )
            if (expected_expression or forbidden_expressions or emotional_intent == "angry") and observed_expression is None:
                add(
                    "facial_expression_unverified", "performance", "medium",
                    f"Facial expression for {expected['name']} was not verified against the explicit shot direction.",
                )
            elif (
                (expected_expression and observed_expression != expected_expression)
                or observed_expression in forbidden_expressions
            ):
                add(
                    "facial_expression_mismatch", "performance", "high",
                    f"Observed facial expression for {expected['name']} conflicts with an explicit filmmaker constraint.",
                )
            expected_delivery = intent.get("vocal_delivery")
            observed_delivery = attributes.get("observed_vocal_delivery")
            if expected_delivery and observed_delivery is None:
                add(
                    "vocal_delivery_unverified", "performance", "medium",
                    f"Vocal delivery for {expected['name']} was not verified against the explicit shot direction.",
                )
            elif expected_delivery and observed_delivery != expected_delivery:
                add(
                    "vocal_delivery_mismatch", "performance", "high",
                    f"Observed vocal delivery for {expected['name']} differs from the filmmaker's explicit direction.",
                )
            if eid in blocking_intent and attributes.get("blocking_match") is False:
                add(
                    "blocking_mismatch", "blocking", "high",
                    f"Observed blocking for {expected['name']} differs from the explicit shot blocking.",
                )
            elif eid in blocking_intent and attributes.get("blocking_match") is not True:
                add(
                    "blocking_unverified", "blocking", "medium",
                    f"Blocking for {expected['name']} was not verified against the explicit shot blocking.",
                )
            if float(item["confidence"]) < minimum_confidence:
                add(
                    "low_observation_confidence",
                    "confidence",
                    "low",
                    f"Observation confidence for {expected['name']} is below {minimum_confidence:.2f}.",
                )
            state = current.get(eid, {}).get("state", {})
            expected_pos = _position(state.get("world_position")) or _position(
                expected["world_position"]
            )
            actual_pos = positions.get(eid)
            if expected_pos is not None and actual_pos is None:
                add(
                    "position_unverified",
                    "spatial",
                    "medium",
                    f"No observed spatial anchor was supplied for {expected['name']}.",
                )
            elif expected_pos is not None and actual_pos is not None:
                distance = math.dist(expected_pos, actual_pos)
                if distance > position_tolerance:
                    add(
                        "spatial_position_drift",
                        "spatial",
                        "high",
                        f"{expected['name']} moved {distance:.3f} scene units from its approved anchor.",
                    )
            outfit = current.get(eid, {}).get("outfit_id", expected.get("outfit_id"))
            if (
                outfit is not None
                and item.get("outfit_id") is not None
                and outfit != item["outfit_id"]
            ):
                add(
                    "outfit_mismatch",
                    "outfit",
                    "high",
                    f"Observed outfit for {expected['name']} differs from the approved WorldState.",
                )
        supplied = evidence or []
        for item in supplied:
            validate_contract("VisualEvidence", item)
            if item["asset_id"] != observed["source_asset"]["id"]:
                raise ProjectDataError(
                    "VisualEvidence must reference the observed source asset"
                )
        score = max(
            0.0, 1.0 - sum(sum(v) for v in penalties.values()) / max(1, len(required))
        )
        scores = {
            k: round(max(0.0, 1.0 - sum(v) / max(1, len(required))), 4)
            for k, v in penalties.items()
        }
        hard_failure = any(x["hard_gate"] for x in violations)
        if hard_failure:
            decision = "fail"
        elif violations:
            decision = "review"
        elif score < float(policy.get("minimum_score", 0.85)):
            decision = "retry"
        else:
            decision = "pass"
        report = {
            "id": str(uuid.uuid4()),
            "shot_id": shot_id,
            "source_asset": observed["source_asset"],
            "expected_world_state_id": world["id"],
            "observed_state_id": observed_state_id,
            "overall_score": round(score, 4),
            "dimension_scores": scores,
            "violations": violations,
            "evidence": supplied,
            "decision": decision,
            "evaluator_version": "scenelock-continuity-1.0.0",
            "created_at": _now(),
        }
        validate_contract("ContinuityReport", report)
        with _project_lock(self.root):
            _atomic_write(self.reports / f"{report['id']}.json", report)
        return report

    def get_report(self, report_id: str) -> dict[str, Any]:
        item = _json_read(self.reports / f"{report_id}.json")
        validate_contract("ContinuityReport", item)
        if item["id"] != report_id:
            raise ProjectDataError("ContinuityReport identity mismatch")
        return item

    def list_reports(self, shot_id: str | None = None) -> list[dict[str, Any]]:
        if not self.reports.exists():
            return []
        items = [self.get_report(p.stem) for p in sorted(self.reports.glob("*.json"))]
        return [x for x in items if shot_id is None or x["shot_id"] == shot_id]
