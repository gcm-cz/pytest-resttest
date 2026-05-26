from contextlib import AsyncExitStack
from typing import Any
from unittest.mock import MagicMock

import orjson
import pytest

from pytest_resttest import Suite, SuiteDefaults
from pytest_resttest.models.exceptions import RestAssertionError
from pytest_resttest.test_types.pact.models import (
    PactInteraction,
    PactRequest,
    PactResponse,
)


def _make_interaction(
    method: str = "GET",
    path: str = "/users/1",
    headers: dict[str, Any] | None = None,
    query: dict[str, Any] | None = None,
    body: object = None,
) -> PactInteraction:
    return PactInteraction(
        description="test",
        request=PactRequest(method=method, path=path, headers=headers, query=query, body=body),
        response=PactResponse(status=200),
    )


def _make_mock_response(status: int, body: object, headers: dict[str, Any] | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status
    resp.headers = headers or {"content-type": "application/json"}
    resp.content = orjson.dumps(body) if body is not None else b""
    resp.text = resp.content.decode()
    return resp


@pytest.mark.asyncio
async def test_interaction_headers_merge_order() -> None:
    """Override headers win over interaction headers, both win over suite defaults."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    suite = Suite(
        name="test",
        defaults=SuiteDefaults(headers={"x-suite": "suite-val", "x-shared": "suite"}),
    )
    interaction = _make_interaction(headers={"x-interaction": "int-val", "x-shared": "interaction"})

    test = PactInteractionTest(
        name="t",
        method="GET",
        endpoint="/users/1",
        headers={"x-override": "override-val", "x-shared": "override"},
        interaction=interaction,
        contract_source="test.json",
    )

    params = await test.build_request_args(suite, AsyncExitStack(), {})
    headers = dict(params["headers"])

    assert headers["x-suite"] == "suite-val"
    assert headers["x-interaction"] == "int-val"
    assert headers["x-override"] == "override-val"
    assert headers["x-shared"] == "override"


@pytest.mark.asyncio
async def test_interaction_query_params() -> None:
    """Interaction query params are included in the request."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    suite = Suite(name="test")
    interaction = _make_interaction(query={"page": ["1"], "limit": ["10"]})

    test = PactInteractionTest(
        name="t",
        method="GET",
        endpoint="/users",
        interaction=interaction,
        contract_source="test.json",
    )

    params = await test.build_request_args(suite, AsyncExitStack(), {})
    assert ("page", "1") in params["params"]
    assert ("limit", "10") in params["params"]


@pytest.mark.asyncio
async def test_interaction_json_body() -> None:
    """JSON body from interaction is serialized as JSON content."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    suite = Suite(name="test")
    interaction = _make_interaction(
        method="POST",
        headers={"Content-Type": "application/json"},
        body={"username": "alice"},
    )

    test = PactInteractionTest(
        name="t",
        method="POST",
        endpoint="/users",
        interaction=interaction,
        contract_source="test.json",
    )

    params = await test.build_request_args(suite, AsyncExitStack(), {})
    assert orjson.loads(params["content"]) == {"username": "alice"}


@pytest.mark.asyncio
async def test_interaction_no_body_no_content_key() -> None:
    """No body in interaction -> no content key in params."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    suite = Suite(name="test")
    interaction = _make_interaction()

    test = PactInteractionTest(
        name="t",
        method="GET",
        endpoint="/users/1",
        interaction=interaction,
        contract_source="test.json",
    )

    params = await test.build_request_args(suite, AsyncExitStack(), {})
    assert "content" not in params


@pytest.mark.asyncio
async def test_response_evaluation_equality_fail() -> None:
    """Without matching rules, different values -> RestAssertionError."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    interaction = _make_interaction()
    interaction.response.status = 200
    interaction.response.body = {"id": 1, "name": "Alice"}

    test = PactInteractionTest(
        name="t",
        method="GET",
        endpoint="/",
        interaction=interaction,
        contract_source="test.json",
    )

    resp = _make_mock_response(200, {"id": 999, "name": "Bob"})
    with pytest.raises(RestAssertionError):
        await test.evaluate_http_response(resp, {"request": {}})


@pytest.mark.asyncio
async def test_response_evaluation_with_type_rule_pass() -> None:
    """Type matcher passes when type matches, even if value differs."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    interaction = _make_interaction()
    interaction.response.status = 200
    interaction.response.body = {"id": 1}
    interaction.response.matchingRules = {"$.body.id": {"match": "type"}}

    test = PactInteractionTest(
        name="t",
        method="GET",
        endpoint="/",
        interaction=interaction,
        contract_source="test.json",
    )

    resp = _make_mock_response(200, {"id": 999})
    await test.evaluate_http_response(resp, {"request": {}})  # should NOT raise


@pytest.mark.asyncio
async def test_response_evaluation_wrong_status() -> None:
    """Wrong status code raises RestAssertionError."""
    from pytest_resttest.test_types.pact.contract import PactInteractionTest

    interaction = _make_interaction()
    interaction.response.status = 200
    interaction.response.body = None

    test = PactInteractionTest(
        name="t",
        method="GET",
        endpoint="/",
        interaction=interaction,
        contract_source="test.json",
    )

    resp = _make_mock_response(404, None)
    with pytest.raises(RestAssertionError, match=r"[Ss]tatus"):
        await test.evaluate_http_response(resp, {"request": {}})
