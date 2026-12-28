# M5: Provider and Media Interfaces

**Status:** Implemented on the M5 feature branch; awaiting merge validation.
**Target:** `develop`

## Goal

Provide stable, provider-neutral boundaries for video generation, editorial applications, and local media assets. The public SDK remains local-first. Concrete adapters may perform network requests, but the core does not.

## Implemented

- Python and TypeScript generation-provider contracts with normalized requests, results, and capability descriptions.
- In-memory provider registry with duplicate-ID and unknown-provider checks.
- Separate editorial-adapter contract. An editor is not misrepresented as a video-generation model.
- Local media import for image, video, audio, and document assets.
- Content-addressed storage under `.scenelock/assets/`, SHA-256 deduplication, canonical AssetReference validation, manifest listing, and safe URI resolution.
- Tests for both SDKs covering registration, validation, deduplication, persistence, and unsafe paths.

## Provider boundaries

Generation adapters implement `GenerationProvider` and declare only capabilities they actually support. Initial adapter targets remain fal.ai, Kling, BytePlus Seedance, and Wan.

M5 establishes the interface only. It does not claim live integrations, submit generation jobs, or require provider credentials. Each concrete adapter must be added and tested separately against the provider's current API and capability limits.

## Adobe Premiere Pro

Premiere Pro is an **editorial integration target**, not a generation provider. Adobe exposes a UXP plugin platform and Premiere DOM APIs for projects, sequences, tracks, clips, markers, media import, and exports. SceneLock therefore defines a separate `EditorialAdapter` boundary.

The editorial contract covers media import, sequence creation, clip placement, and timeline export. A future Premiere integration should be a Premiere UXP panel/plugin that maps these operations to Premiere DOM APIs and exchanges SceneLock project/media data with the SDK. M5 does not ship that plugin or claim direct timeline automation is already available. Version-specific UXP capabilities must be checked against Adobe's current API reference.

Official references:
- https://developer.adobe.com/premiere/uxp/
- https://developer.adobe.com/premiere/uxp/ppro-reference/

## Media behavior and limitations

- Imports copy source files into the project; original source files are not modified.
- Asset URIs are content-addressed: `scenelock://assets/<sha256>.<extension>`.
- The manifest stores a canonical AssetReference, MIME type, source filename, byte size, and import timestamp.
- Duplicate content is stored once.
- M5 does not decode media, transcode, infer duration/dimensions, run FFmpeg, or analyze video. Those belong to later media-processing and continuity stages.
- Treat project assets as immutable inputs; replacing an asset creates a new content hash.

## Security and invariants

- Provider credentials must be supplied by concrete adapters at runtime and must never be placed in project records, manifests, logs, or serialized requests.
- The registry is in-memory only.
- Imports reject unsupported extensions and explicit kind mismatches.
- Asset URI resolution rejects path traversal.
- Provider-specific fields belong in adapter options/metadata, not in the shared core contract.

## Acceptance

- Python and TypeScript expose equivalent provider and media boundaries.
- Existing M1-M4 behavior and shared schemas remain unchanged.
- Media imports validate against the canonical AssetReference schema.
- Tests, type checks, builds, and CI pass before merge.