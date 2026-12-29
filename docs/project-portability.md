# Project portability

M7 adds portable project bundle export and import to both SDKs. A bundle is a directory containing a validated `manifest.json` and, when requested, an `assets/` directory.

## Python

```python
from scenelock import export_project_bundle, import_project_bundle, open_project

project = open_project("./my-film")

# Include local content-addressed assets (default).
bundle_path = export_project_bundle(project, "./exports/my-film.scenelock")

# Restore into a new, empty directory.
restored = import_project_bundle(bundle_path, "./restored/my-film")
print(restored.get_project())
```

To export metadata without copying media:

```python
bundle_path = export_project_bundle(
    project,
    "./exports/my-film-metadata.scenelock",
    include_assets=False,
)
```

Asset entries are marked `included: false` in a metadata-only bundle. The media files must be made available separately before workflows that need them can run.

## TypeScript

```ts
import {
  exportProjectBundle,
  importProjectBundle,
  openProject
} from "@scenelock/contracts";

const project = await openProject("./my-film");
const bundlePath = await exportProjectBundle(project, "./exports/my-film.scenelock");

const restored = await importProjectBundle(bundlePath, "./restored/my-film");
console.log(await restored.getProject());
```

Metadata-only export:

```ts
await exportProjectBundle(project, "./exports/my-film-metadata.scenelock", {
  includeAssets: false
});
```

## Bundle contents

The version 1.0.0 bundle contract includes:

- Project metadata, entities, scenes and shot requests.
- World State snapshots and approved/proposed State Transitions.
- Prompt compilations.
- Continuity baselines, observed states and continuity reports.
- An asset manifest with each asset's inclusion status and SHA-256 checksum.
- Local assets under `assets/` when `include_assets` is enabled.

The bundle preserves the original project and record IDs. Import does not merge into an existing project and does not overwrite a non-empty destination.

## Integrity and safety

- The manifest is validated against the public ProjectBundle contract.
- Included assets are checked against their recorded SHA-256 checksums during export and import.
- Asset paths must be local SceneLock asset references. Unsafe path names, symlinked bundle assets and duplicate record/asset identities are rejected.
- The destination must be new or empty.
- Built-in provider adapters do not persist their credential values in project records. However, bundles copy user-authored metadata, prompts and other project fields as-is. Do not put secrets in those fields; audit custom metadata before sharing.
- Runtime caches, local model weights, camera credentials and transient stream buffers are not part of a project bundle.

Keep a backup of the source project before moving or deleting it. A successful export does not remove or modify the original project.
