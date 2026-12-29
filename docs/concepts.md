# Core concepts

SceneLock models what the filmmaker intends and keeps it separate from what the footage appears to contain.

## Project

A project is the local workspace for a production. It stores project metadata, entities, scenes, shots, World State snapshots, prompt compilations, continuity evidence and imported media references.

## Entity Bible

An Entity Bible record describes a character, location or prop. A character's identity is separate from changeable details such as outfit. This makes it possible to track the same character through wardrobe or scene changes without treating every visual change as a new identity.

## World State

World State is the approved or draft description of the story world at a point in the production. It can include entity state, outfit, location and other scene facts.

Approved snapshots are immutable. A proposed change is represented as a State Transition and must be explicitly approved before it becomes current.

## Scene and Shot Intent

A scene groups related shots. Shot Intent describes what the filmmaker wants a shot to show, including action, dialogue, blocking, gaze and camera direction.

Original prompts and dialogue remain traceable. Compilation can add relevant project context, but must not silently invent dialogue or change the filmmaker's instructions.

## Observed State and evidence

Observed State records what an observer detects in imported or generated footage. Visual Evidence can point to supporting frames or assets. Confidence and evaluator version should remain available to downstream review.

An observation is not proof and is not permission to change canonical state. A discrepancy becomes a Continuity Report and may require a retry or human review.

## Continuity Report

A report compares the observed shot with the approved scene and shot intent. It records scores, violations, evidence and a decision. A high aggregate score does not override a critical hard-gate violation.

## Project Bundle

A Project Bundle is a portable, versioned representation of the production data. It can include local content-addressed media. It does not contain provider credentials, model weights, transient stream buffers or hosted account data.

## Intentional creative changes

Continuity does not mean every shot must look identical. A creator may intentionally change wardrobe, blocking, lighting, location or camera axis. Record that intent explicitly so the system can distinguish a planned change from accidental drift.
