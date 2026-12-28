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
