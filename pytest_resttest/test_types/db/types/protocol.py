from __future__ import annotations

from types import TracebackType
from typing import Protocol, runtime_checkable

from pytest_resttest.test_types.db.types.dbapi2_protocol import CursorProtocol


class TransactionContextProtocol(Protocol):
    """
    Protocol for a database transaction.
    """

    async def __aenter__(self) -> CursorProtocol: ...

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None, traceback: TracebackType | None
    ) -> None: ...


@runtime_checkable
class TransactionFactoryProtocol(Protocol):
    """
    Protocol for a transaction factory.
    """

    def transaction(self) -> TransactionContextProtocol:
        """
        Create a new transaction context.

        Returns:
            A transaction context.

        """
