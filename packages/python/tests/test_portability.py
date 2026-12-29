from pathlib import Path
import json

from scenelock import (
    MediaLibrary,
    create_project,
    export_project_bundle,
    import_project_bundle,
)


def test_project_bundle_round_trip_preserves_project_and_assets(tmp_path: Path):
    source = create_project(tmp_path / "source", "Portable film", "Round-trip test")
    asset_source = tmp_path / "reference.png"
    asset_source.write_bytes(b"scene-lock-test-image")
    asset = MediaLibrary(source.path).import_file(asset_source)

    bundle = export_project_bundle(source, tmp_path / "bundle")
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["project"]["id"] == source.get_project()["id"]
    assert manifest["asset_manifest"] == [{"asset": asset, "included": True}]
    assert (bundle / "assets" / Path(asset["uri"]).name).is_file()

    restored = import_project_bundle(bundle, tmp_path / "restored")
    assert restored.get_project() == source.get_project()
    assert restored.list_entities() == source.list_entities()
    assert MediaLibrary(restored.path).list_assets() == [asset]
    restored_asset = MediaLibrary(restored.path).resolve_uri(asset["uri"])
    assert restored_asset.read_bytes() == asset_source.read_bytes()


def test_metadata_only_bundle_marks_assets_external(tmp_path: Path):
    project = create_project(tmp_path / "source", "Metadata only")
    source = tmp_path / "reference.png"
    source.write_bytes(b"asset")
    asset = MediaLibrary(project.path).import_file(source)

    bundle = export_project_bundle(project, tmp_path / "metadata-bundle", include_assets=False)
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["asset_manifest"][0]["included"] is False
    assert not (bundle / "assets").exists()
    restored = import_project_bundle(bundle, tmp_path / "metadata-restored")
    assert MediaLibrary(restored.path).list_assets() == [asset]
    import pytest
    with pytest.raises(FileNotFoundError):
        MediaLibrary(restored.path).resolve_uri(asset["uri"])

    restored = import_project_bundle(bundle, tmp_path / "restored")
    restored_assets = MediaLibrary(restored.path).list_assets()
    assert restored_assets == MediaLibrary(project.path).list_assets()
    import pytest
    with pytest.raises(FileNotFoundError):
        MediaLibrary(restored.path).resolve_uri(restored_assets[0]["uri"])


def test_import_rejects_tampered_included_asset(tmp_path: Path):
    project = create_project(tmp_path / "source", "Tamper test")
    source = tmp_path / "reference.png"
    source.write_bytes(b"original")
    asset = MediaLibrary(project.path).import_file(source)
    bundle = export_project_bundle(project, tmp_path / "bundle")
    (bundle / "assets" / Path(asset["uri"]).name).write_bytes(b"tampered")

    import pytest
    from scenelock import ProjectDataError

    with pytest.raises(ProjectDataError, match="checksum"):
        import_project_bundle(bundle, tmp_path / "restored")
