# M6: Production Integrations and Live-Action Continuity

**Status:** Implementation phase before M7
**Target:** develop

## Generation provider adapters

The Python and TypeScript SDKs now include concrete asynchronous adapters for four provider targets.

| Adapter | API route | Default model |
|---|---|---|
| fal.ai | fal queue API | Configurable model ID |
| Kling | Native Kling Open Platform | kling-3.0 |
| Seedance | ByteDance model through fal queue API | bytedance/seedance-2.6/text-to-video |
| Wan | Wan model through fal queue API | fal-ai/wan/v2.7/text-to-video |

Seedance is deliberately routed through fal because ByteDance's public Seedance API page currently lists fal as an API access partner. The adapter is still registered and used as its own provider ID, with its own model endpoint and tests. Wan uses its documented fal model endpoint. Kling uses Kling's native task API, not a generic gateway.

### Credentials

Set secrets in the environment or pass them to the adapter constructor. Never put provider credentials in SceneLock project JSON, media manifests, source code, or logs.

- FAL_KEY
- KLING_API_KEY

Python example:

```python
from scenelock import (
    FalQueueVideoProvider, KlingVideoProvider,
    SeedanceVideoProvider, WanVideoProvider,
    GenerationRequest, ProviderRegistry,
)

registry = ProviderRegistry()
registry.register(FalQueueVideoProvider(model_id="fal-ai/wan/v2.7/text-to-video"))
registry.register(KlingVideoProvider())
registry.register(SeedanceVideoProvider())
registry.register(WanVideoProvider())

provider = registry.get("seedance")
job = await provider.generate(GenerationRequest(
    prompt="A busy Lagos market, continuous background action, no camera jump.",
))
while job.status in {"queued", "running"}:
    job = await provider.poll(job)
```

The request returns a queued job; poll it to obtain normalized output assets. fal status/result URLs are taken from the submit response, not guessed. Kling task polling uses the task query endpoint. The SDK does not start billable generation requests during tests.

### Model-specific capability boundaries

Adapters declare capabilities from the configured endpoint rather than claiming every model supports every generation mode. Reference assets must be publicly reachable HTTPS URLs for these remote APIs. Local SceneLock URIs are not silently passed to a provider; upload/hosting of private assets is a separate controlled workflow.

## Model-backed visual continuity analyzer

The Python SDK now includes:

- OpenCV frame decoding and bounded frame sampling.
- OpenAI-compatible multimodal frame analysis via OpenAI or a compatible endpoint.
- Normalized per-character visible-expression, appearance, identity-reference, blocking and screen-position observations.
- Stable shot-local IDs for unregistered background people, so the evaluator can report extras not in the approved scene population.
- Frame-timestamped evidence linked to the exact imported source asset.
- Aggregation into canonical ObservedState records and deterministic continuity evaluation.

### Configuration

Set:

- SCENELOCK_VISION_API_KEY
- SCENELOCK_VISION_BASE_URL (defaults to https://api.openai.com/v1)
- SCENELOCK_VISION_MODEL (defaults to gpt-4.1-mini)

Install the optional local video decoder:

```bash
pip install -e ".[dev,vision]"
```

Example:

```python
from scenelock import (
    ContinuityPipeline, MediaLibrary, OpenAICompatibleFrameAnalyzer,
    OpenCVVisionProvider,
)

library = MediaLibrary(project_path)
entity_catalog = {item["id"]: item for item in project.list_entities()}
analyzer = OpenAICompatibleFrameAnalyzer(entity_catalog=entity_catalog)
observer = OpenCVVisionProvider(
    asset_resolver=lambda asset: library.resolve_uri(asset["uri"]),
    analyzer=analyzer,
    sample_interval_seconds=0.5,
    max_frames=600,
)
report = await ContinuityPipeline(project).inspect(shot_id, observer)
```

### Non-assumption and evidence rules

The model is instructed to describe observable evidence, not infer a person's sentiment, personality, or intent. Filmmaker-authored emotional intent remains canonical. SceneLock applies a deterministic contradiction rule for an explicitly angry character: a visible smile, grin, or laugh is reported as an emotional-expression conflict unless the filmmaker changes the direction. Explicit forbidden expressions and required expressions are checked separately.

The model does not claim vocal delivery from silent image frames. If the shot requires shouting, whispering, or another vocal delivery, the report remains unverified until an audio/transcript observer supplies evidence. Missing evidence is not a pass.

The current visual analyzer can report screen positions, not calibrated world coordinates. It does not invent 3D positions or camera geometry. Spatial movement, exact blocking, lens/camera axis and identity ambiguities remain review items unless the observer can supply sufficiently grounded evidence. Human continuity supervisors retain final approval.

### Privacy and production use

Frames are sent to the configured vision endpoint for analysis. Use a provider approved by the production, secure the endpoint and API key, and obtain the required rights/consents for cast and production footage. A local OpenAI-compatible endpoint can be configured with SCENELOCK_VISION_BASE_URL where footage must remain on-premises.

For live-action production, SceneLock can inspect imported takes after each take or during DIT/dailies review. The current adapter is not a direct live camera feed or real-time on-set monitor. A camera/DIT ingest integration is a separate future workstream.

## Adobe Premiere Pro UXP panel

The first functional Premiere panel lives in `integrations/premiere-uxp/`.

Implemented actions:

1. Import selected local SceneLock media into the active Premiere project.
2. Create a sequence from imported media.
3. Insert a clip at a selected time and video track using Premiere's undoable transaction API.
4. Export the active sequence as OpenTimelineIO.

Target Premiere Pro 26.2+. Load the manifest through Adobe UXP Developer Tool. The panel currently uses locally selected files; it does not require a hosted SceneLock service. It inserts the first imported clip for the initial placement action and does not yet parse a complete SceneLock timeline/EDL. Premiere-host behavior must be verified in Premiere itself; CI validates source syntax and manifest shape only.

## Validation

- Python and TypeScript provider adapter tests use mocked HTTP responses. They never spend provider credits.
- Vision analyzer tests use a mocked model response and validate normalized evidence and explicit emotional-expression conflicts.
- CI checks Python tests, TypeScript tests/typecheck/build, and Premiere UXP manifest/JavaScript syntax.
- Live provider smoke tests and Premiere in-host tests require user-owned API credentials and an installed Premiere Pro environment; they are not run automatically and do not spend credits without explicit execution.
