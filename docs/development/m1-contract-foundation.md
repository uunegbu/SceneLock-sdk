# M1: Shared Contract Foundation

**Milestone:** M1  
**Contract version:** 1.0.0  
**Status:** Complete on `develop`; Python and TypeScript CI checks passed

## Deliverables

- JSON Schema Draft 2020-12 is the canonical wire-contract source.
- Each of the 14 v1 contracts has a standalone schema entry point in `contracts/v1`.
- Reusable nested definitions live in `contracts/v1/shared.schema.json`.
- Python validation uses Pydantic v2 payload containers and the canonical JSON Schema validator.
- TypeScript validation uses Zod at the payload boundary and Ajv 2020 for complete canonical schema validation.
- Python and TypeScript consume the same valid and invalid fixtures under `fixtures/contracts/v1`.
- GitHub Actions runs Python tests, TypeScript tests, and TypeScript type checking for contract changes.

## v1 contract inventory

AssetReference, EntityBible, WorldState, SceneState, SceneInteractionState, ShotIntent, ShotRequest, ObservedState, VisualEvidence, ContinuityReport, PromptCompilation, StateTransition, ProjectState, and ProjectBundle.

## Important invariants

- `EntityBible.visual_traits.kind` must match `entity_type`.
- `default_outfit_id`, when set, must refer to an outfit on that entity.
- A shot cannot depend on itself; dependency and entity ID lists cannot contain duplicates.
- A critical hard-gate violation cannot produce a passing ContinuityReport.
- An approved StateTransition must include its approval timestamp and approver.
- ObservedState is evidence, not permission to mutate canonical WorldState.
- Original prompts and dialogue are preserved as supplied; compilation provenance is explicit.
- Intentional camera-axis crossings are represented as intent, not automatically rejected.

## Run locally

Python:

```bash
cd packages/python
python -m pip install -e ".[dev]"
pytest
```

TypeScript:

```bash
cd packages/typescript
npm install
npm test
npm run typecheck
```

## Scope boundary

M1 is a local SDK contract milestone. It does not require a database, SQL migration, Supabase migration, API deployment, server function, edge function, cloud account, or provider credentials. Hosted services and tenant infrastructure remain in the separate private platform repository.

## Follow-on work

M1 establishes the shared wire contracts. The next public SDK work can build typed project/entity/scene management, prompt compilation, provider adapter interfaces, and local media/continuity workflows on top of these contracts. Do not add hosted-only behavior to this repository.
