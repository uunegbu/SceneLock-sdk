import { randomUUID } from "node:crypto";
import { mkdir, open, readFile, rename, rm, stat, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { validateContract, type ContractName } from "./index.js";

const META_DIR = ".scenelock";
const LOCK_TIMEOUT_MS = 3000;
const LOCK_POLL_MS = 50;

export class SceneLockError extends Error {}
export class ProjectNotFoundError extends SceneLockError {}
export class ProjectAlreadyExistsError extends SceneLockError {}
export class EntityNotFoundError extends SceneLockError {}
export class EntityAlreadyExistsError extends SceneLockError {}
export class EntityInUseError extends SceneLockError {}
export class ProjectLockTimeoutError extends SceneLockError {}
export class ProjectDataError extends SceneLockError {}

type JsonObject = Record<string, unknown>;

function now(): string {
  return new Date().toISOString();
}

async function readJson(path: string): Promise<JsonObject> {
  try {
    const parsed: unknown = JSON.parse(await readFile(path, "utf8"));
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      throw new ProjectDataError(`Expected a JSON object in ${path}`);
    }
    return parsed as JsonObject;
  } catch (error) {
    if (error instanceof ProjectDataError) throw error;
    if ((error as NodeJS.ErrnoException).code === "ENOENT") {
      throw new ProjectNotFoundError(`SceneLock project data not found: ${path}`);
    }
    throw new ProjectDataError(`Could not read SceneLock project data: ${path}`);
  }
}

async function atomicWrite(path: string, value: JsonObject): Promise<void> {
  await mkdir(dirname(path), { recursive: true });
  const temporary = join(dirname(path), `.${randomUUID()}.tmp`);
  try {
    await writeFile(temporary, JSON.stringify(value, null, 2) + "\n", { encoding: "utf8", flag: "wx" });
    await rename(temporary, path);
  } catch {
    await rm(temporary, { force: true });
    throw new ProjectDataError(`Could not persist SceneLock data: ${path}`);
  }
}

async function withProjectLock<T>(metadataPath: string, operation: () => Promise<T>): Promise<T> {
  await mkdir(metadataPath, { recursive: true });
  const lockPath = join(metadataPath, ".write.lock");
  const deadline = Date.now() + LOCK_TIMEOUT_MS;
  let handle: Awaited<ReturnType<typeof open>> | undefined;
  while (!handle) {
    try {
      handle = await open(lockPath, "wx", 0o600);
      await handle.writeFile(`${process.pid}\n`);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "EEXIST") {
        throw new ProjectDataError(`Could not acquire project lock: ${lockPath}`);
      }
      if (Date.now() >= deadline) {
        throw new ProjectLockTimeoutError(
          `Timed out waiting for project lock: ${lockPath}. Check for another writer before retrying.`
        );
      }
      await new Promise((resolvePromise) => setTimeout(resolvePromise, LOCK_POLL_MS));
    }
  }
  try {
    return await operation();
  } finally {
    await handle.close();
    await rm(lockPath, { force: true });
  }
}

function validate(name: ContractName, payload: JsonObject): void {
  try {
    validateContract(name, payload);
  } catch (error) {
    throw new ProjectDataError(`Invalid ${name}: ${error instanceof Error ? error.message : String(error)}`);
  }
}

export class LocalProject {
  readonly path: string;
  readonly metadataPath: string;
  readonly entitiesPath: string;
  readonly scenesPath: string;
  readonly worldStatesPath: string;

  constructor(path: string) {
    this.path = resolve(path);
    this.metadataPath = join(this.path, META_DIR);
    this.entitiesPath = join(this.metadataPath, "entities");
    this.scenesPath = join(this.metadataPath, "scenes");
    this.worldStatesPath = join(this.metadataPath, "world-states");
  }

  private async readProject(): Promise<JsonObject> {
    const state = await readJson(join(this.metadataPath, "project.json"));
    validate("ProjectState", state);
    const world = await readJson(join(this.worldStatesPath, `${String(state.current_world_state_id)}.json`));
    validate("WorldState", world);
    if (world.project_id !== state.id) {
      throw new ProjectDataError("Current WorldState belongs to a different project");
    }
    return state;
  }

  async getProject(): Promise<JsonObject> {
    return this.readProject();
  }

  async updateProject(patch: { name?: string; description?: string | null }): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      if (patch.name !== undefined) state.name = patch.name;
      if (patch.description !== undefined) state.description = patch.description;
      state.updated_at = now();
      validate("ProjectState", state);
      await atomicWrite(join(this.metadataPath, "project.json"), state);
      return state;
    });
  }


  async createScene(sceneState: JsonObject): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      const payload: JsonObject = { ...sceneState, scene_id: sceneState.scene_id === undefined ? randomUUID() : sceneState.scene_id };
      validate("SceneState", payload);
      const sceneId = String(payload.scene_id);
      const locationId = payload.location_entity_id;
      if (locationId !== undefined && locationId !== null) {
        const location = await this.getEntity(String(locationId));
        if (location.entity_type !== "location") throw new ProjectDataError("Scene location_entity_id must reference a location entity");
      }
      const sceneIds = state.scene_ids as string[];
      if (sceneIds.includes(sceneId)) throw new EntityAlreadyExistsError(`Scene already exists: ${sceneId}`);
      const scenePath = join(this.scenesPath, `${sceneId}.json`);
      try {
        await stat(scenePath);
        throw new EntityAlreadyExistsError(`Scene file already exists: ${sceneId}`);
      } catch (error) {
        if (error instanceof EntityAlreadyExistsError) throw error;
        if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
      }
      await atomicWrite(scenePath, payload);
      try {
        await atomicWrite(join(this.metadataPath, "project.json"), { ...state, scene_ids: [...sceneIds, sceneId], updated_at: now() });
      } catch (error) {
        await rm(scenePath, { force: true });
        throw error;
      }
      return payload;
    });
  }

  async getScene(sceneId: string): Promise<JsonObject> {
    const state = await this.readProject();
    if (!(state.scene_ids as string[]).includes(sceneId)) throw new ProjectNotFoundError(`Scene not found: ${sceneId}`);
    const scene = await readJson(join(this.scenesPath, `${sceneId}.json`));
    validate("SceneState", scene);
    if (scene.scene_id !== sceneId) throw new ProjectDataError(`Scene file identity mismatch: ${sceneId}`);
    if (scene.location_entity_id !== undefined && scene.location_entity_id !== null) {
      const location = await this.getEntity(String(scene.location_entity_id));
      if (location.entity_type !== "location") throw new ProjectDataError("Scene location_entity_id must reference a location entity");
    }
    return scene;
  }

  async listScenes(): Promise<JsonObject[]> {
    const state = await this.readProject();
    return Promise.all((state.scene_ids as string[]).map((id) => this.getScene(id)));
  }

  async updateScene(sceneId: string, patch: JsonObject): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      if (!(state.scene_ids as string[]).includes(sceneId)) throw new ProjectNotFoundError(`Scene not found: ${sceneId}`);
      if (patch.scene_id !== undefined && patch.scene_id !== sceneId) throw new ProjectDataError("Scene id cannot be changed");
      const current = await this.getScene(sceneId);
      const updated: JsonObject = { ...current, ...patch, scene_id: sceneId };
      validate("SceneState", updated);
      if (updated.location_entity_id !== undefined && updated.location_entity_id !== null) {
        const location = await this.getEntity(String(updated.location_entity_id));
        if (location.entity_type !== "location") throw new ProjectDataError("Scene location_entity_id must reference a location entity");
      }
      const scenePath = join(this.scenesPath, `${sceneId}.json`);
      await atomicWrite(scenePath, updated);
      try {
        await atomicWrite(join(this.metadataPath, "project.json"), { ...state, updated_at: now() });
      } catch (error) {
        await atomicWrite(scenePath, current);
        throw error;
      }
      return updated;
    });
  }

  async deleteScene(sceneId: string): Promise<void> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      if (!(state.scene_ids as string[]).includes(sceneId)) throw new ProjectNotFoundError(`Scene not found: ${sceneId}`);
      const shotsPath = join(this.metadataPath, "shots");
      try {
        const entries = await (await import("node:fs/promises")).readdir(shotsPath);
        for (const entry of entries.filter((name) => name.endsWith(".json"))) {
          const shot = await readJson(join(shotsPath, entry));
          if (shot.scene_id === sceneId) throw new EntityInUseError(`Scene ${sceneId} is referenced by shot ${String(shot.id)}`);
        }
      } catch (error) {
        if (error instanceof EntityInUseError) throw error;
        if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
      }
      const scenePath = join(this.scenesPath, `${sceneId}.json`);
      const nextState = { ...state, scene_ids: (state.scene_ids as string[]).filter((id) => id !== sceneId), updated_at: now() };
      await atomicWrite(join(this.metadataPath, "project.json"), nextState);
      try {
        await rm(scenePath);
      } catch {
        await atomicWrite(join(this.metadataPath, "project.json"), state);
        throw new ProjectDataError(`Could not delete scene ${sceneId}`);
      }
    });
  }

  async createEntity(entity: JsonObject): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      const payload: JsonObject = {
        ...entity,
        id: entity.id === undefined ? randomUUID() : entity.id,
        project_id: entity.project_id === undefined ? state.id : entity.project_id
      };
      validate("EntityBible", payload);
      if (payload.project_id !== state.id) {
        throw new ProjectDataError("Entity belongs to a different project");
      }
      const entityId = String(payload.id);
      const entityIds = state.entity_ids as string[];
      if (entityIds.includes(entityId)) {
        throw new EntityAlreadyExistsError(`Entity already exists: ${entityId}`);
      }
      const entityPath = join(this.entitiesPath, `${entityId}.json`);
      try {
        await stat(entityPath);
        throw new EntityAlreadyExistsError(`Entity file already exists: ${entityId}`);
      } catch (error) {
        if (error instanceof EntityAlreadyExistsError) throw error;
        if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
      }
      const nextState = { ...state, entity_ids: [...entityIds, entityId], updated_at: now() };
      await atomicWrite(entityPath, payload);
      try {
        await atomicWrite(join(this.metadataPath, "project.json"), nextState);
      } catch (error) {
        await rm(entityPath, { force: true });
        throw error;
      }
      return payload;
    });
  }

  async getEntity(entityId: string): Promise<JsonObject> {
    const state = await this.readProject();
    if (!(state.entity_ids as string[]).includes(entityId)) {
      throw new EntityNotFoundError(`Entity not found: ${entityId}`);
    }
    const entity = await readJson(join(this.entitiesPath, `${entityId}.json`));
    validate("EntityBible", entity);
    if (entity.project_id !== state.id) {
      throw new ProjectDataError(`Entity ${entityId} belongs to a different project`);
    }
    return entity;
  }

  async listEntities(): Promise<JsonObject[]> {
    const state = await this.readProject();
    return Promise.all((state.entity_ids as string[]).map((id) => this.getEntity(id)));
  }

  async updateEntity(entityId: string, patch: JsonObject): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      if (!(state.entity_ids as string[]).includes(entityId)) {
        throw new EntityNotFoundError(`Entity not found: ${entityId}`);
      }
      if (patch.id !== undefined && patch.id !== entityId) {
        throw new ProjectDataError("Entity id cannot be changed");
      }
      if (patch.project_id !== undefined && patch.project_id !== state.id) {
        throw new ProjectDataError("Entity project_id cannot be changed");
      }
      const current = await readJson(join(this.entitiesPath, `${entityId}.json`));
      const updated = { ...current, ...patch, id: entityId, project_id: state.id };
      validate("EntityBible", updated);
      const entityPath = join(this.entitiesPath, `${entityId}.json`);
      await atomicWrite(entityPath, updated);
      try {
        await atomicWrite(join(this.metadataPath, "project.json"), { ...state, updated_at: now() });
      } catch (error) {
        await atomicWrite(entityPath, current);
        throw error;
      }
      return updated;
    });
  }

  async deleteEntity(entityId: string): Promise<void> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      if (!(state.entity_ids as string[]).includes(entityId)) {
        throw new EntityNotFoundError(`Entity not found: ${entityId}`);
      }
      const world = await readJson(join(this.worldStatesPath, `${String(state.current_world_state_id)}.json`));
      const references = (world.entity_states as JsonObject[]).some((item) => item.entity_id === entityId);
      if (references) {
        throw new EntityInUseError(`Entity ${entityId} is referenced by the current WorldState`);
      }
      const entityPath = join(this.entitiesPath, `${entityId}.json`);
      const nextState = {
        ...state,
        entity_ids: (state.entity_ids as string[]).filter((id) => id !== entityId),
        updated_at: now()
      };
      await atomicWrite(join(this.metadataPath, "project.json"), nextState);
      try {
        await rm(entityPath);
      } catch {
        await atomicWrite(join(this.metadataPath, "project.json"), state);
        throw new ProjectDataError(`Could not delete entity ${entityId}`);
      }
    });
  }
}

export async function createProject(
  path: string,
  name: string,
  description?: string
): Promise<LocalProject> {
  const projectPath = resolve(path);
  const metadataPath = join(projectPath, META_DIR);
  const projectFile = join(metadataPath, "project.json");
  try {
    await stat(projectFile);
    throw new ProjectAlreadyExistsError(`A SceneLock project already exists at ${projectPath}`);
  } catch (error) {
    if (error instanceof ProjectAlreadyExistsError) throw error;
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
  }
  await mkdir(join(metadataPath, "entities"), { recursive: true });
  await mkdir(join(metadataPath, "world-states"), { recursive: true });
  const projectId = randomUUID();
  const worldId = randomUUID();
  const timestamp = now();
  const project: JsonObject = {
    id: projectId,
    name,
    schema_version: "1.0.0",
    created_at: timestamp,
    updated_at: timestamp,
    entity_ids: [],
    scene_ids: [],
    current_world_state_id: worldId
  };
  if (description !== undefined) project.description = description;
  const world: JsonObject = {
    id: worldId,
    project_id: projectId,
    version: 1,
    status: "draft",
    summary: "Initial project state",
    entity_states: []
  };
  validate("ProjectState", project);
  validate("WorldState", world);
  await withProjectLock(metadataPath, async () => {
    try {
      await stat(projectFile);
      throw new ProjectAlreadyExistsError(`A SceneLock project already exists at ${projectPath}`);
    } catch (error) {
      if (error instanceof ProjectAlreadyExistsError) throw error;
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }
    await atomicWrite(join(metadataPath, "world-states", `${worldId}.json`), world);
    await atomicWrite(projectFile, project);
  });
  return openProject(projectPath);
}

export async function openProject(path: string): Promise<LocalProject> {
  const project = new LocalProject(path);
  await project.getProject();
  return project;
}

export async function listProjects(parentPath: string): Promise<LocalProject[]> {
  let entries;
  try {
    entries = await (await import("node:fs/promises")).readdir(resolve(parentPath), { withFileTypes: true });
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
    throw error;
  }
  const projects: LocalProject[] = [];
  for (const entry of entries) {
    if (!entry.isDirectory()) continue;
    const projectFile = join(resolve(parentPath), entry.name, META_DIR, "project.json");
    try {
      await stat(projectFile);
      projects.push(await openProject(join(resolve(parentPath), entry.name)));
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") continue;
      throw error;
    }
  }
  return projects;
}
