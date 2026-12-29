import {
  createProject,
  exportProjectBundle,
  importProjectBundle
} from "@scenelock/contracts";

const project = await createProject(
  "./productions/my-film",
  "My Film",
  "A portable SceneLock example"
);

await project.createEntity({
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

const bundle = await exportProjectBundle(project, "./exports/my-film.scenelock");
const restored = await importProjectBundle(bundle, "./restored/my-film");

console.log("Exported:", bundle);
console.log("Restored project:", (await restored.getProject()).name);
