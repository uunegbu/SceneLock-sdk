# M7: Project Portability and Release Readiness

M7 prepares the public SDK for its first stable release. It does not publish packages or merge to `main` by itself.

## M7 scope

- Portable project bundle export/import in Python and TypeScript.
- Versioned bundle contract with checksum-verified local assets.
- Preservation of project records, state transitions and continuity history.
- Full developer documentation, API guides, examples and troubleshooting.
- Accurate package descriptions and capability boundaries.
- Package build and contents checks for Python and TypeScript.
- Cross-language contract parity and portability regression tests.
- A release checklist that separates automated checks from host/provider validation.

## Release principles

- Python and TypeScript must behave consistently for shared project and bundle contracts.
- Built-in adapters must not persist credential values. User-authored metadata and prompt fields are exported verbatim, so applications must keep secrets outside project data.
- Import must reject malformed bundles, checksum mismatches, unsafe asset paths and non-empty destinations.
- Project export must not modify or delete the source project.
- SceneLock Cloud and Studio remain outside this public SDK repository.
- The SDK must remain useful without a hosted account.
- `main` remains untouched until an explicit release approval.

## Automated checks

Run from the repository root:

```bash
python scripts/sync_contracts.py --check

python -m pip install -e "packages/python[dev]"
pytest -q packages/python/tests
ruff check packages/python/src packages/python/tests

python -m pip wheel packages/python --no-deps --wheel-dir /tmp/scenelock-wheel

cd packages/typescript
npm ci
npm test
npm run typecheck
npm run build
npm pack --dry-run
```

The GitHub Actions workflows also validate shared contract parity, package contents, provider integration regressions, live continuity acceptance and Premiere panel checks.

## External validation still required

Automated CI cannot replace:

- Billable live-provider smoke tests using customer-owned credentials.
- A real Premiere Pro host smoke test.
- NVIDIA GPU and representative production-camera acceptance.
- Model licensing and deployment review for optional third-party weights.
- A final review of package names, registry ownership, version numbers, release notes and public support channels.

Record these results separately. Do not report a synthetic test as a live-provider, GPU or Premiere-host test.

## Stable release gate

Before the first stable release:

1. Complete and review M7 on `develop`.
2. Confirm Python and TypeScript APIs, schemas and package contents.
3. Review compatibility and migration policy.
4. Decide the stable version and registry publishing identities. The TypeScript package is marked private during development to prevent accidental publication; change that only as part of the approved release.
5. Run external validation and record its environment.
6. Prepare release notes and a tagged build.
7. Obtain explicit maintainer approval to merge `develop` into `main` and publish.

Until those steps are approved, the project remains on the development branch and no stable release is claimed.
