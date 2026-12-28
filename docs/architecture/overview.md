# SceneLock SDK Architecture Overview

**Status:** Approved architectural baseline  
**Specification:** SCL-ARCH-001  
**Scope:** Public SDK responsibilities and shared contracts

## Product boundary

SceneLock is stateful visual-continuity middleware for multi-shot AI video. It coordinates external generation providers and evaluates generated or imported media. It is not itself a video-generation model.

This repository contains the public SDK. The hosted API, tenant and account management, BYOK credential vault, hosted GPU infrastructure, billing, and SceneLock Studio belong to a separate private platform repository.

The SDK must remain independently useful for local and developer-controlled workflows.

## Architectural model

The system separates intended story state from media observations:

- **World State:** canonical, creator-approved state of the story world.
- **Observed State:** what analysis detects in generated or imported footage.
- **Entity Bible:** identity records for characters, locations, and props.
- **Shot Intent:** action, dialogue, blocking, gaze, and camera intent for a shot.
- **Prompt Compilation:** traceable provider-facing instructions derived from the original prompt and project context.
- **Continuity Report:** scores, violations, evidence, and a review decision.
- **State Transition:** an explicit proposal or approval to change canonical state.

An observation is not authorization to change canonical state. Approved World State snapshots are immutable; changes create new versions.

## Main processing flow

1. Create or load a project and its canonical state.
2. Define entities, scenes, references, and shot intent.
3. Resolve continuity constraints and intentional creative changes.
4. Compile the original prompt into provider-specific instructions while retaining provenance.
5. Generate through a provider adapter or import externally generated media.
6. Process media and inspect selected frames and temporal evidence.
7. Build Observed State and compare it with the expected state.
8. Produce a Continuity Report with evidence and a decision.
9. If needed, propose a targeted repair or request human review.
10. Apply canonical changes only through an explicit approved State Transition.

## Provider boundary

Provider adapters translate between public SceneLock concepts and provider-specific APIs. They must expose verified capabilities and must not claim unsupported controls. Provider credentials are referenced securely; raw secrets must not be stored in ordinary project records, logs, or queued job payloads.

Provider support is considered available only after the adapter, tests, documentation, and capability mapping are complete.

## Continuity dimensions

The approved initial evaluation dimensions are:

- Face identity
- Outfit
- Background
- Gaze
- Spatial continuity
- Props
- Motion
- Lighting

Initial weights and thresholds are configurable starting points, not universal guarantees. Critical violations may override an aggregate score. Evaluation must retain evidence, confidence, and evaluator version.

## Spatial and dialogue continuity

Interaction state should represent participants, speaker/listener/observer roles, screen and world positions, body and head orientation, gaze targets, movement, camera axis and side, and screen direction.

Intentional camera-axis crossings and deliberate blocking changes must be supported. They are not automatic failures.

## Prompt integrity

The original prompt remains unchanged and traceable. Compilation must not invent dialogue, silently change identity or outfit, or add unsupported instructions without a warning. Constraints should record their provenance and distinguish explicit user intent from inference.

## Portability and security

Project exports should include project data, entity and scene definitions, shots, state snapshots, interaction states, prompt compilations, reports, and an asset manifest with checksums. Exports must not contain provider secrets, session tokens, or private credentials.

Biometric-related processing requires appropriate consent, privacy controls, and retention rules. Embeddings from different models or incompatible vector spaces must not be compared as if they were interchangeable.

## Contract authority

JSON Schema Draft 2020-12 defines the public wire contracts. Python and TypeScript validators must enforce equivalent required, optional, nullable, enum, default, and cross-object rules. Shared fixtures are used to test parity across languages.

See the approved specification SCL-ARCH-001 for the complete architecture and contract decisions. Implementation details may evolve through reviewed changes, but approved architectural decisions must not be silently redefined.
