import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import {
  ProjectStateSchema,
  ShotIntentSchema,
  SceneInteractionStateSchema,
  validateContract,
  validateMultimodalObservation,
  type ContractName
} from "../src/index.js";

const fixture = (name: string) => JSON.parse(
  readFileSync(resolve(process.cwd(), "../../fixtures/contracts/v1", name), "utf8")
);

const contracts: ContractName[] = [
  "AssetReference", "EntityBible", "WorldState", "SceneState",
  "SceneInteractionState", "ShotIntent", "ShotRequest", "ObservedState",
  "VisualEvidence", "ContinuityReport", "PromptCompilation",
  "StateTransition", "ProjectState", "ProjectBundle"
];

const kebab = (value: string) => value.replace(/[A-Z]/g, (letter) => "-" + letter.toLowerCase()).replace(/^-/, "");

describe("SceneLock v1 shared contracts", () => {
  it.each(contracts)("accepts the shared valid %s fixture", (name) => {
    expect(validateContract(name, fixture(kebab(name) + ".valid.json"))).toBeTruthy();
  });

  it.each(contracts)("rejects the shared invalid %s fixture", (name) => {
    expect(() => validateContract(name, fixture(kebab(name) + ".invalid.json"))).toThrow();
  });

  it("keeps the typed project schema aligned with the valid fixture", () => {
    expect(ProjectStateSchema.parse(fixture("project-state.valid.json")).name).toBe("Fixture project");
  });

  it("rejects an unknown interaction role in the Zod model", () => {
    const result = SceneInteractionStateSchema.safeParse({
      participants: [{
        entity_id: "0f8fad5b-d9cb-469f-a165-708677289501",
        role: "director"
      }]
    });
    expect(result.success).toBe(false);
  });

  it("does not invent dialogue when parsing explicit shot intent", () => {
    expect(ShotIntentSchema.parse({ action: "A character enters the room." }).dialogue).toBeUndefined();
  });
});


const v2Fixture = (name: string) => JSON.parse(
  readFileSync(resolve(process.cwd(), "../../fixtures/contracts/v1/v2", name), "utf8")
);

describe("SceneLock multimodal observation v2 parity", () => {
  it("accepts the canonical shared valid fixture", () => {
    expect(validateMultimodalObservation(
      v2Fixture("multimodal-observation.valid.json")
    )).toBeTruthy();
  });

  it("rejects the canonical shared invalid fixture", () => {
    expect(() => validateMultimodalObservation(
      v2Fixture("multimodal-observation.invalid.json")
    )).toThrow();
  });

  it("rejects duplicate track IDs even when the JSON schema accepts each person", () => {
    const payload = v2Fixture("multimodal-observation.valid.json");
    payload.people.push({ ...payload.people[0] });
    expect(() => validateMultimodalObservation(payload)).toThrow(/duplicate track_id/);
  });

  it("rejects non-positive bounding boxes", () => {
    const payload = v2Fixture("multimodal-observation.valid.json");
    payload.people[0].bbox_xyxy = [10, 20, 10, 160];
    expect(() => validateMultimodalObservation(payload)).toThrow();
  });
});
