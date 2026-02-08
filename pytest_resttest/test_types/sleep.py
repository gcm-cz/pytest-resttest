import asyncio
from contextlib import AsyncExitStack
from typing import Any, override

from pydantic import Field

from pytest_resttest.jinja import evaluate_jinja
from pytest_resttest.models.exceptions import TestConfigError, TestMalformed
from pytest_resttest.models.jinja import Jinja
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.base import BaseTest


class SleepTest(BaseTest):
    """Test type that sleeps for a specified duration. Always succeeds."""

    sleep: Jinja[float] = Field(
        gt=0.0,
        description="Duration to sleep in seconds. Can be a float or a Jinja2 template that evaluates to a float.",
    )

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        """
        Sleep for the specified duration.

        Args:
            suite: The test suite instance.
            exit_stack: The async exit stack for cleanup.
            context: Context dictionary for passing data between tests.

        Raises:
            TestMalformed: If the evaluated sleep duration is not an int or float (after evaluating Jinja2 template).

        """
        sleep = await evaluate_jinja(self.sleep, context) if isinstance(self.sleep, str) else self.sleep

        if not isinstance(sleep, (int, float)):
            raise TestMalformed([
                TestConfigError(
                    loc=["sleep"],
                    type="type_error",
                    msg=f"Expected sleep duration to be int or float, got {type(sleep).__name__}",
                    ctx={
                        "evaluated": sleep,
                    },
                    input=self.sleep,
                )
            ])

        await asyncio.sleep(sleep)


Suite.register_test_type(SleepTest)

__all__ = ["SleepTest"]
