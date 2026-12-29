# Getting started

This guide installs the SDK from the source repository. Registry publishing is a separate release step and is not implied by a successful local build.

## Requirements

- Python 3.10 or later for the Python package.
- Node.js 20 or later and npm for the TypeScript package.
- Git.
- Optional local vision dependencies only when you use the related vision backend.
- Provider accounts and API keys only when you call a provider adapter.

## Get the repository

```bash
git clone https://github.com/uunegbu/SceneLock-sdk.git
cd SceneLock-sdk
git checkout develop
```

## Python

Install the package and development tools:

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e "packages/python[dev]"
```

Create a project:

```python
from scenelock import create_project, open_project

project = create_project("./my-film", "My Film", "A local production workspace")
print(project.get_project())

reopened = open_project("./my-film")
print(reopened.list_entities())
```

Optional dependencies are separate from the base package. Install `packages/python[vision]` for the OpenCV-based vision support or `packages/python[vision-yolo]` for the Ultralytics tracker integration. These extras do not download model weights for you.

## TypeScript

```bash
cd packages/typescript
npm ci
npm run build
npm test
```

A local project can then be created from a Node.js application:

```ts
import { createProject, openProject } from "@scenelock/contracts";

const project = await createProject("./my-film", "My Film", "A local production workspace");
console.log(await project.getProject());

const reopened = await openProject("./my-film");
console.log(await reopened.listEntities());
```

The TypeScript package is currently named `@scenelock/contracts` in package metadata. Install it from the local package directory while working from this repository. Do not assume a public npm release exists until a release is announced.

## Project folder

Both SDKs use the same local project layout:

```text
my-film/
  .scenelock/
    project.json
    entities/
    scenes/
    shots/
    world-states/
    prompt-compilations/
    state-transitions/
    continuity/
    observed-states/
    assets/
```

The JSON contracts are the shared wire format. Python and TypeScript use the same contract schemas and fixtures.

## Next steps

Read [Core concepts](concepts.md), then [Project portability](project-portability.md) to learn how to move a project between machines.
