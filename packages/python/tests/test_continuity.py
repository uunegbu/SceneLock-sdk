import asyncio
from pathlib import Path
from uuid import uuid4

import pytest
from scenelock import ContinuityPipeline, ProjectDataError, create_project


def setup_market(path: Path):
    project = create_project(path, "Market scene")
    scene_id = str(uuid4())
    project.create_scene(
        {"scene_id": scene_id, "environment": {"place": "open market"}}
    )
    people = []
    for name, kind in (
        ("Maya", "character"),
        ("John", "character"),
        ("Market seller", "character"),
        ("Background buyer", "character"),
        ("Market basket", "prop"),
    ):
        people.append(
            project.create_entity(
                {
                    "project_id": project.state["id"],
                    "name": name,
                    "entity_type": kind,
                    "visual_traits": {
                        "kind": kind,
                        "description": name + " reference appearance",
                    },
                }
            )
        )
    world = project.create_world_state(
        summary="Approved market layout",
        entity_states=[{"entity_id": p["id"], "state": {}} for p in people],
        scene_state={"scene_id": scene_id},
    )
    transition = project.propose_state_transition(
        world["id"], "Approve establishing market layout"
    )
    project.approve_state_transition(transition["id"], str(uuid4()))
    world = project.get_world_state(world["id"])
    asset = {
        "id": str(uuid4()),
        "kind": "video",
        "uri": "scenelock://assets/market-shot.mp4",
    }
    ids = [p["id"] for p in people]
    establishing = project.create_shot(
        {
            "scene_id": scene_id,
            "original_prompt": "Maya speaks with John in a busy market.",
            "intent": {
                "action": "Maya speaks to John while the market continues around them."
            },
            "entity_ids": ids,
            "world_state_id": world["id"],
            "imported_asset": asset,
        }
    )
    positions = [(0, 0, 0), (1, 0, 0), (2, 0, 0), (3, 0, 0), (4, 0, 0)]
    interaction = {
        "participants": [
            {
                "entity_id": p["id"],
                "role": "observer" if p["entity_type"] == "prop" else "participant",
                "world_position": dict(zip(("x", "y", "z"), pos)),
            }
            for p, pos in zip(people, positions)
        ],
        "camera_axis": "Maya-John",
        "camera_side": "A",
    }
    pipeline = ContinuityPipeline(project)
    baseline = pipeline.create_baseline(
        scene_id, establishing["id"], interaction, "director-1"
    )
    shot = project.create_shot(
        {
            "scene_id": scene_id,
            "original_prompt": "Reverse angle in the same market.",
            "intent": {"action": "Maya responds to John; market remains consistent."},
            "entity_ids": ids,
            "world_state_id": world["id"],
            "imported_asset": asset,
        }
    )
    return project, pipeline, people, baseline, shot, asset, positions


def observed(
    shot, asset, people, positions, *, omit=(), duplicates=(), confidence=0.99
):
    omitted = set(omit)
    rows = [
        {
            "entity_id": p["id"],
            "attributes": {"identity_match": True},
            "confidence": confidence,
        }
        for p in people
        if p["id"] not in omitted
    ]
    rows += [
        {
            "entity_id": p["id"],
            "attributes": {"identity_match": True},
            "confidence": confidence,
        }
        for p in people
        if p["id"] in duplicates
    ]
    participants = [
        {
            "entity_id": p["id"],
            "role": "observer" if p["entity_type"] == "prop" else "participant",
            "world_position": dict(zip(("x", "y", "z"), pos)),
        }
        for p, pos in zip(people, positions)
        if p["id"] not in omitted
    ]
    return {
        "id": str(uuid4()),
        "shot_id": shot["id"],
        "observed_at": "2026-12-28T10:00:00Z",
        "entity_observations": rows,
        "interaction_state": {
            "participants": participants,
            "camera_axis": "Maya-John",
            "camera_side": "A",
        },
        "scene_state": {
            "scene_id": shot["scene_id"],
            "environment": {"place": "open market"},
        },
        "source_asset": asset,
        "evaluator_version": "test-observer-1",
    }


def test_market_baseline_preserves_population_and_positions(tmp_path):
    _, pipeline, people, baseline, shot, asset, positions = setup_market(
        tmp_path / "market"
    )
    assert len(baseline["entity_snapshots"]) == 5
    state = pipeline.record_observed_state(observed(shot, asset, people, positions))
    report = pipeline.evaluate(shot["id"], state["id"])
    assert report["decision"] == "pass" and report["overall_score"] == 1.0
    assert pipeline.get_baseline(shot["scene_id"]) == baseline
    assert pipeline.get_report(report["id"]) == report


def test_market_crowd_position_drift_is_a_hard_failure(tmp_path):
    _, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "drift")
    moved = list(positions)
    moved[3] = (7.0, 0.0, 0.0)
    state = pipeline.record_observed_state(observed(shot, asset, people, moved))
    report = pipeline.evaluate(shot["id"], state["id"])
    assert report["decision"] == "fail"
    assert any(
        x["code"] == "spatial_position_drift" and x["hard_gate"]
        for x in report["violations"]
    )


def test_missing_background_person_and_duplicate_detection_fail(tmp_path):
    _, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "missing")
    state = pipeline.record_observed_state(
        observed(shot, asset, people, positions, omit=[people[3]["id"]])
    )
    report = pipeline.evaluate(shot["id"], state["id"])
    assert report["decision"] == "fail"
    assert any(x["code"] == "missing_expected_entity" for x in report["violations"])
    duplicate = pipeline.record_observed_state(
        observed(shot, asset, people, positions, duplicates=[people[2]["id"]])
    )
    assert pipeline.evaluate(shot["id"], duplicate["id"])["decision"] == "fail"
    spatial_duplicate = observed(shot, asset, people, positions)
    spatial_duplicate["interaction_state"]["participants"].append(
        spatial_duplicate["interaction_state"]["participants"][0]
    )
    spatial_state = pipeline.record_observed_state(spatial_duplicate)
    spatial_report = pipeline.evaluate(shot["id"], spatial_state["id"])
    assert any(
        v["code"] == "duplicate_spatial_track" for v in spatial_report["violations"]
    )


def test_off_camera_people_remain_in_scene_baseline(tmp_path):
    project, pipeline, people, baseline, _, asset, positions = setup_market(
        tmp_path / "offscreen"
    )
    closeup = project.create_shot(
        {
            "scene_id": baseline["scene_id"],
            "original_prompt": "Close-up of Maya and John.",
            "intent": {"action": "Maya listens to John."},
            "entity_ids": [people[0]["id"], people[1]["id"]],
            "world_state_id": baseline["world_state_id"],
            "imported_asset": asset,
        }
    )
    state = pipeline.record_observed_state(
        observed(closeup, asset, people[:2], positions[:2])
    )
    assert pipeline.evaluate(closeup["id"], state["id"])["decision"] == "pass"
    assert len(pipeline.get_baseline(baseline["scene_id"])["entity_snapshots"]) == 5


def test_baseline_is_immutable(tmp_path):
    _, pipeline, _, baseline, shot, _, _ = setup_market(tmp_path / "immutable")
    with pytest.raises(ProjectDataError, match="immutable"):
        pipeline.create_baseline(
            baseline["scene_id"],
            shot["id"],
            baseline["interaction_state"],
            "director-2",
        )


def test_visual_evidence_must_reference_observed_video(tmp_path):
    _, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "evidence")
    state = pipeline.record_observed_state(observed(shot, asset, people, positions))
    evidence = {
        "id": str(uuid4()),
        "dimension": "spatial",
        "asset_id": asset["id"],
        "frame_timestamp_seconds": 2.5,
        "description": "Seller remains beside the stall.",
        "confidence": 0.98,
        "evaluator_version": "test-observer-1",
    }
    report = pipeline.evaluate(shot["id"], state["id"], evidence=[evidence])
    assert report["evidence"] == [evidence]
    with pytest.raises(ProjectDataError, match="source asset"):
        pipeline.evaluate(
            shot["id"], state["id"], evidence=[dict(evidence, asset_id=str(uuid4()))]
        )


def test_observation_provider_runs_and_persists_output(tmp_path):
    _, pipeline, people, _, shot, _asset, positions = setup_market(
        tmp_path / "observer"
    )

    class FakeObserver:
        evaluator_version = "test-observer-1"

        async def observe(self, shot, source_asset):
            return {
                "observed_state": observed(shot, source_asset, people, positions),
                "evidence": [],
            }

    report = asyncio.run(pipeline.inspect(shot["id"], FakeObserver()))
    assert report["decision"] == "pass"
    assert len(pipeline.list_observed_states(shot["id"])) == 1
    assert len(pipeline.list_reports(shot["id"])) == 1


def test_camera_axis_crossing_requires_explicit_intent(tmp_path):
    _, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "axis")
    payload = observed(shot, asset, people, positions)
    payload["interaction_state"]["camera_side"] = "crossing"
    state = pipeline.record_observed_state(payload)
    assert pipeline.evaluate(shot["id"], state["id"])["decision"] == "fail"
    intentional = observed(shot, asset, people, positions)
    intentional["interaction_state"]["camera_side"] = "B"
    intentional["interaction_state"]["intentional_axis_crossing"] = True
    state = pipeline.record_observed_state(intentional)
    assert pipeline.evaluate(shot["id"], state["id"])["decision"] == "pass"


def test_environment_and_prop_drift_are_reported(tmp_path):
    _, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "env")
    payload = observed(shot, asset, people, positions)
    payload["scene_state"]["environment"]["place"] = "different street"
    payload["entity_observations"][4]["attributes"]["prop_state_match"] = False
    state = pipeline.record_observed_state(payload)
    report = pipeline.evaluate(shot["id"], state["id"])
    assert report["decision"] == "fail"
    codes = {item["code"] for item in report["violations"]}
    assert "scene_environment_drift" in codes
    assert "prop_state_mismatch" in codes


def test_explicitly_approved_world_state_can_reposition_a_person(tmp_path):
    project, pipeline, people, baseline, shot, asset, positions = setup_market(
        tmp_path / "approved-move"
    )
    moved = (6.0, 0.0, 0.0)
    world = project.create_world_state(
        summary="Seller intentionally moves to new stall",
        entity_states=[
            {
                "entity_id": p["id"],
                "state": {"world_position": dict(zip(("x", "y", "z"), moved))}
                if i == 3
                else {"world_position": dict(zip(("x", "y", "z"), positions[i]))},
            }
            for i, p in enumerate(people)
        ],
        scene_state={
            "scene_id": baseline["scene_id"],
            "environment": {"place": "open market"},
        },
    )
    transition = project.propose_state_transition(
        world["id"], "Approve seller's staged move"
    )
    project.approve_state_transition(transition["id"], str(uuid4()))
    project.update_shot(shot["id"], {"world_state_id": world["id"]})
    observed_positions = list(positions)
    observed_positions[3] = moved
    state = pipeline.record_observed_state(
        observed(shot, asset, people, observed_positions)
    )
    assert pipeline.evaluate(shot["id"], state["id"])["decision"] == "pass"


def test_explicit_forbidden_smile_is_a_performance_hard_gate(tmp_path):
    project, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "performance")
    intent = dict(shot["intent"])
    intent["entity_performance"] = [{
        "entity_id": people[0]["id"],
        "emotional_intent": "angry",
        "forbidden_expressions": ["smiling", "laughing"],
    }]
    project.update_shot(shot["id"], {"intent": intent})
    compilation = project.compile_prompt(shot["id"])
    assert "must not show smiling" in compilation["compiled_prompt"]
    payload = observed(shot, asset, people, positions)
    payload["entity_observations"][0]["attributes"]["observed_facial_expression"] = "smiling"
    state = pipeline.record_observed_state(payload)
    report = pipeline.evaluate(shot["id"], state["id"])
    assert report["decision"] == "fail"
    assert any(item["code"] == "facial_expression_mismatch" for item in report["violations"])


def test_missing_expression_evidence_is_review_not_assumed(tmp_path):
    project, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "unverified")
    intent = dict(shot["intent"])
    intent["entity_performance"] = [{
        "entity_id": people[0]["id"],
        "emotional_intent": "angry",
        "facial_expression": "angry",
    }]
    project.update_shot(shot["id"], {"intent": intent})
    state = pipeline.record_observed_state(observed(shot, asset, people, positions))
    report = pipeline.evaluate(shot["id"], state["id"])
    assert report["decision"] == "review"
    assert any(item["code"] == "facial_expression_unverified" for item in report["violations"])


def test_emotional_intent_alone_does_not_infer_expression_rules(tmp_path):
    project, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "no-inference")
    intent = dict(shot["intent"])
    intent["entity_performance"] = [{
        "entity_id": people[0]["id"],
        "emotional_intent": "angry",
    }]
    project.update_shot(shot["id"], {"intent": intent})
    payload = observed(shot, asset, people, positions)
    payload["entity_observations"][0]["attributes"]["observed_facial_expression"] = "smiling"
    state = pipeline.record_observed_state(payload)
    report = pipeline.evaluate(shot["id"], state["id"])
    assert not any(item["code"] == "facial_expression_mismatch" for item in report["violations"])


def test_explicit_forbidden_smile_is_a_performance_hard_gate(tmp_path):
    project, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "performance")
    intent = dict(shot["intent"])
    intent["entity_performance"] = [{
        "entity_id": people[0]["id"],
        "emotional_intent": "angry",
        "forbidden_expressions": ["smiling", "laughing"],
    }]
    project.update_shot(shot["id"], {"intent": intent})
    payload = observed(shot, asset, people, positions)
    payload["entity_observations"][0]["attributes"]["observed_facial_expression"] = "smiling"
    state = pipeline.record_observed_state(payload)
    report = pipeline.evaluate(shot["id"], state["id"])
    assert report["decision"] == "fail"
    assert any(item["code"] == "facial_expression_mismatch" for item in report["violations"])


def test_missing_expression_evidence_is_review_not_assumed(tmp_path):
    project, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "unverified")
    intent = dict(shot["intent"])
    intent["entity_performance"] = [{
        "entity_id": people[0]["id"],
        "emotional_intent": "angry",
        "facial_expression": "angry",
    }]
    project.update_shot(shot["id"], {"intent": intent})
    state = pipeline.record_observed_state(observed(shot, asset, people, positions))
    report = pipeline.evaluate(shot["id"], state["id"])
    assert report["decision"] == "review"
    assert any(item["code"] == "facial_expression_unverified" for item in report["violations"])


def test_emotional_intent_alone_does_not_infer_expression_rules(tmp_path):
    project, pipeline, people, _, shot, asset, positions = setup_market(tmp_path / "no-inference")
    intent = dict(shot["intent"])
    intent["entity_performance"] = [{
        "entity_id": people[0]["id"],
        "emotional_intent": "angry",
    }]
    project.update_shot(shot["id"], {"intent": intent})
    payload = observed(shot, asset, people, positions)
    payload["entity_observations"][0]["attributes"]["observed_facial_expression"] = "smiling"
    state = pipeline.record_observed_state(payload)
    report = pipeline.evaluate(shot["id"], state["id"])
    assert not any(item["code"] == "facial_expression_mismatch" for item in report["violations"])
