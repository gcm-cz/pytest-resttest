from __future__ import annotations

from types import TracebackType

from pytest_resttest.test_types.db.types.dbapi2_protocol import CursorProtocol, DbApi2Protocol
from pytest_resttest.test_types.db.types.protocol import TransactionContextProtocol, TransactionFactoryProtocol
from pytest_resttest.test_types.db.util import resolve_awaitable


class DbApi2Factory(TransactionFactoryProtocol):
    """
    A TransactionFactoryProtocol implementation for DB-API 2.0-compatible database connections.
    """

    def __init__(self, dbapi: DbApi2Protocol) -> None:
        self._dbapi = dbapi

    def transaction(self) -> TransactionContextProtocol:
        """
        Create a new transaction context for the DB-API 2.0-compatible database connection.

        Returns:
            TransactionContextProtocol for providing transactional-like behavior.

        """

        return SimpleCursorContext(self._dbapi)


class SimpleCursorContext:
    """
    Simple context manager for a database cursor.
    """

    def __init__(self, api: DbApi2Protocol) -> None:
        self._api = api
        self._cursor: CursorProtocol | None = None

    async def __aenter__(self) -> CursorProtocol:
        self._cursor = await resolve_awaitable(self._api.cursor)
        return self._cursor

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None, traceback: TracebackType | None
    ) -> None:
        if exc_type is None:
            await resolve_awaitable(self._api.commit)
        else:
            await resolve_awaitable(self._api.rollback)

        await resolve_awaitable(self._cursor.close)
