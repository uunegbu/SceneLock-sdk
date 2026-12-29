/** Portable SceneLock project bundle export and import. */
import { createHash, randomUUID } from "node:crypto";
import { createReadStream } from "node:fs";
import { copyFile, lstat, mkdir, readFile, readdir, rename, rm, stat, writeFile } from "node:fs/promises";
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { ContinuityPipeline } from "./continuity.js";
import { validateContract } from "./index.js";
import { MediaLibrary } from "./media.js";
import { LocalProject, openProject, ProjectDataError } from "./project.js";

type Json = Record<string, any>;
const BUNDLE_VERSION = "1.0.0";
const MANIFEST = "manifest.json";

async function sha256File(path: string): Promise<string> {
  const digest = createHash("sha256");
  for await (const chunk of createReadStream(path)) digest.update(chunk);
  return digest.digest("hex");
}

async function exists(path: string): Promise<boolean> {
  try { await stat(path); return true; }
  catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return false;
    throw error;
  }
}

async function writeObject(path: string, value: unknown): Promise<void> {
  await mkdir(dirname(path), { recursive: true });
  const temporary = path + "." + randomUUID() + ".tmp";
  try {
    await writeFile(temporary, JSON.stringify(value, null, 2) + "\n", { encoding: "utf8", flag: "wx" });
    await rename(temporary, path);
  } finally {
    await rm(temporary, { force: true });
  }
}

function assetFilename(uri: string): string {
  const prefix = "scenelock://assets/";
  if (!uri.startsWith(prefix)) throw new ProjectDataError("Only local SceneLock assets can be bundled: " + uri);
  const name = uri.slice(prefix.length);
  if (!name || name !== basename(name) || name === "." || name === ".." || name.includes("/") || name.includes("\\") || name.includes("\0")) {
    throw new ProjectDataError("Invalid SceneLock asset URI: " + uri);
  }
  return name;
}

/**
 * Export a validated bundle directory. The destination must not already exist.
 * Set includeAssets=false to export metadata only and mark asset entries as external.
 */
export async function exportProjectBundle(
  projectOrPath: LocalProject | string,
  destination: string,
  options: { includeAssets?: boolean } = {}
): Promise<string> {
  const project = typeof projectOrPath === "string" ? await openProject(projectOrPath) : projectOrPath;
  const destinationPath = resolve(destination);
  const projectRoot = resolve(project.path);
  const exportRelative = relative(projectRoot, destinationPath);
  if (exportRelative === "" || (!exportRelative.startsWith(".." + sep) && exportRelative !== ".." && !isAbsolute(exportRelative))) {
    throw new ProjectDataError("Bundle destination cannot be inside the source project");
  }
  const destinationInfo = await lstat(destinationPath).catch(() => null);
  if (destinationInfo?.isSymbolicLink()) throw new ProjectDataError("Bundle destination must not be a symbolic link");
  if (destinationInfo) throw new ProjectDataError("Bundle destination already exists: " + destinationPath);
  await mkdir(dirname(destinationPath), { recursive: true });
  const staging = join(dirname(destinationPath), "." + basename(destinationPath) + "." + randomUUID() + ".tmp");
  const includeAssets = options.includeAssets ?? true;
  try {
    await mkdir(staging, { recursive: true });
    const library = new MediaLibrary(project.path);
    const assetManifest: Json[] = [];
    const seenAssetIds = new Set<string>();
    const seenAssetUris = new Set<string>();
    const seenAssetFiles = new Set<string>();
    for (const asset of await library.listAssets()) {
      const filename = assetFilename(asset.uri);
      if (seenAssetIds.has(String(asset.id)) || seenAssetUris.has(String(asset.uri)) || seenAssetFiles.has(filename)) {
        throw new ProjectDataError("Project contains duplicate asset identities or paths");
      }
      seenAssetIds.add(String(asset.id));
      seenAssetUris.add(String(asset.uri));
      seenAssetFiles.add(filename);
      const assetRecord: Json = { ...asset };
      let included = false;
      if (includeAssets) {
        const source = await library.resolveUri(asset.uri);
        const digest = await sha256File(source);
        if (asset.sha256 && digest !== asset.sha256) {
          throw new ProjectDataError("Project asset checksum mismatch: " + filename);
        }
        assetRecord.sha256 = digest;
        await mkdir(join(staging, "assets"), { recursive: true });
        await copyFile(source, join(staging, "assets", filename));
        included = true;
      }
      assetManifest.push({ asset: assetRecord, included });
    }

    const pipeline = new ContinuityPipeline(project);
    const bundle: Json = {
      bundle_version: BUNDLE_VERSION,
      exported_at: new Date().toISOString(),
      project: await project.getProject(),
      entities: await project.listEntities(),
      scenes: await project.listScenes(),
      shots: await project.listShots(),
      world_states: await project.listWorldStates(),
      prompt_compilations: await project.listPromptCompilations(),
      continuity_reports: await pipeline.listReports(),
      state_transitions: await project.listStateTransitions(),
      continuity_baselines: await pipeline.listBaselines(),
      observed_states: await pipeline.listObservedStates(),
      asset_manifest: assetManifest
    };
    validateContract("ProjectBundle", bundle);
    await writeObject(join(staging, MANIFEST), bundle);
    await rename(staging, destinationPath);
    return destinationPath;
  } catch (error) {
    await rm(staging, { recursive: true, force: true });
    throw error;
  }
}

/** Restore a bundle into a new directory. Existing non-empty destinations are rejected. */
export async function importProjectBundle(bundleDirectory: string, destination: string): Promise<LocalProject> {
  const bundlePath = resolve(bundleDirectory);
  const bundleInfo = await lstat(bundlePath).catch(() => null);
  if (!bundleInfo || !bundleInfo.isDirectory() || bundleInfo.isSymbolicLink()) {
    throw new ProjectDataError("Bundle path must be a regular directory");
  }
  const manifestPath = join(bundlePath, MANIFEST);
  const manifestInfo = await lstat(manifestPath).catch(() => null);
  if (!manifestInfo || !manifestInfo.isFile() || manifestInfo.isSymbolicLink()) {
    throw new ProjectDataError("Bundle manifest must be a regular file");
  }
  let payload: Json;
  try { payload = JSON.parse(await readFile(manifestPath, "utf8")) as Json; }
  catch (error) { throw new ProjectDataError("Could not read SceneLock bundle manifest: " + String(error)); }
  validateContract("ProjectBundle", payload);
  if (payload.bundle_version !== BUNDLE_VERSION) throw new ProjectDataError("Unsupported bundle version: " + payload.bundle_version);

  const destinationPath = resolve(destination);
  const destinationInfo = await lstat(destinationPath).catch(() => null);
  if (destinationInfo?.isSymbolicLink()) throw new ProjectDataError("Import destination must not be a symbolic link");
  const importRelative = relative(bundlePath, destinationPath);
  if (importRelative === "" || (!importRelative.startsWith(".." + sep) && importRelative !== ".." && !isAbsolute(importRelative))) {
    throw new ProjectDataError("Import destination cannot be inside the bundle");
  }
  if (destinationInfo) {
    if (!destinationInfo.isDirectory()) throw new ProjectDataError("Import destination is not a directory: " + destinationPath);
    const entries = await readdir(destinationPath);
    if (entries.length > 0) throw new ProjectDataError("Import destination is not empty: " + destinationPath);
  } else {
    await mkdir(dirname(destinationPath), { recursive: true });
  }
  const staging = join(dirname(destinationPath), "." + basename(destinationPath) + "." + randomUUID() + ".tmp");
  const root = join(staging, ".scenelock");
  try {
    for (const directory of ["entities", "scenes", "shots", "world-states", "prompt-compilations", "continuity/reports", "assets"]) {
      await mkdir(join(root, directory), { recursive: true });
    }
    const projectId = payload.project.id as string;
    await writeObject(join(root, "project.json"), payload.project);
    const collections: Array<[string, string, string]> = [
      ["entities", "entities", "EntityBible"],
      ["scenes", "scenes", "SceneState"],
      ["shots", "shots", "ShotRequest"],
      ["world_states", "world-states", "WorldState"],
      ["prompt_compilations", "prompt-compilations", "PromptCompilation"],
      ["continuity_reports", "continuity/reports", "ContinuityReport"],
      ["state_transitions", "state-transitions", "StateTransition"],
      ["continuity_baselines", "continuity/baselines", "SceneContinuityBaseline"],
      ["observed_states", "observed-states", "ObservedState"]
    ];
    for (const [field, directory, contract] of collections) {
      const seen = new Set<string>();
      for (const record of (payload[field] ?? []) as Json[]) {
        validateContract(contract as any, record);
        if (record.project_id !== undefined && record.project_id !== projectId) {
          throw new ProjectDataError("Bundle contains a record from another project: " + field);
        }
        const id = String(field === "continuity_baselines" ? record.scene_id : (record.id ?? record.scene_id ?? ""));
        if (!id || id !== basename(id) || id.includes("/") || id.includes("\\") || id === "." || id === ".." || id.includes("\0")) {
          throw new ProjectDataError("Invalid record identity in " + field);
        }
        if (seen.has(id)) throw new ProjectDataError("Duplicate record identity in " + field + ": " + id);
        seen.add(id);
        await writeObject(join(root, directory, id + ".json"), record);
      }
    }

    for (const record of (payload.state_transitions ?? []) as Json[]) validateContract("StateTransition", record);
    for (const record of (payload.continuity_baselines ?? []) as Json[]) validateContract("SceneContinuityBaseline", record);
    for (const record of (payload.observed_states ?? []) as Json[]) validateContract("ObservedState", record);

    const allAssets: Json[] = [];
    const seenAssetIds = new Set<string>();
    const seenAssetUris = new Set<string>();
    const seenAssetFiles = new Set<string>();
    const assetsDirectory = join(bundlePath, "assets");
    if (await exists(assetsDirectory) && (await lstat(assetsDirectory)).isSymbolicLink()) {
      throw new ProjectDataError("Bundle assets directory must not be a symlink");
    }
    for (const entry of payload.asset_manifest as Json[]) {
      const asset = entry.asset as Json;
      if (seenAssetUris.has(String(asset.uri))) throw new ProjectDataError("Duplicate asset reference in bundle: " + asset.uri);
      seenAssetUris.add(String(asset.uri));
      allAssets.push(asset);
      const filename = assetFilename(String(asset.uri));
      if (seenAssetIds.has(String(asset.id)) || seenAssetFiles.has(filename)) {
        throw new ProjectDataError("Bundle contains duplicate asset identities or paths");
      }
      seenAssetIds.add(String(asset.id));
      seenAssetFiles.add(filename);
      if (!entry.included) continue;
      const source = join(bundlePath, "assets", filename);
      if (!(await exists(source))) throw new ProjectDataError("Bundle is missing included asset: " + filename);
      const sourceInfo = await lstat(source);
      if (!sourceInfo.isFile() || sourceInfo.isSymbolicLink()) throw new ProjectDataError("Included asset must be a regular file: " + filename);
      if (asset.sha256 && await sha256File(source) !== asset.sha256) {
        throw new ProjectDataError("Asset checksum mismatch: " + filename);
      }
      await copyFile(source, join(root, "assets", filename));
    }
    if (allAssets.length > 0) await writeObject(join(root, "assets", "index.json"), allAssets);

    const restored = await openProject(staging);
    await restored.listEntities();
    await restored.listScenes();
    await restored.listShots();
    await restored.listWorldStates();
    await restored.listStateTransitions();
    await restored.listPromptCompilations();
    const restoredPipeline = new ContinuityPipeline(restored);
    await restoredPipeline.listBaselines();
    await restoredPipeline.listObservedStates();
    await restoredPipeline.listReports();
    await new MediaLibrary(staging).listAssets();
    if (await exists(destinationPath)) {
      const destinationInfo = await lstat(destinationPath);
      if (!destinationInfo.isDirectory() || destinationInfo.isSymbolicLink()) {
        throw new ProjectDataError("Import destination changed during import: " + destinationPath);
      }
      if ((await readdir(destinationPath)).length > 0) {
        throw new ProjectDataError("Import destination changed during import: " + destinationPath);
      }
      await rm(destinationPath, { recursive: true, force: true });
    }
    await rename(staging, destinationPath);
    return openProject(destinationPath);
  } catch (error) {
    await rm(staging, { recursive: true, force: true });
    throw error;
  }
}
