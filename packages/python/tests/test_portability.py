from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest

from scenelock import (
    MediaLibrary,
    ProjectDataError,
    create_project,
    export_project_bundle,
    import_project_bundle,
)


def test_project_bundle_round_trip_preserves_project_records_and_assets(tmp_path: Path) -> None:
    source = create_project(tmp_path / "source", "Portable film", "Round-trip test")
    project_id = source.get_project()["id"]
    entity = source.create_entity({
        "id": str(uuid4()),
        "project_id": project_id,
        "name": "Mara",
        "entity_type": "character",
        "visual_traits": {"kind": "character", "description": "Short dark hair."},
        "reference_assets": [],
        "outfits": [],
        "metadata": {},
    })
    asset_source = tmp_path / "reference.png"
    asset_source.write_bytes(b"scene-lock-test-image")
    asset = MediaLibrary(source.path).import_file(asset_source)

    bundle = export_project_bundle(source, tmp_path / "bundle")
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["project"]["id"] == project_id
    assert manifest["asset_manifest"] == [{"asset": asset, "included": True}]
    assert (bundle / "assets" / Path(asset["uri"]).name).is_file()

    restored = import_project_bundle(bundle, tmp_path / "restored")
    assert restored.get_project() == source.get_project()
    assert restored.list_entities() == [entity]
    assert MediaLibrary(restored.path).list_assets() == [asset]
    restored_asset = MediaLibrary(restored.path).resolve_uri(asset["uri"])
    assert restored_asset.read_bytes() == asset_source.read_bytes()


def test_metadata_only_bundle_preserves_asset_references_for_relinking(tmp_path: Path) -> None:
    project = create_project(tmp_path / "source", "Metadata only")
    source = tmp_path / "reference.png"
    source.write_bytes(b"asset")
    asset = MediaLibrary(project.path).import_file(source)

    bundle = export_project_bundle(project, tmp_path / "metadata-bundle", include_assets=False)
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["asset_manifest"][0]["included"] is False
    assert not (bundle / "assets").exists()

    restored = import_project_bundle(bundle, tmp_path / "restored")
    restored_media = MediaLibrary(restored.path)
    assert restored_media.list_assets() == [asset]
    with pytest.raises(FileNotFoundError):
        restored_media.resolve_uri(asset["uri"])


def test_import_rejects_tampered_included_asset(tmp_path: Path) -> None:
    project = create_project(tmp_path / "source", "Tamper test")
    source = tmp_path / "reference.png"
    source.write_bytes(b"original")
    asset = MediaLibrary(project.path).import_file(source)
    bundle = export_project_bundle(project, tmp_path / "bundle")
    (bundle / "assets" / Path(asset["uri"]).name).write_bytes(b"tampered")

    with pytest.raises(ProjectDataError, match="checksum"):
        import_project_bundle(bundle, tmp_path / "restored")


def test_import_rejects_unsafe_asset_path_and_non_empty_destination(tmp_path: Path) -> None:
    project = create_project(tmp_path / "source", "Unsafe manifest")
    source = tmp_path / "reference.png"
    source.write_bytes(b"asset")
    MediaLibrary(project.path).import_file(source)
    bundle = export_project_bundle(project, tmp_path / "bundle")
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["asset_manifest"][0]["asset"]["uri"] = "scenelock://assets/../outside"
    manifest["asset_manifest"][0]["included"] = False
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ProjectDataError, match="Invalid SceneLock asset URI"):
        import_project_bundle(bundle, tmp_path / "restored")

    existing = tmp_path / "existing"
    existing.mkdir()
    (existing / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(ProjectDataError, match="not empty"):
        import_project_bundle(bundle, existing)


def test_import_rejects_duplicate_record_identity(tmp_path: Path):
    import pytest
    from scenelock import ProjectDataError

    project = create_project(tmp_path / "source", "Duplicate test")
    bundle = export_project_bundle(project, tmp_path / "bundle")
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["world_states"].append(manifest["world_states"][0])
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ProjectDataError, match="Duplicate record identity"):
        import_project_bundle(bundle, tmp_path / "restored")


def test_bundle_preserves_scenes_world_states_shots_transitions_and_prompts(tmp_path: Path) -> None:
    project = create_project(tmp_path / "source", "Complete project")
    project_id = project.get_project()["id"]
    entity = project.create_entity({
        "id": str(uuid4()),
        "project_id": project_id,
        "name": "Mara",
        "entity_type": "character",
        "visual_traits": {"kind": "character", "description": "Short dark hair."},
        "reference_assets": [],
        "outfits": [],
        "metadata": {},
    })
    scene = project.create_scene({"time_of_day": "night", "environment": {"interior": True}})
    draft = project.create_world_state(
        summary="Mara arrives at the apartment",
        entity_states=[{"entity_id": entity["id"], "state": {"position": "at the door"}}],
        scene_state={"scene_id": scene["scene_id"], "lighting": "warm lamp"},
    )
    transition = project.propose_state_transition(draft["id"], "Approve scene state")
    project.approve_state_transition(transition["id"], str(uuid4()))
    shot = project.create_shot({
        "scene_id": scene["scene_id"],
        "world_state_id": draft["id"],
        "original_prompt": "Mara enters the apartment.",
        "intent": {"action": "Mara enters and closes the door"},
        "entity_ids": [entity["id"]],
    })
    project.compile_prompt(shot["id"])

    bundle = export_project_bundle(project, tmp_path / "complete-bundle")
    restored = import_project_bundle(bundle, tmp_path / "restored")
    assert restored.list_entities() == project.list_entities()
    assert restored.list_scenes() == project.list_scenes()
    assert restored.list_world_states() == project.list_world_states()
    assert restored.list_state_transitions() == project.list_state_transitions()
    assert restored.list_shots() == project.list_shots()
    assert restored.list_prompt_compilations() == project.list_prompt_compilations()
