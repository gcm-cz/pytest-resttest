from __future__ import annotations

import logging
from collections.abc import Mapping, Set
from contextlib import AsyncExitStack
from typing import Any, ClassVar, Literal, Self, override

from pydantic import Field, model_validator

from pytest_resttest.compare.complex_compare import complex_compare_v2
from pytest_resttest.compare.repr import boxed
from pytest_resttest.jinja.evaluate import evaluate_jinja
from pytest_resttest.models.exceptions import JinjaEvaluateError, RestAssertionError, TestConfigError, TestMalformed
from pytest_resttest.models.jinja import Jinja
from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.base import BaseTest
from pytest_resttest.test_types.db.models.query import Query
from pytest_resttest.test_types.db.models.target import DatabaseTarget, FixtureDatabaseTarget
from pytest_resttest.test_types.db.pool import TransactionFactoryPool
from pytest_resttest.test_types.db.types.dbapi2_protocol import CursorProtocol
from pytest_resttest.test_types.db.types.protocol import TransactionContextProtocol
from pytest_resttest.test_types.db.util import resolve_awaitable


class DatabaseQuery(BaseTest):
    """Test type for executing database queries."""

    __pool__: ClassVar[TransactionFactoryPool] = TransactionFactoryPool()

    target: DatabaseTarget
    queries: list[Jinja[str] | Query]
    responses: list[Jinja[list[Jinja[list[Any] | dict[str, Any]]] | Literal[True]]] | None = Field(default=None)

    partial: bool = True

    def required_fixtures(self, suite: Suite) -> Set[str]:
        """
        Returns required fixtures for this test.
        """

        fixtures = set(super().required_fixtures(suite))

        if isinstance(self.target, FixtureDatabaseTarget):
            fixtures.add(self.target.fixture)

        return fixtures

    @model_validator(mode="after")
    def validate_queries(self) -> Self:
        """
        Ensure that the number of queries matches the number of responses if responses are provided.

        Raises:
            ValueError: If the number of queries does not match the number of responses.
        """
        if self.responses and len(self.queries) != len(self.responses):
            raise ValueError("The number of queries must match the number of responses.")

        return self

    async def transaction(self, exit_stack: AsyncExitStack, context: dict[str, Any]) -> TransactionContextProtocol:
        """
        Create a transaction context for the database connection.

        Args:
            exit_stack: The exit stack to manage resource cleanup.
            context: The context for Jinja evaluation.

        Returns:
            The transaction context for database operations.
        """
        pool = self.__class__.__pool__
        return (await pool.get(self.target, exit_stack, context)).transaction()

    @staticmethod
    async def _construct_response(res: CursorProtocol) -> list[dict[str, Any]] | bool:
        if not res.description:
            return True

        out: list[dict[str, Any]] = []

        for row in await resolve_awaitable(res.fetchall):
            if isinstance(row, Mapping):
                out.append(dict(row))

            else:
                out.append({field[0]: value for field, value in zip(res.description, row, strict=True)})

        return out

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        """
        Execute the database queries and compare the results with expected responses.

        Args:
            suite: The test suite.
            exit_stack: The exit stack for resource management.
            context: The context for Jinja evaluation.

        Raises:
            RestAssertionError: If any of the query results do not match the expected responses.
            TestMalformed: If there is an error while preparing test configuration.
        """
        response: list[list[dict[str, Any]] | bool] = []

        async with await self.transaction(exit_stack, context) as trx:
            for query_idx, query in enumerate(self.queries):
                if isinstance(query, str):
                    query = Query(query=query)  # noqa: PLW2901

                errors: list[TestConfigError] = []

                try:
                    query_str = await evaluate_jinja(query.query, context)
                except Exception as exc:  # noqa: BLE001
                    errors.append(
                        JinjaEvaluateError(
                            loc=["queries", query_idx, "query"],
                            msg=f"Error evaluating template: {exc!s}",
                            input=query.query,
                        )
                    )

                args: list[Any] = []

                for arg_idx, arg in enumerate(query.args):
                    try:
                        args.append(await evaluate_jinja(arg, context) if isinstance(arg, str) else arg)
                    except Exception as exc:  # noqa: BLE001
                        errors.append(
                            JinjaEvaluateError(
                                loc=["queries", query_idx, "args", arg_idx],
                                msg=f"Error evaluating template: {exc!s}",
                                input=arg,
                            )
                        )

                if errors:
                    raise TestMalformed(errors)

                try:
                    await resolve_awaitable(trx.execute, query_str, tuple(args))
                    response.append(await self._construct_response(trx))
                except Exception as exc:
                    logging.exception(exc)
                    raise TestMalformed([
                        TestConfigError(
                            loc=["queries", query_idx],
                            type="query_error",
                            msg=f"Error executing query: {exc!s}",
                            input=query_str,
                            ctx={
                                "args": args,
                            },
                        )
                    ]) from exc

        if "responses" in self.model_fields_set:
            outcome = await complex_compare_v2(
                self.responses,
                response,
                partial_content=self.partial,
                context=context,
            )

            if outcome:
                raise RestAssertionError(boxed(str(outcome), header="Query results mismatch", color="red", attrs=["bold"]))


Suite.register_test_type(DatabaseQuery)
