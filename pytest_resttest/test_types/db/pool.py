import importlib
from contextlib import AsyncExitStack
from typing import Any

from asyncdb.aiomysql import TransactionFactory
from asyncdb.factory import TransactionFactory as GenericTransactionFactory

from pytest_resttest.jinja.evaluate import evaluate_jinja
from pytest_resttest.models.exceptions import TestConfigError, TestMalformed
from pytest_resttest.test_types.db.models.mysql import MySQLConfig
from pytest_resttest.test_types.db.models.target import FixtureDatabaseTarget, ImportDatabaseTarget
from pytest_resttest.test_types.db.types.asyncdb_compat import CompatFactory
from pytest_resttest.test_types.db.types.dbapi2_compat import DbApi2Factory
from pytest_resttest.test_types.db.types.dbapi2_protocol import DbApi2Protocol
from pytest_resttest.test_types.db.types.protocol import TransactionFactoryProtocol
from pytest_resttest.test_types.db.util import resolve_awaitable


class TransactionFactoryPool:
    """
    A pool manager for TransactionFactory instances, supporting both asyncdb TransactionFactory
    and DB-API 2.0-compatible instances.
    """

    def __init__(self) -> None:
        self._pool_cache: dict[tuple[str, int, str, str, str] | str, TransactionFactoryProtocol] = {}

    @staticmethod
    def _make_compat(instance: Any, exit_stack: AsyncExitStack) -> TransactionFactoryProtocol:
        if isinstance(instance, GenericTransactionFactory):
            exit_stack.push_async_callback(instance.pool.close)
            return CompatFactory(instance)

        if isinstance(instance, DbApi2Protocol):
            exit_stack.push_async_callback(resolve_awaitable, instance.close)
            return DbApi2Factory(instance)

        raise TypeError(f"Unsupported database engine: {type(instance)}.")

    async def get(
        self,
        config: MySQLConfig | ImportDatabaseTarget | FixtureDatabaseTarget,
        exit_stack: AsyncExitStack,
        context: dict[str, Any],
    ) -> TransactionFactoryProtocol:
        """
        Get a transaction factory based on configuration.

        Args:
            config: Database configuration or import target.
            exit_stack: Exit stack for resource management.
            context: Jinja2 context.

        Returns:
            A TransactionFactoryProtocol instance based on given config.

        Raises:
            TestMalformed: If the config does not specify valid database connection information.
        """

        if isinstance(config, MySQLConfig):
            target = await config.evaluate_jinja(context)

            key: tuple[str, int, str, str, str] | str = (
                target.host,
                target.port,
                target.user,
                target.password,
                target.database,
            )

            if key not in self._pool_cache:
                instance = TransactionFactory(target)
                exit_stack.push_async_callback(instance.pool.close)
                self._pool_cache[key] = self._make_compat(instance, exit_stack)
        elif isinstance(config, FixtureDatabaseTarget):
            key = config.fixture
            if key not in self._pool_cache:
                db = context.get("fixtures", {})[key]
                if not db or not isinstance(db, (GenericTransactionFactory, DbApi2Protocol)):
                    raise TestMalformed([
                        TestConfigError(
                            loc=["target", "fixture"],
                            type="type_error",
                            msg=f"Fixture '{key}' does not return a valid database connection.",
                            input=str(type(db)),
                        )
                    ])

                self._pool_cache[key] = self._make_compat(db, exit_stack)
        else:
            key = str(await evaluate_jinja(config.import_name, context))
            if key not in self._pool_cache:
                module, symbol = key.rsplit(":", 1)
                imported_module = importlib.import_module(module)
                instance = getattr(imported_module, symbol)

                if isinstance(instance, GenericTransactionFactory):
                    exit_stack.push_async_callback(instance.pool.close)

                else:
                    exit_stack.push_async_callback(resolve_awaitable, instance.close)

                self._pool_cache[key] = self._make_compat(instance, exit_stack)

        return self._pool_cache[key]
