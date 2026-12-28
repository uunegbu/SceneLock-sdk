# Branch and Release Workflow

## Long-lived branches

| Branch | Purpose | Rules |
|---|---|---|
| `main` | Stable, release-ready history | Protected; no direct implementation commits |
| `develop` | Integration and validation | Default target for feature pull requests |

## Working branches

Create short-lived branches from the latest `develop`:

- `feature/<name>` for new functionality.
- `fix/<name>` for bug fixes.
- `docs/<name>` for documentation.
- `test/<name>` for test-only changes.
- `release/<version>` for release preparation, when needed.

## Pull requests

1. Update your local `develop`.
2. Create a focused working branch.
3. Make and test the change.
4. Open a pull request targeting `develop`.
5. Address review feedback and required checks.
6. Merge only after maintainer approval.

## Releases

Release candidates are prepared from reviewed and tested work on `develop`. A maintainer coordinates release notes, version changes, package publication, and the merge to `main`.

No contributor should merge to `main` or push directly to it. Maintainer approval is required for every change to the release branch.
