# SceneLock TypeScript SDK

The TypeScript SDK provides canonical contract validation and local-first project/entity management. It stores project data in a portable directory on the developer's machine. No cloud account, database, or provider credentials are required.

## Install for development

```bash
cd packages/typescript
npm ci
npm test
npm run typecheck
npm audit --audit-level=moderate
```

## Create a project

```ts
import { createProject, openProject, listProjects } from "@scenelock/contracts";

const project = await createProject("./my-film", "My Film", "A local SceneLock project");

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

await project.updateEntity(String(character.id), { name: "Mara Okafor" });

const reopened = await openProject("./my-film");
console.log((await reopened.listEntities()).map((entity) => entity.name));
const projects = await listProjects(".");
console.log(await Promise.all(projects.map(async (item) => (await item.getProject()).name)));
```

## On-disk layout

```text
my-film/
  .scenelock/
    project.json
    entities/
      <entity-uuid>.json
    world-states/
      <world-state-uuid>.json
```

JSON files use the M1 canonical v1 contracts. Writes use temporary files followed by atomic rename. Manifest-changing operations use an exclusive lock file with a bounded wait. A stale lock is never silently removed.

See [M2 project and entity management](../../docs/development/m2-project-entity-management.md) for scope and invariants.

## Provider adapters and media

`ProviderRegistry` registers application-supplied `GenerationProvider` adapters. The SDK does not ship live provider API integrations or store credentials. `MediaLibrary` imports local assets into a project and deduplicates them by SHA-256:

```ts
import { MediaLibrary } from "@scenelock/contracts";
const media = new MediaLibrary("./my-film");
const asset = await media.importFile("./references/market.png");
console.log(asset.uri, await media.resolveUri(asset.uri));
```

See [M5 provider and media interfaces](../../docs/development/m5-provider-media-interfaces.md). Adobe Premiere Pro is planned as a separate UXP editorial integration.
## Continuity pipeline (M6)

Create an immutable scene baseline from an approved establishing shot, then record normalized observations and evaluate later shots:

```ts
import { ContinuityPipeline, openProject } from "@scenelock/contracts";
const project = await openProject("./my-film");
const pipeline = new ContinuityPipeline(project);
const baseline = await pipeline.createBaseline(sceneId, establishingShotId, interactionState, "director");
const observed = await pipeline.recordObservedState(observedState);
const report = await pipeline.evaluate(shotId, observed.id);
```

A caller-supplied `ObservationProvider` can automate observation. M6 does not include a built-in video detector; the observer must supply normalized ObservedState and optional frame evidence. See [M6 implementation requirements and limitations](../../docs/development/m6-continuity-pipeline-requirements.md).