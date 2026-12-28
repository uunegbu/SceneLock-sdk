import { describe, expect, it } from "vitest";
import {
  ProjectStateSchema,
  ShotIntentSchema,
  SceneInteractionStateSchema
} from "../src/index.js";

const project = {
  id: "0f8fad5b-d9cb-469f-a165-70867728950e",
  name: "Demo project",
  schema_version: "1.0.0",
  created_at: "2026-01-01T10:00:00Z",
  updated_at: "2026-01-01T10:00:00Z",
  entity_ids: [],
  scene_ids: [],
  current_world_state_id: "0f8fad5b-d9cb-469f-a165-70867728950f"
};

describe("SceneLock v1 Zod contracts", () => {
  it("accepts a valid project state", () => {
    expect(ProjectStateSchema.parse(project).name).toBe("Demo project");
  });

  it("rejects a project state without a name", () => {
    const { name: _name, ...invalid } = project;
    expect(ProjectStateSchema.safeParse(invalid).success).toBe(false);
  });

  it("accepts explicit shot intent without inventing dialogue", () => {
    expect(ShotIntentSchema.parse({ action: "A character enters the room." }).dialogue).toBeUndefined();
  });

  it("rejects an unknown interaction role", () => {
    const result = SceneInteractionStateSchema.safeParse({
      participants: [{
        entity_id: "0f8fad5b-d9cb-469f-a165-70867728950e",
        role: "director"
      }]
    });
    expect(result.success).toBe(false);
  });
});
