import json
from pathlib import Path

import pytest

from scenelock import validate_contract

FIXTURES = Path(__file__).parents[3] / "fixtures" / "contracts" / "v1"


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_valid_project_state_is_accepted():
    result = validate_contract("ProjectState", fixture("project-state.valid.json"))
    assert result.root["name"] == "Demo project"


def test_project_state_without_name_is_rejected():
    with pytest.raises(ValueError, match="Invalid ProjectState"):
        validate_contract("ProjectState", fixture("project-state.invalid.json"))


def test_valid_shot_intent_is_accepted():
    result = validate_contract("ShotIntent", fixture("shot-intent.valid.json"))
    assert result.root["action"] == "A character enters the room."


def test_scene_interaction_rejects_unknown_role():
    with pytest.raises(ValueError, match="Invalid SceneInteractionState"):
        validate_contract("SceneInteractionState", fixture("interaction-state.invalid.json"))
