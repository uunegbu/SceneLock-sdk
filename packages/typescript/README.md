# SceneLock TypeScript SDK

The TypeScript package provides local project management, shared contract validation, provider adapters, media handling and continuity workflows. It does not require a SceneLock Cloud account.

## Install from this repository

Requires Node.js 20 or later.

```bash
cd packages/typescript
npm ci
npm run build
npm test
```

The package name in metadata is `@scenelock/contracts`. Use the local package while working from this repository. Do not assume a public npm release exists until it is announced.

## Create a project

```ts
import { createProject, openProject } from "@scenelock/contracts";

const project = await createProject("./my-film", "My Film", "A local production workspace");
const character = await project.createEntity({
  name: "Mara",
  entity_type: "character",
  visual_traits: {
    kind: "character",
    description: "A woman with short dark hair."
  },
  reference_assets: [],
  outfits: [],
  metadata: {}
});

const reopened = await openProject("./my-film");
console.log(await reopened.listEntities());
```

## Local media

```ts
import { MediaLibrary } from "@scenelock/contracts";

const media = new MediaLibrary("./my-film");
const asset = await media.importFile("./references/market.png");
console.log(asset.uri, await media.resolveUri(asset.uri));
```

## Project portability

```ts
import { exportProjectBundle, importProjectBundle } from "@scenelock/contracts";

const bundle = await exportProjectBundle(project, "./exports/my-film.scenelock");
const restored = await importProjectBundle(bundle, "./restored/my-film");
```

Assets are included by default and verified using SHA-256. Pass `{ includeAssets: false }` for a metadata-only bundle. See [Project portability](../../docs/project-portability.md).

## Provider adapters and BYOK

The package includes adapters for fal.ai, Kling, BytePlus ModelArk Seedance and Alibaba Cloud Model Studio Wan. You supply your own credentials. Keep secrets in protected environment variables or application configuration, never in project files, logs or bundles.

See [Provider integrations](../../docs/provider-integrations.md).

## Shared contracts

JSON Schema Draft 2020-12 is the wire-format authority. Use `validateContract(name, payload)` to validate a public payload. The TypeScript package shares schemas and fixtures with Python.

## Limitations

The package does not include hosted account management, hosted inference, a BYOK vault, billing, a full video editor or the commercial SceneLock Cloud/Studio applications.
