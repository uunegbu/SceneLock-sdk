# M4: Prompt Compilation

**Milestone:** M4  
**Target branch:** `develop`  
**Implementation branch:** `feature/m4-prompt-compilation`  
**Status:** In progress

## Goal

Compile an existing M3 ShotRequest and its referenced project context into a deterministic, traceable, provider-neutral prompt artifact. Compilation must preserve creator intent and must never silently invent story facts.

## Scope

- Compile from a stored ShotRequest, its referenced SceneState, WorldState, EntityBible records, outfit selections, and structured ShotIntent.
- Preserve `original_prompt` exactly in the PromptCompilation record and compiled text.
- Render explicit action, dialogue, blocking, gaze, camera direction, intentional changes, and notes without rewriting their meaning.
- Include canonical visual traits, selected outfit details, entity state, scene environment, location, time, weather, lighting, and continuity notes when supplied.
- Keep original prompt, explicit intent, and WorldState context clearly separated.
- Return a PromptCompilation conforming to the existing M1 schema, including provenance, compiler version, timestamp, and warnings.
- Persist compilation artifacts locally and expose get/list operations.
- Keep output deterministic apart from generated artifact ID and timestamp.
- Warn when the referenced WorldState is draft or superseded; do not silently promote it or block local preview compilation.
- Store optional provider identifiers as metadata only. When omitted, use the neutral defaults `provider-neutral` and `unspecified`; do not add provider-specific syntax or make network calls.

## Public API

Python:
- `compile_prompt(shot_id, provider_id=None, provider_model=None)`
- `get_prompt_compilation(compilation_id)`
- `list_prompt_compilations(shot_id=None)`

TypeScript camelCase equivalents:
- `compilePrompt(shotId, options?)`
- `getPromptCompilation(compilationId)`
- `listPromptCompilations(shotId?)`

Artifacts are stored under `.scenelock/prompt-compilations/{compilation_id}.json`.

## Invariants

- M1 PromptCompilation schema is the wire-format authority; M4 does not alter schemas.
- `original_prompt` is copied exactly, including whitespace and punctuation.
- The compiler may format supplied information but may not invent dialogue, actions, visual details, motivations, camera instructions, or continuity rules.
- No external LLM, API, provider SDK, credential, or network access is used.
- Canonical WorldState remains read-only during compilation.
- Python and TypeScript produce equivalent content and provenance structures for the same project data.

## Acceptance criteria

- Compilation resolves every referenced shot, scene, WorldState, entity, and selected outfit from the same local project.
- All explicit ShotIntent fields are represented without dropping dialogue text or changing creator instructions.
- Entity visual traits, selected outfit, entity state, and scene context are included only when supplied.
- Provenance labels every compiled instruction with its source.
- Compilation conforms to PromptCompilation and is persisted locally.
- Draft/superseded WorldState produces a warning.
- Tests cover missing references, prompt preservation, deterministic content, provenance, warning behavior, storage, and Python/TypeScript parity.
- Both SDK test suites, type checks, builds, schema sync, package checks, and dependency audit pass.

## Out of scope

- Provider-specific prompt rewriting, model routing, generation API calls, credentials, retries, and orchestration.
- LLM-based prompt interpretation or enrichment.
- Automatic continuity-rule generation or inferred story facts.
- Media analysis, frame extraction, embeddings, CV/GPU work, and continuity scoring.
- Hosted API, SceneLock Cloud, Studio, BYOK vault, billing, tenant management, or database migrations.
