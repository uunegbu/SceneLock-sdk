"""Local-first project and entity management for SceneLock."""

from __future__ import annotations

import json
import os
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .contracts import validate_contract

_METADATA = ".scenelock"
_LOCK_TIMEOUT_SECONDS = 3.0
_LOCK_POLL_SECONDS = 0.05
_UNSET = object()


class SceneLockError(Exception):
    """Base class for local SceneLock SDK errors."""


class ProjectNotFoundError(SceneLockError):
    pass


class ProjectAlreadyExistsError(SceneLockError):
    pass


class EntityNotFoundError(SceneLockError):
    pass


class EntityAlreadyExistsError(SceneLockError):
    pass


class EntityInUseError(SceneLockError):
    pass


class ProjectLockTimeoutError(SceneLockError):
    pass


class ProjectDataError(SceneLockError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _json_read(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ProjectNotFoundError(f"SceneLock project data not found: {path}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectDataError(f"Could not read SceneLock project data: {path}") from exc
    if not isinstance(value, dict):
        raise ProjectDataError(f"Expected a JSON object in {path}")
    return value


def _atomic_write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise ProjectDataError(f"Could not persist SceneLock data: {path}") from exc


@contextmanager
def _project_lock(metadata: Path, timeout: float = _LOCK_TIMEOUT_SECONDS) -> Iterator[None]:
    metadata.mkdir(parents=True, exist_ok=True)
    lock_path = metadata / ".write.lock"
    deadline = time.monotonic() + timeout
    descriptor: int | None = None
    while descriptor is None:
        try:
            descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(descriptor, f"{os.getpid()}\n".encode())
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise ProjectLockTimeoutError(
                    f"Timed out waiting for the project lock: {lock_path}. "
                    "Check that no other SceneLock process is writing to this project."
                )
            time.sleep(_LOCK_POLL_SECONDS)
    try:
        yield
    finally:
        if descriptor is not None:
            os.close(descriptor)
        lock_path.unlink(missing_ok=True)


class Project:
    """A project backed by portable JSON files in a local directory."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser().resolve()
        self.metadata_path = self.path / _METADATA
        self.entities_path = self.metadata_path / "entities"
        self.scenes_path = self.metadata_path / "scenes"
        self.world_states_path = self.metadata_path / "world-states"
        if not (self.metadata_path / "project.json").is_file():
            raise ProjectNotFoundError(f"No SceneLock project exists at {self.path}")
        self._read_project()

    @property
    def state(self) -> dict[str, Any]:
        """Return the latest validated ProjectState from disk."""
        return self._read_project()

    def _read_project(self) -> dict[str, Any]:
        state = _json_read(self.metadata_path / "project.json")
        try:
            validate_contract("ProjectState", state)
        except (TypeError, ValueError) as exc:
            raise ProjectDataError(f"Invalid ProjectState in {self.path}: {exc}") from exc
        world_path = self.world_states_path / f"{state['current_world_state_id']}.json"
        world = _json_read(world_path)
        try:
            validate_contract("WorldState", world)
        except (TypeError, ValueError) as exc:
            raise ProjectDataError(f"Invalid current WorldState in {self.path}: {exc}") from exc
        if world.get("project_id") != state["id"]:
            raise ProjectDataError("Current WorldState belongs to a different project")
        return state

    def get_project(self) -> dict[str, Any]:
        return self._read_project()

    def update_project(self, *, name: str | None = None, description: str | None | object = _UNSET) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            if name is not None:
                state["name"] = name
            if description is not _UNSET:
                state["description"] = description
            state["updated_at"] = _now()
            try:
                validate_contract("ProjectState", state)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid project update: {exc}") from exc
            _atomic_write(self.metadata_path / "project.json", state)
            return state


    def create_scene(self, scene_state: dict[str, Any]) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            payload = dict(scene_state)
            payload.setdefault("scene_id", str(uuid.uuid4()))
            try:
                validate_contract("SceneState", payload)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid SceneState: {exc}") from exc
            scene_id = payload["scene_id"]
            location_id = payload.get("location_entity_id")
            if location_id is not None:
                location = self.get_entity(location_id)
                if location.get("entity_type") != "location":
                    raise ProjectDataError("Scene location_entity_id must reference a location entity")
            if scene_id in state["scene_ids"]:
                raise EntityAlreadyExistsError(f"Scene already exists: {scene_id}")
            scene_path = self.scenes_path / f"{scene_id}.json"
            if scene_path.exists():
                raise EntityAlreadyExistsError(f"Scene file already exists: {scene_id}")
            next_state = dict(state)
            next_state["scene_ids"] = [*state["scene_ids"], scene_id]
            next_state["updated_at"] = _now()
            _atomic_write(scene_path, payload)
            try:
                _atomic_write(self.metadata_path / "project.json", next_state)
            except Exception:
                scene_path.unlink(missing_ok=True)
                raise
            return payload

    def get_scene(self, scene_id: str) -> dict[str, Any]:
        state = self._read_project()
        if scene_id not in state["scene_ids"]:
            raise ProjectNotFoundError(f"Scene not found: {scene_id}")
        scene = _json_read(self.scenes_path / f"{scene_id}.json")
        try:
            validate_contract("SceneState", scene)
        except (TypeError, ValueError) as exc:
            raise ProjectDataError(f"Invalid SceneState {scene_id}: {exc}") from exc
        if scene.get("scene_id") != scene_id:
            raise ProjectDataError(f"Scene file identity mismatch: {scene_id}")
        location_id = scene.get("location_entity_id")
        if location_id is not None:
            location = self.get_entity(location_id)
            if location.get("entity_type") != "location":
                raise ProjectDataError("Scene location_entity_id must reference a location entity")
        return scene

    def list_scenes(self) -> list[dict[str, Any]]:
        state = self._read_project()
        return [self.get_scene(scene_id) for scene_id in state["scene_ids"]]

    def update_scene(self, scene_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            if scene_id not in state["scene_ids"]:
                raise ProjectNotFoundError(f"Scene not found: {scene_id}")
            if "scene_id" in patch and patch["scene_id"] != scene_id:
                raise ProjectDataError("Scene id cannot be changed")
            current = self.get_scene(scene_id)
            updated = {**current, **patch, "scene_id": scene_id}
            try:
                validate_contract("SceneState", updated)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid SceneState update: {exc}") from exc
            location_id = updated.get("location_entity_id")
            if location_id is not None:
                location = self.get_entity(location_id)
                if location.get("entity_type") != "location":
                    raise ProjectDataError("Scene location_entity_id must reference a location entity")
            scene_path = self.scenes_path / f"{scene_id}.json"
            _atomic_write(scene_path, updated)
            next_state = dict(state)
            next_state["updated_at"] = _now()
            try:
                _atomic_write(self.metadata_path / "project.json", next_state)
            except Exception:
                _atomic_write(scene_path, current)
                raise
            return updated

    def delete_scene(self, scene_id: str) -> None:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            if scene_id not in state["scene_ids"]:
                raise ProjectNotFoundError(f"Scene not found: {scene_id}")
            shots_path = self.metadata_path / "shots"
            if shots_path.exists():
                for shot_path in shots_path.glob("*.json"):
                    shot = _json_read(shot_path)
                    if shot.get("scene_id") == scene_id:
                        raise EntityInUseError(f"Scene {scene_id} is referenced by shot {shot.get('id')}")
            scene_path = self.scenes_path / f"{scene_id}.json"
            _json_read(scene_path)
            next_state = dict(state)
            next_state["scene_ids"] = [value for value in state["scene_ids"] if value != scene_id]
            next_state["updated_at"] = _now()
            _atomic_write(self.metadata_path / "project.json", next_state)
            try:
                scene_path.unlink()
            except OSError as exc:
                _atomic_write(self.metadata_path / "project.json", state)
                raise ProjectDataError(f"Could not delete scene {scene_id}") from exc

    def create_entity(self, entity: dict[str, Any]) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            payload = dict(entity)
            payload.setdefault("id", str(uuid.uuid4()))
            payload.setdefault("project_id", state["id"])
            try:
                validate_contract("EntityBible", payload)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid EntityBible: {exc}") from exc
            if payload["project_id"] != state["id"]:
                raise ProjectDataError("Entity belongs to a different project")
            if payload["id"] in state["entity_ids"]:
                raise EntityAlreadyExistsError(f"Entity already exists: {payload['id']}")
            entity_path = self.entities_path / f"{payload['id']}.json"
            if entity_path.exists():
                raise EntityAlreadyExistsError(f"Entity file already exists: {payload['id']}")
            next_state = dict(state)
            next_state["entity_ids"] = [*state["entity_ids"], payload["id"]]
            next_state["updated_at"] = _now()
            _atomic_write(entity_path, payload)
            try:
                _atomic_write(self.metadata_path / "project.json", next_state)
            except Exception:
                entity_path.unlink(missing_ok=True)
                raise
            return payload

    def get_entity(self, entity_id: str) -> dict[str, Any]:
        state = self._read_project()
        if entity_id not in state["entity_ids"]:
            raise EntityNotFoundError(f"Entity not found: {entity_id}")
        entity = _json_read(self.entities_path / f"{entity_id}.json")
        try:
            validate_contract("EntityBible", entity)
        except (TypeError, ValueError) as exc:
            raise ProjectDataError(f"Invalid EntityBible {entity_id}: {exc}") from exc
        if entity.get("project_id") != state["id"]:
            raise ProjectDataError(f"Entity {entity_id} belongs to a different project")
        return entity

    def list_entities(self) -> list[dict[str, Any]]:
        state = self._read_project()
        return [self.get_entity(entity_id) for entity_id in state["entity_ids"]]

    def update_entity(self, entity_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            if entity_id not in state["entity_ids"]:
                raise EntityNotFoundError(f"Entity not found: {entity_id}")
            current = _json_read(self.entities_path / f"{entity_id}.json")
            if "id" in patch and patch["id"] != entity_id:
                raise ProjectDataError("Entity id cannot be changed")
            if "project_id" in patch and patch["project_id"] != state["id"]:
                raise ProjectDataError("Entity project_id cannot be changed")
            updated = {**current, **patch, "id": entity_id, "project_id": state["id"]}
            try:
                validate_contract("EntityBible", updated)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid EntityBible update: {exc}") from exc
            entity_path = self.entities_path / f"{entity_id}.json"
            _atomic_write(entity_path, updated)
            next_state = dict(state)
            next_state["updated_at"] = _now()
            try:
                _atomic_write(self.metadata_path / "project.json", next_state)
            except Exception:
                _atomic_write(entity_path, current)
                raise
            return updated

    def delete_entity(self, entity_id: str) -> None:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            if entity_id not in state["entity_ids"]:
                raise EntityNotFoundError(f"Entity not found: {entity_id}")
            world_path = self.world_states_path / f"{state['current_world_state_id']}.json"
            world = _json_read(world_path)
            references = [
                item for item in world.get("entity_states", [])
                if item.get("entity_id") == entity_id
            ]
            if references:
                raise EntityInUseError(
                    f"Entity {entity_id} is referenced by the current WorldState"
                )
            entity_path = self.entities_path / f"{entity_id}.json"
            entity = _json_read(entity_path)
            next_state = dict(state)
            next_state["entity_ids"] = [value for value in state["entity_ids"] if value != entity_id]
            next_state["updated_at"] = _now()
            _atomic_write(self.metadata_path / "project.json", next_state)
            try:
                entity_path.unlink()
            except OSError as exc:
                _atomic_write(self.metadata_path / "project.json", state)
                raise ProjectDataError(f"Could not delete entity {entity_id}") from exc


def create_project(path: str | Path, name: str, description: str | None = None) -> Project:
    """Create a project and its initial draft WorldState in a local directory."""
    project_path = Path(path).expanduser().resolve()
    metadata = project_path / _METADATA
    project_file = metadata / "project.json"
    if project_file.exists():
        raise ProjectAlreadyExistsError(f"A SceneLock project already exists at {project_path}")
    metadata.mkdir(parents=True, exist_ok=True)
    (metadata / "entities").mkdir(exist_ok=True)
    (metadata / "world-states").mkdir(exist_ok=True)
    project_id = str(uuid.uuid4())
    world_state_id = str(uuid.uuid4())
    timestamp = _now()
    project_state: dict[str, Any] = {
        "id": project_id,
        "name": name,
        "schema_version": "1.0.0",
        "created_at": timestamp,
        "updated_at": timestamp,
        "entity_ids": [],
        "scene_ids": [],
        "current_world_state_id": world_state_id,
    }
    if description is not None:
        project_state["description"] = description
    world_state = {
        "id": world_state_id,
        "project_id": project_id,
        "version": 1,
        "status": "draft",
        "summary": "Initial project state",
        "entity_states": [],
    }
    try:
        validate_contract("ProjectState", project_state)
        validate_contract("WorldState", world_state)
    except (TypeError, ValueError) as exc:
        raise ProjectDataError(f"Could not create project: {exc}") from exc
    with _project_lock(metadata):
        if project_file.exists():
            raise ProjectAlreadyExistsError(f"A SceneLock project already exists at {project_path}")
        _atomic_write(metadata / "world-states" / f"{world_state_id}.json", world_state)
        _atomic_write(project_file, project_state)
    return Project(project_path)


def open_project(path: str | Path) -> Project:
    """Open and validate an existing local SceneLock project."""
    return Project(path)


def list_projects(parent_path: str | Path) -> list[Project]:
    """List valid SceneLock projects directly inside a parent directory."""
    parent = Path(parent_path).expanduser().resolve()
    if not parent.is_dir():
        return []
    projects: list[Project] = []
    for candidate in sorted(parent.iterdir()):
        if candidate.is_dir() and (candidate / _METADATA / "project.json").is_file():
            projects.append(open_project(candidate))
    return projects
