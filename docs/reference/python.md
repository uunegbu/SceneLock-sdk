# Python API reference

Install from the repository:

```bash
python -m pip install -e "packages/python"
```

## Project management

```python
from scenelock import create_project, open_project, list_projects

project = create_project("./my-film", "My Film")
project = open_project("./my-film")
projects = list_projects("./productions")
```

The `Project` object manages entities, scenes, shots, World State snapshots, State Transitions and prompt compilations. See the method docstrings in `packages/python/src/scenelock/project.py`.

## Contracts

```python
from scenelock import validate_contract

validate_contract("ProjectState", project.get_project())
```

JSON Schema Draft 2020-12 in `contracts/v1` is the wire-format authority.

## Media

```python
from scenelock import MediaLibrary

media = MediaLibrary("./my-film")
asset = media.import_file("./references/market.png")
local_path = media.resolve_uri(asset["uri"])
```

Assets are stored by content hash in the project directory.

## Portability

```python
from scenelock import export_project_bundle, import_project_bundle

bundle = export_project_bundle(project, "./exports/my-film.scenelock")
restored = import_project_bundle(bundle, "./restored/my-film")
```

See [Project portability](../project-portability.md) for bundle contents, metadata-only exports and integrity rules.

## Continuity and providers

Public exports include `ContinuityPipeline`, `ObservationProvider`, `ProviderRegistry`, `FalQueueVideoProvider`, `KlingVideoProvider`, `SeedanceVideoProvider`, `WanVideoProvider`, `FrameAnalyzer`, `OpenAICompatibleFrameAnalyzer`, `OpenCVVisionProvider`, streaming primitives, tracking, gaze and audio alignment components.

Optional dependencies and local model requirements vary by backend. Do not assume model weights or system transport plugins are installed by the base package. See [Provider integrations](../provider-integrations.md) and [Live continuity](../live-continuity.md).
