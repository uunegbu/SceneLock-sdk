# SceneLock SDK

**Stateful visual continuity for multi-shot video production.**

SceneLock helps production teams keep characters, outfits, props, locations, blocking and scene state consistent across shots and takes. It works alongside video tools such as Veo, Seedance, Kling and Wan, and editorial tools such as Adobe Premiere Pro. It does not replace them or generate video itself.

SceneLock is continuity infrastructure around your existing production workflow.

## What it helps you do

- Keep a structured record of characters, locations and props.
- Separate a character's identity from changeable details such as wardrobe.
- Record approved scene state and shot intent.
- Compile provider-ready prompts while preserving the original creative instructions.
- Submit generation jobs through supported provider adapters using your own API keys.
- Import generated or live-action media and inspect it for continuity.
- Track people, movement, gaze and audio/video speaker alignment.
- Compare observed footage with the intended state and produce reviewable continuity reports.
- Export a portable project bundle and restore it on another machine.
- Move approved local media and shot timelines into Premiere Pro.

## How SceneLock fits your workflow

1. Build your project and Entity Bible.
2. Define scenes, approved World State and shot intent.
3. Generate with Veo, Seedance, Kling, Wan or another supported workflow.
4. Import the resulting media or submit it through a provider adapter.
5. Inspect the footage and compare observed state with the approved intent.
6. Review discrepancies, then decide whether to accept, retry or approve a state change.
7. Continue editing in Premiere Pro or your preferred editor.

The generator makes the video. SceneLock keeps track of what should remain consistent.

## Public SDK boundary

This repository contains the open-source, MIT-licensed SDK. It is designed to work locally and does not require a SceneLock Cloud account.

Included:
- Python and TypeScript SDKs.
- Shared JSON Schema contracts and cross-language fixtures.
- Local project, entity, scene, shot and World State management.
- Provider adapters for fal.ai, Kling, BytePlus ModelArk Seedance and Alibaba Cloud Model Studio Wan.
- Local media library and continuity workflows.
- Model-backed visual observation interfaces, streaming and multimodal tracking components.
- Adobe Premiere Pro UXP integration.
- Portable project bundle export/import.
- Documentation, tests and examples.

Not included:
- Hosted multi-tenant accounts or administration.
- A hosted BYOK credential vault or billing system.
- Hosted GPU workers or hosted inference.
- A full video editor.
- A video-generation model.
- The commercial SceneLock Studio or SceneLock Cloud application.

Those hosted services belong in a separate private product layer. A customer can build their own orchestration layer around this SDK and connect their own provider credentials.

## BYOK and local-first

You provide the API keys for any external generation provider you use. Keys are supplied through protected environment variables or adapter configuration. The built-in adapters do not persist those credential values. Project bundles copy user-authored metadata and prompt text as-is, so keep secrets out of project data.

The SDK does not silently download model weights or upload footage. You provision optional model weights and transport dependencies locally. Your application controls camera access, retention, permissions and any remote asset transfer.

## Install from source

### Python

Requires Python 3.10 or later.

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -e "packages/python[dev]"
```

### TypeScript

Requires Node.js 20 or later.

```bash
cd packages/typescript
npm ci
npm run build
npm test
```

See [Getting started](docs/getting-started.md) for complete setup instructions.

## Quick example

### Python

```python
from scenelock import create_project, export_project_bundle, import_project_bundle, open_project

project = create_project("./my-film", "My Film", "A local production workspace")
print(project.get_project())

bundle = export_project_bundle(project, "./exports/my-film.scenelock")
restored = import_project_bundle(bundle, "./restored/my-film")
```

### TypeScript

```ts
import { createProject, exportProjectBundle, importProjectBundle } from "@scenelock/contracts";

const project = await createProject("./my-film", "My Film");
const bundle = await exportProjectBundle(project, "./exports/my-film.scenelock");
const restored = await importProjectBundle(bundle, "./restored/my-film");
```

## Documentation

Start at the [SceneLock SDK documentation index](docs/index.md).

- [Getting started](docs/getting-started.md)
- [Core concepts](docs/concepts.md)
- [Project portability](docs/project-portability.md)
- [Provider integrations and BYOK](docs/provider-integrations.md)
- [Live continuity and multimodal tracking](docs/live-continuity.md)
- [Premiere Pro integration](docs/premiere-pro.md)
- [Python API reference](docs/reference/python.md)
- [TypeScript API reference](docs/reference/typescript.md)
- [Troubleshooting](docs/troubleshooting.md)
- [M7 release-readiness checklist](docs/release-readiness.md)

## Current status

M1 through M6.5-H7 are implemented on `develop`. M6.5-H7 adds cross-language acceptance, recovery/privacy regression checks and a synthetic CPU performance gate. M7 is the current project portability and release-readiness milestone.

The H7 CPU benchmark is a regression baseline. It is not certification of NVIDIA GPU performance or real production camera feeds. Billable provider smoke tests and an in-Premiere host test require the relevant external accounts, hardware and customer-owned credentials.

The Python and TypeScript package metadata currently use version `0.1.0`. A stable `1.0.0` release will only be announced after the release checklist is complete and the maintainer approves the release.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request. Normal implementation work targets `develop`. Do not merge to `main` without explicit maintainer approval.

## License

SceneLock SDK is licensed under the [MIT License](LICENSE).

## Links

- Repository: https://github.com/uunegbu/SceneLock-sdk
- Issues: https://github.com/uunegbu/SceneLock-sdk/issues
