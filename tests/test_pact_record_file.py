"""Unit tests for writing and merging recorded Pact contract files."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from pytest_resttest import Suite

from pytest_resttest.test_types.pact.models import PactContract, PactMeta, PactRequest, PactResponse
from pytest_resttest.test_types.pact.record import record_interaction

META = PactMeta(consumer="frontend", provider="warehouse-api")


def _request() -> PactRequest:
    return PactRequest(method="GET", path="/products/1")


def _response(body: object, rules: dict[str, object] | None = None) -> PactResponse:
    return PactResponse(status=200, body=body, matchingRules={"body": rules} if rules else None)


def test_creates_contract_file(tmp_path: Path) -> None:
    """Recording into a nonexistent path writes a complete, parseable contract."""
    target = tmp_path / "contracts" / "c.json"
    record_interaction(target, META, "get product", _request(), _response({"id": 1}))

    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert contract.consumer.name == "frontend"
    assert contract.provider.name == "warehouse-api"
    assert [i.description for i in contract.interactions] == ["get product"]


def test_declares_pact_v3_metadata(tmp_path: Path) -> None:
    """The written file declares the Pact specification version it uses."""
    target = tmp_path / "c.json"
    record_interaction(target, META, "get product", _request(), _response({"id": 1}))

    data = json.loads(target.read_text())
    assert data["metadata"]["pactSpecification"]["version"] == "3.0.0"


def test_second_description_appends(tmp_path: Path) -> None:
    """Two differently-named interactions accumulate in one contract file."""
    target = tmp_path / "c.json"
    record_interaction(target, META, "get product", _request(), _response({"id": 1}))
    record_interaction(target, META, "list products", _request(), _response([{"id": 1}]))

    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert [i.description for i in contract.interactions] == ["get product", "list products"]


def test_same_description_replaces_in_place(tmp_path: Path) -> None:
    """Re-recording an interaction updates it rather than appending a duplicate."""
    target = tmp_path / "c.json"
    record_interaction(target, META, "get product", _request(), _response({"id": 1}))
    record_interaction(target, META, "get product", _request(), _response({"id": 2}))

    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert len(contract.interactions) == 1
    assert contract.interactions[0].response.body == {"id": 2}


def test_replacement_preserves_order(tmp_path: Path) -> None:
    """Updating an earlier interaction leaves the file's interaction order unchanged."""
    target = tmp_path / "c.json"
    record_interaction(target, META, "a", _request(), _response({"id": 1}))
    record_interaction(target, META, "b", _request(), _response({"id": 2}))
    record_interaction(target, META, "a", _request(), _response({"id": 3}))

    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert [i.description for i in contract.interactions] == ["a", "b"]


def test_matching_rules_round_trip(tmp_path: Path) -> None:
    """Recorded matching rules survive serialisation unchanged."""
    target = tmp_path / "c.json"
    rules = {"$.id": {"matchers": [{"match": "type"}]}}
    record_interaction(target, META, "get product", _request(), _response({"id": 1}, rules))

    contract = PactContract.model_validate(json.loads(target.read_text()))
    assert contract.interactions[0].response.matchingRules == {"body": rules}


def test_written_json_is_stable(tmp_path: Path) -> None:
    """Output has sorted keys and a trailing newline so diffs stay readable."""
    target = tmp_path / "c.json"
    record_interaction(target, META, "get product", _request(), _response({"b": 1, "a": 2}))

    text = target.read_text()
    assert text.endswith("\n")
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n"


def test_suite_accepts_pact_meta() -> None:
    """A suite may declare consumer/provider names for recording."""
    suite = Suite.model_validate(
        {
            "name": "s",
            "pact_meta": {"consumer": "frontend", "provider": "api"},
            "defaults": {"target": "http://localhost"},
            "tests": [{"name": "t", "method": "GET", "endpoint": "/x", "pact": "c.json"}],
        }
    )
    assert suite.pact_meta is not None
    assert suite.pact_meta.consumer == "frontend"


def test_suite_without_pact_meta_is_fine_when_nothing_records() -> None:
    """pact_meta stays optional for suites that use no pact annotation."""
    suite = Suite.model_validate(
        {
            "name": "s",
            "defaults": {"target": "http://localhost"},
            "tests": [{"name": "t", "method": "GET", "endpoint": "/x"}],
        }
    )
    assert suite.pact_meta is None


def test_pact_annotation_without_meta_fails_at_load() -> None:
    """A recording test in a suite with no pact_meta is rejected when the suite loads."""
    with pytest.raises(ValidationError, match="pact_meta"):
        Suite.model_validate(
            {
                "name": "s",
                "defaults": {"target": "http://localhost"},
                "tests": [{"name": "t", "method": "GET", "endpoint": "/x", "pact": "c.json"}],
            }
        )
