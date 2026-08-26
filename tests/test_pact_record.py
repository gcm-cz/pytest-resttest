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
from pytest_resttest.test_types.http.plain import HttpTestPlainBody
from pytest_resttest.test_types.pact.models import PactContract

app = FastAPI()


@app.get("/products/{product_id}")
async def get_product(product_id: int) -> JSONResponse:
    """Return a product with a server-assigned id and a stable display hint."""
    return JSONResponse({"id": product_id, "name": "Widget", "display": "badge"})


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
