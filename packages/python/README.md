# SceneLock Python contracts

This package exposes the public v1 contract validator. JSON Schema Draft 2020-12 is the wire-format authority. Pydantic v2 provides typed Python payload containers; the canonical JSON Schema validator enforces the full contract, including formats and nested references.

## Development

```bash
python -m pip install -e ".[dev]"
pytest
```

No cloud account, database, provider key, or hosted service is required.
