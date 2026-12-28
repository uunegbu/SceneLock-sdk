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

function stableJson(value: unknown): string {
  if (Array.isArray(value)) return "[" + value.map(stableJson).join(", ") + "]";
  if (value !== null && typeof value === "object") {
    const object = value as Record<string, unknown>;
    return "{" + Object.keys(object).sort().map((key) => JSON.stringify(key) + ": " + stableJson(object[key])).join(", ") + "}";
  }
  return JSON.stringify(value) ?? "null";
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

  private worldStatePath(id: string): string {
    return join(this.worldStatesPath, `${id}.json`);
  }

  async listWorldStates(): Promise<JsonObject[]> {
    const state = await this.readProject();
    let entries: string[];
    try { entries = await (await import("node:fs/promises")).readdir(this.worldStatesPath); }
    catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
      throw error;
    }
    const result: JsonObject[] = [];
    for (const name of entries.filter((item) => item.endsWith(".json")).sort()) {
      const item = await readJson(join(this.worldStatesPath, name));
      validate("WorldState", item);
      if (item.project_id !== state.id || item.id !== name.slice(0, -5)) {
        throw new ProjectDataError(`WorldState identity mismatch: ${name}`);
      }
      result.push(item);
    }
    return result.sort((a, b) => Number(a.version) - Number(b.version));
  }

  async getWorldState(id?: string): Promise<JsonObject> {
    const state = await this.readProject();
    const worldStateId = id ?? String(state.current_world_state_id);
    const item = await readJson(this.worldStatePath(worldStateId));
    validate("WorldState", item);
    if (item.id !== worldStateId || item.project_id !== state.id) throw new ProjectDataError("WorldState belongs to another project or has an invalid identity");
    for (const ref of (item.entity_states as JsonObject[] ?? [])) {
      const entity = await this.getEntity(String(ref.entity_id));
      if (ref.outfit_id !== undefined && ref.outfit_id !== null) {
        const outfits = Array.isArray(entity.outfits) ? entity.outfits as JsonObject[] : [];
        if (!outfits.some((outfit) => outfit.id === ref.outfit_id)) throw new ProjectDataError(`Unknown outfit ${String(ref.outfit_id)}`);
      }
    }
    const scene = item.scene_state as JsonObject | undefined;
    if (scene?.location_entity_id) {
      const location = await this.getEntity(String(scene.location_entity_id));
      if (location.entity_type !== "location") throw new ProjectDataError("WorldState scene location must reference a location entity");
    }
    return item;
  }

  async createWorldState(input: { summary?: string; entity_states?: JsonObject[]; scene_state?: JsonObject }): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      const current = await this.getWorldState(String(state.current_world_state_id));
      const history = await this.listWorldStates();
      const payload: JsonObject = {
        id: randomUUID(), project_id: state.id,
        version: Math.max(...history.map((item) => Number(item.version))) + 1,
        status: "draft", summary: input.summary ?? "",
        entity_states: input.entity_states ?? current.entity_states ?? [],
        supersedes_id: current.id
      };
      if (input.scene_state !== undefined) payload.scene_state = input.scene_state;
      else if (current.scene_state !== undefined) payload.scene_state = current.scene_state;
      validate("WorldState", payload);
      for (const ref of payload.entity_states as JsonObject[]) {
        const entity = await this.getEntity(String(ref.entity_id));
        if (ref.outfit_id !== undefined && ref.outfit_id !== null) {
          const outfits = Array.isArray(entity.outfits) ? entity.outfits as JsonObject[] : [];
          if (!outfits.some((outfit) => outfit.id === ref.outfit_id)) throw new ProjectDataError(`Unknown outfit ${String(ref.outfit_id)}`);
        }
      }
      const scene = payload.scene_state as JsonObject | undefined;
      if (scene?.location_entity_id) {
        const location = await this.getEntity(String(scene.location_entity_id));
        if (location.entity_type !== "location") throw new ProjectDataError("WorldState scene location must reference a location entity");
      }
      await atomicWrite(this.worldStatePath(String(payload.id)), payload);
      return payload;
    });
  }

  async updateWorldState(id: string, patch: JsonObject): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const current = await this.getWorldState(id);
      if (current.status !== "draft") throw new ProjectDataError("Only draft WorldState snapshots can be updated");
      if ((await this.listStateTransitions()).some((item) => item.status === "proposed" && item.to_world_state_id === id)) {
        throw new ProjectDataError("A proposed WorldState cannot be edited while awaiting a decision");
      }
      const immutable = ["id", "project_id", "version", "status", "supersedes_id", "approved_at"];
      if (immutable.some((key) => Object.prototype.hasOwnProperty.call(patch, key))) {
        throw new ProjectDataError("WorldState identity, version, and lifecycle fields cannot be changed");
      }
      const updated: JsonObject = { ...current, ...patch };
      validate("WorldState", updated);
      for (const ref of updated.entity_states as JsonObject[]) {
        const entity = await this.getEntity(String(ref.entity_id));
        if (ref.outfit_id !== undefined && ref.outfit_id !== null) {
          const outfits = Array.isArray(entity.outfits) ? entity.outfits as JsonObject[] : [];
          if (!outfits.some((outfit) => outfit.id === ref.outfit_id)) throw new ProjectDataError(`Unknown outfit ${String(ref.outfit_id)}`);
        }
      }
      const scene = updated.scene_state as JsonObject | undefined;
      if (scene?.location_entity_id) {
        const location = await this.getEntity(String(scene.location_entity_id));
        if (location.entity_type !== "location") throw new ProjectDataError("WorldState scene location must reference a location entity");
      }
      await atomicWrite(this.worldStatePath(id), updated);
      return updated;
    });
  }

  async listStateTransitions(): Promise<JsonObject[]> {
    const directory = join(this.metadataPath, "state-transitions");
    let entries: string[];
    try { entries = await (await import("node:fs/promises")).readdir(directory); }
    catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
      throw error;
    }
    const projectId = (await this.readProject()).id;
    const result: JsonObject[] = [];
    for (const name of entries.filter((item) => item.endsWith(".json")).sort()) {
      const item = await readJson(join(directory, name));
      validate("StateTransition", item);
      if (item.id !== name.slice(0, -5) || item.project_id !== projectId) {
        throw new ProjectDataError(`StateTransition identity mismatch: ${name}`);
      }
      result.push(item);
    }
    return result;
  }

  async proposeStateTransition(worldStateId: string, reason: string): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      const current = await this.getWorldState(String(state.current_world_state_id));
      const target = await this.getWorldState(worldStateId);
      if (target.status !== "draft" || target.id === current.id) throw new ProjectDataError("Only a non-current draft WorldState can be proposed");
      if (target.supersedes_id !== current.id) throw new ProjectDataError("Draft WorldState must supersede the current WorldState");
      if ((await this.listStateTransitions()).some((item) => item.status === "proposed")) {
        throw new ProjectDataError("A state transition is already awaiting a decision");
      }
      const transition: JsonObject = {
        id: randomUUID(), project_id: state.id, from_world_state_id: current.id,
        to_world_state_id: target.id, reason, status: "proposed", proposed_at: now()
      };
      validate("StateTransition", transition);
      await atomicWrite(join(this.metadataPath, "state-transitions", `${String(transition.id)}.json`), transition);
      return transition;
    });
  }

  async approveStateTransition(transitionId: string, approvedBy: string): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      const transitionPath = join(this.metadataPath, "state-transitions", `${transitionId}.json`);
      const transition = await readJson(transitionPath);
      validate("StateTransition", transition);
      if (transition.status !== "proposed" || transition.project_id !== state.id) throw new ProjectDataError("Transition is not pending for this project");
      if (transition.from_world_state_id !== state.current_world_state_id) throw new ProjectDataError("Transition source is no longer current");
      const old = await this.getWorldState(String(transition.from_world_state_id));
      const target = await this.getWorldState(String(transition.to_world_state_id));
      if (target.status !== "draft") throw new ProjectDataError("Only a draft WorldState can be approved");
      if (target.supersedes_id !== old.id) throw new ProjectDataError("Transition target does not supersede its source WorldState");
      const timestamp = now();
      const approved: JsonObject = { ...target, status: "approved", approved_at: timestamp };
      const superseded: JsonObject = { ...old, status: "superseded" };
      const decided: JsonObject = { ...transition, status: "approved", approved_at: timestamp, approved_by: approvedBy };
      validate("StateTransition", decided);
      const nextState: JsonObject = { ...state, current_world_state_id: target.id, updated_at: timestamp };
      const paths = [this.worldStatePath(String(old.id)), this.worldStatePath(String(target.id)), transitionPath, join(this.metadataPath, "project.json")];
      const originals = [old, target, transition, state];
      const replacements = [superseded, approved, decided, nextState];
      let written = 0;
      try {
        for (let i = 0; i < paths.length; i++) { await atomicWrite(paths[i], replacements[i]); written++; }
      } catch (error) {
        for (let i = 0; i < written; i++) await atomicWrite(paths[i], originals[i]);
        throw error;
      }
      return decided;
    });
  }

  async rejectStateTransition(transitionId: string, rejectedBy?: string): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      const path = join(this.metadataPath, "state-transitions", `${transitionId}.json`);
      const transition = await readJson(path);
      validate("StateTransition", transition);
      if (transition.status !== "proposed" || transition.project_id !== state.id) throw new ProjectDataError("Transition is not pending for this project");
      const decided: JsonObject = { ...transition, status: "rejected", approved_at: now(), approved_by: rejectedBy ?? null };
      validate("StateTransition", decided);
      await atomicWrite(path, decided);
      return decided;
    });
  }

  private async validateShot(shot: JsonObject, replacingId?: string): Promise<void> {
    const state = await this.readProject();
    validate("ShotRequest", shot);
    if (shot.project_id !== state.id) throw new ProjectDataError("Shot belongs to another project");
    await this.getScene(String(shot.scene_id));
    const worldState = await this.getWorldState(String(shot.world_state_id));
    const entityIds = new Set(shot.entity_ids as string[]);
    const worldEntityIds = new Set((worldState.entity_states as JsonObject[]).map((item) => String(item.entity_id)));
    if ([...entityIds].some((id) => !worldEntityIds.has(id))) {
      throw new ProjectDataError("Shot entities must be present in the referenced WorldState");
    }
    for (const id of entityIds) await this.getEntity(id);
    const intent = shot.intent as JsonObject;
    const referenced: string[] = [];
    for (const item of (intent.dialogue as JsonObject[] ?? [])) referenced.push(String(item.speaker_entity_id));
    for (const item of (intent.blocking as JsonObject[] ?? [])) referenced.push(String(item.entity_id));
    for (const item of (intent.gaze as JsonObject[] ?? [])) {
      referenced.push(String(item.entity_id));
      if (item.target_entity_id) referenced.push(String(item.target_entity_id));
    }
    for (const item of (intent.entity_performance as JsonObject[] ?? [])) referenced.push(String(item.entity_id));
    if (referenced.some((id) => !entityIds.has(id))) throw new ProjectDataError("ShotIntent references an entity not listed in entity_ids");
    const directory = join(this.metadataPath, "shots");
    let names: string[] = [];
    try { names = await (await import("node:fs/promises")).readdir(directory); }
    catch (error) { if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error; }
    const all = new Map<string, JsonObject>();
    for (const name of names.filter((item) => item.endsWith(".json"))) {
      const item = await readJson(join(directory, name));
      if (item.id !== replacingId) all.set(String(item.id), item);
    }
    const deps = shot.depends_on_shot_ids as string[] ?? [];
    if (deps.includes(String(shot.id)) || new Set(deps).size !== deps.length) throw new ProjectDataError("Shot dependencies cannot contain self or duplicates");
    for (const dep of deps) if (!all.has(dep)) throw new ProjectDataError(`Unknown dependent shot: ${dep}`);
    const graph = new Map<string, string[]>();
    for (const [id, item] of all) graph.set(id, item.depends_on_shot_ids as string[] ?? []);
    graph.set(String(shot.id), deps);
    const active = new Set<string>(), done = new Set<string>();
    const visit = (id: string): void => {
      if (active.has(id)) throw new ProjectDataError("Shot dependency cycle detected");
      if (done.has(id)) return;
      active.add(id);
      for (const child of graph.get(id) ?? []) visit(child);
      active.delete(id); done.add(id);
    };
    visit(String(shot.id));
  }

  async createShot(input: JsonObject): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const state = await this.readProject();
      const payload: JsonObject = { ...input, id: input.id ?? randomUUID(), project_id: input.project_id ?? state.id };
      await this.validateShot(payload);
      const path = join(this.metadataPath, "shots", `${String(payload.id)}.json`);
      try { await stat(path); throw new EntityAlreadyExistsError(`Shot already exists: ${String(payload.id)}`); }
      catch (error) {
        if (error instanceof EntityAlreadyExistsError) throw error;
        if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
      }
      await atomicWrite(path, payload);
      return payload;
    });
  }

  async getShot(shotId: string): Promise<JsonObject> {
    const item = await readJson(join(this.metadataPath, "shots", `${shotId}.json`));
    if (item.id !== shotId) throw new ProjectDataError("Shot identity mismatch");
    await this.validateShot(item, shotId);
    return item;
  }

  async listShots(sceneId?: string): Promise<JsonObject[]> {
    const directory = join(this.metadataPath, "shots");
    let names: string[];
    try { names = await (await import("node:fs/promises")).readdir(directory); }
    catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
      throw error;
    }
    const result: JsonObject[] = [];
    for (const name of names.filter((item) => item.endsWith(".json")).sort()) result.push(await this.getShot(name.slice(0, -5)));
    return result.filter((shot) => sceneId === undefined || shot.scene_id === sceneId);
  }

  async updateShot(shotId: string, patch: JsonObject): Promise<JsonObject> {
    return withProjectLock(this.metadataPath, async () => {
      const current = await this.getShot(shotId);
      if ((patch.id !== undefined && patch.id !== shotId) || (patch.project_id !== undefined && patch.project_id !== current.project_id)) {
        throw new ProjectDataError("Shot identity and project cannot be changed");
      }
      if (patch.original_prompt !== undefined && patch.original_prompt !== current.original_prompt) throw new ProjectDataError("original_prompt is immutable");
      const updated: JsonObject = { ...current, ...patch, id: shotId, project_id: current.project_id, original_prompt: current.original_prompt };
      await this.validateShot(updated, shotId);
      await atomicWrite(join(this.metadataPath, "shots", `${shotId}.json`), updated);
      return updated;
    });
  }

  async deleteShot(shotId: string): Promise<void> {
    return withProjectLock(this.metadataPath, async () => {
      await this.getShot(shotId);
      for (const item of await this.listShots()) {
        if ((item.depends_on_shot_ids as string[] ?? []).includes(shotId)) throw new EntityInUseError(`Shot ${shotId} is referenced by another shot`);
      }
      await rm(join(this.metadataPath, "shots", `${shotId}.json`));
    });
  }

  async compilePrompt(
    shotId: string,
    options: { providerId?: string; providerModel?: string } = {}
  ): Promise<JsonObject> {
    const shot = await this.getShot(shotId);
    const scene = await this.getScene(String(shot.scene_id));
    const world = await this.getWorldState(String(shot.world_state_id));
    const intent = shot.intent as JsonObject;
    const lines = ["# SceneLock compiled shot", "", "## Creator prompt (verbatim)", String(shot.original_prompt)];
    const provenance: JsonObject[] = [{
      instruction: "Creator's original prompt is included verbatim.",
      source: "original_prompt"
    }];
    const warnings: string[] = [];
    if (world.status !== "approved") {
      warnings.push(`Referenced WorldState version ${String(world.version)} is ${String(world.status)}; this compilation does not approve it.`);
    }
    const add = (instruction: string, source: "explicit_intent" | "world_state"): void => {
      lines.push("", instruction);
      provenance.push({ instruction, source });
    };

    lines.push("", "## Explicit shot intent");
    add(`Action: ${String(intent.action)}`, "explicit_intent");
    for (const raw of (intent.dialogue as JsonObject[] ?? [])) {
      const speaker = await this.getEntity(String(raw.speaker_entity_id));
      let instruction = `Dialogue: ${String(speaker.name)} says "${String(raw.text)}"`;
      if (raw.delivery) instruction += ` (delivery: ${String(raw.delivery)})`;
      add(instruction, "explicit_intent");
    }
    for (const raw of (intent.blocking as JsonObject[] ?? [])) {
      const entity = await this.getEntity(String(raw.entity_id));
      let instruction = `Blocking: ${String(entity.name)} ${String(raw.action)}`;
      if (raw.position) instruction += ` (position: ${String(raw.position)})`;
      add(instruction, "explicit_intent");
    }
    const camera = intent.camera as JsonObject | undefined;
    const cameraFields = new Set(["shot_type", "movement", "angle", "axis"]);
    for (const key of ["shot_type", "movement", "angle", "axis"]) {
      if (camera?.[key]) add(`Camera ${key.replaceAll("_", " ")}: ${String(camera[key])}`, "explicit_intent");
    }
    for (const key of Object.keys(camera ?? {}).filter((item) => !cameraFields.has(item)).sort()) {
      const value = camera?.[key];
      if (value !== undefined && value !== null) {
        add(`Camera ${key.replaceAll("_", " ")}: ${typeof value === "object" ? stableJson(value) : String(value)}`, "explicit_intent");
      }
    }
    for (const raw of (intent.entity_performance as JsonObject[] ?? [])) {
      const entity = await this.getEntity(String(raw.entity_id));
      if (raw.emotional_intent) add(`Performance intent: ${String(entity.name)} is ${String(raw.emotional_intent)}`, "explicit_intent");
      if (raw.facial_expression) add(`Facial expression: ${String(entity.name)} must show ${String(raw.facial_expression)}`, "explicit_intent");
      for (const expression of (raw.forbidden_expressions as string[] ?? [])) {
        add(`Facial expression constraint: ${String(entity.name)} must not show ${expression}`, "explicit_intent");
      }
      if (raw.vocal_delivery) add(`Vocal delivery: ${String(entity.name)} must use ${String(raw.vocal_delivery)}`, "explicit_intent");
      for (const note of (raw.notes as string[] ?? [])) add(`Performance note for ${String(entity.name)}: ${note}`, "explicit_intent");
    }
    for (const raw of (intent.gaze as JsonObject[] ?? [])) {
      const entity = await this.getEntity(String(raw.entity_id));
      let target = raw.target_description ? String(raw.target_description) : "";
      if (raw.target_entity_id) {
        const targetEntity = await this.getEntity(String(raw.target_entity_id));
        target = String(targetEntity.name);
      }
      add(target ? `Gaze: ${String(entity.name)} looks toward ${target}` : `Gaze subject: ${String(entity.name)}`, "explicit_intent");
    }
    for (const raw of (intent.intentional_changes as JsonObject[] ?? [])) {
      let instruction = `Intentional change: ${String(raw.target)} -> ${String(raw.change)}`;
      if (raw.reason) instruction += ` (reason: ${String(raw.reason)})`;
      add(instruction, "explicit_intent");
    }
    for (const note of (intent.notes as string[] ?? [])) add(`Creator note: ${note}`, "explicit_intent");

    const worldScene = world.scene_state as JsonObject | undefined;
    if (worldScene?.scene_id !== undefined && worldScene.scene_id !== scene.scene_id) {
      throw new ProjectDataError("WorldState scene context does not match the ShotRequest scene");
    }
    const sceneContext: JsonObject = { ...scene, ...(worldScene ?? {}) };
    lines.push("", "## Canonical WorldState");
    add(`WorldState version: ${String(world.version)} (${String(world.status)})`, "world_state");
    if (world.summary) add(`WorldState summary: ${String(world.summary)}`, "world_state");
    lines.push("", "## Canonical scene context");
    for (const [key, label] of [
      ["time_of_day", "Time of day"], ["weather", "Weather"], ["lighting", "Lighting"],
      ["environment", "Environment"], ["continuity_notes", "Continuity notes"]
    ]) {
      const value = sceneContext[key];
      if (value !== undefined && value !== null && value !== "" &&
          !(Array.isArray(value) && value.length === 0) &&
          !(typeof value === "object" && !Array.isArray(value) && Object.keys(value as object).length === 0)) {
        const rendered = typeof value === "object" ? stableJson(value) : String(value);
        add(`${label}: ${rendered}`, "world_state");
      }
    }
    if (sceneContext.location_entity_id) {
      const location = await this.getEntity(String(sceneContext.location_entity_id));
      const traits = location.visual_traits as JsonObject;
      add(`Location: ${String(location.name)} (${String(traits.description)})`, "world_state");
      const attributes = traits.attributes as JsonObject | undefined;
      if (attributes && Object.keys(attributes).length > 0) {
        add(`${String(location.name)} visual attributes: ${stableJson(attributes)}`, "world_state");
      }
    }

    const stateItems = world.entity_states as JsonObject[];
    const stateByEntity = new Map(stateItems.map((item) => [String(item.entity_id), item]));
    lines.push("", "## Canonical entity continuity");
    for (const entityId of shot.entity_ids as string[]) {
      const entity = await this.getEntity(entityId);
      const traits = entity.visual_traits as JsonObject;
      const stateItem = stateByEntity.get(entityId) ?? {};
      const state = stateItem.state as JsonObject | undefined;
      add(`${String(entity.name)} (${String(entity.entity_type)}): ${String(traits.description)}`, "world_state");
      const attributes = traits.attributes as JsonObject | undefined;
      if (attributes && Object.keys(attributes).length > 0) {
        add(`${String(entity.name)} visual attributes: ${stableJson(attributes)}`, "world_state");
      }
      const outfits = entity.outfits as JsonObject[] ?? [];
      const outfitId = stateItem.outfit_id ?? entity.default_outfit_id;
      if (outfitId) {
        const outfit = outfits.find((item) => item.id === outfitId);
        if (!outfit) throw new ProjectDataError(`Unknown outfit ${String(outfitId)} for entity ${entityId}`);
        let instruction = `${String(entity.name)} outfit: ${String(outfit.name ?? "unnamed outfit")}`;
        if (outfit.description) instruction += ` (${String(outfit.description)})`;
        add(instruction, "world_state");
      }
      if (state && Object.keys(state).length > 0) {
        add(`${String(entity.name)} current state: ${stableJson(state)}`, "world_state");
      }
    }

    const payload: JsonObject = {
      id: randomUUID(), shot_id: shotId, original_prompt: shot.original_prompt,
      extracted_intent: intent, compiled_prompt: lines.join("\n"),
      provenance, warnings, compiler_version: "1.0.0", created_at: now(),
      provider_id: options.providerId ?? "provider-neutral",
      provider_model: options.providerModel ?? "unspecified"
    };
    validate("PromptCompilation", payload);
    await atomicWrite(join(this.metadataPath, "prompt-compilations", `${String(payload.id)}.json`), payload);
    return payload;
  }

  async getPromptCompilation(compilationId: string): Promise<JsonObject> {
    const item = await readJson(join(this.metadataPath, "prompt-compilations", `${compilationId}.json`));
    validate("PromptCompilation", item);
    if (item.id !== compilationId) throw new ProjectDataError("PromptCompilation identity mismatch");
    return item;
  }

  async listPromptCompilations(shotId?: string): Promise<JsonObject[]> {
    const directory = join(this.metadataPath, "prompt-compilations");
    let names: string[];
    try { names = await (await import("node:fs/promises")).readdir(directory); }
    catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
      throw error;
    }
    const items: JsonObject[] = [];
    for (const name of names.filter((item) => item.endsWith(".json")).sort()) {
      items.push(await this.getPromptCompilation(name.slice(0, -5)));
    }
    return items.filter((item) => shotId === undefined || item.shot_id === shotId);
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
      const snapshots = await this.listWorldStates();
      for (const snapshot of snapshots) {
        if ((snapshot.entity_states as JsonObject[]).some((item) => item.entity_id === entityId)) {
          throw new EntityInUseError(`Entity ${entityId} is referenced by WorldState ${String(snapshot.id)}`);
        }
        const scene = snapshot.scene_state as JsonObject | undefined;
        if (scene?.location_entity_id === entityId) throw new EntityInUseError("Entity is referenced as a WorldState scene location");
      }
      for (const scene of await this.listScenes()) {
        if (scene.location_entity_id === entityId) throw new EntityInUseError("Entity is referenced as a scene location");
      }
      for (const shot of await this.listShots()) {
        const intent = shot.intent as JsonObject;
        const refs = new Set(shot.entity_ids as string[]);
        for (const item of (intent.dialogue as JsonObject[] ?? [])) refs.add(String(item.speaker_entity_id));
        for (const item of (intent.blocking as JsonObject[] ?? [])) refs.add(String(item.entity_id));
        for (const item of (intent.gaze as JsonObject[] ?? [])) {
          refs.add(String(item.entity_id));
          if (item.target_entity_id) refs.add(String(item.target_entity_id));
        }
        for (const item of (intent.entity_performance as JsonObject[] ?? [])) refs.add(String(item.entity_id));
        if (refs.has(entityId)) throw new EntityInUseError(`Entity ${entityId} is referenced by shot ${String(shot.id)}`);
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
