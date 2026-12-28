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
