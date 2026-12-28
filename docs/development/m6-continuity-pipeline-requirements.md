# M6: Continuity Pipeline

**Milestone:** M6
**Status:** Complete and merged to `develop`
**Target:** `develop`

## Goal

Turn the canonical project model into a repeatable local continuity workflow. M6 keeps the creator's approved scene population and staging separate from what an observer detects in generated or imported footage. Observations create evidence and reports; they never silently rewrite canonical state.

## Market-scene acceptance case

Maya is speaking with John in a busy market. The approved first establishing shot registers Maya, John, the seller, buyers, and any other relevant people/props. Each registered entity receives a persistent spatial anchor. Register people/extras as participants and relevant props as observer-role entities in the establishing shot's interaction state.

M6 must ensure:

- A reverse angle or close-up cannot delete or replace background people in the scene registry.
- People outside the current frame remain in the immutable scene baseline. They are not treated as missing merely because a shot is framed tightly.
- If an entity is expected in the current shot (`ShotRequest.entity_ids`), its absence is a continuity violation.
- When a background person or prop reappears, identity, outfit/prop state, and spatial anchor are checked against the approved baseline.
- Displacement beyond the configured tolerance, duplicates, unexpected people, and identity substitutions are reported.
- Intentional movement is permitted only when a new approved WorldState explicitly records the new `state.world_position`.
- A camera-side change across the established axis requires `intentional_axis_crossing=true` in the observed interaction state.
- Scene location, environment, time of day, weather, and lighting are compared when supplied by the observer.
- Observed state and frame evidence are traceable to the exact imported video asset.

## Additional continuity dimensions

- **Scene population:** missing, duplicated, unregistered, or unexpected characters/extras/props.
- **Identity and appearance:** normalized identity/appearance match flags from the observer.
- **Wardrobe and props:** outfit IDs and prop-state match flags.
- **Spatial staging:** persistent x/y/z anchors and configurable position tolerance.
- **Camera grammar:** axis side and explicitly intentional axis crossings.
- **Environment:** location, time of day, weather, lighting, and environment metadata.
- **Performance intent:** normalized gaze, dialogue, and action match flags where the observer can provide them.
- **Confidence:** low-confidence observations are sent for review rather than treated as proof.

## Public API

Python and TypeScript expose equivalent `ContinuityPipeline` APIs:

- `create_baseline(scene_id, establishing_shot_id, interaction_state, approved_by)`
- `get_baseline(scene_id)`, `list_baselines()`
- `record_observed_state(observed_state)`
- `get_observed_state(id)`, `list_observed_states(shot_id?)`
- `evaluate(shot_id, observed_state_id, options?)`
- `get_report(id)`, `list_reports(shot_id?)`
- `inspect(shot_id, observation_provider)`

A baseline requires an approved WorldState, all establishing-shot entities, unique participants, and a spatial anchor for every registered participant. Baselines, observations, and reports are immutable records.

## Observer boundary and honest limitations

`ObservationProvider` is an adapter boundary, not a built-in computer-vision model. It receives the shot and imported asset and returns:

- A canonical `ObservedState` with entity observations, confidence, optional positions, scene state, and evaluator version.
- Optional `VisualEvidence[]` with source asset ID, frame timestamp, description, confidence, and evaluator version.

The SDK validates and persists these records, then evaluates them deterministically. The optional OpenCV frame sampler can decode local video and pass sampled frames to a configured analyzer. It does not itself detect people, track faces, infer positions, or classify expressions. A caller can provide observations from a human review or a model-backed adapter. SceneLock does not claim that a generated video has been visually verified unless an observer supplies those observations.

The current evaluator consumes normalized observer flags such as `identity_match`, `appearance_match`, `prop_state_match`, `gaze_match`, `dialogue_match`, and `action_match`. These flags are not invented by the SDK. Unsupported dimensions remain unverified and should be routed to review.

## Decisions and hard gates

- Missing expected entities, duplicate/unexpected entities, spatial drift, identity mismatch, outfit mismatch, prop-state mismatch, unapproved camera-axis crossing, and scene-environment drift are default hard gates.
- Hard-gate violations produce `fail`.
- Other detected differences or incomplete observations produce `review`.
- A clean report above the shot's minimum score produces `pass`.
- Reports retain the expected WorldState, observed-state ID, imported source asset, scores, violations, evaluator version, and supplied frame evidence.

Shot coverage is explicit: include entities expected to be visible in that shot's `entity_ids`. The scene baseline still retains every registered participant, including people temporarily outside the frame. This avoids treating a legitimate close-up as disappearance while still detecting drift when an extra reappears.

## Storage

```text
.scenelock/
  continuity/
    baselines/{scene_id}.json
    reports/{report_id}.json
  observed-states/{observed_state_id}.json
```

The baseline contract is additive to the shared v1 schema bundle. Existing M1-M5 contract payloads remain unchanged.

## Acceptance and validation

- Python and TypeScript create and validate equivalent baselines, observations, and reports.
- Market-scene tests cover the full crowd, off-camera retention, missing extras, duplicate entities, displaced extras, and immutable baselines.
- Additional tests cover camera-axis crossing, scene environment drift, evidence source matching, observer adapters, and report persistence.
- No provider credentials, network calls, external LLM calls, or hosted services are required.
- The observer implementation is deliberately pluggable. A model-backed visual analyzer is now available through the Python SDK; identity-reference, pose, expression, and blocking observations are confidence-scored and evidence-linked. Audio/vocal-delivery analysis and calibrated world-coordinate tracking remain separate observer integrations.


## M6 extension: performance continuity and local vision

### Filmmaker-authored performance intent

ShotIntent supports `entity_performance` entries keyed by character/entity ID:
- `emotional_intent`: the filmmaker's narrative direction (for example, `angry`).
- `facial_expression`: an explicitly required visible expression (for example, `angry`).
- `forbidden_expressions`: expressions that must not appear (for example, `smiling`, `laughing`).
- `vocal_delivery`: an explicitly required delivery (for example, `shouting`, `whispering`).

These are filmmaker-authored constraints. SceneLock does not translate an emotion label into facial-expression rules, infer an emotion from a smile, or rewrite the prompt. If a filmmaker wants "angry and not smiling", the contract must say so, such as `emotional_intent: "angry"` and `forbidden_expressions: ["smiling", "laughing"]`, or `facial_expression: "angry"`.

Both prompt compilers preserve these constraints as explicit prompt instructions with provenance. Entity references are validated and protected from accidental deletion. Observed frame adapters can return `observed_facial_expression`, `observed_vocal_delivery`, and `blocking_match` in each entity observation's attributes. A mismatch against an explicit requirement is reported; missing evidence is unverified and routed to review. Blocking discrepancies are reported, never repaired automatically.

### Vision adapter

The Python SDK includes an optional OpenCV-based video frame sampler (`scenelock-sdk[vision]`) and an `OpenCVVisionProvider` adapter. It samples frames from the exact imported asset and delegates per-frame detection to an injected `FrameAnalyzer`, then delegates aggregation to a supplied state builder. This keeps model-specific face, person, pose, expression, lip-sync, and audio analysis outside the core evaluator.

**Important limitation:** OpenCV frame sampling is implemented, but no pretrained facial-expression, sentiment, identity-recognition, or body-pose model is bundled. SceneLock does not claim to detect anger or sentiment from pixels by itself. A configured analyzer must provide normalized labels, confidence, timestamps, and evidence. Sentiment/emotional intent remains a creative instruction, not an objective fact inferred by the SDK.

### Non-assumption rule

Canonical intent, observed evidence, and continuity decisions remain separate. The evaluator only compares fields the filmmaker explicitly authored. It must not infer missing blocking, expressions, dialogue delivery, emotional intent, character movement, or scene changes. Missing evidence produces an unverified/review result, not an invented observation or a silent pass.


## Live-action production use

M6 is applicable to live-action footage as well as generated clips. A continuity supervisor can register the approved scene and blocking, import each take or dailies clip, run the configured visual observer, and review timestamped discrepancies before approving a take. The current workflow is post-take or DIT/dailies review, not a direct live camera feed. Human continuity personnel retain final authority.
