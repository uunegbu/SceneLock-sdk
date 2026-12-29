# SceneLock public contracts

The files in `contracts/v1` define the public JSON wire format. JSON Schema Draft 2020-12 is the source of truth. Each contract has a standalone entry point and references reusable definitions in `shared.schema.json`.

## v1 contracts

AssetReference, EntityBible, WorldState, SceneState, SceneInteractionState, ShotIntent, ShotRequest, ObservedState, VisualEvidence, ContinuityReport, PromptCompilation, StateTransition, ProjectState, and ProjectBundle. A ProjectBundle carries project records, State Transitions, continuity baselines, observed states, reports and an asset manifest with inclusion flags.

## Compatibility rules

- Keep canonical field names in snake_case.
- Distinguish required fields, optional fields, and nullable fields.
- Never put provider credentials or access tokens in a contract.
- ObservedState never changes canonical WorldState by itself.
- Approved WorldState snapshots are immutable; create a StateTransition for changes.
- Original prompts and dialogue remain verbatim and traceable.
- Intentional creative changes and intentional camera-axis crossings are valid states.
- Bump the schema version for breaking wire changes and provide migration guidance.
- Python and TypeScript validators must share the same fixtures.
