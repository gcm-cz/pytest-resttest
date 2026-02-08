from contextlib import AsyncExitStack
from typing import Any, override

from pytest_resttest.jinja.evaluate import evaluate_jinja_recursive
from pytest_resttest.models.exceptions import TestConfigError, TestMalformed
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.http.base import HttpTestBase


class HttpTestFormBody(HttpTestBase):
    """Represents a test, that is executed over HTTP with a form body encoded as application/x-www-form-urlencoded."""

    form: dict[str, Any]

    @override
    async def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration, including the body as form data.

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

        if self.form is not None:
            try:
                params["data"] = (
                    await evaluate_jinja_recursive(self.form, context, ["form"]) if isinstance(self.form, dict) else self.form
                )
            except TestMalformed as exc:
                errors.extend(exc.errors)

        if errors:
            raise TestMalformed(errors)

        return params


Suite.register_test_type(HttpTestFormBody)
