# M2: Core Project and Entity Management

**Milestone:** M2  
**Target branch:** `develop`  
**Implementation branch:** `feature/m2-core-project-entity`  
**Status:** Implementation in progress; cross-language CI and package checks passing

## Goal

Turn the M1 wire contracts into a useful local-first SDK. A developer should be able to create and reopen a SceneLock project, manage its canonical entities, and keep project data portable without creating a SceneLock Cloud account.

## Scope

### Project lifecycle
- Create a project in a caller-selected local directory.
- Open and validate an existing project.
- Read and update project metadata.
- List projects in a caller-selected parent directory.
- Initialize a first draft WorldState when a project is created, because ProjectState requires a current world-state reference.

### Entity management
- Create, retrieve, list, update, and delete EntityBible records.
- Support outfit profiles and reference AssetReferences as part of an entity.
- Validate entity type against visual trait kind.
- Validate default outfit membership.
- Keep project entity membership synchronized with entity files.
- Reject duplicate IDs, cross-project entities, invalid references, and deletion of entities still referenced by the current world state.

### Local persistence
- Use a portable directory layout shared by Python and TypeScript:
  - `.scenelock/project.json`
  - `.scenelock/world-states/{world_state_id}.json`
  - `.scenelock/entities/{entity_id}.json`
- Persist canonical JSON payloads using the M1 schemas.
- Write files atomically using a temporary sibling file and rename.
- Serialize manifest-changing operations with a shared exclusive lock file. Lock acquisition must have a bounded timeout; do not silently break a lock that may belong to a live process.
- Keep paths local and explicit. No network access, database, hosted account, provider key, or cloud dependency.

## Public API shape

Python and TypeScript should expose equivalent concepts and behavior:

- `create_project(path, name, description?)`
- `open_project(path)`
- `list_projects(parent_path)`
- `get_project()`
- `update_project(name?, description?)`
- `create_entity(entity)`
- `get_entity(entity_id)`
- `list_entities()`
- `update_entity(entity_id, patch)`
- `delete_entity(entity_id)`

Language idioms may differ, but persisted JSON, validation rules, errors, and lifecycle behavior must remain compatible.

## Contract and data rules

- JSON Schema Draft 2020-12 remains the wire-format authority.
- Use the M1 ProjectState, EntityBible, WorldState, OutfitProfile, and AssetReference definitions.
- Do not create a second, divergent project or entity schema.
- Preserve unknown future-compatible data only where the canonical contract explicitly allows it.
- The initial WorldState is draft, version 1, and has no entity states.
- Entity updates must not silently alter approved WorldState snapshots.
- A deleted entity must not remain referenced by the current WorldState.
- Project IDs and entity IDs are UUIDs; timestamps are ISO 8601 UTC.
- Never persist credentials, access tokens, or provider secrets.

## Error behavior

Provide stable typed errors for:
- Project not found or invalid project directory.
- Corrupt or unsupported project data.
- Entity not found.
- Duplicate entity ID.
- Validation failure.
- Entity belongs to another project.
- Entity still referenced by current state.
- Lock acquisition timeout and storage I/O failure.

Do not return success when a write or validation failed.

## Tests and acceptance criteria

- Python and TypeScript can create and reopen the same project fixture layout.
- Both implementations read the same canonical project/entity JSON.
- Project creation creates the required directories, ProjectState, and initial WorldState.
- Entity CRUD updates the entity file and ProjectState membership consistently.
- Invalid EntityBible data is rejected before persistence.
- Cross-project and duplicate entity operations are rejected.
- Deleting an entity referenced by the current WorldState is rejected.
- Atomic-write and lock-timeout behavior are covered by focused tests.
- Canonical schemas are bundled with both SDK packages; a sync check prevents drift from the root contracts.
- The Python wheel includes its JSON Schemas, and the TypeScript package builds to distributable JavaScript with its schemas included.
- Python tests, TypeScript tests, type checking, package build checks, and npm audit pass in CI.

## Out of scope

- Scene creation and storyboard management.
- Provider adapters and generation orchestration.
- Prompt compilation.
- Video processing and continuity evaluation.
- Cloud API, authentication, tenant management, BYOK, billing, GPU workers, or Studio.
- Database or Supabase migrations and server/edge functions.

These are separate milestones or belong to the private hosted platform.

## Implementation notes

The current implementation branch includes:
- Python `create_project`, `open_project`, `list_projects`, project metadata updates, and EntityBible CRUD.
- TypeScript `createProject`, `openProject`, `listProjects`, project metadata updates, and EntityBible CRUD.
- Cross-field invariant checks in both languages.
- Atomic file writes, bounded exclusive locks, and rollback for failed entity-manifest updates.
- A shared `.scenelock` directory layout and a script that verifies packaged schemas match the canonical contracts.
- Python wheel and TypeScript package build/contents smoke checks.

The implementation is under review in [PR #3](https://github.com/uunegbu/SceneLock-sdk/pull/3). It has not been merged to `develop`.
