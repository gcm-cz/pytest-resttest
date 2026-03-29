from contextlib import AsyncExitStack
from typing import Any, override

import orjson
from pydantic import Field

from pytest_resttest.jinja.evaluate import evaluate_jinja_recursive
from pytest_resttest.models.exceptions import TestConfigError, TestMalformed
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.http.base import HttpTestBase


class HttpTestJsonBody(HttpTestBase):
    """Represents a test, that is executed over HTTP with a JSON body, encoded as application/json."""

    # This needs to be named differently, as pydantic still contains a `json()` method on models as backward
    # compatible layer with Pydantic v1.
    json_data: dict[str, Any] | list[Any] | str | int | float = Field(alias="json")

    @override
    async def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration, including the body as JSON data.

        Args:
            suite: The test suite the test belongs to.
            exit_stack: An async exit stack for managing context.
            context: The context for Jinja template evaluation.

        Returns:
            A dictionary of request arguments for the httpx request.

        Raises:
            TestMalformed: If there are errors in building the request arguments.

        """
        errors: list[TestConfigError] = []

        try:
            params = await super().build_request_args(suite, exit_stack, context)
        except TestMalformed as exc:
            errors.extend(exc.errors)
            params = {}

        try:
            params.setdefault("headers", []).append(("Content-Type", "application/json"))
            params["content"] = orjson.dumps(
                await evaluate_jinja_recursive(self.json_data, context, ["json"])
                if isinstance(self.json_data, (str, dict, list))
                else self.json_data
            )
        except TestMalformed as exc:
            errors.extend(exc.errors)

        if errors:
            raise TestMalformed(errors)

        return params


Suite.register_test_type(HttpTestJsonBody)
