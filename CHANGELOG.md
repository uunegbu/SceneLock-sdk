# Changelog

All notable SceneLock SDK changes are recorded here.

## Unreleased

### Added
- Portable project bundle export and import for Python and TypeScript.
- Versioned ProjectBundle manifest preserving entities, scenes, shots, World State, transitions, continuity history, prompt compilations and asset references.
- Optional media inclusion with SHA-256 verification.
- Full SDK user and developer documentation, provider guides, portability guidance and release checklist.
- M7 release-readiness CI for portability tests, package artifacts, documentation links and version alignment.

### Security and portability
- Import rejects unsafe asset names, symlinks, duplicate record identities and checksum mismatches.
- Metadata-only imports retain asset references so media can be relinked later.
- Provider API keys and camera credentials remain outside SDK-managed project records; free-form metadata is preserved as supplied and must not contain secrets.

## 0.1.0

Initial development package version. This version has not been published as a stable release.
