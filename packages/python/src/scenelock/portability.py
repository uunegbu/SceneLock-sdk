"""Portable SceneLock project bundle export and import.

Bundles are directories containing a validated manifest.json and optional
content-addressed assets. SDK-managed credentials and runtime caches are not exported.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .continuity import ContinuityPipeline
from .contracts import validate_contract
from .media import MediaLibrary
from .project import Project, ProjectDataError, open_project

BUNDLE_VERSION = "1.0.0"
_MANIFEST = "manifest.json"


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")  # noqa: UP017


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectDataError(f"Could not read bundle data: {path}") from exc


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _asset_filename(uri: str) -> str:
    prefix = "scenelock://assets/"
    if not uri.startswith(prefix):
        raise ProjectDataError(f"Only local SceneLock assets can be bundled: {uri}")
    name = uri[len(prefix):]
    if (
        not name or name in {".", ".."} or "/" in name or "\\" in name
        or "\x00" in name
    ):
        raise ProjectDataError(f"Invalid SceneLock asset URI: {uri}")
    return name


def export_project_bundle(
    project: Project | str | Path,
    destination: str | Path,
    *,
    include_assets: bool = True,
) -> Path:
    """Export project records and optional local assets to a portable bundle directory.

    The destination must not already exist. The returned path is the bundle directory.
    """
    opened = project if isinstance(project, Project) else open_project(project)
    destination_path = Path(destination).expanduser().resolve()
    if opened.path == destination_path or opened.path in destination_path.parents:
        raise ProjectDataError("Bundle destination cannot be inside the source project")
    if destination_path.exists():
        raise ProjectDataError(f"Bundle destination already exists: {destination_path}")
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    staging = destination_path.with_name(f".{destination_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        staging.mkdir()
        library = MediaLibrary(opened.path)
        asset_manifest: list[dict[str, Any]] = []
        seen_asset_ids: set[str] = set()
        seen_asset_uris: set[str] = set()
        seen_asset_files: set[str] = set()
        for asset in library.list_assets():
            filename = _asset_filename(asset["uri"])
            if asset["id"] in seen_asset_ids or asset["uri"] in seen_asset_uris or filename in seen_asset_files:
                raise ProjectDataError("Project contains duplicate asset identities or paths")
            seen_asset_ids.add(asset["id"])
            seen_asset_uris.add(asset["uri"])
            seen_asset_files.add(filename)
            asset_record = dict(asset)
            included = False
            if include_assets:
                source = library.resolve_uri(asset["uri"])
                digest = _sha256_file(source)
                if asset.get("sha256") and digest != asset["sha256"]:
                    raise ProjectDataError(f"Project asset checksum mismatch: {filename}")
                asset_record["sha256"] = digest
                (staging / "assets").mkdir(exist_ok=True)
                shutil.copy2(source, staging / "assets" / filename)
                included = True
            asset_manifest.append({"asset": asset_record, "included": included})

        bundle: dict[str, Any] = {
            "bundle_version": BUNDLE_VERSION,
            "exported_at": _timestamp(),
            "project": opened.get_project(),
            "entities": opened.list_entities(),
            "scenes": opened.list_scenes(),
            "shots": opened.list_shots(),
            "world_states": opened.list_world_states(),
            "prompt_compilations": opened.list_prompt_compilations(),
            "continuity_reports": ContinuityPipeline(opened).list_reports(),
            "state_transitions": opened.list_state_transitions(),
            "continuity_baselines": ContinuityPipeline(opened).list_baselines(),
            "observed_states": ContinuityPipeline(opened).list_observed_states(),
            "asset_manifest": asset_manifest,
        }
        validate_contract("ProjectBundle", bundle)
        _write_json(staging / _MANIFEST, bundle)
        os.replace(staging, destination_path)
        return destination_path
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def import_project_bundle(bundle: str | Path, destination: str | Path) -> Project:
    """Restore a bundle into a new local project directory without overwriting data."""
    bundle_input = Path(bundle).expanduser()
    if bundle_input.is_symlink():
        raise ProjectDataError("Bundle path must not be a symbolic link")
    bundle_path = bundle_input.resolve()
    if not bundle_path.is_dir():
        raise ProjectDataError("Bundle path must be a regular directory")
    manifest_path = bundle_path / _MANIFEST
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ProjectDataError("Bundle manifest must be a regular file")
    payload = _read_json(manifest_path)
    try:
        validate_contract("ProjectBundle", payload)
    except (TypeError, ValueError) as exc:
        raise ProjectDataError(f"Invalid SceneLock ProjectBundle: {exc}") from exc
    if payload["bundle_version"] != BUNDLE_VERSION:
        raise ProjectDataError(f"Unsupported bundle version: {payload['bundle_version']}")

    destination_input = Path(destination).expanduser()
    if destination_input.is_symlink():
        raise ProjectDataError("Import destination must not be a symbolic link")
    destination_path = destination_input.resolve()
    if destination_path == bundle_path or bundle_path in destination_path.parents:
        raise ProjectDataError("Import destination cannot be inside the bundle")
    if destination_path.exists() and (not destination_path.is_dir() or any(destination_path.iterdir())):
        raise ProjectDataError(f"Import destination is not empty: {destination_path}")
    destination_path.parent.mkdir(parents=True, exist_ok=True)

    staging = destination_path.with_name(f".{destination_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        root = staging / ".scenelock"
        for name in ("entities", "scenes", "shots", "world-states", "prompt-compilations", "state-transitions", "continuity/reports", "continuity/baselines", "observed-states", "assets"):
            (root / name).mkdir(parents=True, exist_ok=True)

        project_state = payload["project"]
        project_id = project_state["id"]
        _write_json(root / "project.json", project_state)
        collections = (
            ("entities", "entities"),
            ("scenes", "scenes"),
            ("shots", "shots"),
            ("world_states", "world-states"),
            ("prompt_compilations", "prompt-compilations"),
            ("continuity_reports", Path("continuity") / "reports"),
            ("state_transitions", Path("state-transitions")),
            ("continuity_baselines", Path("continuity") / "baselines"),
            ("observed_states", Path("observed-states")),
        )
        for field, directory in collections:
            target_dir = root / directory
            target_dir.mkdir(parents=True, exist_ok=True)
            seen: set[str] = set()
            for record in payload.get(field, []):
                if record.get("project_id") is not None and record["project_id"] != project_id:
                    raise ProjectDataError(f"Bundle contains a {field} record from another project")
                filename = record.get("scene_id") if field == "continuity_baselines" else record.get("id") or record.get("scene_id")
                if (
                    not isinstance(filename, str) or filename in {"", ".", ".."}
                    or "/" in filename or "\\" in filename or "\x00" in filename
                ):
                    raise ProjectDataError(f"Invalid record identity in {field}")
                if filename in seen:
                    raise ProjectDataError(f"Duplicate record identity in {field}: {filename}")
                seen.add(filename)
                _write_json(target_dir / f"{filename}.json", record)

        all_assets = []
        seen_asset_ids: set[str] = set()
        seen_asset_uris: set[str] = set()
        seen_asset_files: set[str] = set()
        assets_root = bundle_path / "assets"
        if assets_root.is_symlink():
            raise ProjectDataError("Bundle assets directory must not be a symlink")
        for entry in payload["asset_manifest"]:
            asset, included = entry["asset"], entry["included"]
            filename = _asset_filename(asset["uri"])
            if asset["id"] in seen_asset_ids or asset["uri"] in seen_asset_uris or filename in seen_asset_files:
                raise ProjectDataError("Bundle contains duplicate asset identities or paths")
            seen_asset_ids.add(asset["id"])
            seen_asset_uris.add(asset["uri"])
            seen_asset_files.add(filename)
            all_assets.append(asset)
            if not included:
                continue
            source = assets_root / filename
            if source.is_symlink() or not source.is_file() or source.resolve().parent != assets_root.resolve():
                raise ProjectDataError(f"Included asset must be a regular file: {filename}")
            digest = _sha256_file(source)
            if asset.get("sha256") and digest != asset["sha256"]:
                raise ProjectDataError(f"Asset checksum mismatch: {filename}")
            shutil.copy2(source, root / "assets" / filename)
        if all_assets:
            _write_json(root / "assets" / "index.json", all_assets)

        # Validate the restored project before making it visible at its final path.
        restored = open_project(staging)
        restored.list_entities()
        restored.list_scenes()
        restored.list_shots()
        restored.list_world_states()
        restored.list_state_transitions()
        restored.list_prompt_compilations()
        restored_pipeline = ContinuityPipeline(restored)
        restored_pipeline.list_baselines()
        restored_pipeline.list_observed_states()
        restored_pipeline.list_reports()
        MediaLibrary(staging).list_assets()
        for report in payload.get("continuity_reports", []):
            validate_contract("ContinuityReport", report)
        for record in payload.get("state_transitions", []):
            validate_contract("StateTransition", record)
        for record in payload.get("continuity_baselines", []):
            validate_contract("SceneContinuityBaseline", record)
        for record in payload.get("observed_states", []):
            validate_contract("ObservedState", record)
        if destination_path.exists():
            if not destination_path.is_dir() or any(destination_path.iterdir()):
                raise ProjectDataError(f"Import destination changed during import: {destination_path}")
            destination_path.rmdir()
        os.replace(staging, destination_path)
        return open_project(destination_path)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
