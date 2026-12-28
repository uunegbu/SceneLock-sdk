import json
from pathlib import Path

import pytest

from scenelock import validate_contract

FIXTURES = Path(__file__).parents[3] / "fixtures" / "contracts" / "v1"
CONTRACTS = [
    "AssetReference", "EntityBible", "WorldState", "SceneState",
    "SceneInteractionState", "ShotIntent", "ShotRequest", "ObservedState",
    "VisualEvidence", "ContinuityReport", "PromptCompilation",
    "StateTransition", "ProjectState", "ProjectBundle",
]


def fixture(contract: str, validity: str):
    filename = contract.replace("State", "-state")
    kebab = "".join(("-" + c.lower()) if c.isupper() else c for c in contract).lstrip("-")
    return json.loads((FIXTURES / f"{kebab}.{validity}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("contract", CONTRACTS)
def test_all_valid_contract_fixtures_are_accepted(contract: str):
    result = validate_contract(contract, fixture(contract, "valid"))
    assert isinstance(result.root, dict)


@pytest.mark.parametrize("contract", CONTRACTS)
def test_all_invalid_contract_fixtures_are_rejected(contract: str):
    with pytest.raises(ValueError, match=f"Invalid {contract}"):
        validate_contract(contract, fixture(contract, "invalid"))
