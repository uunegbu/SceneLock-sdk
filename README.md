# SceneLock SDK

**Stateful visual continuity for multi-shot AI video production.**

SceneLock is an open-source SDK for building, managing, and validating visual continuity across AI-generated and live-action video. It helps production teams preserve character identity, performance, wardrobe, props, blocking, locations, spatial relationships, gaze, and scene state across shots and takes.

SceneLock is continuity infrastructure. It is not a video-generation model and does not replace providers such as Veo, Kling, Seedance, or Wan. Instead, it provides a consistent project model and orchestration layer around external generation tools, imported media, and continuity evaluation.

> **Project status:** M6.5 integration acceptance is being completed on `develop`. Native fal.ai, Kling, BytePlus ModelArk Seedance, and Alibaba Model Studio Wan adapters, the model-backed visual observer, and the Premiere Pro UXP timeline workflow are implemented. The automated cross-component acceptance gate is being added. Premiere-host and billable provider smoke tests still require local production environments and customer-owned credentials.

## Why SceneLock?

Generating individual clips is only part of making a coherent video. Across multiple shots, characters can change appearance, props can disappear, locations can drift, gaze can point in the wrong direction, and dialogue blocking can become inconsistent.

SceneLock is designed to help developers:

- Maintain a canonical record of the intended story world.
- Keep character identity separate from changeable details such as outfits.
- Describe shot intent, dialogue roles, gaze, blocking, and camera relationships.
- Compile prompts using project context without silently changing the creator's intent.
- Orchestrate external video-generation providers through adapters.
- Import videos generated elsewhere and inspect their continuity.
- Compare intended state with what is actually visible in video.
- Record evidence, continuity decisions, and approved state changes.
- Export portable project data for use in other production tools.

These are the project's design goals. Individual capabilities will become available as their implementation and tests are completed.

## Repository scope

This repository contains the **public, MIT-licensed SceneLock SDK**. It is intended to be independently useful and must not require a SceneLock Cloud account or private platform service.

The public SDK is expected to own:

- Python and TypeScript SDKs.
- Public data contracts and JSON Schemas.
- Project, scene, entity, world-state, and shot models.
- Provider adapter interfaces and public integrations.
- Local prompt compilation and media-processing interfaces.
- Local continuity workflow components.
- CLI tools, examples, documentation, and tests.

Hosted services such as multi-tenant account management, hosted GPU workers, BYOK credential vaults, billing, and the commercial SceneLock Studio belong in a separate private repository. The public SDK must not depend on private source code or private services to perform its documented local functions.

## Core concepts

| Concept | Meaning |
|---|---|
| **Project** | A complete production workspace and its configuration. |
| **Entity Bible** | Canonical identity records for characters, locations, and props. |
| **World State** | The approved state of the story world at a particular point. |
| **Shot Intent** | What a shot is meant to show, including action, dialogue, blocking, and camera intent. |
| **Observed State** | What the video analysis detects in the actual media. |
| **Prompt Compilation** | A traceable transformation of the original prompt into provider-ready instructions. |
| **Continuity Report** | Scores, violations, evidence, and a decision about a shot's continuity. |
| **State Transition** | An explicit proposed or approved change to canonical world state. |
| **Project Bundle** | A portable export of project data and its asset manifest. |

### Canonical state and observed state

SceneLock keeps two things separate:

1. **Canonical state:** what the creator intends to be true.
2. **Observed state:** what the generated or imported footage appears to show.

Analysis must not silently rewrite the canonical state. A detected difference is evidence for review, not automatic permission to change the story.

### Creative intent comes first

Continuity is not a rule that every shot must look identical. A creator may intentionally change an outfit, move a character, change the location, cross the camera axis, or alter the lighting. SceneLock must represent intentional changes explicitly and distinguish them from unintended drift.

The original user prompt must remain traceable. The compiler must not invent dialogue or silently change the creator's instructions.

## Architecture principles

- **Local-first public SDK:** useful without SceneLock Cloud.
- **Provider-neutral core:** provider-specific behavior stays behind adapters and capability descriptions.
- **Explicit state:** canonical state, observed state, and proposed changes remain distinct.
- **Traceability:** prompts, decisions, evidence, and repairs retain provenance.
- **Portable projects:** exports should not depend on private platform infrastructure.
- **Safe credentials:** raw provider secrets must never be stored in ordinary project records, logs, or job payloads.
- **Human control:** consequential state changes and destructive repair actions require explicit policy and approval.
- **Versioned contracts:** shared schemas evolve with compatibility rules and tests.

## Planned repository layout

The exact package layout will be finalized during implementation. The intended organization is:

```text
SceneLock-sdk/
├── packages/
│   ├── python/             # Python SDK
│   └── typescript/         # TypeScript SDK
├── schemas/                # Public JSON Schema contracts
├── docs/
│   ├── architecture/
│   ├── concepts/
│   └── guides/
├── examples/
├── tests/
├── CONTRIBUTING.md
├── CODE_OF_CONDUCT.md
├── SECURITY.md
├── LICENSE
└── README.md
```

Do not create a package or import path based only on this proposed tree. Follow the package documentation added with the implementation.

## Providers and media

Concrete Python and TypeScript adapters are available for fal.ai, native Kling, native BytePlus ModelArk Seedance, and native Alibaba Cloud Model Studio Wan. They normalize asynchronous job submission, status polling, and output assets. Seedance uses the customer's `ARK_API_KEY` with the native ModelArk `/api/v3/contents/generations/tasks` API. Wan uses the customer's `DASHSCOPE_API_KEY` and `WAN_WORKSPACE_ID` with the native Model Studio task API. fal.ai uses `FAL_KEY`.

Model capabilities are derived from the configured endpoint. Remote reference assets must be publicly accessible HTTPS URLs; local SceneLock URIs are not silently submitted. Provider credentials stay in environment variables or constructor arguments and are never placed in project records. Configure `FAL_KEY`, `KLING_API_KEY`, `ARK_API_KEY`, or the matching Model Studio key and workspace for the adapter being used. Never commit or log these values. Provider APIs, model versions, media limits, and pricing can change.

## Development status and roadmap

The architecture and shared contract specification are approved. M1-M6.5-F are merged to `develop`; M6.5-G adds the cross-component regression and acceptance gate before M7.

1. **Repository foundation:** documentation, contribution rules, and branch workflow.
2. **Shared contracts:** standalone schemas, language parity, fixtures, and validation.
3. **Core project model:** projects, entities, scenes, world state, and shot intent.
4. **Prompt compilation:** traceable, intent-preserving compilation.
5. **Provider and media interfaces:** adapters, imports, and media handling.
6. **Continuity pipeline:** observed state, evidence, reports, and review decisions.
7. **Project portability:** export/import bundles, examples, and release readiness.

The roadmap is directional. Each stage will be implemented, tested, and documented before being described as complete.

## Contributing

Contributions are welcome. Before opening a pull request:

1. Read [CONTRIBUTING.md](CONTRIBUTING.md).
2. Check existing issues and discussions to avoid duplicate work.
3. Keep changes focused and explain the problem they solve.
4. Add or update tests and documentation with behavior changes.
5. Never commit credentials, private user media, or generated secrets.
6. Submit changes against `develop`, not `main`.

By contributing, you agree that your contributions are submitted under the repository's MIT license, subject to applicable law.

## Branch workflow

- `main` is the protected, release-ready branch.
- `develop` is the integration and validation target.
- Use short-lived branches such as `feature/<name>`, `fix/<name>`, and `docs/<name>`.
- Open pull requests into `develop`.
- Do not push implementation work directly to `main`.
- Releases are prepared from reviewed and tested work. Merging to `main` requires maintainer approval.

## License

SceneLock SDK is released under the [MIT License](LICENSE).

## Project links

- **Repository:** https://github.com/uunegbu/SceneLock-sdk
- **Issues:** https://github.com/uunegbu/SceneLock-sdk/issues

More documentation and project resources will be added as the SDK takes shape.

## Implementation status

- **M1: Shared Contract Foundation:** complete on `develop`. The v1 JSON Schemas, Python and TypeScript validators, shared valid/invalid fixtures, and CI checks are in place.
- **M2: Core Project and Entity Management:** complete and merged to `develop`. Python and TypeScript local project/entity APIs, portable storage, validation, and package checks are in place.
- **M3: Scenes, World State, and Shot Intent:** complete and merged to `develop`. Python and TypeScript support scene CRUD, editable draft and immutable approved WorldState snapshots, explicit transition decisions, and validated ShotRequest CRUD. See [M3 implementation notes](docs/development/m3-scenes-world-state-shots.md).
- **M4: Prompt Compilation:** complete and merged to `develop`. Python and TypeScript produce matching, traceable, intent-preserving, provider-neutral prompt artifacts from M3 project context. See [M4 implementation notes](docs/development/m4-prompt-compilation.md).
- **M5: Provider and Media Interfaces:** complete and merged to `develop`. Python and TypeScript expose provider/editor adapter contracts, a provider registry, and local content-addressed media import. Premiere Pro is an editorial integration target through Adobe UXP, not a generation provider. See [M5 implementation notes](docs/development/m5-provider-media-interfaces.md).
- **M6: Continuity Pipeline:** includes immutable scene baselines, market-crowd retention, explicit performance and blocking checks, model-backed frame observation, frame evidence, and discrepancy reports. Emotion is never inferred from pixels; filmmaker direction remains canonical. See [M6 continuity pipeline](docs/development/m6-continuity-pipeline-requirements.md) and [M6 production integrations](docs/development/m6-integrations-live-continuity.md).
- **M6.5-A through M6.5-F:** provider hardening, native Kling/Seedance/Wan adapters, model-backed vision hardening, and Premiere Pro UXP timeline integration are merged to `develop`.
- **M6.5-G:** cross-component acceptance workflow and reproducible integration test guidance are being added. See [M6.5-G acceptance](docs/development/m6.5-g-integration-acceptance.md).
- The public SDK remains local-first and independent of SceneLock Cloud.
- Hosted API, BYOK vault, GPU workers, billing, and Studio are out of scope for this repository.

See [M1 implementation notes](docs/development/m1-contract-foundation.md).