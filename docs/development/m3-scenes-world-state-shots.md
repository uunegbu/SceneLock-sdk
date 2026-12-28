# M3: Scenes, World State, and Shot Intent

**Milestone:** M3  
**Target branch:** `develop`  
**Implementation branch:** `feature/m3-scenes-world-state-shots`  
**Status:** Complete

## Goal

Complete the public SDK's core project model on top of M1 contracts and M2 local project/entity storage. A developer must be able to define scenes, maintain versioned canonical WorldState, and manage shot requests with explicit ShotIntent, entirely on the local filesystem.

## Scope

### Scene management
- Create, read, list, update, and delete project scenes using the canonical `SceneState` contract.
- Persist scene records under `.scenelock/scenes/{scene_id}.json`.
- Keep `ProjectState.scene_ids` synchronized with scene files.
- Validate a scene's optional `location_entity_id` belongs to the same project and is a location entity.
- Reject duplicate IDs, cross-project location references, and deleting scenes referenced by a stored shot.

### World State lifecycle
- Read the current WorldState and list historical snapshots.
- Create a new draft snapshot from the current state without modifying the source snapshot.
- Validate every entity and outfit reference in a WorldState against the project's EntityBible records.
- Draft snapshots are editable; approved and superseded snapshots are immutable.
- Propose a StateTransition from the current state to a draft snapshot.
- Approve or reject a proposed transition explicitly. Approval records approver and timestamp, marks the prior state superseded, marks the target approved, and updates ProjectState.current_world_state_id atomically under the project lock.
- Never infer approval from observed media or a continuity result. No state transition is applied without an explicit approval call.

### Shot requests and intent
- Create, read, list, update, and delete canonical `ShotRequest` records.
- Persist shots under `.scenelock/shots/{shot_id}.json`.
- Validate project, scene, world-state, entity, dependency, dialogue-speaker, blocking, and gaze-target membership.
- Reject self-dependencies, duplicate IDs, cross-project references, missing dependency shots, and dependency cycles.
- Preserve `original_prompt` exactly as supplied. ShotIntent is explicit structured input; no intent or dialogue is generated or silently rewritten by this layer.
- Imported media is represented only through the canonical `imported_asset` field when present; provider generation is out of scope.

## Public API

Python and TypeScript expose equivalent behavior with idiomatic naming.

Project scenes:
- `create_scene(scene_state)`
- `get_scene(scene_id)`
- `list_scenes()`
- `update_scene(scene_id, patch)`
- `delete_scene(scene_id)`

World State (TypeScript uses camelCase equivalents, including `getWorldState()`, `createWorldState()`, and `updateWorldState()`):
- `get_world_state(world_state_id=None)` (defaults to the current WorldState)
- `list_world_states()`
- `create_world_state(summary?, entity_states?, scene_state?)`
- `update_world_state(world_state_id, patch)` (draft snapshots only)
- `propose_state_transition(world_state_id, reason)`
- `approve_state_transition(transition_id, approved_by)`
- `reject_state_transition(transition_id)`
- `list_state_transitions()`

Shots:
- `create_shot(shot_request)`
- `get_shot(shot_id)`
- `list_shots(scene_id=None)` (optional scene filter)
- `update_shot(shot_id, patch)`
- `delete_shot(shot_id)`

## Portable storage

```text
.scenelock/
  project.json
  entities/{entity_id}.json
  scenes/{scene_id}.json
  shots/{shot_id}.json
  world-states/{world_state_id}.json
  state-transitions/{transition_id}.json
  .write.lock
```

The existing M2 layout remains compatible. New directories are created lazily or when the corresponding record is first written. No database, network service, cloud account, or provider credentials are required.

## Contract rules and invariants

- M1 JSON Schema Draft 2020-12 remains the wire-format authority. M3 does not alter canonical schemas without separate approval.
- Python and TypeScript persist identical JSON structures and enforce equivalent cross-object rules.
- Approved WorldState snapshots are immutable. A new state version is created for every change.
- Only an approved StateTransition can advance the project's current WorldState pointer.
- StateTransition approval requires a non-empty approver UUID and an approval timestamp.
- A proposed transition must originate from the project's current WorldState and target a draft WorldState in the same project.
- Scene, shot, world-state, entity, and dependency references must resolve within the same project.
- A scene cannot be deleted while any shot references it.
- A world state cannot be deleted through the public API in M3; history is retained.
- Entity deletion is blocked when referenced by any retained WorldState snapshot, a scene location, a ShotRequest entity/dialogue/blocking/gaze reference, or a WorldState scene location.
- Writes use the M2 exclusive lock and atomic persistence pattern. Failed multi-file operations must restore the prior manifest/pointer and avoid partial logical success.

## Tests and acceptance criteria

- Python and TypeScript implement equivalent scene, world-state, transition, and shot APIs.
- Scene CRUD updates ProjectState membership consistently.
- Invalid and cross-project scene/entity references are rejected.
- WorldState creation does not mutate the source snapshot.
- Approved snapshots cannot be edited.
- Proposed transitions do not change the current-state pointer.
- Approval advances the pointer and records immutable history; rejection does not advance it.
- Shot CRUD validates project, scene, WorldState, entity membership within the referenced WorldState, intent references, and dependencies; original prompt text is preserved exactly.
- Missing dependencies, self-dependencies, duplicate dependencies, and dependency cycles are rejected.
- Atomic persistence and lock timeout behavior are covered by the SDK test suites; multi-file transition approval includes rollback on write failure.
- Python and TypeScript tests, type checks, builds, package contents, schema sync, and npm audit pass in CI.

## Out of scope

- Prompt compiler implementation.
- Provider adapters, provider calls, generation orchestration, and credentials.
- FFmpeg processing, frame extraction, embeddings, CV/GPU continuity analysis.
- Hosted API, BYOK vault, Studio, billing, tenant management, database migrations, and server/edge functions.
- Changes to M1 schemas or approved architecture without explicit approval.

## Implementation sequence

1. Shared local persistence and scene CRUD.
2. WorldState history, draft creation, validation, and explicit StateTransition lifecycle.
3. ShotRequest CRUD and dependency/reference validation.
4. Python/TypeScript parity tests, package checks, docs, and CI.
