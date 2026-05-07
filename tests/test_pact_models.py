import json
from pathlib import Path

import pytest

from pytest_resttest.test_types.pact.models import PactContract, PactProviderState

PACTS_DIR = Path(__file__).parent / "pacts"


def test_load_v2_contract() -> None:
    data = json.loads((PACTS_DIR / "v2_sample.json").read_text())
    contract = PactContract.model_validate(data)
    assert contract.consumer.name == "Consumer"
    assert contract.provider.name == "Provider"
    assert len(contract.interactions) == 1
    assert contract.interactions[0].description == "get user by id"
    assert contract.interactions[0].request.method == "GET"
    assert contract.interactions[0].request.path == "/users/1"
    assert contract.interactions[0].response.status == 200


def test_load_v3_contract() -> None:
    data = json.loads((PACTS_DIR / "v3_sample.json").read_text())
    contract = PactContract.model_validate(data)
    assert len(contract.interactions) == 1
    assert contract.interactions[0].providerStates[0].name == "users exist"
    assert contract.interactions[0].providerStates[0].params == {"count": 2}


def test_get_provider_states_v2() -> None:
    data = json.loads((PACTS_DIR / "v2_sample.json").read_text())
    contract = PactContract.model_validate(data)
    states = contract.interactions[0].get_provider_states()
    assert len(states) == 1
    assert states[0].name == "user with id 1 exists"
    assert states[0].params == {}


def test_get_provider_states_v3() -> None:
    data = json.loads((PACTS_DIR / "v3_sample.json").read_text())
    contract = PactContract.model_validate(data)
    states = contract.interactions[0].get_provider_states()
    assert len(states) == 1
    assert states[0].name == "users exist"
    assert states[0].params == {"count": 2}


def test_get_provider_states_empty() -> None:
    from pytest_resttest.test_types.pact.models import PactInteraction, PactRequest, PactResponse

    interaction = PactInteraction(
        description="no state",
        request=PactRequest(method="GET", path="/"),
        response=PactResponse(status=200),
    )
    assert interaction.get_provider_states() == []
