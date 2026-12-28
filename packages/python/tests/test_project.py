import json
from pathlib import Path
from uuid import uuid4

import pytest

from scenelock import (
    EntityAlreadyExistsError,
    EntityInUseError,
    EntityNotFoundError,
    ProjectAlreadyExistsError,
    ProjectDataError,
    ProjectNotFoundError,
    create_project,
    list_projects,
    open_project,
)


def entity_payload(project_id: str, *, entity_id: str | None = None):
    return {
        "id": entity_id or str(uuid4()),
        "project_id": project_id,
        "name": "Mara",
        "entity_type": "character",
        "visual_traits": {
            "kind": "character",
            "description": "A woman with short dark hair."
        },
        "reference_assets": [],
        "outfits": [],
        "default_outfit_id": None,
        "metadata": {}
    }


def test_create_open_and_list_project(tmp_path: Path):
    project_path = tmp_path / "demo"
    project = create_project(project_path, "Demo project", "Local test project")

    assert project.state["name"] == "Demo project"
    assert project.state["description"] == "Local test project"
    assert (project_path / ".scenelock" / "project.json").is_file()
    assert len(list(project_path.joinpath(".scenelock", "world-states").glob("*.json"))) == 1

    reopened = open_project(project_path)
    assert reopened.get_project()["id"] == project.state["id"]
    assert [item.state["name"] for item in list_projects(tmp_path)] == ["Demo project"]


def test_duplicate_project_is_rejected(tmp_path: Path):
    path = tmp_path / "existing"
    create_project(path, "Existing")
    with pytest.raises(ProjectAlreadyExistsError):
        create_project(path, "Duplicate")


def test_entity_crud_updates_project_membership(tmp_path: Path):
    project = create_project(tmp_path / "crud", "CRUD")
    created = project.create_entity(entity_payload(project.state["id"]))

    assert created["name"] == "Mara"
    assert created["id"] in project.state["entity_ids"]
    assert project.get_entity(created["id"])["name"] == "Mara"
    assert len(project.list_entities()) == 1

    updated = project.update_entity(created["id"], {"name": "Mara Okafor"})
    assert updated["name"] == "Mara Okafor"

    project.delete_entity(created["id"])
    assert project.state["entity_ids"] == []
    assert project.list_entities() == []
    with pytest.raises(EntityNotFoundError):
        project.get_entity(created["id"])


def test_entity_id_and_project_id_are_assigned_when_omitted(tmp_path: Path):
    project = create_project(tmp_path / "generated", "Generated")
    payload = entity_payload(project.state["id"])
    payload.pop("id")
    payload.pop("project_id")
    created = project.create_entity(payload)
    assert created["id"]
    assert created["project_id"] == project.state["id"]


def test_invalid_entity_and_cross_project_entity_are_rejected(tmp_path: Path):
    project = create_project(tmp_path / "one", "One")
    with pytest.raises(ProjectDataError, match="visual_traits.kind"):
        project.create_entity({
            **entity_payload(project.state["id"]),
            "visual_traits": {"kind": "prop", "description": "Not a character"}
        })

    with pytest.raises(ProjectDataError, match="different project"):
        project.create_entity(entity_payload(str(uuid4())))


def test_duplicate_entity_id_is_rejected(tmp_path: Path):
    project = create_project(tmp_path / "duplicate", "Duplicate")
    entity_id = str(uuid4())
    project.create_entity(entity_payload(project.state["id"], entity_id=entity_id))
    with pytest.raises(EntityAlreadyExistsError):
        project.create_entity(entity_payload(project.state["id"], entity_id=entity_id))


def test_entity_referenced_by_current_world_state_cannot_be_deleted(tmp_path: Path):
    project = create_project(tmp_path / "referenced", "Referenced")
    entity = project.create_entity(entity_payload(project.state["id"]))
    world_id = project.state["current_world_state_id"]
    world_path = project.world_states_path / f"{world_id}.json"
    world = json.loads(world_path.read_text(encoding="utf-8"))
    world["entity_states"] = [{"entity_id": entity["id"], "state": {}}]
    world_path.write_text(json.dumps(world), encoding="utf-8")

    with pytest.raises(EntityInUseError):
        project.delete_entity(entity["id"])

    assert entity["id"] in project.state["entity_ids"]



def test_scene_crud_updates_project_membership(tmp_path: Path):
    project = create_project(tmp_path / "scene-crud", "Scene CRUD")
    scene_id = str(uuid4())
    created = project.create_scene({"scene_id": scene_id, "time_of_day": "night", "environment": {"interior": True}})
    assert created["scene_id"] == scene_id
    assert scene_id in project.state["scene_ids"]
    assert project.get_scene(scene_id)["time_of_day"] == "night"
    assert len(project.list_scenes()) == 1
    updated = project.update_scene(scene_id, {"lighting": "warm practical lamps"})
    assert updated["lighting"] == "warm practical lamps"
    project.delete_scene(scene_id)
    assert project.state["scene_ids"] == []
    with pytest.raises(ProjectNotFoundError):
        project.get_scene(scene_id)


def test_scene_rejects_non_location_entity_as_location(tmp_path: Path):
    project = create_project(tmp_path / "scene-location", "Scene Location")
    character = project.create_entity(entity_payload(project.state["id"]))
    with pytest.raises(ProjectDataError, match="location entity"):
        project.create_scene({"location_entity_id": character["id"]})

def test_invalid_project_data_is_rejected_on_open(tmp_path: Path):
    project = create_project(tmp_path / "corrupt", "Corrupt")
    project_file = project.metadata_path / "project.json"
    project_data = json.loads(project_file.read_text(encoding="utf-8"))
    project_data["schema_version"] = "99.0.0"
    project_file.write_text(json.dumps(project_data), encoding="utf-8")

    with pytest.raises(ProjectDataError):
        open_project(project.path)


def test_project_lock_times_out_without_stealing_existing_lock(tmp_path: Path):
    from scenelock.project import ProjectLockTimeoutError, _project_lock

    project = create_project(tmp_path / "locked", "Locked")
    lock_path = project.metadata_path / ".write.lock"
    lock_path.write_text("another-process\\n", encoding="utf-8")

    with pytest.raises(ProjectLockTimeoutError):
        with _project_lock(project.metadata_path, timeout=0.01):
            pass

    assert lock_path.read_text(encoding="utf-8") == "another-process\\n"
    lock_path.unlink()


def test_project_writes_leave_no_temporary_files(tmp_path: Path):
    project = create_project(tmp_path / "atomic", "Atomic")
    project.update_project(name="Atomic updated")
    assert list(project.metadata_path.rglob("*.tmp")) == []


def test_packaged_schema_bundle_validates_project_payload(monkeypatch):
    import scenelock.contracts as contracts

    packaged = Path(__file__).parents[1] / "src" / "scenelock" / "contracts" / "v1"
    monkeypatch.setattr(contracts, "_CONTRACTS", packaged)
    contracts._validator.cache_clear()
    payload = json.loads((Path(__file__).parents[3] / "fixtures" / "contracts" / "v1" / "project-state.valid.json").read_text(encoding="utf-8"))
    try:
        assert contracts.validate_contract("ProjectState", payload).root["name"] == "Fixture project"
    finally:
        contracts._validator.cache_clear()


def test_world_state_versions_and_explicit_approval_lifecycle(tmp_path: Path):
    project = create_project(tmp_path / "world-lifecycle", "World lifecycle")
    initial = project.get_world_state(project.state["current_world_state_id"])
    draft = project.create_world_state(summary="Continuity update")
    assert draft["version"] == initial["version"] + 1
    assert draft["status"] == "draft"
    assert project.state["current_world_state_id"] == initial["id"]
    draft = project.update_world_state(draft["id"], {"summary": "Updated continuity"})
    assert draft["summary"] == "Updated continuity"

    transition = project.propose_state_transition(draft["id"], "Approve the continuity update")
    assert transition["status"] == "proposed"
    with pytest.raises(ProjectDataError, match="awaiting a decision"):
        project.update_world_state(draft["id"], {"summary": "Late edit"})
    approved_by = str(uuid4())
    decided = project.approve_state_transition(transition["id"], approved_by)
    assert decided["status"] == "approved"
    assert project.state["current_world_state_id"] == draft["id"]
    history = project.list_world_states()
    assert next(item for item in history if item["id"] == initial["id"])["status"] == "superseded"
    assert project.get_world_state(draft["id"])["status"] == "approved"
    with pytest.raises(ProjectDataError, match="Only draft"):
        project.update_world_state(draft["id"], {"summary": "Edit approved state"})


def test_rejected_transition_does_not_change_current_world_state(tmp_path: Path):
    project = create_project(tmp_path / "world-reject", "World reject")
    initial_id = project.state["current_world_state_id"]
    draft = project.create_world_state(summary="Rejected draft")
    transition = project.propose_state_transition(draft["id"], "Review pending")
    rejected = project.reject_state_transition(transition["id"])
    assert rejected["status"] == "rejected"
    assert project.state["current_world_state_id"] == initial_id
    assert project.get_world_state(draft["id"])["status"] == "draft"


def test_shot_crud_preserves_original_prompt_and_validates_dependencies(tmp_path: Path):
    project = create_project(tmp_path / "shot-crud", "Shot CRUD")
    scene = project.create_scene({"time_of_day": "night", "environment": {"interior": True}})
    world_id = project.state["current_world_state_id"]
    first = project.create_shot({
        "scene_id": scene["scene_id"], "world_state_id": world_id,
        "original_prompt": "  Keep this prompt exactly.  ", "intent": {"action": "Mara enters"},
        "entity_ids": []
    })
    second = project.create_shot({
        "scene_id": scene["scene_id"], "world_state_id": world_id,
        "original_prompt": "A second shot", "intent": {"action": "Cut to the window"},
        "entity_ids": [], "depends_on_shot_ids": [first["id"]]
    })
    assert project.get_shot(first["id"])["original_prompt"] == "  Keep this prompt exactly.  "
    assert len(project.list_shots()) == 2
    with pytest.raises(ProjectDataError, match="original_prompt is immutable"):
        project.update_shot(first["id"], {"original_prompt": "Changed"})
    with pytest.raises(EntityInUseError):
        project.delete_shot(first["id"])
    updated = project.update_shot(second["id"], {"intent": {"action": "Cut to the door"}})
    assert updated["intent"]["action"] == "Cut to the door"
    project.delete_shot(second["id"])
    project.delete_shot(first["id"])
    assert project.list_shots() == []


def test_shot_rejects_unknown_entities_and_dependency_cycles(tmp_path: Path):
    project = create_project(tmp_path / "shot-invalid", "Shot invalid")
    scene = project.create_scene({"time_of_day": "night", "environment": {"interior": True}})
    world_id = project.state["current_world_state_id"]
    base = {
        "scene_id": scene["scene_id"], "world_state_id": world_id,
        "original_prompt": "A shot", "intent": {"action": "Move"}, "entity_ids": []
    }
    with pytest.raises(ProjectDataError):
        project.create_shot({**base, "intent": {"action": "Speak", "dialogue": [{"speaker_entity_id": str(uuid4()), "text": "Hello"}]}})
    shot_id = str(uuid4())
    with pytest.raises(ProjectDataError):
        project.create_shot({**base, "id": shot_id, "depends_on_shot_ids": [shot_id]})


def test_shot_entities_must_belong_to_referenced_world_state(tmp_path: Path):
    project = create_project(tmp_path / "shot-world-membership", "Shot membership")
    entity = project.create_entity(entity_payload(project.state["id"]))
    scene = project.create_scene({"time_of_day": "night", "environment": {"interior": True}})
    base = {
        "scene_id": scene["scene_id"],
        "world_state_id": project.state["current_world_state_id"],
        "original_prompt": "Mara enters",
        "intent": {"action": "Enter"},
        "entity_ids": [entity["id"]],
    }
    with pytest.raises(ProjectDataError, match="present in the referenced WorldState"):
        project.create_shot(base)
    draft = project.create_world_state(entity_states=[{"entity_id": entity["id"], "state": {}}])
    transition = project.propose_state_transition(draft["id"], "Add Mara to scene state")
    project.approve_state_transition(transition["id"], str(uuid4()))
    base["world_state_id"] = draft["id"]
    assert project.create_shot(base)["entity_ids"] == [entity["id"]]


def test_prompt_compilation_preserves_intent_and_records_traceable_context(tmp_path: Path):
    project = create_project(tmp_path / "prompt-compile", "Prompt compile")
    entity = entity_payload(project.state["id"])
    outfit_id = str(uuid4())
    entity["outfits"] = [{"id": outfit_id, "name": "Blue jacket", "description": "A deep blue jacket"}]
    entity["default_outfit_id"] = outfit_id
    entity = project.create_entity(entity)
    scene = project.create_scene({"time_of_day": "night", "lighting": "soft moonlight", "environment": {"interior": False}})
    draft = project.create_world_state(
        entity_states=[{"entity_id": entity["id"], "state": {"position": "beside the window"}, "outfit_id": outfit_id}],
        scene_state={"scene_id": scene["scene_id"], "time_of_day": "late night", "lighting": "single warm lamp",
                     "continuity_notes": ["Keep the rain visible outside."]}
    )
    transition = project.propose_state_transition(draft["id"], "Approve scene continuity")
    project.approve_state_transition(transition["id"], str(uuid4()))
    original = "  Mara looks outside.\nDo not change her dialogue.  "
    shot = project.create_shot({
        "scene_id": scene["scene_id"], "world_state_id": draft["id"],
        "original_prompt": original,
        "intent": {
            "action": "Mara turns toward the window",
            "dialogue": [{"speaker_entity_id": entity["id"], "text": "I can hear the rain.", "delivery": "quietly"}],
            "blocking": [{"entity_id": entity["id"], "action": "stands", "position": "beside the window"}],
            "camera": {"shot_type": "medium close-up", "movement": "slow push-in", "lens": "50mm"},
            "gaze": [{"entity_id": entity["id"], "target_description": "the rain outside"}],
            "intentional_changes": [{"target": "lighting", "change": "warm lamp replaces moonlight", "reason": "story beat"}],
            "notes": ["Keep the frame intimate."]
        },
        "entity_ids": [entity["id"]]
    })

    compiled = project.compile_prompt(shot["id"], provider_id="neutral", provider_model="generic")
    expected = (Path(__file__).parents[3] / "fixtures" / "prompt-compilation" / "expected_compiled_prompt.txt").read_text(encoding="utf-8").removesuffix("\n")
    assert compiled["compiled_prompt"] == expected
    assert compiled["original_prompt"] == original
    assert original in compiled["compiled_prompt"]
    assert "Mara turns toward the window" in compiled["compiled_prompt"]
    assert "Mara says \"I can hear the rain.\"" in compiled["compiled_prompt"]
    assert "Blue jacket" in compiled["compiled_prompt"]
    assert "beside the window" in compiled["compiled_prompt"]
    assert "single warm lamp" in compiled["compiled_prompt"]
    assert "Camera lens: 50mm" in compiled["compiled_prompt"]
    assert compiled["warnings"] == []
    assert {item["source"] for item in compiled["provenance"]} == {"original_prompt", "explicit_intent", "world_state"}
    assert compiled["provider_id"] == "neutral"
    assert project.get_prompt_compilation(compiled["id"]) == compiled
    assert project.list_prompt_compilations(shot["id"]) == [compiled]
    second = project.compile_prompt(shot["id"], provider_id="neutral", provider_model="generic")
    assert second["compiled_prompt"] == compiled["compiled_prompt"]
    assert second["provenance"] == compiled["provenance"]


def test_prompt_compilation_warns_when_world_state_is_not_approved(tmp_path: Path):
    project = create_project(tmp_path / "prompt-warning", "Prompt warning")
    scene = project.create_scene({"time_of_day": "day"})
    shot = project.create_shot({
        "scene_id": scene["scene_id"], "world_state_id": project.state["current_world_state_id"],
        "original_prompt": "A quiet establishing shot.", "intent": {"action": "Hold on the empty street"},
        "entity_ids": []
    })
    compiled = project.compile_prompt(shot["id"])
    assert compiled["warnings"]
    assert "draft" in compiled["warnings"][0]
    assert compiled["provider_id"] == "provider-neutral"
    assert compiled["provider_model"] == "unspecified"


def test_prompt_compilation_rejects_world_state_for_another_scene(tmp_path: Path):
    project = create_project(tmp_path / "prompt-scene-mismatch", "Prompt scene mismatch")
    scene = project.create_scene({"time_of_day": "day"})
    other_scene = project.create_scene({"time_of_day": "night"})
    draft = project.create_world_state(scene_state={"scene_id": other_scene["scene_id"]})
    shot = project.create_shot({
        "scene_id": scene["scene_id"], "world_state_id": draft["id"],
        "original_prompt": "A street scene.", "intent": {"action": "Hold"},
        "entity_ids": []
    })
    with pytest.raises(ProjectDataError, match="does not match"):
        project.compile_prompt(shot["id"])
