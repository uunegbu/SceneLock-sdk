# Contributing to SceneLock SDK

Thank you for helping improve SceneLock. This guide explains the project boundaries, contribution workflow, and quality expectations.

## 1. Understand the project

SceneLock is continuity infrastructure for multi-shot AI video production. It is not a video-generation model.

The public SDK is responsible for reusable, provider-neutral functionality:

- Public schemas and data contracts.
- Project, scene, entity, shot, and world-state models.
- Prompt compilation interfaces and core behavior.
- Provider adapter interfaces and public adapters.
- Local media and continuity workflows.
- CLI, examples, tests, and developer documentation.

Hosted account management, tenant administration, BYOK secret storage, billing, hosted GPU workers, and the commercial Studio application belong to the separate private platform. Do not add dependencies on private source code or require a cloud account for local SDK functionality.

## 2. Before you start

- Read the README and the relevant architecture documents.
- Search existing issues and pull requests.
- For a significant change, open an issue or discussion first.
- Confirm that the proposed change belongs in this public repository.
- Do not introduce a breaking contract change without an explicit design discussion.

## 3. Branch and pull-request workflow

- `main` is release-ready and must remain protected.
- `develop` is the integration branch and the target for normal pull requests.
- Create short-lived branches from the latest `develop`.
- Use `feature/<short-description>`, `fix/<short-description>`, `docs/<short-description>`, or `test/<short-description>`.
- Do not push directly to `main` or merge into it without maintainer approval.
- Keep pull requests focused and reasonably small.
- Explain the problem, the approach, compatibility impact, and how the change was tested.

## 4. Engineering expectations

- Prefer clear, typed, maintainable code over clever abstractions.
- Keep the core provider-neutral. Put provider-specific behavior behind adapters.
- Preserve the distinction between canonical World State and Observed State.
- Never silently rewrite the original user prompt or invent dialogue.
- Treat intentional creative changes as explicit intent, not continuity defects.
- Keep secrets out of source code, fixtures, logs, examples, and issue attachments.
- Avoid unnecessary dependencies and explain new runtime dependencies.
- Do not claim support for a provider feature until it has been verified and tested.

## 5. Contracts and compatibility

Shared contracts are public product interfaces, not implementation details.

- JSON Schema Draft 2020-12 is the wire-contract authority.
- Python validators and TypeScript validators must match the published schemas.
- Keep required, optional, and nullable fields consistent across languages.
- Add valid and invalid fixtures for contract changes.
- Document defaults, enum changes, numeric bounds, and cross-object invariants.
- Follow semantic versioning. Breaking changes require a major version and a migration path.
- Do not make a private platform extension redefine a public contract.

## 6. Tests and documentation

Before requesting review:

- Run the relevant unit and integration tests.
- Run formatting, linting, and type checks available for the affected package.
- Add regression tests for bug fixes.
- Add contract fixtures when schemas or serialization change.
- Update examples and documentation when public behavior changes.
- State clearly which checks you ran and which you could not run.

Do not mark work as complete when required checks are failing or have not been run.

## 7. Pull-request checklist

- [ ] The change belongs in the public SDK.
- [ ] The PR targets `develop`.
- [ ] The scope is focused and explained.
- [ ] Tests cover the changed behavior.
- [ ] Documentation and examples are updated where needed.
- [ ] No secrets, private data, or generated credentials are included.
- [ ] Public API and schema compatibility have been considered.
- [ ] All reported test results are accurate.

## 8. Security and responsible media handling

Do not commit provider API keys, access tokens, private video, personal data, or biometric data. Use synthetic fixtures or assets with clear permission for testing. Report suspected vulnerabilities privately using the process in [SECURITY.md](SECURITY.md), rather than publishing exploit details in an issue.

## 9. Review and acceptance

Maintainers may request changes, tests, documentation, or a narrower scope. A pull request is accepted when it fits the project architecture, is understandable and maintainable, has appropriate tests, and receives maintainer approval.

By submitting a contribution, you agree that it is provided under the repository's MIT License, subject to applicable law.
