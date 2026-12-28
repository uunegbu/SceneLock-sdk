import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import {
  ProjectStateSchema,
  ShotIntentSchema,
  SceneInteractionStateSchema
} from "../src/index.js";

const fixture = (name: string) => JSON.parse(
  readFileSync(resolve(process.cwd(), "../../fixtures/contracts/v1", name), "utf8")
);

describe("SceneLock v1 Zod contracts", () => {
  it("accepts the shared valid project fixture", () => {
    expect(ProjectStateSchema.parse(fixture("project-state.valid.json")).name).toBe("Demo project");
  });

  it("rejects the shared invalid project fixture", () => {
    expect(ProjectStateSchema.safeParse(fixture("project-state.invalid.json")).success).toBe(false);
  });

  it("accepts shared shot intent without inventing dialogue", () => {
    const parsed = ShotIntentSchema.parse(fixture("shot-intent.valid.json"));
    expect(parsed.action).toBe("A character enters the room.");
    expect(parsed.dialogue).toEqual([]);
  });

  it("rejects an unknown interaction role from the shared fixture", () => {
    expect(SceneInteractionStateSchema.safeParse(fixture("interaction-state.invalid.json")).success).toBe(false);
  });
});
