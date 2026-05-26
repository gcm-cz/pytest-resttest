"""End-to-end integration test for Pact contract verification using FastAPI ASGI app."""

from __future__ import annotations

import shutil
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from pytest_resttest import Suite, SuiteDefaults
from pytest_resttest.lib.stored_result import StoredResult
from pytest_resttest.models.http_types import ASGITarget
from pytest_resttest.test_types.pact.contract import PactContractsTest, PactInteractionTest
from pytest_resttest.test_types.pact.models import PactContractsParams, PactStateSetup

PACTS_DIR = Path(__file__).parent / "pacts"

app = FastAPI()


@app.get("/users/{user_id}")
async def get_user(user_id: int) -> JSONResponse:
    return JSONResponse({"id": user_id, "name": "MockUser"})


@app.post("/users")
async def create_user(body: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"id": 42, "name": body.get("name", "")}, status_code=201)


@pytest.mark.asyncio
async def test_pact_e2e_asgi_app(tmp_path: Path) -> None:
    """Pact interactions run against an ASGI app and pass with matching rules."""
    shutil.copy(PACTS_DIR / "e2e_contract.json", tmp_path / "e2e_contract.json")

    suite = Suite(
        name="pact e2e",
        defaults=SuiteDefaults(target=ASGITarget(app="tests.test_pact_e2e:app")),
    )

    pact_test = PactContractsTest(
        name="Verify Contracts",
        pact_contracts=PactContractsParams(contracts="*.json"),
    )

    expanded = pact_test.expand(tmp_path)
    assert len(expanded) == 2

    async with AsyncExitStack() as stack:
        context = await suite.setup(stack)
        context["fixtures"] = {}
        context["storedResult"] = StoredResult()

        for item in expanded:
            await suite.run_test(item, stack, context)


def test_pact_e2e_state_setup_config(tmp_path: Path) -> None:
    """State setup is correctly wired from pact_contracts config to PactInteractionTest."""
    shutil.copy(PACTS_DIR / "e2e_contract.json", tmp_path / "e2e_contract.json")

    pact_test = PactContractsTest(
        name="Verify",
        pact_contracts=PactContractsParams(
            contracts="*.json",
            state_setup=PactStateSetup(endpoint="/_pact/setup"),
        ),
    )

    expanded = pact_test.expand(tmp_path)
    first = expanded[0]  # "get user" — has providerState
    assert isinstance(first, PactInteractionTest)

    assert first.state_setup is not None
    assert first.state_setup.endpoint == "/_pact/setup"
    assert first.interaction.get_provider_states()[0].name == "user 1 exists"
