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

  it("versions WorldState snapshots and requires explicit approval", async () => {
    const project = await createProject(join(await root(), "world-lifecycle"), "World lifecycle");
    const initial = await project.getWorldState(String((await project.getProject()).current_world_state_id));
    const draft = await project.createWorldState({ summary: "Continuity update" });
    expect(draft.version).toBe(Number(initial.version) + 1);
    expect(draft.status).toBe("draft");
    expect((await project.getProject()).current_world_state_id).toBe(initial.id);
    const edited = await project.updateWorldState(String(draft.id), { summary: "Updated continuity" });
    expect(edited.summary).toBe("Updated continuity");
    const transition = await project.proposeStateTransition(String(draft.id), "Approve continuity update");
    expect(transition.status).toBe("proposed");
    await expect(project.updateWorldState(String(draft.id), { summary: "Late edit" })).rejects.toThrow("awaiting a decision");
    const decided = await project.approveStateTransition(String(transition.id), randomUUID());
    expect(decided.status).toBe("approved");
    expect((await project.getProject()).current_world_state_id).toBe(draft.id);
    expect((await project.getWorldState(String(initial.id))).status).toBe("superseded");
    expect((await project.getWorldState(String(draft.id))).status).toBe("approved");
    await expect(project.updateWorldState(String(draft.id), { summary: "Edit approved state" })).rejects.toThrow("Only draft");
  });

  it("rejects a proposed transition without changing the current state", async () => {
    const project = await createProject(join(await root(), "world-reject"), "World reject");
    const initialId = (await project.getProject()).current_world_state_id;
    const draft = await project.createWorldState({ summary: "Rejected draft" });
    const transition = await project.proposeStateTransition(String(draft.id), "Review pending");
    const rejected = await project.rejectStateTransition(String(transition.id));
    expect(rejected.status).toBe("rejected");
    expect((await project.getProject()).current_world_state_id).toBe(initialId);
    expect((await project.getWorldState(String(draft.id))).status).toBe("draft");
  });

  it("manages ShotRequests and keeps original_prompt immutable", async () => {
    const project = await createProject(join(await root(), "shot-crud"), "Shot CRUD");
    const scene = await project.createScene({ time_of_day: "night", environment: { interior: true } });
    const worldId = String((await project.getProject()).current_world_state_id);
    const first = await project.createShot({
      scene_id: String(scene.scene_id), world_state_id: worldId,
      original_prompt: "  Keep this prompt exactly.  ", intent: { action: "Mara enters" }, entity_ids: []
    });
    const second = await project.createShot({
      scene_id: String(scene.scene_id), world_state_id: worldId,
      original_prompt: "A second shot", intent: { action: "Cut to the window" },
      entity_ids: [], depends_on_shot_ids: [String(first.id)]
    });
    expect((await project.getShot(String(first.id))).original_prompt).toBe("  Keep this prompt exactly.  ");
    expect(await project.listShots()).toHaveLength(2);
    await expect(project.updateShot(String(first.id), { original_prompt: "Changed" })).rejects.toThrow("immutable");
    await expect(project.deleteShot(String(first.id))).rejects.toBeInstanceOf(EntityInUseError);
    const updated = await project.updateShot(String(second.id), { intent: { action: "Cut to the door" } });
    expect((updated.intent as Record<string, unknown>).action).toBe("Cut to the door");
    await project.deleteShot(String(second.id));
    await project.deleteShot(String(first.id));
    expect(await project.listShots()).toHaveLength(0);
  });

  it("rejects ShotRequests with unlisted dialogue entities and dependency cycles", async () => {
    const project = await createProject(join(await root(), "shot-invalid"), "Shot invalid");
    const scene = await project.createScene({ time_of_day: "night", environment: { interior: true } });
    const base = {
      scene_id: String(scene.scene_id),
      world_state_id: String((await project.getProject()).current_world_state_id),
      original_prompt: "A shot", intent: { action: "Move" }, entity_ids: []
    };
    await expect(project.createShot({
      ...base,
      intent: { action: "Speak", dialogue: [{ speaker_entity_id: randomUUID(), text: "Hello" }] }
    })).rejects.toBeInstanceOf(ProjectDataError);
    const id = randomUUID();
    await expect(project.createShot({ ...base, id, depends_on_shot_ids: [id] })).rejects.toBeInstanceOf(ProjectDataError);
  });


  it("requires ShotRequest entities to exist in its referenced WorldState", async () => {
    const project = await createProject(join(await root(), "shot-world-membership"), "Shot membership");
    const entity = await project.createEntity(entityPayload(String((await project.getProject()).id)));
    const scene = await project.createScene({ time_of_day: "night", environment: { interior: true } });
    const base = {
      scene_id: String(scene.scene_id),
      world_state_id: String((await project.getProject()).current_world_state_id),
      original_prompt: "Mara enters",
      intent: { action: "Enter" },
      entity_ids: [String(entity.id)]
    };
    await expect(project.createShot(base)).rejects.toThrow("present in the referenced WorldState");
    const draft = await project.createWorldState({ entity_states: [{ entity_id: entity.id, state: {} }] });
    const transition = await project.proposeStateTransition(String(draft.id), "Add Mara to scene state");
    await project.approveStateTransition(String(transition.id), randomUUID());
    const shot = await project.createShot({ ...base, world_state_id: String(draft.id) });
    expect(shot.entity_ids).toEqual([entity.id]);
  });


  it("compiles a traceable prompt without changing original creative intent", async () => {
    const project = await createProject(join(await root(), "prompt-compile"), "Prompt compile");
    const projectId = String((await project.getProject()).id);
    const entityId = randomUUID();
    const outfitId = randomUUID();
    const entity = await project.createEntity({
      ...entityPayload(projectId, entityId),
      outfits: [{ id: outfitId, name: "Blue jacket", description: "A deep blue jacket" }],
      default_outfit_id: outfitId
    });
    const scene = await project.createScene({
      time_of_day: "night", lighting: "soft moonlight", environment: { interior: false }
    });
    const draft = await project.createWorldState({
      entity_states: [{ entity_id: entity.id, state: { position: "beside the window" }, outfit_id: outfitId }],
      scene_state: {
        scene_id: scene.scene_id, time_of_day: "late night", lighting: "single warm lamp",
        continuity_notes: ["Keep the rain visible outside."]
      }
    });
    const transition = await project.proposeStateTransition(String(draft.id), "Approve scene continuity");
    await project.approveStateTransition(String(transition.id), randomUUID());
    const original = "  Mara looks outside.\nDo not change her dialogue.  ";
    const shot = await project.createShot({
      scene_id: scene.scene_id, world_state_id: draft.id,
      original_prompt: original,
      intent: {
        action: "Mara turns toward the window",
        dialogue: [{ speaker_entity_id: entity.id, text: "I can hear the rain.", delivery: "quietly" }],
        blocking: [{ entity_id: entity.id, action: "stands", position: "beside the window" }],
        camera: { shot_type: "medium close-up", movement: "slow push-in", lens: "50mm" },
        gaze: [{ entity_id: entity.id, target_description: "the rain outside" }],
        intentional_changes: [{ target: "lighting", change: "warm lamp replaces moonlight", reason: "story beat" }],
        notes: ["Keep the frame intimate."]
      },
      entity_ids: [entity.id]
    });

    const compiled = await project.compilePrompt(String(shot.id), { providerId: "neutral", providerModel: "generic" });
    const expected = (await readFile(new URL("../../../fixtures/prompt-compilation/expected_compiled_prompt.txt", import.meta.url), "utf8")).replace(/\n$/, "");
    expect(compiled.compiled_prompt).toBe(expected);
    expect(compiled.original_prompt).toBe(original);
    expect(String(compiled.compiled_prompt)).toContain(original);
    expect(String(compiled.compiled_prompt)).toContain("Mara turns toward the window");
    expect(String(compiled.compiled_prompt)).toContain('Mara says "I can hear the rain."');
    expect(String(compiled.compiled_prompt)).toContain("Blue jacket");
    expect(String(compiled.compiled_prompt)).toContain("beside the window");
    expect(String(compiled.compiled_prompt)).toContain("single warm lamp");
    expect(String(compiled.compiled_prompt)).toContain("Camera lens: 50mm");
    expect(compiled.warnings).toEqual([]);
    expect(new Set((compiled.provenance as Array<Record<string, unknown>>).map((item) => item.source)))
      .toEqual(new Set(["original_prompt", "explicit_intent", "world_state"]));
    expect(compiled.provider_id).toBe("neutral");
    expect(await project.getPromptCompilation(String(compiled.id))).toEqual(compiled);
    expect(await project.listPromptCompilations(String(shot.id))).toEqual([compiled]);
    const second = await project.compilePrompt(String(shot.id), { providerId: "neutral", providerModel: "generic" });
    expect(second.compiled_prompt).toBe(compiled.compiled_prompt);
    expect(second.provenance).toEqual(compiled.provenance);
  });

  it("warns when compiling against an unapproved WorldState", async () => {
    const project = await createProject(join(await root(), "prompt-warning"), "Prompt warning");
    const scene = await project.createScene({ time_of_day: "day" });
    const shot = await project.createShot({
      scene_id: scene.scene_id,
      world_state_id: (await project.getProject()).current_world_state_id,
      original_prompt: "A quiet establishing shot.",
      intent: { action: "Hold on the empty street" },
      entity_ids: []
    });
    const compiled = await project.compilePrompt(String(shot.id));
    expect(compiled.warnings).toHaveLength(1);
    expect(String((compiled.warnings as string[])[0])).toContain("draft");
    expect(compiled.provider_id).toBe("provider-neutral");
    expect(compiled.provider_model).toBe("unspecified");
  });


  it("rejects WorldState scene context that belongs to another scene", async () => {
    const project = await createProject(join(await root(), "prompt-scene-mismatch"), "Prompt scene mismatch");
    const scene = await project.createScene({ time_of_day: "day" });
    const otherScene = await project.createScene({ time_of_day: "night" });
    const draft = await project.createWorldState({ scene_state: { scene_id: otherScene.scene_id } });
    const shot = await project.createShot({
      scene_id: scene.scene_id, world_state_id: draft.id,
      original_prompt: "A street scene.", intent: { action: "Hold" }, entity_ids: []
    });
    await expect(project.compilePrompt(String(shot.id))).rejects.toThrow("does not match");
  });

});
