from pathlib import Path

import pytest
from scenelock import (
    GenerationRequest,
    MediaLibrary,
    ProviderCapabilities,
    ProviderRegistry,
    create_project,
)


class FakeProvider:
    provider_id = "fake"
    display_name = "Fake"
    capabilities = ProviderCapabilities(text_to_video=True)
    async def generate(self, request):
        raise NotImplementedError

def test_registry():
    registry, provider = ProviderRegistry(), FakeProvider()
    registry.register(provider)
    assert registry.get("fake") is provider
    assert registry.list() == (provider,)
    with pytest.raises(ValueError): registry.register(provider)
    with pytest.raises(KeyError): registry.get("missing")

def test_request_requires_prompt():
    with pytest.raises(ValueError): GenerationRequest(" ")

def test_media_import_deduplicates_and_resolves(tmp_path: Path):
    root = tmp_path / "film"
    create_project(root, "Film")
    source = tmp_path / "ref.png"
    source.write_bytes(b"sample")
    library = MediaLibrary(root)
    asset = library.import_file(source)
    assert library.import_file(source) == asset
    assert asset["kind"] == "image" and len(asset["sha256"]) == 64
    assert library.list_assets() == [asset]
    assert library.resolve_uri(asset["uri"]).read_bytes() == b"sample"

def test_media_rejects_mismatch_and_path_traversal(tmp_path: Path):
    root = tmp_path / "film"
    create_project(root, "Film")
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    library = MediaLibrary(root)
    with pytest.raises(ValueError): library.import_file(source, kind="image")
    with pytest.raises(ValueError): library.resolve_uri("scenelock://assets/../project.json")