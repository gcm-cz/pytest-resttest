import json
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, override

from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.base import BaseTest


class NonExpandableTest(BaseTest):
    """Stub test that is not expandable."""

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        pass


def test_base_test_expand_returns_none() -> None:
    t = NonExpandableTest(name="t")
    assert t.expand(Path()) is None


PACTS_DIR = Path(__file__).parent / "pacts"


def test_expand_v2_contract_yields_one_item(tmp_path: Path) -> None:
    from pytest_resttest.test_types.pact.contract import PactContractsTest, PactInteractionTest
    from pytest_resttest.test_types.pact.models import PactContractsParams

    (tmp_path / "pacts").mkdir()
    (tmp_path / "pacts" / "v2.json").write_text((PACTS_DIR / "v2_sample.json").read_text())

    test = PactContractsTest(
        name="Verify Contracts",
        pact_contracts=PactContractsParams(contracts="pacts/v2.json"),
    )
    expanded = test.expand(tmp_path)
    assert expanded is not None
    assert len(expanded) == 1
    item = expanded[0]
    assert isinstance(item, PactInteractionTest)
    assert item.method == "GET"
    assert item.endpoint == "/users/1"
    assert "Consumer" in item.name
    assert "Provider" in item.name
    assert "get user by id" in item.name


def test_expand_glob_pattern(tmp_path: Path) -> None:
    from pytest_resttest.test_types.pact.contract import PactContractsTest
    from pytest_resttest.test_types.pact.models import PactContractsParams

    (tmp_path / "pacts").mkdir()
    for name in ("a.json", "b.json"):
        (tmp_path / "pacts" / name).write_text((PACTS_DIR / "v2_sample.json").read_text())

    test = PactContractsTest(
        name="Verify Contracts",
        pact_contracts=PactContractsParams(contracts="pacts/*.json"),
    )
    expanded = test.expand(tmp_path)
    assert expanded is not None
    assert len(expanded) == 2


def test_expand_passes_overrides_to_interactions(tmp_path: Path) -> None:
    from pytest_resttest.test_types.pact.contract import PactContractsTest, PactInteractionTest
    from pytest_resttest.test_types.pact.models import PactContractsParams

    (tmp_path / "pacts").mkdir()
    (tmp_path / "pacts" / "v2.json").write_text((PACTS_DIR / "v2_sample.json").read_text())

    test = PactContractsTest(
        name="Verify",
        pact_contracts=PactContractsParams(
            contracts="pacts/*.json",
            headers={"Authorization": "Bearer {{ storedResult.token }}"},
            partial=False,
        ),
    )
    expanded = test.expand(tmp_path)
    assert expanded is not None
    item = expanded[0]
    assert isinstance(item, PactInteractionTest)
    assert item.partial is False
    assert item.headers == {"Authorization": "Bearer {{ storedResult.token }}"}


def test_expand_empty_glob_returns_empty_list(tmp_path: Path) -> None:
    from pytest_resttest.test_types.pact.contract import PactContractsTest
    from pytest_resttest.test_types.pact.models import PactContractsParams

    test = PactContractsTest(
        name="Verify",
        pact_contracts=PactContractsParams(contracts="pacts/*.json"),
    )
    expanded = test.expand(tmp_path)
    assert expanded == []


def test_expand_with_interaction_query_in_endpoint(tmp_path: Path) -> None:
    """Interaction query params are encoded into the endpoint URL."""
    from pytest_resttest.test_types.pact.contract import PactContractsTest, PactInteractionTest
    from pytest_resttest.test_types.pact.models import PactContractsParams

    contract = {
        "consumer": {"name": "C"},
        "provider": {"name": "P"},
        "interactions": [
            {
                "description": "search",
                "request": {"method": "GET", "path": "/search", "query": {"q": ["test"], "page": ["1"]}},
                "response": {"status": 200},
            }
        ],
        "metadata": {"pactSpecification": {"version": "2.0.0"}},
    }
    (tmp_path / "c.json").write_text(json.dumps(contract))

    test = PactContractsTest(
        name="Verify",
        pact_contracts=PactContractsParams(contracts="*.json"),
    )
    expanded = test.expand(tmp_path)
    item = expanded[0]
    assert isinstance(item, PactInteractionTest)
    assert "q=test" in item.endpoint or item.interaction.request.query == {"q": ["test"], "page": ["1"]}
