# M6: Continuity Pipeline

**Milestone:** M6
**Status:** Implemented on feature branch; validation and review in progress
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

The SDK validates and persists these records, then evaluates them deterministically. A caller can provide observations from a human review, a local CV model, or a future multimodal adapter. M6 does **not** decode video, detect people, track faces, or infer positions by itself. It does not claim that a generated video has been visually verified unless an observer supplies those observations.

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
- The observer implementation is deliberately pluggable; a production CV/vision adapter remains a separate integration.
