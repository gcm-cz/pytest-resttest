from contextlib import AsyncExitStack
from typing import Any, override

from pydantic import Field

from pytest_resttest.compare.complex_compare import complex_compare_v2
from pytest_resttest.jinja import evaluate_jinja, evaluate_jinja_recursive
from pytest_resttest.models.exceptions import JinjaEvaluateError, RestAssertionError, TestMalformed
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.base import BaseTest


class EvaluateTest(BaseTest):
    """Evaluate a template and optionally compare it with result."""

    template: str = Field(
        description="Jinja template to evaluate.",
    )
    result: Any = Field(
        default=None,
        description="Expected result to compare with the evaluated template. If not provided, no comparison is done.",
    )

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        """
        Evaluate the template with optional result comparison.

        Args:
            suite: The test suite that is executing this test.
            exit_stack: The async exit stack for cleanup.
            context: Context dictionary for passing data between tests.

        Raises:
            TestMalformed: If there is an error evaluating the Jinja template.
            RestAssertionError: If the evaluated result does not match the expected result.

        """
        try:
            evaluated_result = await evaluate_jinja(self.template, context)
        except Exception as exc:
            raise TestMalformed([JinjaEvaluateError(loc=["template"], msg=str(exc), input=self.template)]) from exc

        if "result" in self.model_fields_set:
            try:
                if isinstance(self.result, (str, dict, list)):
                    expected_result = await evaluate_jinja_recursive(self.result, context)
                else:
                    expected_result = self.result
            except Exception as exc:
                raise TestMalformed([JinjaEvaluateError(loc=["result"], msg=str(exc), input=self.result)]) from exc

            errors = await complex_compare_v2(expected_result, evaluated_result, partial_content=False, context={**context})
            if errors:
                raise RestAssertionError("\n".join(["Test failed:", *errors]))


Suite.register_test_type(EvaluateTest)

__all__ = ["EvaluateTest"]
