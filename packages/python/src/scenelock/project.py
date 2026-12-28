"""Local-first project and entity management for SceneLock."""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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

    def _world_state_path(self, world_state_id: str) -> Path:
        return self.world_states_path / f"{world_state_id}.json"

    def list_world_states(self) -> list[dict[str, Any]]:
        state = self._read_project()
        result = []
        for path in sorted(self.world_states_path.glob("*.json")):
            item = _json_read(path)
            try:
                validate_contract("WorldState", item)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid WorldState {path.name}: {exc}") from exc
            if item.get("project_id") != state["id"] or item.get("id") != path.stem:
                raise ProjectDataError(f"WorldState identity mismatch: {path.name}")
            result.append(item)
        return sorted(result, key=lambda item: item["version"])

    def get_world_state(self, world_state_id: str | None = None) -> dict[str, Any]:
        state = self._read_project()
        world_state_id = world_state_id or state["current_world_state_id"]
        item = _json_read(self._world_state_path(world_state_id))
        try:
            validate_contract("WorldState", item)
        except (TypeError, ValueError) as exc:
            raise ProjectDataError(f"Invalid WorldState {world_state_id}: {exc}") from exc
        if item.get("id") != world_state_id or item.get("project_id") != state["id"]:
            raise ProjectDataError("WorldState belongs to a different project or has an invalid identity")
        for ref in item.get("entity_states", []):
            entity = self.get_entity(ref["entity_id"])
            outfit_id = ref.get("outfit_id")
            if outfit_id is not None:
                outfits = entity.get("outfits", [])
                if not any(isinstance(outfit, dict) and outfit.get("id") == outfit_id for outfit in outfits):
                    raise ProjectDataError(f"Unknown outfit {outfit_id} for entity {ref['entity_id']}")
        scene = item.get("scene_state")
        if scene is not None and scene.get("location_entity_id") is not None:
            location = self.get_entity(scene["location_entity_id"])
            if location.get("entity_type") != "location":
                raise ProjectDataError("WorldState scene location must reference a location entity")
        return item

    def create_world_state(self, *, summary: str = "", entity_states: list[dict[str, Any]] | None = None,
                           scene_state: dict[str, Any] | None = None) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            current = self.get_world_state(state["current_world_state_id"])
            payload: dict[str, Any] = {
                "id": str(uuid.uuid4()), "project_id": state["id"],
                "version": max(x["version"] for x in self.list_world_states()) + 1,
                "status": "draft", "summary": summary,
                "entity_states": entity_states if entity_states is not None else current.get("entity_states", []),
                "supersedes_id": current["id"],
            }
            if scene_state is not None:
                payload["scene_state"] = scene_state
            elif "scene_state" in current:
                payload["scene_state"] = current["scene_state"]
            try:
                validate_contract("WorldState", payload)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid WorldState: {exc}") from exc
            for ref in payload["entity_states"]:
                self.get_entity(ref["entity_id"])
                if ref.get("outfit_id") is not None:
                    entity = self.get_entity(ref["entity_id"])
                    if not any(isinstance(o, dict) and o.get("id") == ref["outfit_id"] for o in entity.get("outfits", [])):
                        raise ProjectDataError(f"Unknown outfit {ref['outfit_id']}")
            if payload.get("scene_state", {}).get("location_entity_id"):
                location = self.get_entity(payload["scene_state"]["location_entity_id"])
                if location.get("entity_type") != "location":
                    raise ProjectDataError("Scene location must reference a location entity")
            path = self._world_state_path(payload["id"])
            _atomic_write(path, payload)
            return payload

    def update_world_state(self, world_state_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            current = self.get_world_state(world_state_id)
            if current["status"] != "draft":
                raise ProjectDataError("Only draft WorldState snapshots can be updated")
            if any(t["status"] == "proposed" and t["to_world_state_id"] == world_state_id
                   for t in self.list_state_transitions()):
                raise ProjectDataError("A proposed WorldState cannot be edited while awaiting a decision")
            immutable = {"id", "project_id", "version", "status", "supersedes_id", "approved_at"}
            if immutable.intersection(patch):
                raise ProjectDataError("WorldState identity, version, and lifecycle fields cannot be changed")
            updated = {**current, **patch}
            try:
                validate_contract("WorldState", updated)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid WorldState update: {exc}") from exc
            for ref in updated.get("entity_states", []):
                entity = self.get_entity(ref["entity_id"])
                outfit_id = ref.get("outfit_id")
                if outfit_id is not None and not any(
                    isinstance(outfit, dict) and outfit.get("id") == outfit_id
                    for outfit in entity.get("outfits", [])
                ):
                    raise ProjectDataError(f"Unknown outfit {outfit_id} for entity {ref['entity_id']}")
            scene = updated.get("scene_state") or {}
            if scene.get("location_entity_id"):
                location = self.get_entity(scene["location_entity_id"])
                if location.get("entity_type") != "location":
                    raise ProjectDataError("WorldState scene location must reference a location entity")
            _atomic_write(self._world_state_path(world_state_id), updated)
            return updated

    def list_state_transitions(self) -> list[dict[str, Any]]:
        directory = self.metadata_path / "state-transitions"
        if not directory.exists():
            return []
        result = []
        project_id = self._read_project()["id"]
        for path in sorted(directory.glob("*.json")):
            item = _json_read(path)
            try:
                validate_contract("StateTransition", item)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid StateTransition {path.name}: {exc}") from exc
            if item.get("id") != path.stem or item.get("project_id") != project_id:
                raise ProjectDataError(f"StateTransition identity mismatch: {path.name}")
            result.append(item)
        return result

    def propose_state_transition(self, world_state_id: str, reason: str) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            current = self.get_world_state(state["current_world_state_id"])
            target = self.get_world_state(world_state_id)
            if target["status"] != "draft" or target["id"] == current["id"]:
                raise ProjectDataError("Only a non-current draft WorldState can be proposed")
            if target.get("supersedes_id") != current["id"]:
                raise ProjectDataError("Draft WorldState must supersede the current WorldState")
            pending = [t for t in self.list_state_transitions() if t["status"] == "proposed"]
            if pending:
                raise ProjectDataError("A state transition is already awaiting a decision")
            transition = {
                "id": str(uuid.uuid4()), "project_id": state["id"],
                "from_world_state_id": current["id"], "to_world_state_id": target["id"],
                "reason": reason, "status": "proposed", "proposed_at": _now(),
            }
            try:
                validate_contract("StateTransition", transition)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid StateTransition: {exc}") from exc
            _atomic_write(self.metadata_path / "state-transitions" / f"{transition['id']}.json", transition)
            return transition

    def _transition_path(self, transition_id: str) -> Path:
        return self.metadata_path / "state-transitions" / f"{transition_id}.json"

    def approve_state_transition(self, transition_id: str, approved_by: str) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            transition = _json_read(self._transition_path(transition_id))
            validate_contract("StateTransition", transition)
            if transition["status"] != "proposed" or transition["project_id"] != state["id"]:
                raise ProjectDataError("Transition is not pending for this project")
            if transition["from_world_state_id"] != state["current_world_state_id"]:
                raise ProjectDataError("Transition source is no longer the current WorldState")
            target = self.get_world_state(transition["to_world_state_id"])
            if target["status"] != "draft":
                raise ProjectDataError("Only a draft WorldState can be approved")
            old = self.get_world_state(transition["from_world_state_id"])
            if target.get("supersedes_id") != old["id"]:
                raise ProjectDataError("Transition target does not supersede its source WorldState")
            timestamp = _now()
            approved = {**target, "status": "approved", "approved_at": timestamp}
            superseded = {**old, "status": "superseded"}
            decided = {**transition, "status": "approved", "approved_at": timestamp, "approved_by": approved_by}
            try:
                validate_contract("StateTransition", decided)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid transition approval: {exc}") from exc
            next_state = {**state, "current_world_state_id": target["id"], "updated_at": timestamp}
            paths = [self._world_state_path(old["id"]), self._world_state_path(target["id"]),
                     self._transition_path(transition_id), self.metadata_path / "project.json"]
            originals = [old, target, transition, state]
            replacements = [superseded, approved, decided, next_state]
            written = []
            try:
                for path, value in zip(paths, replacements):
                    _atomic_write(path, value)
                    written.append(path)
            except Exception:
                for path, value in zip(paths[:len(written)], originals[:len(written)]):
                    _atomic_write(path, value)
                raise
            return decided

    def reject_state_transition(self, transition_id: str, rejected_by: str | None = None) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            transition = _json_read(self._transition_path(transition_id))
            validate_contract("StateTransition", transition)
            if transition["status"] != "proposed" or transition["project_id"] != state["id"]:
                raise ProjectDataError("Transition is not pending for this project")
            decided = {**transition, "status": "rejected", "approved_at": _now(), "approved_by": rejected_by}
            try:
                validate_contract("StateTransition", decided)
            except (TypeError, ValueError) as exc:
                raise ProjectDataError(f"Invalid transition rejection: {exc}") from exc
            _atomic_write(self._transition_path(transition_id), decided)
            return decided

    def _validate_shot(self, shot: dict[str, Any], replacing_id: str | None = None) -> None:
        state = self._read_project()
        try:
            validate_contract("ShotRequest", shot)
        except (TypeError, ValueError) as exc:
            raise ProjectDataError(f"Invalid ShotRequest: {exc}") from exc
        if shot["project_id"] != state["id"]:
            raise ProjectDataError("Shot belongs to a different project")
        self.get_scene(shot["scene_id"])
        world_state = self.get_world_state(shot["world_state_id"])
        entity_ids = set(shot["entity_ids"])
        world_entity_ids = {item["entity_id"] for item in world_state.get("entity_states", [])}
        if not entity_ids.issubset(world_entity_ids):
            raise ProjectDataError("Shot entities must be present in the referenced WorldState")
        for entity_id in entity_ids:
            self.get_entity(entity_id)
        intent = shot["intent"]
        referenced = []
        referenced += [x["speaker_entity_id"] for x in intent.get("dialogue", [])]
        referenced += [x["entity_id"] for x in intent.get("blocking", [])]
        referenced += [x["entity_id"] for x in intent.get("gaze", [])]
        referenced += [x["target_entity_id"] for x in intent.get("gaze", []) if x.get("target_entity_id")]
        referenced += [x["entity_id"] for x in intent.get("entity_performance", [])]
        if any(entity_id not in entity_ids for entity_id in referenced):
            raise ProjectDataError("ShotIntent references an entity not listed in entity_ids")
        if shot["world_state_id"] != state["current_world_state_id"]:
            # Historical approved snapshots remain valid for continuity references.
            self.get_world_state(shot["world_state_id"])
        deps = shot.get("depends_on_shot_ids", [])
        if shot["id"] in deps or len(set(deps)) != len(deps):
            raise ProjectDataError("Shot dependencies cannot contain self or duplicates")
        shots_dir = self.metadata_path / "shots"
        all_shots = {}
        if shots_dir.exists():
            for shot_path in shots_dir.glob("*.json"):
                existing = _json_read(shot_path)
                if existing.get("id") != replacing_id:
                    all_shots[existing["id"]] = existing
        for dep in deps:
            if dep not in all_shots:
                raise ProjectDataError(f"Unknown dependent shot: {dep}")
        graph = {key: list(value.get("depends_on_shot_ids", [])) for key, value in all_shots.items()}
        graph[shot["id"]] = deps
        def visit(node: str, active: set[str], done: set[str]) -> None:
            if node in active:
                raise ProjectDataError("Shot dependency cycle detected")
            if node in done:
                return
            active.add(node)
            for child in graph.get(node, []):
                visit(child, active, done)
            active.remove(node)
            done.add(node)
        visit(shot["id"], set(), set())

    def create_shot(self, shot_request: dict[str, Any]) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            state = self._read_project()
            payload = dict(shot_request)
            payload.setdefault("id", str(uuid.uuid4()))
            payload.setdefault("project_id", state["id"])
            self._validate_shot(payload)
            path = self.metadata_path / "shots" / f"{payload['id']}.json"
            if path.exists():
                raise EntityAlreadyExistsError(f"Shot already exists: {payload['id']}")
            _atomic_write(path, payload)
            return payload

    def get_shot(self, shot_id: str) -> dict[str, Any]:
        item = _json_read(self.metadata_path / "shots" / f"{shot_id}.json")
        self._validate_shot(item, replacing_id=shot_id)
        if item["id"] != shot_id:
            raise ProjectDataError("Shot identity mismatch")
        return item

    def list_shots(self, scene_id: str | None = None) -> list[dict[str, Any]]:
        directory = self.metadata_path / "shots"
        if not directory.exists():
            return []
        shots = [self.get_shot(path.stem) for path in sorted(directory.glob("*.json"))]
        return [shot for shot in shots if scene_id is None or shot["scene_id"] == scene_id]

    def update_shot(self, shot_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with _project_lock(self.metadata_path):
            current = self.get_shot(shot_id)
            if patch.get("id", shot_id) != shot_id or patch.get("project_id", current["project_id"]) != current["project_id"]:
                raise ProjectDataError("Shot identity and project cannot be changed")
            if patch.get("original_prompt", current["original_prompt"]) != current["original_prompt"]:
                raise ProjectDataError("original_prompt is immutable")
            updated = {**current, **patch, "id": shot_id, "project_id": current["project_id"],
                       "original_prompt": current["original_prompt"]}
            self._validate_shot(updated, replacing_id=shot_id)
            _atomic_write(self.metadata_path / "shots" / f"{shot_id}.json", updated)
            return updated

    def delete_shot(self, shot_id: str) -> None:
        with _project_lock(self.metadata_path):
            self.get_shot(shot_id)
            if any(shot_id in item.get("depends_on_shot_ids", []) for item in self.list_shots()):
                raise EntityInUseError(f"Shot {shot_id} is referenced by another shot")
            (self.metadata_path / "shots" / f"{shot_id}.json").unlink()

    def compile_prompt(
        self, shot_id: str, provider_id: str | None = None,
        provider_model: str | None = None,
    ) -> dict[str, Any]:
        """Compile a ShotRequest into a deterministic, provider-neutral artifact."""
        shot = self.get_shot(shot_id)
        scene = self.get_scene(shot["scene_id"])
        world = self.get_world_state(shot["world_state_id"])
        intent = shot["intent"]
        lines: list[str] = ["# SceneLock compiled shot", "", "## Creator prompt (verbatim)", shot["original_prompt"]]
        provenance: list[dict[str, str]] = [{
            "instruction": "Creator's original prompt is included verbatim.",
            "source": "original_prompt",
        }]
        warnings: list[str] = []
        if world["status"] != "approved":
            warnings.append(f"Referenced WorldState version {world['version']} is {world['status']}; this compilation does not approve it.")

        def add(instruction: str, source: str) -> None:
            lines.extend(["", instruction])
            provenance.append({"instruction": instruction, "source": source})

        lines.extend(["", "## Explicit shot intent"])
        add(f"Action: {intent['action']}", "explicit_intent")
        for dialogue in intent.get("dialogue", []):
            speaker = self.get_entity(dialogue["speaker_entity_id"])
            text = f'Dialogue: {speaker["name"]} says "{dialogue["text"]}"'
            if dialogue.get("delivery"):
                text += f' (delivery: {dialogue["delivery"]})'
            add(text, "explicit_intent")
        for blocking in intent.get("blocking", []):
            entity = self.get_entity(blocking["entity_id"])
            text = f"Blocking: {entity['name']} {blocking['action']}"
            if blocking.get("position"):
                text += f" (position: {blocking['position']})"
            add(text, "explicit_intent")
        camera = intent.get("camera") or {}
        camera_fields = {"shot_type", "movement", "angle", "axis"}
        for key in ("shot_type", "movement", "angle", "axis"):
            if camera.get(key):
                add(f"Camera {key.replace('_', ' ')}: {camera[key]}", "explicit_intent")
        for key in sorted(set(camera) - camera_fields):
            value = camera[key]
            if value is not None:
                rendered = json.dumps(value, ensure_ascii=False, sort_keys=True) if isinstance(value, (dict, list)) else str(value)
                add(f"Camera {key.replace('_', ' ')}: {rendered}", "explicit_intent")
        for performance in intent.get("entity_performance", []):
            entity = self.get_entity(performance["entity_id"])
            if performance.get("emotional_intent"):
                add(f"Performance intent: {entity['name']} is {performance['emotional_intent']}", "explicit_intent")
            if performance.get("facial_expression"):
                add(f"Facial expression: {entity['name']} must show {performance['facial_expression']}", "explicit_intent")
            for expression in performance.get("forbidden_expressions", []):
                add(f"Facial expression constraint: {entity['name']} must not show {expression}", "explicit_intent")
            if performance.get("vocal_delivery"):
                add(f"Vocal delivery: {entity['name']} must use {performance['vocal_delivery']}", "explicit_intent")
            for note in performance.get("notes", []):
                add(f"Performance note for {entity['name']}: {note}", "explicit_intent")
        for gaze in intent.get("gaze", []):
            entity = self.get_entity(gaze["entity_id"])
            target = gaze.get("target_description")
            if gaze.get("target_entity_id"):
                target_entity = self.get_entity(gaze["target_entity_id"])
                target = target_entity["name"]
            if target:
                add(f"Gaze: {entity['name']} looks toward {target}", "explicit_intent")
            else:
                add(f"Gaze subject: {entity['name']}", "explicit_intent")
        for change in intent.get("intentional_changes", []):
            text = f"Intentional change: {change['target']} -> {change['change']}"
            if change.get("reason"):
                text += f" (reason: {change['reason']})"
            add(text, "explicit_intent")
        for note in intent.get("notes", []):
            add(f"Creator note: {note}", "explicit_intent")

        world_scene = world.get("scene_state") or {}
        if world_scene.get("scene_id") not in (None, scene["scene_id"]):
            raise ProjectDataError("WorldState scene context does not match the ShotRequest scene")
        scene_context = {**scene, **world_scene}
        lines.extend(["", "## Canonical WorldState"])
        add(f"WorldState version: {world['version']} ({world['status']})", "world_state")
        if world.get("summary"):
            add(f"WorldState summary: {world['summary']}", "world_state")
        lines.extend(["", "## Canonical scene context"])
        for key, label in (("time_of_day", "Time of day"), ("weather", "Weather"),
                           ("lighting", "Lighting"), ("environment", "Environment"),
                           ("continuity_notes", "Continuity notes")):
            value = scene_context.get(key)
            if value not in (None, "", [], {}):
                rendered = json.dumps(value, ensure_ascii=False, sort_keys=True) if isinstance(value, (dict, list)) else str(value)
                add(f"{label}: {rendered}", "world_state")
        location_id = scene_context.get("location_entity_id")
        if location_id:
            location = self.get_entity(location_id)
            add(f"Location: {location['name']} ({location['visual_traits']['description']})", "world_state")
            location_attributes = location["visual_traits"].get("attributes") or {}
            if location_attributes:
                rendered = json.dumps(location_attributes, ensure_ascii=False, sort_keys=True)
                add(f"{location['name']} visual attributes: {rendered}", "world_state")

        state_by_entity = {item["entity_id"]: item for item in world.get("entity_states", [])}
        lines.extend(["", "## Canonical entity continuity"])
        for entity_id in shot["entity_ids"]:
            entity = self.get_entity(entity_id)
            state_item = state_by_entity.get(entity_id, {})
            state = state_item.get("state") or {}
            description = entity["visual_traits"]["description"]
            add(f"{entity['name']} ({entity['entity_type']}): {description}", "world_state")
            attributes = entity["visual_traits"].get("attributes") or {}
            if attributes:
                rendered = json.dumps(attributes, ensure_ascii=False, sort_keys=True)
                add(f"{entity['name']} visual attributes: {rendered}", "world_state")
            outfits = entity.get("outfits", [])
            outfit_id = state_item.get("outfit_id") or entity.get("default_outfit_id")
            if outfit_id:
                outfit = next((item for item in outfits if item["id"] == outfit_id), None)
                if outfit is None:
                    raise ProjectDataError(f"Unknown outfit {outfit_id} for entity {entity_id}")
                outfit_text = f"{entity['name']} outfit: {outfit.get('name', 'unnamed outfit')}"
                if outfit.get("description"):
                    outfit_text += f" ({outfit['description']})"
                add(outfit_text, "world_state")
            if state:
                rendered = json.dumps(state, ensure_ascii=False, sort_keys=True)
                add(f"{entity['name']} current state: {rendered}", "world_state")

        payload: dict[str, Any] = {
            "id": str(uuid.uuid4()), "shot_id": shot_id,
            "original_prompt": shot["original_prompt"], "extracted_intent": intent,
            "compiled_prompt": "\n".join(lines), "provenance": provenance,
            "warnings": warnings, "compiler_version": "1.0.0", "created_at": _now(),
            "provider_id": provider_id if provider_id is not None else "provider-neutral",
            "provider_model": provider_model if provider_model is not None else "unspecified",
        }
        try:
            validate_contract("PromptCompilation", payload)
        except (TypeError, ValueError) as exc:
            raise ProjectDataError(f"Invalid PromptCompilation: {exc}") from exc
        _atomic_write(self.metadata_path / "prompt-compilations" / f"{payload['id']}.json", payload)
        return payload

    def get_prompt_compilation(self, compilation_id: str) -> dict[str, Any]:
        item = _json_read(self.metadata_path / "prompt-compilations" / f"{compilation_id}.json")
        try:
            validate_contract("PromptCompilation", item)
        except (TypeError, ValueError) as exc:
            raise ProjectDataError(f"Invalid PromptCompilation {compilation_id}: {exc}") from exc
        if item.get("id") != compilation_id:
            raise ProjectDataError("PromptCompilation identity mismatch")
        return item

    def list_prompt_compilations(self, shot_id: str | None = None) -> list[dict[str, Any]]:
        directory = self.metadata_path / "prompt-compilations"
        if not directory.exists():
            return []
        items = [self.get_prompt_compilation(path.stem) for path in sorted(directory.glob("*.json"))]
        return [item for item in items if shot_id is None or item["shot_id"] == shot_id]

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
            for snapshot_path in self.world_states_path.glob("*.json"):
                snapshot = _json_read(snapshot_path)
                if any(item.get("entity_id") == entity_id for item in snapshot.get("entity_states", [])):
                    raise EntityInUseError(f"Entity {entity_id} is referenced by WorldState {snapshot.get('id')}")
                scene = snapshot.get("scene_state") or {}
                if scene.get("location_entity_id") == entity_id:
                    raise EntityInUseError("Entity is referenced as a WorldState scene location")
            shots_dir = self.metadata_path / "shots"
            if shots_dir.exists():
                for shot_path in shots_dir.glob("*.json"):
                    shot = _json_read(shot_path)
                    intent = shot.get("intent", {})
                    refs = set(shot.get("entity_ids", []))
                    refs.update(x.get("speaker_entity_id") for x in intent.get("dialogue", []))
                    refs.update(x.get("entity_id") for x in intent.get("blocking", []))
                    refs.update(x.get("entity_id") for x in intent.get("gaze", []))
                    refs.update(x.get("target_entity_id") for x in intent.get("gaze", []))
                    refs.update(x.get("entity_id") for x in intent.get("entity_performance", []))
                    if entity_id in refs:
                        raise EntityInUseError(f"Entity {entity_id} is referenced by shot {shot.get('id')}")
            for scene_path in self.scenes_path.glob("*.json"):
                scene = _json_read(scene_path)
                if scene.get("location_entity_id") == entity_id:
                    raise EntityInUseError("Entity is referenced as a scene location")
            entity_path = self.entities_path / f"{entity_id}.json"
            _json_read(entity_path)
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
