# TypeScript API reference

The TypeScript package is located at `packages/typescript` and is named `@scenelock/contracts` in package metadata.

Install dependencies and build it locally:

```bash
cd packages/typescript
npm ci
npm run build
npm test
```

## Project management

```ts
import { createProject, openProject, listProjects } from "@scenelock/contracts";

const project = await createProject("./my-film", "My Film");
const reopened = await openProject("./my-film");
const projects = await listProjects("./productions");
```

The `LocalProject` object manages entities, scenes, shots, World State snapshots, State Transitions and prompt compilations.

## Contracts

```ts
import { validateContract } from "@scenelock/contracts";

validateContract("ProjectState", await project.getProject());
```

JSON Schema Draft 2020-12 in `contracts/v1` is the wire-format authority.

## Media and portability

```ts
import {
  MediaLibrary,
  exportProjectBundle,
  importProjectBundle
} from "@scenelock/contracts";

const media = new MediaLibrary("./my-film");
const asset = await media.importFile("./references/market.png");
const localPath = await media.resolveUri(asset.uri);

const bundle = await exportProjectBundle(project, "./exports/my-film.scenelock");
const restored = await importProjectBundle(bundle, "./restored/my-film");
```

See [Project portability](../project-portability.md) for the bundle contract and safety rules.

## Other exports

The package also exports provider adapters, continuity evaluation, video adapters and shared contract validation. The exact exports are listed in `packages/typescript/src/index.ts`. Use the TypeScript declarations produced by `npm run build` as the source for editor autocomplete and API signatures.
