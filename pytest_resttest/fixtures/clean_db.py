from collections.abc import AsyncGenerator, Set
from contextlib import AsyncExitStack
from enum import StrEnum
from typing import Any

from pydantic import Field

from pytest_resttest.models.fixture import FixtureParams, FixtureType
from pytest_resttest.models.jinja import Jinja
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.db import DatabaseQuery, DatabaseTarget, Query
from pytest_resttest.test_types.db.models.target import FixtureDatabaseTarget


class CleanupMode(StrEnum):
    """When to run the cleanup queries."""

    BEFORE = "before"  # Run before the test suite
    AFTER = "after"  # Run after the test suite
    BOTH = "both"  # Run before and after the test suite


class CleanQueries(FixtureParams):
    """Model for defining cleanup queries to run before or after a test suite."""

    target: DatabaseTarget
    queries: list[Jinja[str] | Query] = Field(default=[])
    mode: CleanupMode = CleanupMode.BEFORE

    def required_fixtures(self, suite: Suite) -> Set[str]:
        """
        Returns required fixtures for this fixture.
        If the target is a fixture database target, add that fixture to the required fixtures.

        Args:
            suite: The test suite.

        Returns:
            A set of required fixture names.
        """

        fixtures = set(super().required_fixtures(suite))

        if isinstance(self.target, FixtureDatabaseTarget):
            fixtures.add(self.target.fixture)

        return fixtures


async def clean_db(
    suite: Suite,
    exit_stack: AsyncExitStack,
    context: dict[str, Any],
    params: CleanQueries,
) -> AsyncGenerator[None]:
    """
    Fixture to clean the database before running tests.
    This fixture should be used at the suite level.

    Args:
        suite: The test suite.
        exit_stack: The exit stack for managing async context.
        context: Jinja2 context.
        params: Fixture arguments.

    """
    query = DatabaseQuery(name="Cleanup database", target=params.target, queries=params.queries, description=None)

    if params.mode in {CleanupMode.BEFORE, CleanupMode.BOTH}:
        await query(suite, exit_stack, context)

    # Yield control back to the test runner
    yield

    if params.mode in {CleanupMode.AFTER, CleanupMode.BOTH}:
        await query(suite, exit_stack, context)


Suite.register_fixture("CleanDB", FixtureType.SUITE, clean_db, CleanQueries)
