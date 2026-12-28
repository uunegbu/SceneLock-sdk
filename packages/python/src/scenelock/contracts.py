"""Pydantic v2 payloads backed by canonical JSON Schema contracts."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from jsonschema import Draft202012Validator, FormatChecker
from pydantic import BaseModel, ConfigDict, Field, RootModel, ValidationError

_CONTRACTS = Path(__file__).resolve().parents[5] / "contracts" / "v1"


class ContractPayload(RootModel[dict[str, Any]]):
    """A JSON object that has passed a named SceneLock wire contract."""

    model_config = ConfigDict(strict=True)


@lru_cache(maxsize=None)
def _validator(contract: str) -> Draft202012Validator:
    allowed = {
        "AssetReference", "EntityBible", "WorldState", "SceneState",
        "SceneInteractionState", "ShotIntent", "ShotRequest",
        "ObservedState", "VisualEvidence", "ContinuityReport",
        "PromptCompilation", "StateTransition", "ProjectState", "ProjectBundle",
    }
    if contract not in allowed:
        raise ValueError(f"Unknown SceneLock contract: {contract}")
    path = _CONTRACTS / f"{contract}.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    # Resolve local shared-schema references from the checked-in contract directory.
    shared = json.loads((_CONTRACTS / "shared.schema.json").read_text(encoding="utf-8"))
    schema["$defs"] = shared["$defs"]
    schema["allOf"][0]["$ref"] = "#/$defs/" + contract
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def validate_contract(contract: str, payload: dict[str, Any]) -> ContractPayload:
    """Validate a payload against its canonical v1 schema and return a Pydantic root model."""

    if not isinstance(payload, dict):
        raise TypeError("SceneLock contract payloads must be JSON objects")
    validator = _validator(contract)
    errors = sorted(validator.iter_errors(payload), key=lambda error: list(error.path))
    if errors:
        details = "; ".join(
            f"{'.'.join(map(str, error.path)) or '<root>'}: {error.message}"
            for error in errors
        )
        raise ValueError(f"Invalid {contract} payload: {details}")
    return ContractPayload.model_validate(payload)


class ProjectStateModel(BaseModel):
    """Typed Pydantic convenience model for project state."""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str
    name: str = Field(min_length=1)
    schema_version: Literal["1.0.0"]
    created_at: str
    updated_at: str
    entity_ids: list[str]
    scene_ids: list[str]
    current_world_state_id: str


class ShotIntentModel(BaseModel):
    """Typed Pydantic convenience model for a shot's explicit creative intent."""

    model_config = ConfigDict(extra="forbid", strict=True)

    action: str = Field(min_length=1)
    dialogue: list[dict[str, Any]] = Field(default_factory=list)
    blocking: list[dict[str, Any]] = Field(default_factory=list)
    camera: dict[str, Any] = Field(default_factory=dict)
    gaze: list[dict[str, Any]] = Field(default_factory=list)
    intentional_changes: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
