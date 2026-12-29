# Provider integrations

SceneLock is not a video generator. It provides project context, provider adapters and continuity workflows around external generation services.

The SDK includes Python and TypeScript adapters for:

- fal.ai queue-based video generation.
- Kling.
- BytePlus ModelArk Seedance.
- Alibaba Cloud Model Studio Wan.

Veo can also remain part of your workflow: generate with Veo externally, then import the resulting clips into a SceneLock project for continuity tracking. This repository does not currently ship a native Veo adapter. Provider APIs, models, endpoints, supported controls, limits and pricing can change. Check the adapter's current capability information and the provider's documentation before production use.

## Bring your own key

Provider credentials belong to the application or operator. SceneLock does not provide provider credits or a hosted credential vault in this public repository.

Common credential names used by the adapters include:

| Provider | Credential/configuration |
|---|---|
| fal.ai | `FAL_KEY` |
| Kling | `KLING_API_KEY` |
| Seedance / ModelArk | `ARK_API_KEY` |
| Wan / Model Studio | `DASHSCOPE_API_KEY` and `WAN_WORKSPACE_ID` |

Supply credentials through the adapter constructor or a protected environment variable, according to the adapter's API. Never commit keys, place them in project JSON, include them in prompts, or print them in logs.

## Basic flow

1. Create a SceneLock project and define the intended shot.
2. Select a provider adapter supported by your application.
3. Submit a validated generation request.
4. Poll the returned job until it reaches a terminal state.
5. Import the resulting media into the local project.
6. Record observations and evaluate continuity against the approved scene state.

The provider creates the video. SceneLock records context and coordinates the workflow.

## Remote reference assets

Provider endpoints may require reference assets to be reachable over HTTPS. Local `scenelock://` asset URIs are not automatically uploaded or converted into public URLs. Your application must explicitly provide a supported remote reference URL and must control its access and expiry.

## Retries and errors

Provider adapters normalize submission and polling results and surface provider errors. Applications should handle timeouts, retryable responses, cancellation and terminal job failures. Avoid retrying non-idempotent requests blindly. Record provider job IDs, but do not store raw credentials with them.

## Hosted products are separate

A customer can build a private orchestration service around the public SDK and connect their own provider credentials. Hosted multi-tenant account management, encrypted BYOK vaults, hosted workers, billing and SceneLock Studio are not included in this repository.
