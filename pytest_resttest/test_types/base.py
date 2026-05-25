from __future__ import annotations

import re
from abc import abstractmethod
from collections.abc import Set
from contextlib import AsyncExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import Field

from pytest_resttest.models.base import BaseModel

if TYPE_CHECKING:
    from pytest_resttest.models.suite import Suite


class BaseTest(BaseModel):
    """Base class for all test types in pytest-resttest."""

    name: str
    desc: str | None = Field(default=None, alias="description")
    skip: bool | str = Field(default=False)

    def required_fixtures(self, suite: Suite) -> Set[str]:  # noqa: PLR6301, ARG002
        """
        Returns a set of fixture names that are required by this test.
        This can be overridden by subclasses to specify which fixtures they require.
        """

        return set()

    def expand(self, suite_dir: Path) -> list[BaseTest] | None:  # noqa: ARG002, PLR6301
        """
        Expand this test into multiple sub-tests at collection time.

        Return a list of BaseTest instances to replace this test in the collected items.
        Return None (default) if this test is not expandable.
        """
        return None

    @abstractmethod
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        """
        Execute the test logic. Raise an exception if the test should be reported as failed.

        Args:
            suite: The test suite this test belongs to.
            exit_stack: An AsyncExitStack for managing context managers.
            context: A dictionary for sharing data between tests.

        """

    @property
    def safe_name(self) -> str:
        """
        Returns a safe name for the test, suitable for use in URLs or filenames.
        Replaces spaces with underscores and removes any non-alphanumeric characters.
        """
        return re.sub(r"[^\w]", "_", self.name)
