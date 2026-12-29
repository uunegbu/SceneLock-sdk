import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { z } from "zod";

/** Canonical wire version for the initial public SceneLock contracts. */
export const SCHEMA_VERSION = "1.0.0" as const;

export const UUIDSchema = z.string().uuid();
export const DateTimeSchema = z.string().datetime({ offset: true });
export const NonEmptyStringSchema = z.string().min(1);

export const AssetReferenceSchema = z.object({
  id: UUIDSchema,
  kind: z.enum(["image", "video", "audio", "document"]),
  uri: NonEmptyStringSchema,
  mime_type: NonEmptyStringSchema.optional(),
  sha256: z.string().regex(/^[a-f0-9]{64}$/).optional(),
  width: z.number().int().positive().optional(),
  height: z.number().int().positive().optional(),
  duration_seconds: z.number().nonnegative().optional(),
  metadata: z.record(z.string(), z.unknown()).optional()
}).strict();

export const ProjectStateSchema = z.object({
  id: UUIDSchema,
  name: NonEmptyStringSchema,
  description: z.string().nullable().optional(),
  schema_version: z.literal(SCHEMA_VERSION),
  created_at: DateTimeSchema,
  updated_at: DateTimeSchema,
  entity_ids: z.array(UUIDSchema),
  scene_ids: z.array(UUIDSchema),
  current_world_state_id: UUIDSchema
}).strict();

export const ShotIntentSchema = z.object({
  action: NonEmptyStringSchema,
  dialogue: z.array(z.object({
    speaker_entity_id: UUIDSchema,
    text: z.string(),
    delivery: z.string().nullable().optional()
  }).strict()).optional(),
  blocking: z.array(z.object({
    entity_id: UUIDSchema,
    action: NonEmptyStringSchema,
    position: z.string().nullable().optional()
  }).strict()).optional(),
  camera: z.object({
    shot_type: z.string().nullable().optional(),
    movement: z.string().nullable().optional(),
    angle: z.string().nullable().optional(),
    axis: z.string().nullable().optional()
  }).passthrough().optional(),
  gaze: z.array(z.object({
    entity_id: UUIDSchema,
    target_entity_id: UUIDSchema.nullable().optional(),
    target_description: z.string().nullable().optional()
  }).strict()).optional(),
  intentional_changes: z.array(z.object({
    target: NonEmptyStringSchema,
    change: NonEmptyStringSchema,
    reason: z.string().nullable().optional()
  }).strict()).optional(),
  entity_performance: z.array(z.object({
    entity_id: UUIDSchema,
    emotional_intent: z.string().nullable().optional(),
    facial_expression: z.string().nullable().optional(),
    forbidden_expressions: z.array(NonEmptyStringSchema).optional(),
    vocal_delivery: z.string().nullable().optional(),
    notes: z.array(NonEmptyStringSchema).optional()
  }).strict()).optional(),
  notes: z.array(NonEmptyStringSchema).optional()
}).strict();

export const InteractionParticipantSchema = z.object({
  entity_id: UUIDSchema,
  role: z.enum(["speaker", "listener", "observer", "participant"]),
  screen_position: z.enum(["far_left", "left", "center", "right", "far_right", "off_screen"]).optional(),
  world_position: z.object({ x: z.number(), y: z.number(), z: z.number() }).strict().nullable().optional(),
  body_orientation: z.string().nullable().optional(),
  head_orientation: z.string().nullable().optional(),
  gaze_target: z.string().nullable().optional(),
  movement: z.string().nullable().optional()
}).strict();

export const SceneInteractionStateSchema = z.object({
  participants: z.array(InteractionParticipantSchema),
  camera_axis: z.string().nullable().optional(),
  camera_side: z.enum(["A", "B", "crossing", "unknown"]).nullable().optional(),
  screen_direction: z.enum(["left_to_right", "right_to_left", "static", "unknown"]).nullable().optional(),
  intentional_axis_crossing: z.boolean().default(false),
  notes: z.array(NonEmptyStringSchema).optional()
}).strict();

export type AssetReference = z.infer<typeof AssetReferenceSchema>;
export type ProjectState = z.infer<typeof ProjectStateSchema>;
export type ShotIntent = z.infer<typeof ShotIntentSchema>;
export type SceneInteractionState = z.infer<typeof SceneInteractionStateSchema>;

export type ContractName =
  | "AssetReference" | "EntityBible" | "WorldState" | "SceneState"
  | "SceneInteractionState" | "SceneContinuityBaseline" | "ShotIntent" | "ShotRequest"
  | "ObservedState" | "VisualEvidence" | "ContinuityReport"
  | "PromptCompilation" | "StateTransition" | "ProjectState" | "ProjectBundle";

const contractNames: ContractName[] = [
  "AssetReference", "EntityBible", "WorldState", "SceneState",
  "SceneInteractionState", "SceneContinuityBaseline", "ShotIntent", "ShotRequest", "ObservedState",
  "VisualEvidence", "ContinuityReport", "PromptCompilation",
  "StateTransition", "ProjectState", "ProjectBundle"
];

type SchemaValidator = {
  (data: unknown): boolean;
  errors?: Array<{ instancePath?: string; message?: string }>;
};
type AjvRuntime = {
  addSchema(schema: unknown): void;
  compile(schema: unknown): SchemaValidator;
};
const Ajv2020Constructor = Ajv2020 as unknown as new (options: { allErrors: boolean; strict: boolean }) => AjvRuntime;
const addFormatsPlugin = addFormats as unknown as (ajv: AjvRuntime) => void;
const ajv = new Ajv2020Constructor({ allErrors: true, strict: false });
addFormatsPlugin(ajv);
const contractValidators = new Map<ContractName, SchemaValidator>();

function loadCanonicalValidators(): void {
  const directory = resolve(dirname(fileURLToPath(import.meta.url)), "../contracts/v1");
  const shared = JSON.parse(readFileSync(resolve(directory, "shared.schema.json"), "utf8"));
  ajv.addSchema(shared);
  for (const name of contractNames) {
    const schema = JSON.parse(readFileSync(resolve(directory, name + ".schema.json"), "utf8"));
    contractValidators.set(name, ajv.compile(schema));
  }
}

loadCanonicalValidators();

/** Zod checks the payload boundary; Draft 2020-12 enforces the complete nested contract. */
export function validateContract(name: ContractName, payload: unknown): unknown {
  const root = z.record(z.string(), z.unknown()).parse(payload);
  const validate = contractValidators.get(name);
  if (!validate) throw new Error("No validator registered for " + name);
  if (!validate(root)) {
    const details = (validate.errors ?? [])
      .map((error) => (error.instancePath || "/") + ": " + (error.message ?? "invalid"))
      .join("; ");
    throw new Error("Invalid " + name + " payload: " + details);
  }

  const invariantErrors: string[] = [];
  if (name === "EntityBible") {
    const traits = root.visual_traits as Record<string, unknown>;
    if (traits?.kind !== root.entity_type) {
      invariantErrors.push("visual_traits.kind must match entity_type");
    }
    const outfits = Array.isArray(root.outfits) ? root.outfits as Array<Record<string, unknown>> : [];
    const outfitIds = new Set(outfits.map((outfit) => outfit.id));
    if (root.default_outfit_id !== undefined && root.default_outfit_id !== null && !outfitIds.has(root.default_outfit_id)) {
      invariantErrors.push("default_outfit_id must reference an outfit in outfits");
    }
  } else if (name === "ShotRequest") {
    const dependencies = Array.isArray(root.depends_on_shot_ids) ? root.depends_on_shot_ids as unknown[] : [];
    const entities = Array.isArray(root.entity_ids) ? root.entity_ids as unknown[] : [];
    if (dependencies.includes(root.id)) invariantErrors.push("a shot cannot depend on itself");
    if (new Set(entities).size !== entities.length) invariantErrors.push("entity_ids must not contain duplicates");
    if (new Set(dependencies).size !== dependencies.length) invariantErrors.push("depends_on_shot_ids must not contain duplicates");
  } else if (name === "ContinuityReport") {
    const violations = Array.isArray(root.violations) ? root.violations as Array<Record<string, unknown>> : [];
    const hardFailure = violations.some((item) => item.hard_gate === true && item.severity === "critical");
    if (hardFailure && root.decision === "pass") {
      invariantErrors.push("a critical hard-gate violation cannot have decision=pass");
    }
  } else if (name === "StateTransition") {
    if (root.status === "approved" && (!root.approved_at || !root.approved_by)) {
      invariantErrors.push("an approved transition requires approved_at and approved_by");
    }
  }
  if (invariantErrors.length > 0) {
    throw new Error("Invalid " + name + " payload: " + invariantErrors.join("; "));
  }
  return root;
}

export {
  LocalProject,
  SceneLockError,
  ProjectNotFoundError,
  ProjectAlreadyExistsError,
  ProjectDataError,
  ProjectLockTimeoutError,
  EntityNotFoundError,
  EntityAlreadyExistsError,
  EntityInUseError,
  createProject,
  openProject,
  listProjects
} from "./project.js";

export {
  ProviderRegistry,
  validateGenerationRequest,
  type ProviderCapabilities,
  type GenerationRequest,
  type GenerationResult,
  type GenerationProvider,
  type EditorCapabilities,
  type EditorialAdapter
} from "./providers.js";
export { MediaLibrary } from "./media.js";
export { ContinuityPipeline, type ObservationProvider, type ContinuityEvaluationOptions } from "./continuity.js";

export {
  FalQueueVideoProvider,
  KlingVideoProvider,
  ProviderAPIError,
  SeedanceVideoProvider,
  WanVideoProvider
} from "./video-adapters.js";


const multimodalObservationSchema = JSON.parse(readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), "../contracts/v1/v2/multimodal-observation.schema.json"),
  "utf8"
));
const multimodalObservationValidator = ajv.compile(multimodalObservationSchema);

/** Validate the shared H6 frame-level v2 contract and its cross-field safety invariants. */
export function validateMultimodalObservation(payload: unknown): unknown {
  const root = z.record(z.string(), z.unknown()).parse(payload);
  if (!multimodalObservationValidator(root)) {
    const details = (multimodalObservationValidator.errors ?? [])
      .map((error) => (error.instancePath || "/") + ": " + (error.message ?? "invalid"))
      .join("; ");
    throw new Error("Invalid MultimodalObservation v2 payload: " + details);
  }

  const people = root.people as Array<Record<string, unknown>>;
  const trackIds = new Set<string>();
  for (const person of people) {
    const trackId = person.track_id as string;
    if (trackIds.has(trackId)) throw new Error("Invalid MultimodalObservation: duplicate track_id");
    trackIds.add(trackId);

    const bbox = person.bbox_xyxy as number[];
    if (!bbox.every(Number.isFinite) || bbox[2] <= bbox[0] || bbox[3] <= bbox[1]) {
      throw new Error("Invalid MultimodalObservation: invalid bbox_xyxy bounds");
    }

    const identity = person.identity as Record<string, unknown>;
    if (identity.status === "confirmed") {
      if (typeof person.global_person_id !== "string" || !person.global_person_id
        || person.entity_id !== identity.entity_id) {
        throw new Error("Invalid MultimodalObservation: confirmed identity fields disagree");
      }
    } else if (person.global_person_id !== null || person.entity_id !== null) {
      throw new Error("Invalid MultimodalObservation: unconfirmed identity cannot bind a global person or entity");
    }

    const gaze = person.gaze as Record<string, unknown> | null;
    if (gaze && gaze.track_id !== trackId) {
      throw new Error("Invalid MultimodalObservation: gaze track_id mismatch");
    }
    const speaker = person.active_speaker as Record<string, unknown> | null;
    if (speaker && Number(speaker.end_pts_ns) <= Number(speaker.start_pts_ns)) {
      throw new Error("Invalid MultimodalObservation: invalid speaker interval");
    }
  }
  return root;
}

export { exportProjectBundle, importProjectBundle } from "./portability.js";

export { exportProjectBundle, importProjectBundle } from "./project-bundle.js";
