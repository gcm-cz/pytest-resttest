import asyncio
from collections.abc import Set
from contextlib import AsyncExitStack
from typing import Annotated, Any, override

from pydantic import BeforeValidator, Field, SerializeAsAny

from pytest_resttest.jinja.evaluate import evaluate_jinja, is_template_string
from pytest_resttest.models.exceptions import TestConfigError, TestMalformed
from pytest_resttest.models.jinja import Jinja
from pytest_resttest.models.suite import Suite, validate_test_types
from pytest_resttest.test_types.base import BaseTest


class WaitForSuccess(BaseTest):
    """Try to run the test until it succeeds or the maximum number of retries is reached."""

    max_attempts: Jinja[int | None] = Field(
        default=None,
        description="Maximum number of attempts to run the test. If None, will retry indefinitely. Can contain Jinja2 template, "
        "which will be evaluated at the start of the test.",
    )
    delay_seconds: Jinja[float] = Field(
        default=1.0,
        description="Number of seconds to wait between attempts. Can contain Jinja2 template, which will be evaluated before "
        "each sleep.",
    )

    wait_for: Annotated[SerializeAsAny[BaseTest], BeforeValidator(validate_test_types)]

    @override
    def required_fixtures(self, suite: Suite) -> Set[str]:
        """
        Returns required fixtures for this test suite.
        """

        return {
            *super().required_fixtures(suite),
            *self.wait_for.required_fixtures(suite),
        }

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        """
        Wait for specified test to succeed. Wait `delay_seconds` between attempts. When test is failing after `max_attempts`,
        this test fails.

        Args:
            suite: The test suite containing this test.
            exit_stack: An async exit stack for managing context.
            context: The context for the test execution.

        Raises:
            TestMalformed: If the test to wait for is malformed.

            Any exception raised from the inner test, when max attempts are reached.

        """
        max_attempts = self.max_attempts

        if isinstance(max_attempts, str) and is_template_string(max_attempts):
            max_attempts = await evaluate_jinja(max_attempts, context)

        if max_attempts is not None and not isinstance(max_attempts, int):
            raise TestMalformed([
                TestConfigError(
                    loc=["max_attempts"],
                    type="type_error",
                    msg="Must be an integer or None",
                    ctx={"evaluated": max_attempts},
                    input=self.max_attempts,
                )
            ])

        attempt = 0

        while (attempt < max_attempts) if max_attempts is not None else True:
            try:
                context["x_grid_attempt"] = attempt + 1
                await self.wait_for(suite, exit_stack, context)
                return  # noqa: TRY300  # Success
            except TestMalformed:
                # Test malformed means that there is something wrong with the test itself, so we should not retry.
                raise
            except Exception:
                attempt += 1

                if max_attempts is not None and attempt >= max_attempts:
                    raise  # Re-raise the last exception

                delay_seconds = self.delay_seconds

                if isinstance(delay_seconds, str) and is_template_string(delay_seconds):
                    delay_seconds = await evaluate_jinja(delay_seconds, context)

                if not isinstance(delay_seconds, (int, float)):
                    raise TestMalformed([  # noqa: B904  # This is an error in exception handling.
                        TestConfigError(
                            loc=["delay_seconds"],
                            type="type_error",
                            msg="Must be a number",
                            ctx={"evaluated": delay_seconds},
                            input=self.delay_seconds,
                        )
                    ])

                await asyncio.sleep(delay_seconds)


Suite.register_test_type(WaitForSuccess)

__all__ = ["WaitForSuccess"]
