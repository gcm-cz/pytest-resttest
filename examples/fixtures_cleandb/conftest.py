import logging
from sqlite3 import Connection
from typing import Any

import pytest


class LoggingConn(Connection):
    def __call__(self, sql: str) -> Any:
        logging.info("Executing SQL: %s", sql)
        return super().__call__(sql)


@pytest.fixture(scope="module")
def sqlite() -> Connection:
    logging.info("Creating in-memory SQLite database connection.")

    return LoggingConn(":memory:", check_same_thread=False)
