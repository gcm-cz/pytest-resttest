from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from asyncdb import BoolResult, Result, Transaction, TransactionContext
from asyncdb.factory import TransactionFactory

from pytest_resttest.test_types.db.types.protocol import TransactionContextProtocol


class CompatTransaction:
    """
    A very simple compatibility layer to adapt asyncdb Transaction to a DB-API 2.0-like cursor interface.

    It might seem strange to adapt a Transaction back to Cursor, but in this framework, when the intention is to support
    even user-provided DB-API 2.0 connections, this approach simplifies the overall design.
    """

    def __init__(self, transaction: Transaction) -> None:
        self._trx = transaction
        self._last_result: Result | None = None

    @property
    def description(self) -> Sequence[Sequence[Any]]:
        """
        Not implemented: DB-API 2.0 cursor description attribute. It is not needed, as fetchall()
        always returns dict.
        """
        # As of DB-API 2.0 spec, when description is empty, it indicates no result has been returned by last query.
        if isinstance(self._last_result, BoolResult):
            return []

        # Provide a dummy description to satisfy non-empty check.
        return [["column", None, None, None, None, None, None]]

    async def execute(self, query: str, args: Iterable[Any]) -> None:
        """
        Execute a query within the transaction.

        Args:
            query: The SQL query to execute.
            args: The arguments for the SQL query.

        """

        self._last_result = await self._trx.query(query, *args)

    async def fetchall(self) -> Sequence[Mapping[str, Any]] | Sequence[Sequence[Any]]:
        """
        Fetch all rows from the last executed query as a list of dictionaries.

        Returns:
            A list of rows, each represented as a dictionary.

        Raises:
            RuntimeError: If no query has been executed before calling this method.
        """

        if self._last_result is None:
            raise RuntimeError("Attempting to fetch rows without executing query.")

        return [row async for row in self._last_result.fetch_all_dict()]

    async def close(self) -> None:
        """
        Close the cursor and release any associated resources.
        """

        if self._last_result:
            await self._last_result.close()


class CompatTransactionContext[T: Transaction]:
    """
    Compatibility layer to provide a DB-API 2.0-like transaction context manager interface over asyncdb TransactionContext.

    If no exception occurs, the transaction is committed upon exit; otherwise, it is rolled back.
    """

    def __init__(self, transaction_context: TransactionContext[T]) -> None:
        self._txc = transaction_context
        self._tx: T | None = None

    async def __aenter__(self) -> CompatTransaction:
        self._tx = await self._txc.__aenter__()
        return CompatTransaction(self._tx)

    async def __aexit__(self, exc_type: type[BaseException] | None, exc_value: BaseException | None, traceback: Any) -> None:
        if not await self._tx.is_committed():
            if exc_type is None:
                await self._tx.commit()
            else:
                await self._tx.rollback()

        await self._txc.__aexit__(exc_type, exc_value, traceback)


class CompatFactory:
    """
    A simple compatibility layer to adapt asyncdb TransactionFactory to a DB-API 2.0-compatible interface,
    """

    def __init__(self, factory: TransactionFactory[Any, Any, Any]) -> None:
        self._factory = factory

    def transaction(self) -> TransactionContextProtocol:
        """
        Create a new transaction context.

        Returns:
            TransactionContextProtocol: The transaction context manager.
        """
        return CompatTransactionContext(self._factory.transaction())
