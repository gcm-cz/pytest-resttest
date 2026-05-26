from contextlib import AsyncExitStack
from io import BytesIO
from pathlib import Path
from typing import IO, Any, Self, override

from pydantic import Field, model_validator

from pytest_resttest.jinja.evaluate import evaluate_jinja
from pytest_resttest.models import BaseModel
from pytest_resttest.models.exceptions import TestConfigError, TestMalformed
from pytest_resttest.models.jinja import Jinja
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.http.form import HttpTestFormBody


class UploadFile(BaseModel):
    """Model representing uploaded file, where file content is part of the test file."""

    filename: str | None = Field(default=None)
    content: Jinja[bytes]
    content_type: str | None = Field(default=None, alias="contentType")


class UploadPath(BaseModel):
    """Model representing uploaded file, where file content is loaded from disk."""

    filename: str | None = Field(default=None)
    path: Path
    content_type: str | None = Field(default=None, alias="contentType")

    _content: bytes

    @model_validator(mode="after")
    def _load_file_content(self) -> Self:
        self._content = self.path.read_bytes()
        return self

    @property
    def content(self) -> bytes:
        """Return content of the file specified by path."""
        return self._content


class HttpTestFileUpload(HttpTestFormBody):
    """Represents a test, that is executed over HTTP with a file upload form body encoded as multipart/form-data."""

    # Contrary to parent class, form data here are optional, as the files is the required field in this test type.
    form: dict[str, Any] | None = Field(default=None)

    files: dict[str, UploadFile | UploadPath] | list[tuple[str, UploadFile | UploadPath]]

    async def _build_files(
        self, exit_stack: AsyncExitStack, context: dict[str, Any]
    ) -> list[tuple[str, tuple[str | None, IO[bytes], str | None]]]:
        files: list[tuple[str, tuple[str | None, IO[bytes], str | None]]] = []
        for field_name, file_info in self.files.items() if isinstance(self.files, dict) else self.files:
            if isinstance(file_info.content, str):
                content: IO[bytes] = BytesIO(await evaluate_jinja(file_info.content, context))
            else:
                content = BytesIO(file_info.content)
            exit_stack.callback(content.close)
            files.append((field_name, (file_info.filename, content, file_info.content_type)))
        return files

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

        try:
            params["files"] = await self._build_files(exit_stack, context)
        except TestMalformed as exc:  # pragma: no cover
            errors.extend(exc.errors)

        if errors:
            raise TestMalformed(errors)

        return params


Suite.register_test_type(HttpTestFileUpload)
