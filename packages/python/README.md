# SceneLock Python SDK

The Python SDK provides canonical contract validation and local-first project/entity management. Project files are stored on the developer's machine. No SceneLock Cloud account, database, or provider credentials are required.

## Install for development

```bash
cd packages/python
python -m pip install -e ".[dev]"
pytest
```

## Create a project

```python
from scenelock import create_project, open_project, list_projects

project = create_project("./my-film", "My Film", "A local SceneLock project")
print(project.get_project())

# EntityBible data is validated against the canonical v1 schema.
character = project.create_entity({
    "name": "Mara",
    "entity_type": "character",
    "visual_traits": {
        "kind": "character",
        "description": "A woman with short dark hair."
    },
    "reference_assets": [],
    "outfits": [],
    "metadata": {}
})

print(project.get_entity(character["id"]))
project.update_entity(character["id"], {"name": "Mara Okafor"})

reopened = open_project("./my-film")
print([item["name"] for item in reopened.list_entities()])
print([item.get_project()["name"] for item in list_projects(".")])
```

## On-disk layout

```text
my-film/
  .scenelock/
    project.json
    entities/
      <entity-uuid>.json
    world-states/
      <world-state-uuid>.json
```

Writes use temporary files followed by atomic rename. Manifest-changing operations use an exclusive lock file with a bounded wait. A stale lock is never silently removed; check that no other process is writing before removing one manually.

## Public contract validation

JSON Schema Draft 2020-12 remains the wire-format authority. Use `validate_contract(name, payload)` to validate a v1 payload. Python and TypeScript share the same valid/invalid fixtures.

See [M2 project and entity management](../../docs/development/m2-project-entity-management.md) for scope and invariants.

## Provider adapters and media

`ProviderRegistry` registers application-supplied `GenerationProvider` adapters. The SDK does not ship live provider API integrations or store credentials. `MediaLibrary` imports local assets into a project and deduplicates them by SHA-256:

```python
from scenelock import MediaLibrary
media = MediaLibrary("./my-film")
asset = media.import_file("./references/market.png")
print(asset["uri"], media.resolve_uri(asset["uri"]))
```

See [M5 provider and media interfaces](../../docs/development/m5-provider-media-interfaces.md). Adobe Premiere Pro is planned as a separate UXP editorial integration.
## Continuity pipeline (M6)

Create an immutable scene baseline from an approved establishing shot, then record normalized observations and evaluate later shots:

```python
from scenelock import ContinuityPipeline, open_project
project = open_project("./my-film")
pipeline = ContinuityPipeline(project)
baseline = pipeline.create_baseline(scene_id, establishing_shot_id, interaction_state, approved_by="director")
observed = pipeline.record_observed_state(observed_state)
report = pipeline.evaluate(shot_id, observed["id"])
```

A caller-supplied `ObservationProvider` can automate observation. M6 does not include a built-in video detector; the observer must supply normalized ObservedState and optional frame evidence. See [M6 implementation requirements and limitations](../../docs/development/m6-continuity-pipeline-requirements.md).

## Optional real-time streaming foundation (M6.5-H1)

The SDK exposes transport-neutral asynchronous stream interfaces, bounded PTS jitter buffering, audio/video packet synchronization, reconnect supervision, and an adaptive bounded frame router:

```python
from scenelock.streaming import (
    AVSynchronizer, AdaptiveFrameRouter, StreamConfig,
    StreamIngestor, StreamProtocol,
)

config = StreamConfig(
    stream_id="camera-01",
    uri="rtsp://camera.example/live",
    protocol=StreamProtocol.RTSP,
)
router = AdaptiveFrameRouter(maxsize=90, video_stride=1)
sync = AVSynchronizer(tolerance_ms=50)
```

A transport-specific StreamSource is supplied by the application. The optional GStreamer bridge is available from scenelock.streaming.gstreamer and requires GStreamer, PyGObject and the appropriate system plugins. WebRTC signaling and camera credentials remain host-application responsibilities. No camera stream is opened automatically and no footage is uploaded by the SDK.

See [M6.5-H1 streaming foundation](../../docs/development/m6.5-h1-streaming.md) for transport boundaries, overload behaviour and validation.
