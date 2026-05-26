from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Self, override

from pydantic import model_validator

from pytest_resttest.jinja.evaluate import evaluate_jinja
from pytest_resttest.models import BaseModel
from pytest_resttest.models.exceptions import JinjaEvaluateError, TestConfigError, TestMalformed
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.http.base import HttpTestBase


class UploadRawPath(BaseModel):
    """Model specifying the request body should be loaded from file."""

    path: Path

    _content: bytes

    @model_validator(mode="after")
    def _load_file_from_path(self) -> Self:
        with self.path.open("rb") as f:
            self._content = f.read()

        return self

    @property
    def content(self) -> bytes:
        """Return content of the file specified by path."""
        return self._content


class HttpTestPlainBody(HttpTestBase):
    """Represents a test, that is executed over HTTP with a plain body."""

    body: str | bytes | UploadRawPath | None = None

    async def _resolve_body(self, context: dict[str, Any]) -> bytes | str | None:
        if isinstance(self.body, str):
            return await evaluate_jinja(self.body, context)
        if isinstance(self.body, bytes):
            return self.body
        if isinstance(self.body, UploadRawPath):
            return self.body.content
        return None

    @override
    async def build_request_args(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> dict[str, Any]:
        """
        Build the HTTP request arguments from the test configuration, including the body as plaintext.

        Args:
            suite: The test suite containing the test.
            exit_stack: An async exit stack for managing context.
            context: The context for Jinja2 evaluation.

        Returns:
            A dictionary of HTTP request arguments for the httpx request.

        Raises:
            TestMalformed: If there are errors in evaluating the body or other parameters.

        """
        errors: list[TestConfigError] = []

        try:
            params = await super().build_request_args(suite, exit_stack, context)
        except TestMalformed as exc:
            errors.extend(exc.errors)
            params = {}

        if "body" in self.model_fields_set:
            try:
                params["content"] = await self._resolve_body(context)
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    JinjaEvaluateError(
                        loc=["body"],
                        msg=str(exc),
                        input=self.body,
                    )
                )

        if errors:
            raise TestMalformed(errors)

        return params


Suite.register_test_type(HttpTestPlainBody)
