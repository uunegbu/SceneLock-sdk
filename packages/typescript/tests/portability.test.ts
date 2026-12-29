import { randomUUID } from "node:crypto";
import { mkdtemp, mkdir, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import {
  createProject,
  exportProjectBundle,
  importProjectBundle,
  MediaLibrary
} from "../src/index.js";

const roots: string[] = [];
async function root(): Promise<string> {
  const path = await mkdtemp(join(tmpdir(), "scenelock-m7-"));
  roots.push(path);
  return path;
}
afterEach(async () => {
  await Promise.all(roots.splice(0).map((path) => rm(path, { recursive: true, force: true })));
});

describe("SceneLock portable project bundles", () => {
  it("round-trips project records and included content-addressed assets", async () => {
    const base = await root();
    const project = await createProject(join(base, "source"), "Portable film");
    const projectState = await project.getProject();
    const entity = await project.createEntity({
      name: "Mara",
      entity_type: "character",
      visual_traits: { kind: "character", description: "Short dark hair." },
      reference_assets: [],
      outfits: [],
      metadata: {}
    });
    const sourceAsset = join(base, "reference.png");
    await writeFile(sourceAsset, Buffer.from("portable-image-fixture"));
    const asset = await new MediaLibrary(project.path).importFile(sourceAsset);
    const bundle = await exportProjectBundle(project, join(base, "bundle"));
    const manifest = JSON.parse(await readFile(join(bundle, "manifest.json"), "utf8"));
    expect(manifest.project.id).toBe(projectState.id);
    expect(manifest.asset_manifest).toEqual([{ asset, included: true }]);

    const restored = await importProjectBundle(bundle, join(base, "restored"));
    expect(await restored.getProject()).toEqual(await project.getProject());
    expect(await restored.listEntities()).toEqual([entity]);
    expect(await new MediaLibrary(restored.path).listAssets()).toEqual([asset]);
    const restoredPath = await new MediaLibrary(restored.path).resolveUri(asset.uri);
    expect(await readFile(restoredPath)).toEqual(await readFile(sourceAsset));
  });

  it("preserves asset references in metadata-only imports", async () => {
    const base = await root();
    const project = await createProject(join(base, "source"), "Metadata only");
    const sourceAsset = join(base, "reference.png");
    await writeFile(sourceAsset, Buffer.from("external-image-fixture"));
    const asset = await new MediaLibrary(project.path).importFile(sourceAsset);
    const bundle = await exportProjectBundle(project, join(base, "bundle"), { includeAssets: false });
    const manifest = JSON.parse(await readFile(join(bundle, "manifest.json"), "utf8"));
    expect(manifest.asset_manifest[0].included).toBe(false);
    await expect(readdir(join(bundle, "assets"))).rejects.toMatchObject({ code: "ENOENT" });

    const restored = await importProjectBundle(bundle, join(base, "restored"));
    const restoredMedia = new MediaLibrary(restored.path);
    expect(await restoredMedia.listAssets()).toEqual([asset]);
    await expect(restoredMedia.resolveUri(asset.uri)).rejects.toThrow();
  });

  it("rejects duplicate record identities in a bundle", async () => {
    const base = await root();
    const project = await createProject(join(base, "source"), "Duplicate test");
    const bundle = await exportProjectBundle(project, join(base, "bundle"));
    const manifestPath = join(bundle, "manifest.json");
    const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
    manifest.world_states.push(manifest.world_states[0]);
    await writeFile(manifestPath, JSON.stringify(manifest));
    await expect(importProjectBundle(bundle, join(base, "restored"))).rejects.toThrow(/duplicate record identity/i);
  });

  it("rejects an included asset whose checksum has changed", async () => {
    const base = await root();
    const project = await createProject(join(base, "source"), "Tamper test");
    const sourceAsset = join(base, "reference.png");
    await writeFile(sourceAsset, Buffer.from("original-image-fixture"));
    const asset = await new MediaLibrary(project.path).importFile(sourceAsset);
    const bundle = await exportProjectBundle(project, join(base, "bundle"));
    const filename = basename(asset.uri);
    await writeFile(join(bundle, "assets", filename), Buffer.from("tampered"));
    await expect(importProjectBundle(bundle, join(base, "restored"))).rejects.toThrow(/checksum/i);
  });

  it("rejects unsafe asset paths and non-empty import destinations", async () => {
    const base = await root();
    const project = await createProject(join(base, "source"), "Unsafe manifest");
    const sourceAsset = join(base, "reference.png");
    await writeFile(sourceAsset, Buffer.from("asset"));
    await new MediaLibrary(project.path).importFile(sourceAsset);
    const bundle = await exportProjectBundle(project, join(base, "bundle"));
    const manifestPath = join(bundle, "manifest.json");
    const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
    manifest.asset_manifest[0].asset.uri = "scenelock://assets/../outside";
    manifest.asset_manifest[0].included = false;
    await writeFile(manifestPath, JSON.stringify(manifest));
    await expect(importProjectBundle(bundle, join(base, "restored"))).rejects.toThrow("Invalid SceneLock asset URI");

    const existing = join(base, "existing");
    await mkdir(existing);
    await writeFile(join(existing, "keep.txt"), "keep");
    await expect(importProjectBundle(bundle, existing)).rejects.toThrow("not empty");
  });

  it("preserves scenes, WorldState, transitions, shots and prompt compilations", async () => {
    const base = await root();
    const project = await createProject(join(base, "source"), "Complete project");
    const entity = await project.createEntity({
      name: "Mara",
      entity_type: "character",
      visual_traits: { kind: "character", description: "Short dark hair." },
      reference_assets: [],
      outfits: [],
      metadata: {}
    });
    const scene = await project.createScene({ time_of_day: "night", environment: { interior: true } });
    const sceneId = String(scene.scene_id);
    const draft = await project.createWorldState({
      summary: "Mara arrives at the apartment",
      entity_states: [{ entity_id: entity.id, state: { position: "at the door" } }],
      scene_state: { scene_id: sceneId, lighting: "warm lamp" }
    });
    const draftId = String(draft.id);
    const transition = await project.proposeStateTransition(draftId, "Approve scene state");
    const transitionId = String(transition.id);
    await project.approveStateTransition(transitionId, randomUUID());
    const shot = await project.createShot({
      scene_id: sceneId,
      world_state_id: draftId,
      original_prompt: "Mara enters the apartment.",
      intent: { action: "Mara enters and closes the door" },
      entity_ids: [entity.id]
    });
    await project.compilePrompt(String(shot.id));

    const bundle = await exportProjectBundle(project, join(base, "complete-bundle"));
    const restored = await importProjectBundle(bundle, join(base, "restored"));
    expect(await restored.listEntities()).toEqual(await project.listEntities());
    expect(await restored.listScenes()).toEqual(await project.listScenes());
    expect(await restored.listWorldStates()).toEqual(await project.listWorldStates());
    expect(await restored.listStateTransitions()).toEqual(await project.listStateTransitions());
    expect(await restored.listShots()).toEqual(await project.listShots());
    expect(await restored.listPromptCompilations()).toEqual(await project.listPromptCompilations());
  });
});
