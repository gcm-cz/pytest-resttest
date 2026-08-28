"""End-to-end tests for Pact contract recording from ordinary HTTP tests."""

from __future__ import annotations

import json
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from pytest_resttest import Suite, SuiteDefaults
from pytest_resttest.models.http_types import ASGITarget
from pytest_resttest.models.pact import PactMeta
from pytest_resttest.test_types.http.json import HttpTestJsonBody
from pytest_resttest.test_types.http.plain import HttpTestPlainBody
from pytest_resttest.test_types.pact.models import PactContract
from pytest_resttest.test_types.pact.record import REDACTED

app = FastAPI()


@app.get("/products/{product_id}")
async def get_product(product_id: int) -> JSONResponse:
    """Return a product with a server-assigned id and a stable display hint."""
    return JSONResponse({"id": product_id, "name": "Widget", "display": "badge"})


@app.post("/orders")
async def create_order() -> JSONResponse:
    """Accept an order. The test cares about what was sent, not what this returns."""
    return JSONResponse({"id": 1, "status": "accepted"})


@app.get("/session")
async def get_session() -> JSONResponse:
    """Return a response body containing a value that must never be committed."""
    return JSONResponse({"token": "super-secret-response-token", "user": "alice"})


def _suite(tests: list[Any]) -> Suite:
    return Suite(
        name="pact-record",
        pact_meta=PactMeta(consumer="frontend", provider="api"),
        defaults=SuiteDefaults(target=ASGITarget(app="tests.test_pact_record:app")),
        tests=tests,
    )


async def _run(suite: Suite, context: dict[str, Any]) -> None:
    async with AsyncExitStack() as stack:
        for test in suite.tests:
            await suite.run_test(test, stack, dict(context))


def _product_test(**extra: Any) -> HttpTestPlainBody:
    return HttpTestPlainBody.model_validate(
        {
            "name": "get product",
            "method": "GET",
            "endpoint": "/products/1",
            "status": 200,
            "pact": "contracts/products.json",
            **extra,
        }
    )


def _contract(tmp_path: Path, name: str = "products.json") -> PactContract:
    return PactContract.model_validate(json.loads((tmp_path / "contracts" / name).read_text()))


@pytest.mark.asyncio
async def test_record_creates_contract(tmp_path: Path) -> None:
    """A pact-annotated test writes its interaction when run with recording enabled."""
    await _run(_suite([_product_test()]), {"pact_record": True, "suite_dir": tmp_path})

    contract = _contract(tmp_path)
    assert [i.description for i in contract.interactions] == ["get product"]
    assert contract.interactions[0].response.body == {"id": 1, "name": "Widget", "display": "badge"}


@pytest.mark.asyncio
async def test_record_applies_id_matcher(tmp_path: Path) -> None:
    """A recorded integer id is type-matched, while stable strings stay equality."""
    await _run(_suite([_product_test()]), {"pact_record": True, "suite_dir": tmp_path})

    rules = _contract(tmp_path).interactions[0].response.matchingRules or {}
    assert rules["body"] == {"$.id": {"matchers": [{"match": "type"}]}}


@pytest.mark.asyncio
async def test_pact_volatile_paths_are_recorded(tmp_path: Path) -> None:
    """An explicitly declared volatile path is type-matched though nothing else flags it."""
    await _run(
        _suite([_product_test(pact_volatile=["$.display"])]),
        {"pact_record": True, "suite_dir": tmp_path},
    )

    rules = (_contract(tmp_path).interactions[0].response.matchingRules or {})["body"]
    assert rules["$.display"] == {"matchers": [{"match": "type"}]}


@pytest.mark.asyncio
async def test_normal_assertions_still_run_while_recording(tmp_path: Path) -> None:
    """Recording does not suppress the test's own status assertion."""
    with pytest.raises(AssertionError):
        await _run(_suite([_product_test(status=404)]), {"pact_record": True, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_failing_test_records_nothing(tmp_path: Path) -> None:
    """A response that failed its own assertions must never become the contract."""
    with pytest.raises(AssertionError):
        await _run(_suite([_product_test(status=404)]), {"pact_record": True, "suite_dir": tmp_path})

    assert list(tmp_path.rglob("*.json")) == []


@pytest.mark.asyncio
async def test_unannotated_test_records_nothing(tmp_path: Path) -> None:
    """A test without a pact annotation writes no file even in record mode."""
    plain = HttpTestPlainBody.model_validate(
        {"name": "get product", "method": "GET", "endpoint": "/products/1", "status": 200}
    )
    await _run(_suite([plain]), {"pact_record": True, "suite_dir": tmp_path})

    assert list(tmp_path.rglob("*.json")) == []


@pytest.mark.asyncio
async def test_record_captures_query_params(tmp_path: Path) -> None:
    """The recorded request carries the query parameters actually sent, grouped by name."""
    test = _product_test(query={"q": "widget", "tag": ["a", "b"]})
    await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    request = _contract(tmp_path).interactions[0].request
    assert request.query == {"q": ["widget"], "tag": ["a", "b"]}


@pytest.mark.asyncio
async def test_record_captures_json_body(tmp_path: Path) -> None:
    """The recorded request carries the JSON body actually sent."""
    test = HttpTestJsonBody.model_validate(
        {
            "name": "create order",
            "method": "POST",
            "endpoint": "/orders",
            "json": {"item": "widget", "quantity": 2},
            "status": 200,
            "pact": "contracts/orders.json",
        }
    )
    await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    request = _contract(tmp_path, "orders.json").interactions[0].request
    assert request.body == {"item": "widget", "quantity": 2}


def _refresh_test(**extra: Any) -> HttpTestJsonBody:
    return HttpTestJsonBody.model_validate(
        {
            "name": "refresh token",
            "method": "POST",
            "endpoint": "/orders",
            "json": {"refresh_token": "super-secret-value", "item": "widget"},
            "status": 200,
            "pact": "contracts/orders.json",
            **extra,
        }
    )


@pytest.mark.asyncio
async def test_pact_secret_request_path_redacts_secret(tmp_path: Path) -> None:
    """A `$request`-prefixed pact_secret path replaces the value; the secret is nowhere in the file."""
    await _run(
        _suite([_refresh_test(pact_secret=["$request.refresh_token"])]),
        {"pact_record": True, "suite_dir": tmp_path},
    )

    contract_path = tmp_path / "contracts" / "orders.json"
    assert "super-secret-value" not in contract_path.read_text()

    request = _contract(tmp_path, "orders.json").interactions[0].request
    assert request.body == {"refresh_token": REDACTED, "item": "widget"}


@pytest.mark.asyncio
async def test_pact_secret_request_path_absent_is_noop(tmp_path: Path) -> None:
    """A declared `$request` pact_secret path that doesn't appear in this body changes nothing."""
    test = HttpTestJsonBody.model_validate(
        {
            "name": "create order",
            "method": "POST",
            "endpoint": "/orders",
            "json": {"item": "widget", "quantity": 2},
            "status": 200,
            "pact": "contracts/orders.json",
            "pact_secret": ["$request.refresh_token"],
        }
    )
    await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    request = _contract(tmp_path, "orders.json").interactions[0].request
    assert request.body == {"item": "widget", "quantity": 2}


@pytest.mark.asyncio
async def test_pact_volatile_response_path_still_records_real_value(tmp_path: Path) -> None:
    """pact_volatile is unchanged: the real value is recorded, and a type matcher is installed.

    This is the regression that would break a downstream fixture reading a volatile response value.
    """
    await _run(_suite([_product_test(pact_volatile=["$.display"])]), {"pact_record": True, "suite_dir": tmp_path})

    interaction = _contract(tmp_path).interactions[0]
    assert interaction.response.body == {"id": 1, "name": "Widget", "display": "badge"}

    rules = (interaction.response.matchingRules or {})["body"]
    assert rules["$.display"] == {"matchers": [{"match": "type"}]}


def _session_test(**extra: Any) -> HttpTestPlainBody:
    return HttpTestPlainBody.model_validate(
        {
            "name": "get session",
            "method": "GET",
            "endpoint": "/session",
            "status": 200,
            "pact": "contracts/session.json",
            **extra,
        }
    )


@pytest.mark.asyncio
async def test_pact_secret_response_path_redacts_and_verifies(tmp_path: Path) -> None:
    """A pact_secret response path is absent from the file, and the interaction still verifies.

    Verifying proves the installed type matcher, not just the redaction: without it a later run
    would compare the real "super-secret-response-token" against the stored placeholder and fail.
    """
    suite = _suite([_session_test(pact_secret=["$.token"])])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    contract_path = tmp_path / "contracts" / "session.json"
    assert "super-secret-response-token" not in contract_path.read_text()

    # The real value only ever existed in this run's live response; verification replays that
    # response and compares it against the stored placeholder -- passing here is what proves the
    # matcher, not just the redaction, actually made it into the contract.
    await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_pact_secret_query_path_redacts(tmp_path: Path) -> None:
    """A pact_secret `$query` path replaces the query value; the secret is nowhere in the file."""
    test = _product_test(
        query={"access_token": "super-secret-query-value"},
        pact_secret=["$query.access_token"],
    )
    await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    contract_path = tmp_path / "contracts" / "products.json"
    assert "super-secret-query-value" not in contract_path.read_text()

    request = _contract(tmp_path).interactions[0].request
    assert request.query == {"access_token": [REDACTED]}


@pytest.mark.asyncio
async def test_malformed_pact_target_raises(tmp_path: Path) -> None:
    """An unrecognised prefix -- here a typo'd `$request` -- raises, naming the bad path.

    Nothing is written: silently no-opping here would leave the author believing the secret above
    it is protected when it is not.
    """
    test = _refresh_test(pact_secret=["$requst.refresh_token"])
    with pytest.raises(AssertionError) as excinfo:
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    assert "$requst.refresh_token" in str(excinfo.value)
    assert list(tmp_path.rglob("*.json")) == []


@pytest.mark.asyncio
async def test_request_target_in_pact_volatile_raises(tmp_path: Path) -> None:
    """A well-formed `$request` path in pact_volatile raises -- that target belongs to pact_secret."""
    test = _refresh_test(pact_volatile=["$request.refresh_token"])
    with pytest.raises(AssertionError) as excinfo:
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    assert "$request.refresh_token" in str(excinfo.value)


_MUTABLE: dict[str, Any] = {"id": 1, "display": "badge"}


@app.get("/mutable")
async def mutable() -> JSONResponse:
    """Return a body the tests mutate, to simulate provider drift."""
    return JSONResponse(dict(_MUTABLE))


def _mutable_test(name: str = "get mutable", **extra: Any) -> HttpTestPlainBody:
    return HttpTestPlainBody.model_validate(
        {
            "name": name,
            "method": "GET",
            "endpoint": "/mutable",
            "status": 200,
            "pact": "contracts/mutable.json",
            **extra,
        }
    )


def _reset_mutable() -> None:
    _MUTABLE.clear()
    _MUTABLE.update({"id": 1, "display": "badge"})


@pytest.mark.asyncio
async def test_recorded_contract_verifies(tmp_path: Path) -> None:
    """A contract just recorded passes verification on the next run."""
    _reset_mutable()
    suite = _suite([_mutable_test()])

    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})
    await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_provider_changes_contracted_value_fails(tmp_path: Path) -> None:
    """Changing an equality-matched value fails verification."""
    _reset_mutable()
    suite = _suite([_mutable_test()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    _MUTABLE["display"] = "enum-label"
    with pytest.raises(AssertionError, match="display"):
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_provider_adds_field_passes(tmp_path: Path) -> None:
    """An added response field does not break an existing contract (partial matching)."""
    _reset_mutable()
    suite = _suite([_mutable_test()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    _MUTABLE["rank"] = "a0z"
    await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_provider_removes_field_fails(tmp_path: Path) -> None:
    """A removed contracted field fails verification."""
    _reset_mutable()
    suite = _suite([_mutable_test()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    del _MUTABLE["display"]
    with pytest.raises(AssertionError, match="display"):
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_missing_contract_fails_with_command(tmp_path: Path) -> None:
    """Verifying with no contract file fails and names the flag to run."""
    _reset_mutable()
    with pytest.raises(AssertionError, match="--pact-record"):
        await _run(_suite([_mutable_test()]), {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_missing_interaction_fails_with_command(tmp_path: Path) -> None:
    """A contract lacking this test's interaction fails and names the flag to run."""
    _reset_mutable()
    await _run(_suite([_mutable_test(name="other")]), {"pact_record": True, "suite_dir": tmp_path})

    with pytest.raises(AssertionError, match="--pact-record"):
        await _run(_suite([_mutable_test()]), {"pact_record": False, "suite_dir": tmp_path})


_COUNTER = {"n": 0}


@app.get("/counter")
async def counter() -> JSONResponse:
    """Return a body whose `seq` advances on every call."""
    _COUNTER["n"] += 1
    return JSONResponse({"id": 1, "seq": _COUNTER["n"], "display": "badge"})


@app.post("/counter")
async def counter_post() -> JSONResponse:
    """Same counter, but on a non-idempotent method."""
    _COUNTER["n"] += 1
    return JSONResponse({"seq": _COUNTER["n"]})


def _counter_test(**extra: Any) -> HttpTestPlainBody:
    return HttpTestPlainBody.model_validate(
        {
            "name": "counter",
            "method": "GET",
            "endpoint": "/counter",
            "status": 200,
            "pact": "contracts/counter.json",
            **extra,
        }
    )


@pytest.mark.asyncio
async def test_probe_marks_changing_leaf_volatile(tmp_path: Path) -> None:
    """With the probe on, a leaf that changes between two calls is type-matched."""
    await _run(_suite([_counter_test(pact_probe=True)]), {"pact_record": True, "suite_dir": tmp_path})

    rules = (_contract(tmp_path, "counter.json").interactions[0].response.matchingRules or {})["body"]
    assert rules["$.seq"] == {"matchers": [{"match": "type"}]}


@pytest.mark.asyncio
async def test_probed_contract_stays_green_across_runs(tmp_path: Path) -> None:
    """A probed contract verifies on a later run despite the value having moved on."""
    suite = _suite([_counter_test(pact_probe=True)])

    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})
    await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_without_probe_volatile_leaf_breaks_next_run(tmp_path: Path) -> None:
    """Without the probe the changing leaf records as equality and the next run fails."""
    suite = _suite([_counter_test()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    with pytest.raises(AssertionError, match="seq"):
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_probe_skipped_for_non_idempotent_method(tmp_path: Path) -> None:
    """A POST is never issued twice, even with the probe requested."""
    _COUNTER["n"] = 0
    post = HttpTestPlainBody.model_validate(
        {
            "name": "post counter",
            "method": "POST",
            "endpoint": "/counter",
            "status": 200,
            "pact": "contracts/post.json",
            "pact_probe": True,
        }
    )

    await _run(_suite([post]), {"pact_record": True, "suite_dir": tmp_path})
    assert _COUNTER["n"] == 1


@pytest.mark.asyncio
async def test_probe_not_issued_when_verifying(tmp_path: Path) -> None:
    """The probe runs only while recording — verification issues a single request."""
    suite = _suite([_counter_test(pact_probe=True)])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    before = _COUNTER["n"]
    await _run(suite, {"pact_record": False, "suite_dir": tmp_path})
    assert _COUNTER["n"] == before + 1


@pytest.mark.asyncio
async def test_type_matching_mismatch_suggests_volatile(tmp_path: Path) -> None:
    """A same-type value change names the pact_volatile line that would fix it."""
    suite = _suite([_counter_test()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    with pytest.raises(AssertionError) as excinfo:
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})

    message = str(excinfo.value)
    assert "likely volatile" in message
    assert 'pact_volatile: ["$.seq"]' in message
    assert "pact_probe: true" in message


@pytest.mark.asyncio
async def test_type_change_does_not_suggest_volatile(tmp_path: Path) -> None:
    """A genuine type change is a real contract break, not a volatility hint."""
    _reset_mutable()
    suite = _suite([_mutable_test()])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    _MUTABLE["display"] = 42
    with pytest.raises(AssertionError) as excinfo:
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})

    assert "likely volatile" not in str(excinfo.value)
