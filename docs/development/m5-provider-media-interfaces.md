# M5: Provider and Media Interfaces

**Status:** Complete and merged to `develop`.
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

Generation adapters implement `GenerationProvider` and declare only capabilities they actually support. Concrete adapters are now implemented in Python and TypeScript for fal.ai, Kling, Seedance through fal.ai, and Wan through fal.ai. See [M6 production integrations](m6-integrations-live-continuity.md) for credential setup, normalized job lifecycle, and current capability boundaries.

M5 established the provider-neutral interface. The concrete M6 adapters now submit and poll asynchronous jobs using runtime credentials. Tests mock provider responses and do not consume credits. Live smoke tests remain opt-in and require user-owned credentials.

## Adobe Premiere Pro

Premiere Pro is an **editorial integration target**, not a generation provider. Adobe exposes a UXP plugin platform and Premiere DOM APIs for projects, sequences, tracks, clips, markers, media import, and exports. SceneLock therefore defines a separate `EditorialAdapter` boundary.

The editorial contract covers media import, sequence creation, clip placement, and timeline export. A future Premiere integration should be a Premiere UXP panel/plugin that maps these operations to Premiere DOM APIs and exchanges SceneLock project/media data with the SDK. The first functional UXP panel now ships under integrations/premiere-uxp. It imports local media, creates a sequence from imported media, inserts a clip, and exports OpenTimelineIO. Full SceneLock edit-decision-list import and Premiere-host verification remain follow-up acceptance items. Version-specific UXP capabilities must be checked against Adobe's current API reference.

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