# SceneLock SDK Documentation

SceneLock is continuity infrastructure for multi-shot AI video production. It keeps project state, reference assets, shot intent and continuity evidence organised around the video tools you already use.

This documentation describes the public SDK in this repository. It does not describe the separate hosted SceneLock Cloud or commercial Studio application.

## Start here

- [Getting started](getting-started.md): install the SDK and create your first local project.
- [Core concepts](concepts.md): projects, Entity Bibles, World State, Shot Intent and Observed State.
- [Project portability](project-portability.md): export and restore a project on another machine.
- [Provider integrations](provider-integrations.md): connect generation providers with your own API keys.
- [Live continuity](live-continuity.md): streaming, tracking, gaze and audio/video alignment.
- [Premiere Pro integration](premiere-pro.md): use the UXP panel to move local media and timelines into Premiere.
- [Troubleshooting](troubleshooting.md): common setup and runtime issues.

## API reference

- [Python SDK](reference/python.md)
- [TypeScript SDK](reference/typescript.md)
- [Public JSON contracts](../contracts/README.md)

## Architecture and engineering

- [Architecture overview](architecture/overview.md)
- [Contribution guide](../CONTRIBUTING.md)
- [Security policy](../SECURITY.md)
- [Release readiness](release-readiness.md)

## Product boundary

The SDK is local-first and useful without a SceneLock Cloud account. It does not provide a hosted dashboard, account management, hosted GPU workers, billing, a full video editor, or a video-generation model. Those belong to separate products or external tools.

The SDK keeps creator-approved canonical state separate from what a model or observer detects. Analysis creates evidence and reports. It does not silently rewrite the creator's story or approved World State.
