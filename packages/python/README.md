# SceneLock Python SDK

The Python SDK provides local project management, shared contract validation, provider adapters, media handling, continuity analysis and multimodal tracking. It does not require a SceneLock Cloud account.

## Install

From the repository root:

```bash
python -m pip install -e "packages/python[dev]"
```

Python 3.10 or later is required. Optional extras:

- `vision`: OpenCV-based vision support.
- `vision-yolo`: Ultralytics person tracking integration.

Model weights and system transport dependencies are provisioned separately.

## Create a project

```python
from scenelock import create_project, open_project

project = create_project("./my-film", "My Film", "A local production workspace")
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

reopened = open_project("./my-film")
print(reopened.list_entities())
```

## Local media

```python
from scenelock import MediaLibrary

media = MediaLibrary("./my-film")
asset = media.import_file("./references/market.png")
print(asset["uri"], media.resolve_uri(asset["uri"]))
```

Imported files are stored by SHA-256 content hash under `.scenelock/assets`.

## Project portability

```python
from scenelock import export_project_bundle, import_project_bundle

bundle = export_project_bundle(project, "./exports/my-film.scenelock")
restored = import_project_bundle(bundle, "./restored/my-film")
```

Bundles preserve project records and continuity history. Local media is included by default and checksum-verified. Use `include_assets=False` for metadata-only exports. See [Project portability](../../docs/project-portability.md).

## Provider adapters and BYOK

The SDK includes adapters for fal.ai, Kling, BytePlus ModelArk Seedance and Alibaba Cloud Model Studio Wan. You supply your own provider credentials. Common environment variable names are `FAL_KEY`, `KLING_API_KEY`, `ARK_API_KEY`, `DASHSCOPE_API_KEY` and `WAN_WORKSPACE_ID`. Never put secrets in project files, logs or bundles.

See [Provider integrations](../../docs/provider-integrations.md).

## Continuity and live streams

The SDK includes `ContinuityPipeline`, frame analysis interfaces, tracking, motion-aware tracking, identity gallery, calibrated gaze, active-speaker alignment, multimodal fusion and asynchronous streaming primitives.

The application supplies camera transports, credentials and any optional model files. GStreamer, PyGObject and protocol plugins are optional system dependencies. The SDK does not automatically open a camera or upload footage.

See [Live continuity](../../docs/live-continuity.md) and the [M6.5-H7 acceptance guide](../../docs/development/m6.5-h7-production-acceptance.md).

## Public contracts

JSON Schema Draft 2020-12 is the wire-format authority. Use `validate_contract(name, payload)` to validate a public payload. Python and TypeScript share the same fixtures.

## Limitations

The Python package does not include hosted account management, hosted inference, a BYOK vault, billing, a full editor or the commercial SceneLock Cloud/Studio applications.
