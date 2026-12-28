"""Provider-neutral generation and editorial adapter contracts."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable


@dataclass(frozen=True)
class ProviderCapabilities:
    text_to_video: bool = False
    image_to_video: bool = False
    video_to_video: bool = False
    reference_images: bool = False
    reference_video: bool = False
    audio_input: bool = False
    max_duration_seconds: float | None = None
    supported_models: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class GenerationRequest:
    prompt: str
    model: str | None = None
    reference_assets: tuple[dict[str, Any], ...] = ()
    options: dict[str, Any] = field(default_factory=dict)
    def __post_init__(self) -> None:
        if not self.prompt.strip():
            raise ValueError("GenerationRequest.prompt must not be empty")
        if self.model and self.model.strip() != self.model:
            raise ValueError("model must not contain surrounding whitespace")

@dataclass(frozen=True)
class GenerationResult:
    job_id: str
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    output_assets: tuple[dict[str, Any], ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

@runtime_checkable
class GenerationProvider(Protocol):
    provider_id: str
    display_name: str
    capabilities: ProviderCapabilities
    async def generate(self, request: GenerationRequest) -> GenerationResult: ...

@dataclass(frozen=True)
class EditorCapabilities:
    import_media: bool = True
    create_sequences: bool = False
    place_clips: bool = False
    export_timeline: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

@runtime_checkable
class EditorialAdapter(Protocol):
    editor_id: str
    display_name: str
    capabilities: EditorCapabilities
    async def import_media(self, asset: dict[str, Any]) -> str: ...
    async def create_sequence(self, options: dict[str, Any]) -> str: ...
    async def place_clip(
        self, sequence_id: str, asset_id: str, track: int, start_seconds: float,
        duration_seconds: float,
    ) -> None: ...
    async def export_timeline(self, project_path: str, destination: str) -> str: ...

class ProviderRegistry:
    """In-memory adapter registry; credentials are never persisted."""
    def __init__(self) -> None:
        self._providers: dict[str, GenerationProvider] = {}
    def register(self, provider: GenerationProvider) -> None:
        key = provider.provider_id.strip().lower()
        if not key or key != provider.provider_id:
            raise ValueError("provider_id must be a non-empty lowercase identifier")
        if key in self._providers:
            raise ValueError(f"Provider already registered: {key}")
        self._providers[key] = provider
    def get(self, provider_id: str) -> GenerationProvider:
        try:
            return self._providers[provider_id]
        except KeyError as exc:
            raise KeyError(f"Unknown provider: {provider_id}") from exc
    def list(self) -> tuple[GenerationProvider, ...]:
        return tuple(self._providers[key] for key in sorted(self._providers))