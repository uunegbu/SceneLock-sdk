import { mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import {
  createProject,
  exportProjectBundle,
  importProjectBundle,
  MediaLibrary,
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
  it("round-trips project metadata and included content-addressed assets", async () => {
    const base = await root();
    const project = await createProject(join(base, "source"), "Portable film");
    const sourceAsset = join(base, "reference.png");
    await writeFile(sourceAsset, Buffer.from("portable-image-fixture"));
    const asset = await new MediaLibrary(project.path).importFile(sourceAsset);
    const bundle = await exportProjectBundle(project, join(base, "bundle"));
    const manifest = JSON.parse(await readFile(join(bundle, "manifest.json"), "utf8"));
    expect(manifest.project.id).toBe((await project.getProject()).id);
    expect(manifest.asset_manifest).toEqual([{ asset, included: true }]);

    const restored = await importProjectBundle(bundle, join(base, "restored"));
    expect(await restored.getProject()).toEqual(await project.getProject());
    expect(await new MediaLibrary(restored.path).listAssets()).toEqual([asset]);
    const restoredPath = await new MediaLibrary(restored.path).resolveUri(asset.uri);
    expect(await readFile(restoredPath)).toEqual(await readFile(sourceAsset));
  });

  it("marks assets as external when exporting metadata only", async () => {
    const base = await root();
    const project = await createProject(join(base, "source"), "Metadata only");
    const sourceAsset = join(base, "reference.png");
    await writeFile(sourceAsset, Buffer.from("external-image-fixture"));
    await new MediaLibrary(project.path).importFile(sourceAsset);
    const bundle = await exportProjectBundle(project, join(base, "bundle"), { includeAssets: false });
    const manifest = JSON.parse(await readFile(join(bundle, "manifest.json"), "utf8"));
    expect(manifest.asset_manifest[0].included).toBe(false);
    await expect(readdir(join(bundle, "assets"))).rejects.toMatchObject({ code: "ENOENT" });
    const restored = await importProjectBundle(bundle, join(base, "restored"));
    const restoredAssets = await new MediaLibrary(restored.path).listAssets();
    expect(restoredAssets).toEqual(await new MediaLibrary(project.path).listAssets());
    await expect(new MediaLibrary(restored.path).resolveUri(restoredAssets[0].uri)).rejects.toThrow();
  });

  it("rejects an included asset whose checksum has changed", async () => {
    const base = await root();
    const project = await createProject(join(base, "source"), "Tamper test");
    const sourceAsset = join(base, "reference.png");
    await writeFile(sourceAsset, Buffer.from("original-image-fixture"));
    const asset = await new MediaLibrary(project.path).importFile(sourceAsset);
    const bundle = await exportProjectBundle(project, join(base, "bundle"));
    const filename = asset.uri.split("/").at(-1)!;
    await writeFile(join(bundle, "assets", filename), Buffer.from("tampered"));
    await expect(importProjectBundle(bundle, join(base, "restored"))).rejects.toThrow(/checksum/i);
  });
});
