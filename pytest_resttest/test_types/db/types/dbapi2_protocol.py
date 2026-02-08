from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Protocol, runtime_checkable

from pytest_resttest.test_types.db.util import MaybeAwaitable


class CursorProtocol(Protocol):
    """Protocol for DB-API 2.0 compliant cursor."""

    @property
    def description(self) -> Sequence[Sequence[Any]]:
        """Return the description of the columns in the result set."""

    def execute(self, query: str, args: Iterable[Any]) -> MaybeAwaitable[Any]:
        """Execute a database operation (query or command)."""

    def fetchall(self) -> MaybeAwaitable[Sequence[Mapping[str, Any]] | Sequence[Sequence[Any]]]:
        """Fetch all (remaining) rows of a query result."""

    def close(self) -> MaybeAwaitable[Any]:
        """Close the cursor and free the resources."""


@runtime_checkable
class DbApi2Protocol(Protocol):
    """Protocol for DB-API 2.0 compliant database connection."""

    def cursor(self) -> MaybeAwaitable[CursorProtocol]:
        """Return a new cursor object using the connection."""

    def commit(self) -> MaybeAwaitable[Any]:
        """Commit any pending transaction to the database."""

    def rollback(self) -> MaybeAwaitable[Any]:
        """Roll back to the start of any pending transaction."""

    def close(self) -> MaybeAwaitable[Any]:
        """Close the database connection."""
