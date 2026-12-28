import { mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { randomUUID } from "node:crypto";
import { afterEach, describe, expect, it } from "vitest";
import {
  createProject,
  openProject,
  listProjects,
  ProjectAlreadyExistsError,
  ProjectDataError,
  ProjectNotFoundError,
  EntityAlreadyExistsError,
  EntityInUseError,
  EntityNotFoundError
} from "../src/index.js";

const roots: string[] = [];

async function root(): Promise<string> {
  const path = await mkdtemp(join(tmpdir(), "scenelock-m2-"));
  roots.push(path);
  return path;
}

function entityPayload(projectId: string, id = randomUUID()) {
  return {
    id,
    project_id: projectId,
    name: "Mara",
    entity_type: "character",
    visual_traits: {
      kind: "character",
      description: "A woman with short dark hair."
    },
    reference_assets: [],
    outfits: [],
    default_outfit_id: null,
    metadata: {}
  };
}

afterEach(async () => {
  await Promise.all(roots.splice(0).map((path) => rm(path, { recursive: true, force: true })));
});

describe("SceneLock local project and entity management", () => {
  it("creates, reopens, and lists a portable project", async () => {
    const parent = await root();
    const path = join(parent, "demo");
    const project = await createProject(path, "Demo project", "Local test project");
    const state = await project.getProject();

    expect(state.name).toBe("Demo project");
    expect(state.description).toBe("Local test project");
    expect(await readFile(join(path, ".scenelock", "project.json"), "utf8")).toContain("Demo project");
    expect(await openProject(path).then((opened) => opened.getProject()).then((p) => p.id)).toBe(state.id);
    expect((await listProjects(parent)).map((item) => item.path)).toEqual([path]);
  });

  it("rejects duplicate project creation", async () => {
    const path = join(await root(), "existing");
    await createProject(path, "Existing");
    await expect(createProject(path, "Duplicate")).rejects.toBeInstanceOf(ProjectAlreadyExistsError);
  });

  it("creates, reads, updates, and deletes entities", async () => {
    const project = await createProject(join(await root(), "crud"), "CRUD");
    const entity = await project.createEntity(entityPayload(String((await project.getProject()).id)));

    expect((await project.getProject()).entity_ids).toContain(entity.id);
    expect((await project.getEntity(String(entity.id))).name).toBe("Mara");
    expect((await project.listEntities())).toHaveLength(1);

    const updated = await project.updateEntity(String(entity.id), { name: "Mara Okafor" });
    expect(updated.name).toBe("Mara Okafor");

    await project.deleteEntity(String(entity.id));
    expect((await project.getProject()).entity_ids).toEqual([]);
    await expect(project.getEntity(String(entity.id))).rejects.toBeInstanceOf(EntityNotFoundError);
  });

  it("generates missing entity and project IDs", async () => {
    const project = await createProject(join(await root(), "generated"), "Generated");
    const payload = entityPayload(String((await project.getProject()).id));
    delete (payload as Partial<typeof payload>).id;
    delete (payload as Partial<typeof payload>).project_id;
    const entity = await project.createEntity(payload);
    expect(entity.id).toBeTruthy();
    expect(entity.project_id).toBe((await project.getProject()).id);
  });

  it("rejects explicit null IDs instead of treating them as omitted", async () => {
    const project = await createProject(join(await root(), "null-ids"), "Null IDs");
    const projectId = String((await project.getProject()).id);
    const payload = entityPayload(projectId);
    await expect(project.createEntity({ ...payload, id: null })).rejects.toBeInstanceOf(ProjectDataError);
    await expect(project.createEntity({ ...payload, project_id: null })).rejects.toBeInstanceOf(ProjectDataError);
  });

  it("rejects invalid and cross-project entities", async () => {
    const project = await createProject(join(await root(), "invalid"), "Invalid");
    const projectId = String((await project.getProject()).id);
    await expect(project.createEntity({
      ...entityPayload(projectId),
      visual_traits: { kind: "prop", description: "Not a character" }
    })).rejects.toBeInstanceOf(ProjectDataError);
    await expect(project.createEntity(entityPayload(randomUUID()))).rejects.toThrow("different project");
  });

  it("rejects duplicate entity IDs", async () => {
    const project = await createProject(join(await root(), "duplicate"), "Duplicate");
    const projectId = String((await project.getProject()).id);
    const id = randomUUID();
    await project.createEntity(entityPayload(projectId, id));
    await expect(project.createEntity(entityPayload(projectId, id))).rejects.toBeInstanceOf(EntityAlreadyExistsError);
  });

  it("prevents deleting an entity referenced by current WorldState", async () => {
    const project = await createProject(join(await root(), "referenced"), "Referenced");
    const entity = await project.createEntity(entityPayload(String((await project.getProject()).id)));
    const state = await project.getProject();
    const worldPath = join(project.worldStatesPath, `${String(state.current_world_state_id)}.json`);
    const world = JSON.parse(await readFile(worldPath, "utf8"));
    world.entity_states = [{ entity_id: entity.id, state: {} }];
    await writeFile(worldPath, JSON.stringify(world), "utf8");

    await expect(project.deleteEntity(String(entity.id))).rejects.toBeInstanceOf(EntityInUseError);
    expect((await project.getProject()).entity_ids).toContain(entity.id);
  });


  it("creates, updates, lists, and deletes scenes", async () => {
    const project = await createProject(join(await root(), "scene-crud"), "Scene CRUD");
    const sceneId = randomUUID();
    const created = await project.createScene({ scene_id: sceneId, time_of_day: "night", environment: { interior: true } });
    expect(created.scene_id).toBe(sceneId);
    expect((await project.getProject()).scene_ids).toContain(sceneId);
    expect((await project.getScene(sceneId)).time_of_day).toBe("night");
    expect(await project.listScenes()).toHaveLength(1);
    const updated = await project.updateScene(sceneId, { lighting: "warm practical lamps" });
    expect(updated.lighting).toBe("warm practical lamps");
    await project.deleteScene(sceneId);
    expect((await project.getProject()).scene_ids).toEqual([]);
    await expect(project.getScene(sceneId)).rejects.toBeInstanceOf(ProjectNotFoundError);
  });

  it("rejects a character as a scene location entity", async () => {
    const project = await createProject(join(await root(), "scene-location"), "Scene Location");
    const character = await project.createEntity(entityPayload(String((await project.getProject()).id)));
    await expect(project.createScene({ location_entity_id: character.id })).rejects.toThrow("location entity");
  });

  it("rejects corrupt project data when reopening", async () => {
    const path = join(await root(), "corrupt");
    const project = await createProject(path, "Corrupt");
    const projectFile = join(project.metadataPath, "project.json");
    const state = JSON.parse(await readFile(projectFile, "utf8"));
    state.schema_version = "99.0.0";
    await writeFile(projectFile, JSON.stringify(state), "utf8");
    await expect(openProject(path)).rejects.toBeInstanceOf(ProjectDataError);
  });

  it("uses an exclusive lock and times out when another writer owns it", async () => {
    const project = await createProject(join(await root(), "locked"), "Locked");
    const lockPath = join(project.metadataPath, ".write.lock");
    await writeFile(lockPath, "another-process\n", "utf8");
    await expect(project.updateProject({ name: "Blocked" })).rejects.toThrow("Timed out waiting for project lock");
    expect(await readFile(lockPath, "utf8")).toBe("another-process\n");
  });

  it("leaves no temporary files after atomic writes", async () => {
    const project = await createProject(join(await root(), "atomic"), "Atomic");
    await project.updateProject({ name: "Atomic updated" });
    const files = await readdir(project.metadataPath);
    expect(files.some((file) => file.endsWith(".tmp"))).toBe(false);
  });
});
