"""End-to-end tests for Pact contract recording from ordinary HTTP tests."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Literal

import pytest
from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from pytest_resttest import Suite, SuiteDefaults
from pytest_resttest.models.http_types import ASGITarget
from pytest_resttest.models.pact import PactMeta
from pytest_resttest.test_types.http.base import HttpTestBase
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


_RICH: dict[str, Any] = {
    "id": 1,
    "str_secret": "secret-str-value",
    "int_secret": 424242,
    "bool_secret": True,
    "null_secret": None,
    "obj_secret": {"inner": "secret-obj-value"},
    "array_secret": ["secret-array-item"],
    "items": [{"token": "secret-item-0"}, {"token": "secret-item-1"}],
    "obj": {"k1": "secret-k1", "k2": "secret-k2"},
    "safe": "not-a-secret",
}


@app.get("/rich")
async def get_rich() -> JSONResponse:
    """A response object covering every value type/shape the redaction matrix exercises."""
    return JSONResponse(_RICH)


@app.get("/rich-list")
async def get_rich_list() -> JSONResponse:
    """A bare JSON array as the whole response body."""
    return JSONResponse(["secret-list-item-0", "secret-list-item-1"])


@app.get("/rich-text")
async def get_rich_text() -> PlainTextResponse:
    """A scalar (non-JSON) response body."""
    return PlainTextResponse("secret-text-value")


@app.get("/empty-json")
async def get_empty_json() -> Response:
    """A response declaring a JSON content type but sending no body at all."""
    return Response(status_code=200, media_type="application/json", content=b"")


@app.get("/dotted-key")
async def get_dotted_key() -> JSONResponse:
    """A response whose only top-level key literally contains a dot."""
    return JSONResponse({"a.b": "secret-dotted-value"})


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
async def test_pact_secret_request_path_absent_raises(tmp_path: Path) -> None:
    """A declared `$request` pact_secret path that doesn't appear in this body raises.

    Round 1/2 treated this as a no-op; the invariant this round enforces rules that out -- a
    declared secret must be provably redacted or recording must fail, never silently un-redacted.
    """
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
    with pytest.raises(AssertionError) as excinfo:
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    assert "$request.refresh_token" in str(excinfo.value)
    assert list(tmp_path.rglob("*.json")) == []


@pytest.mark.asyncio
async def test_pact_volatile_response_path_still_records_real_value(tmp_path: Path) -> None:
    """pact_volatile is unchanged: the real value is recorded, with a plain `type` matcher.

    This is the regression that would break a downstream fixture reading a volatile response
    value. The matcher is asserted to be `type` specifically (not the `redacted` kind pact_secret
    installs) -- pact_volatile must never get the new any-value treatment, since it isn't redacting.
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

    Verifying proves the installed matcher, not just the redaction: without it a later run would
    compare the real "super-secret-response-token" against the stored placeholder and fail.
    """
    suite = _suite([_session_test(pact_secret=["$.token"])])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    contract_path = tmp_path / "contracts" / "session.json"
    assert "super-secret-response-token" not in contract_path.read_text()

    rules = (_contract(tmp_path, "session.json").interactions[0].response.matchingRules or {})["body"]
    assert rules["$.token"] == {"matchers": [{"match": "redacted"}]}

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
async def test_pact_secret_query_path_redacts_every_repeated_value(tmp_path: Path) -> None:
    """A repeated query parameter has EVERY one of its values redacted, not just the first."""
    test = _product_test(
        query={"tag": ["secret-tag-a", "secret-tag-b"]},
        pact_secret=["$query.tag"],
    )
    await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    contract_path = tmp_path / "contracts" / "products.json"
    text = contract_path.read_text()
    assert "secret-tag-a" not in text
    assert "secret-tag-b" not in text

    request = _contract(tmp_path).interactions[0].request
    assert request.query == {"tag": [REDACTED, REDACTED]}


@pytest.mark.asyncio
async def test_pact_secret_query_path_absent_key_raises(tmp_path: Path) -> None:
    """A pact_secret `$query` path naming a parameter that wasn't sent raises."""
    test = _product_test(query={"q": "widget"}, pact_secret=["$query.access_token"])
    with pytest.raises(AssertionError, match=r"\$query\.access_token"):
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    assert list(tmp_path.rglob("*.json")) == []


@pytest.mark.asyncio
async def test_pact_secret_query_path_no_query_at_all_raises(tmp_path: Path) -> None:
    """A pact_secret `$query` path against a request with no query parameters at all raises."""
    test = _product_test(pact_secret=["$query.access_token"])
    with pytest.raises(AssertionError, match=r"\$query\.access_token"):
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_malformed_pact_target_raises(tmp_path: Path) -> None:
    """An unrecognised prefix -- here a typo'd `$request` -- raises, naming the bad path.

    Nothing is written for THIS test's own interaction: silently no-opping here would leave the
    author believing the secret above it is protected when it is not. (A malformed path is
    validated per-test at record time, not suite-wide at load time -- an earlier test in the same
    suite that already recorded successfully is not undone by a later test's bad path; see the
    README and this round's report for why that distinction matters.)
    """
    test = _refresh_test(pact_secret=["$requst.refresh_token"])
    with pytest.raises(AssertionError) as excinfo:
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    assert "$requst.refresh_token" in str(excinfo.value)
    assert list(tmp_path.rglob("*.json")) == []


@pytest.mark.asyncio
async def test_unrelated_unknown_namespace_raises(tmp_path: Path) -> None:
    """A `$`-prefixed path in an entirely unrelated, unknown namespace also raises."""
    test = _refresh_test(pact_secret=["$foo.refresh_token"])
    with pytest.raises(AssertionError, match=r"\$foo\.refresh_token"):
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_malformed_bracket_raises(tmp_path: Path) -> None:
    """A dangling, unclosed bracket path raises rather than being silently swallowed."""
    test = _refresh_test(pact_secret=["$["])
    with pytest.raises(AssertionError, match=r"\$\["):
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_bare_request_prefix_always_raises(tmp_path: Path) -> None:
    """`$request` names no field and always raises -- a syntax rule, not data-dependent.

    Unlike the bare "$" (response), which deliberately means "the whole body", a bare
    "$request"/"$query" has no such meaning: it is simply incomplete. This holds regardless of
    what the request body looks like -- there is no whole-request-body redaction shorthand, so a
    raw-string request body (the OAuth form-encoded example) has no way to be partially redacted at
    all; see this round's report for that limitation.
    """
    test = _refresh_test(pact_secret=["$request"])
    with pytest.raises(AssertionError, match=r"\$request.*names no field"):
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_request_target_in_pact_volatile_raises(tmp_path: Path) -> None:
    """A well-formed `$request` path in pact_volatile raises -- that target belongs to pact_secret."""
    test = _refresh_test(pact_volatile=["$request.refresh_token"])
    with pytest.raises(AssertionError) as excinfo:
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})

    assert "$request.refresh_token" in str(excinfo.value)


@pytest.mark.asyncio
async def test_dotted_literal_key_always_raises(tmp_path: Path) -> None:
    """A path segment can't address a key that literally contains a dot (e.g. `"a.b"`).

    There is no escaping syntax in this JSONPath subset for a literal dot inside a key name, so
    `$.a.b` can never resolve `{"a.b": ...}` -- it looks for a key `"a"` first, which doesn't
    exist. This is a real limitation of the path language, not a bug: the invariant still holds,
    because the mismatch is caught as an ordinary zero-match and raises, exactly like a genuinely
    missing field. A dotted-literal key can never be silently left un-redacted.
    """
    test = HttpTestPlainBody.model_validate(
        {
            "name": "dotted key",
            "method": "GET",
            "endpoint": "/dotted-key",
            "status": 200,
            "pact": "contracts/dotted_key.json",
            "pact_secret": ["$.a.b"],
        }
    )
    with pytest.raises(AssertionError, match=r"\$\.a\.b"):
        await _run(_suite([test]), {"pact_record": True, "suite_dir": tmp_path})


@pytest.mark.asyncio
async def test_secret_error_message_never_prints_values(tmp_path: Path) -> None:
    """A typo'd pact_secret path names the available keys, never a value.

    One misspelled path must not dump every sibling secret in the body/query to the terminal and
    CI logs -- the whole point of pact_secret is to keep exactly this kind of value out of places
    like that. The message still names the real key, so a typo stays diagnosable.
    """
    body_test = _refresh_test(pact_secret=["$request.refresh_tokn"])
    with pytest.raises(AssertionError) as body_excinfo:
        await _run(_suite([body_test]), {"pact_record": True, "suite_dir": tmp_path})

    body_message = str(body_excinfo.value)
    assert "super-secret-value" not in body_message
    assert "refresh_token" in body_message

    query_test = _product_test(
        query={"access_token": "super-secret-query-value"}, pact_secret=["$query.acces_token"]
    )
    with pytest.raises(AssertionError) as query_excinfo:
        await _run(_suite([query_test]), {"pact_record": True, "suite_dir": tmp_path})

    query_message = str(query_excinfo.value)
    assert "super-secret-query-value" not in query_message
    assert "access_token" in query_message


# --- table-driven adversarial matrix -----------------------------------------------------------
#
# Attacks the pact_secret invariant directly: for every declared path x target x body shape below,
# either the secret string never appears in the written file, or recording raises. There is no
# third outcome. Cases that redact are re-verified in a second, non-recording pass to prove the
# installed matcher (not just the redaction) survived into the file.


def _plain_get(name: str, endpoint: str, contract: str, **extra: Any) -> HttpTestPlainBody:
    return HttpTestPlainBody.model_validate(
        {"name": name, "method": "GET", "endpoint": endpoint, "status": 200, "pact": f"contracts/{contract}", **extra}
    )


def _json_post(name: str, endpoint: str, contract: str, json_body: Any, **extra: Any) -> HttpTestJsonBody:
    return HttpTestJsonBody.model_validate(
        {
            "name": name,
            "method": "POST",
            "endpoint": endpoint,
            "json": json_body,
            "status": 200,
            "pact": f"contracts/{contract}",
            **extra,
        }
    )


def _plain_post(name: str, endpoint: str, contract: str, body: str, **extra: Any) -> HttpTestPlainBody:
    return HttpTestPlainBody.model_validate(
        {
            "name": name,
            "method": "POST",
            "endpoint": endpoint,
            "body": body,
            "status": 200,
            "pact": f"contracts/{contract}",
            **extra,
        }
    )


Outcome = Literal["redacts", "raises"]

# (case id, builder, contract filename, outcome, secret marker text -- required when outcome is
# "redacts", ignored when "raises")
SECRET_MATRIX: list[tuple[str, Callable[[], HttpTestBase], str, Outcome, str]] = [
    # --- "$": the whole body, whatever shape it is ---
    (
        "$ over dict response body",
        lambda: _plain_get("whole dict", "/rich", "whole_dict.json", pact_secret=["$"]),
        "whole_dict.json",
        "redacts",
        "secret-str-value",
    ),
    (
        "$ over list response body",
        lambda: _plain_get("whole list", "/rich-list", "whole_list.json", pact_secret=["$"]),
        "whole_list.json",
        "redacts",
        "secret-list-item-0",
    ),
    (
        "$ over text response body",
        lambda: _plain_get("whole text", "/rich-text", "whole_text.json", pact_secret=["$"]),
        "whole_text.json",
        "redacts",
        "secret-text-value",
    ),
    (
        "$ over absent response body raises",
        lambda: _plain_get("whole absent", "/empty-json", "whole_absent.json", pact_secret=["$"]),
        "whole_absent.json",
        "raises",
        "",
    ),
    # NOTE: there is deliberately no "$request"/"$query" whole-body form -- a bare prefix names no
    # field and always raises (round 2's own design; the bare "$" that means "the whole body" is a
    # response-only concept). See test_bare_request_prefix_always_raises below and this round's
    # report for why raw-string request bodies therefore have no partial-redaction remedy at all.
    # --- dangling prefixes: a syntax mistake, not the deliberate bare "$"/prefix ---
    (
        "$. dangling dot raises",
        lambda: _plain_get("dangling dot response", "/rich", "dangling_dot_response.json", pact_secret=["$."]),
        "dangling_dot_response.json",
        "raises",
        "",
    ),
    (
        "$request. dangling dot raises",
        lambda: _refresh_test(pact_secret=["$request."]),
        "orders.json",
        "raises",
        "",
    ),
    (
        "$query. dangling dot raises",
        lambda: _product_test(query={"q": "widget"}, pact_secret=["$query."]),
        "products.json",
        "raises",
        "",
    ),
    # --- field-level leaves of every value type ---
    (
        "$.field str value",
        lambda: _plain_get("str leaf", "/rich", "str_leaf.json", pact_secret=["$.str_secret"]),
        "str_leaf.json",
        "redacts",
        "secret-str-value",
    ),
    (
        "$.field int value",
        lambda: _plain_get("int leaf", "/rich", "int_leaf.json", pact_secret=["$.int_secret"]),
        "int_leaf.json",
        "redacts",
        "424242",
    ),
    (
        "$.field whole object value",
        lambda: _plain_get("obj leaf", "/rich", "obj_leaf.json", pact_secret=["$.obj_secret"]),
        "obj_leaf.json",
        "redacts",
        "secret-obj-value",
    ),
    (
        "$.field whole array value",
        lambda: _plain_get("array leaf", "/rich", "array_leaf.json", pact_secret=["$.array_secret"]),
        "array_leaf.json",
        "redacts",
        "secret-array-item",
    ),
    (
        "$.field missing raises",
        lambda: _plain_get("missing leaf", "/rich", "missing_leaf.json", pact_secret=["$.does_not_exist"]),
        "missing_leaf.json",
        "raises",
        "",
    ),
    # --- list index vs wildcard ---
    (
        "$.items[0] redacts only that element",
        lambda: _plain_get("index leaf", "/rich", "index_leaf.json", pact_secret=["$.items[0].token"]),
        "index_leaf.json",
        "redacts",
        "secret-item-0",
    ),
    (
        "$.items[*] redacts every element",
        lambda: _plain_get("wildcard list leaf", "/rich", "wildcard_list.json", pact_secret=["$.items[*].token"]),
        "wildcard_list.json",
        "redacts",
        "secret-item-0",
    ),
    # --- wildcard over a dict (the exact "matcher never consulted" bug) ---
    (
        "$.obj[*] redacts every value of a dict",
        lambda: _plain_get("wildcard dict leaf", "/rich", "wildcard_dict.json", pact_secret=["$.obj[*]"]),
        "wildcard_dict.json",
        "redacts",
        "secret-k1",
    ),
    # --- request body shapes ---
    (
        "$request.field over dict request body",
        lambda: _refresh_test(pact_secret=["$request.refresh_token"]),
        "orders.json",
        "redacts",
        "super-secret-value",
    ),
    (
        "$request.field missing raises",
        lambda: _json_post(
            "request missing field", "/orders", "request_missing.json", {"item": "widget"},
            pact_secret=["$request.refresh_token"],
        ),
        "request_missing.json",
        "raises",
        "",
    ),
    (
        "$request.field over raw-string body raises",
        lambda: _plain_post(
            "oauth form body",
            "/orders",
            "oauth_form.json",
            "grant_type=refresh_token&refresh_token=super-secret-value",
            pact_secret=["$request.refresh_token"],
        ),
        "oauth_form.json",
        "raises",
        "",
    ),
    (
        "$request.field over absent request body raises",
        lambda: _plain_get(
            "no body get", "/products/1", "no_body_get.json", pact_secret=["$request.refresh_token"]
        ),
        "no_body_get.json",
        "raises",
        "",
    ),
    (
        "$request bare raises",
        lambda: _refresh_test(pact_secret=["$request"]),
        "orders.json",
        "raises",
        "",
    ),
    (
        "$request[0] over list request body",
        lambda: _json_post(
            "request list index", "/orders", "request_list_index.json", ["secret-req-item-0", "safe-item-1"],
            pact_secret=["$request[0]"],
        ),
        "request_list_index.json",
        "redacts",
        "secret-req-item-0",
    ),
]


# --- query parameter targets ---
_QUERY_MATRIX: list[tuple[str, Callable[[], HttpTestBase], str, Outcome, str]] = [
    (
        "$query.field present",
        lambda: _product_test(query={"access_token": "secret-query-single"}, pact_secret=["$query.access_token"]),
        "products.json",
        "redacts",
        "secret-query-single",
    ),
    (
        "$query.field repeated value",
        lambda: _product_test(
            query={"tag": ["secret-tag-x", "secret-tag-y"]},
            pact_secret=["$query.tag"],
        ),
        "products.json",
        "redacts",
        "secret-tag-x",
    ),
    (
        "$query.field absent key raises",
        lambda: _product_test(query={"q": "widget"}, pact_secret=["$query.access_token"]),
        "products.json",
        "raises",
        "",
    ),
    (
        "$query.field no query at all raises",
        lambda: _product_test(pact_secret=["$query.access_token"]),
        "products.json",
        "raises",
        "",
    ),
]

SECRET_MATRIX.extend(_QUERY_MATRIX)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("build", "contract_name", "outcome", "marker"),
    [pytest.param(build, contract, outcome, marker, id=case_id) for case_id, build, contract, outcome, marker in SECRET_MATRIX],
)
async def test_secret_matrix_invariant(
    tmp_path: Path,
    build: Callable[[], HttpTestBase],
    contract_name: str,
    outcome: Outcome,
    marker: str,
) -> None:
    """
    The pact_secret invariant, attacked across path forms x targets x body shapes x value types:
    for every declared secret path, EITHER its value never appears in the written file, OR
    recording raises. There is no third outcome.
    """
    suite = _suite([build()])

    if outcome == "raises":
        with pytest.raises(AssertionError):
            await _run(suite, {"pact_record": True, "suite_dir": tmp_path})
        return

    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    contract_path = tmp_path / "contracts" / contract_name
    assert marker not in contract_path.read_text()

    # A response-side redaction also carries a matcher; re-verifying (a fresh, non-recording run)
    # proves that matcher survived into the file, not just the redaction -- this is the meaningful
    # check for a response target. For a request/query target it proves nothing extra (nothing
    # ever reads interaction.request back -- see the README), but every endpoint here is
    # deterministic, so it's still a free, harmless regression check either way.
    await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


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
async def test_pact_volatile_type_change_still_fails(tmp_path: Path) -> None:
    """pact_volatile still uses a real `type` matcher: a genuine type change still fails to verify.

    Proves pact_volatile keeps its own tolerance (same type, any value), unaffected by pact_secret's
    any-value matcher now living alongside it in the same matching-rules engine.
    """
    _reset_mutable()
    suite = _suite([_mutable_test(pact_volatile=["$.id"])])
    await _run(suite, {"pact_record": True, "suite_dir": tmp_path})

    _MUTABLE["id"] = "not-an-int"
    with pytest.raises(AssertionError, match=r"\$\.id"):
        await _run(suite, {"pact_record": False, "suite_dir": tmp_path})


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
