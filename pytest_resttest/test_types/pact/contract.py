from __future__ import annotations

import json as _json
import warnings
from collections.abc import Set
from contextlib import AsyncExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast, override
from urllib.parse import parse_qs, urlencode

import orjson

from pytest_resttest.models.exceptions import RestAssertionError, TestConfigError, TestMalformed
from pytest_resttest.models.http_types import FixtureTarget, Headers
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.base import BaseTest
from pytest_resttest.test_types.http.base import HttpTestBase
from pytest_resttest.test_types.pact.matching import apply_matching_rules
from pytest_resttest.test_types.pact.models import (
    PactContract,
    PactContractsParams,
    PactInteraction,
    PactStateSetup,
)

if TYPE_CHECKING:
    from httpx import Response


_HTTP_ERROR_THRESHOLD = 300


class PactInteractionTest(HttpTestBase):
    """
    Internal test type for a single Pact interaction.

    Not registered as a user-facing test type. Created by PactContractsTest.expand().
    """

    interaction: PactInteraction
    contract_source: str
    state_setup: PactStateSetup | None = None

    @override
    def required_fixtures(self, suite: Suite) -> Set[str]:
        fixtures = set(super().required_fixtures(suite))
        if self.state_setup and self.state_setup.target and isinstance(self.state_setup.target, FixtureTarget):
            fixtures.add(self.state_setup.target.fixture)
        return fixtures

    async def _collect_interaction_headers(self, suite: Suite, context: dict[str, Any]) -> list[tuple[str, str]]:
        """Merge headers from suite defaults, interaction, and test-level override."""
        suite_hdrs = await self._process_headers([(["defaults", "headers"], suite.defaults.headers or [])], context)
        interaction_hdrs = await self._process_headers(
            [(["interaction", "headers"], cast(Headers, self.interaction.request.headers or {}))], context
        )
        override_hdrs = await self._process_headers([(["headers"], self.headers or [])], context)
        merged: dict[str, str] = dict(suite_hdrs)
        merged.update(interaction_hdrs)
        merged.update(override_hdrs)
        return list(merged.items())

    @override
    async def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:  # noqa: PLR0912
        """
        Build request args merging: suite defaults -> interaction -> override.

        Headers: suite defaults < interaction.request.headers < self.headers (override).
        Query: URL query < interaction.request.query < self.query (override).
        Body: from interaction.request.body only.

        Raises:
            TestMalformed: If header processing or base arg construction fails.
        """
        errors: list[TestConfigError] = []

        try:
            params = await super().build_request_args(suite, exit_stack, context)
        except TestMalformed as exc:
            errors.extend(exc.errors)
            params = {}

        # Rebuild query: base already has url_query + self.query (override).
        # Insert interaction query between them (override still wins).
        if self.interaction.request.query:
            interaction_q = self.interaction.request.query
            if isinstance(interaction_q, str):
                interaction_q = parse_qs(interaction_q, keep_blank_values=True)
            interaction_pairs = [(key, val) for key, vals in interaction_q.items() for val in vals]
            existing = params.get("params", [])
            merged_q: dict[str, str] = dict(interaction_pairs)
            merged_q.update(existing)
            new_params = list(merged_q.items())
            if new_params:
                params["params"] = new_params
            else:
                params.pop("params", None)

        # Rebuild headers: suite defaults < interaction headers < override.
        try:
            merged_h = await self._collect_interaction_headers(suite, context)
            if merged_h:
                params["headers"] = merged_h
            else:
                params.pop("headers", None)
        except TestMalformed as exc:
            errors.extend(exc.errors)

        # Add body from interaction
        if self.interaction.request.body is not None:
            content_type = ""
            for name, val in params.get("headers", []):
                if name == "content-type":
                    content_type = val
                    break

            body = self.interaction.request.body
            if isinstance(body, (dict, list)) or "application/json" in content_type:
                params["content"] = orjson.dumps(body)
                if "content-type" not in {n for n, _ in params.get("headers", [])}:
                    params.setdefault("headers", []).append(("content-type", "application/json"))
            else:
                params["content"] = str(body).encode()

        if errors:
            raise TestMalformed(errors)

        return params

    @override
    async def evaluate_http_response(self, resp: Response, context: dict[str, Any]) -> None:
        """
        Verify the response against the Pact interaction using Pact matching rules.

        Raises:
            RestAssertionError: If status, body, or header assertions fail.
        """
        errors: list[str] = []

        if resp.status_code != self.interaction.response.status:
            errors.append(f"Status: expected {self.interaction.response.status}, got {resp.status_code}")

        actual_body: Any = resp.content
        ct = resp.headers.get("content-type", "")
        if ct.startswith("application/json"):
            actual_body = orjson.loads(resp.content) if resp.content else None
        elif ct.startswith("text/"):
            actual_body = resp.text

        if self.interaction.response.body is not None:
            body_errors = apply_matching_rules(
                "body",
                self.interaction.response.body,
                actual_body,
                self.interaction.response.matchingRules,
                partial=self.partial,
            )
            errors.extend(body_errors)

        if self.interaction.response.headers:
            actual_headers = {k.lower(): v for k, v in resp.headers.items()}
            expected_headers = {k.lower(): v for k, v in self.interaction.response.headers.items()}
            header_errors = apply_matching_rules(
                "header",
                expected_headers,
                actual_headers,
                self.interaction.response.matchingRules,
                partial=True,
            )
            errors.extend(header_errors)

        if errors:
            request_info = context.get("request", {})
            raise RestAssertionError(
                f"Pact interaction failed [{self.contract_source}]: {self.interaction.description}\n"
                + "\n".join(errors)
                + f"\n\nRequest: {request_info}"
            )

    async def _do_state_setup(
        self,
        suite: Suite,
        exit_stack: AsyncExitStack,
        context: dict[str, Any],
        *,
        action: str = "setup",
    ) -> None:
        """
        POST provider states to the state setup endpoint.

        Raises:
            RestAssertionError: If setup request fails (non-2xx or network error).
        """
        if self.state_setup is None:
            return

        states = self.interaction.get_provider_states()
        if not states:
            return

        target = self.state_setup.target or self.target or suite.defaults.target
        client = await self.client(target, exit_stack, context)

        for state in states:
            payload: dict[str, Any] = {"state": state.name, "params": state.params}
            if action == "teardown":
                payload["action"] = "teardown"

            try:
                resp = await client.post(
                    self.state_setup.endpoint,
                    content=orjson.dumps(payload),
                    headers={"content-type": "application/json"},
                )
                if action == "setup" and resp.status_code >= _HTTP_ERROR_THRESHOLD:
                    raise RestAssertionError(  # noqa: TRY301
                        f"Provider state setup failed for state '{state.name}': status {resp.status_code}"
                    )
                if action == "teardown" and resp.status_code >= _HTTP_ERROR_THRESHOLD:
                    warnings.warn(
                        f"Provider state teardown returned {resp.status_code} for state '{state.name}'",
                        stacklevel=2,
                    )
            except RestAssertionError:
                raise
            except Exception as exc:
                if action == "setup":
                    raise RestAssertionError(f"Provider state setup error for state '{state.name}': {exc}") from exc
                warnings.warn(
                    f"Provider state teardown error for state '{state.name}': {exc}",
                    stacklevel=2,
                )

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        """Execute the Pact interaction: setup state, make request, verify response, teardown state."""
        await self._do_state_setup(suite, exit_stack, context, action="setup")

        session = await self.client(self.target or suite.defaults.target, exit_stack, context)
        request_args = await self.build_request_args(suite, exit_stack, context)

        resp = await session.request(**request_args)
        try:
            await self.evaluate_http_response(resp, {**context, "request": request_args})
        finally:
            session.cookies.clear()
            await self._do_state_setup(suite, exit_stack, context, action="teardown")


class PactContractsTest(BaseTest):
    """
    User-facing test type for Pact contract verification.

    At collection time, expand() loads the contract files and returns one
    PactInteractionTest per interaction. PactContractsTest.__call__ is never invoked.
    """

    pact_contracts: PactContractsParams

    @override
    def expand(self, suite_dir: Path) -> list[BaseTest]:
        """Load contract files and return one PactInteractionTest per interaction."""
        contracts_spec = self.pact_contracts.contracts
        if isinstance(contracts_spec, str):
            contracts_spec = [contracts_spec]

        result: list[BaseTest] = []

        for pattern in contracts_spec:
            matches = sorted(suite_dir.glob(pattern))
            for contract_file in matches:
                contract = _load_contract(contract_file)
                for interaction in contract.interactions:
                    endpoint = interaction.request.path
                    if interaction.request.query:
                        q = interaction.request.query
                        if isinstance(q, str):
                            endpoint = f"{endpoint}?{q}" if q else endpoint
                        else:
                            qs = urlencode(
                                {k: v[0] if len(v) == 1 else v for k, v in q.items()},
                                doseq=True,
                            )
                            endpoint = f"{endpoint}?{qs}" if qs else endpoint

                    result.append(
                        PactInteractionTest(
                            name=f"{contract.consumer.name} → {contract.provider.name}: {interaction.description}",
                            method=interaction.request.method,
                            endpoint=endpoint,
                            headers=self.pact_contracts.headers,
                            cookies=self.pact_contracts.cookies,
                            target=self.pact_contracts.target,
                            partial=self.pact_contracts.partial,
                            state_setup=self.pact_contracts.state_setup,
                            interaction=interaction,
                            contract_source=str(contract_file),
                        )
                    )

        return result

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        raise RuntimeError("PactContractsTest cannot be called directly — it must be expanded via expand() first.")


def _load_contract(path: Path) -> PactContract:
    """Load and validate a Pact contract JSON file."""
    data = _json.loads(path.read_text(encoding="utf-8"))
    return PactContract.model_validate(data)


Suite.register_test_type(PactContractsTest)
