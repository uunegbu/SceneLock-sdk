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
  metadata: z.record(z.unknown()).optional()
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
  | "SceneInteractionState" | "ShotIntent" | "ShotRequest"
  | "ObservedState" | "VisualEvidence" | "ContinuityReport"
  | "PromptCompilation" | "StateTransition" | "ProjectState" | "ProjectBundle";

/**
 * Validate the high-traffic local contracts with Zod.
 * Other v1 contracts are currently validated by the canonical JSON Schema package.
 */
export function validateContract(name: ContractName, payload: unknown): unknown {
  switch (name) {
    case "AssetReference": return AssetReferenceSchema.parse(payload);
    case "ProjectState": return ProjectStateSchema.parse(payload);
    case "ShotIntent": return ShotIntentSchema.parse(payload);
    case "SceneInteractionState": return SceneInteractionStateSchema.parse(payload);
    default:
      throw new Error(`No Zod validator is registered for ${name} yet.`);
  }
}
