from sqlite3 import Connection, connect

import pytest


@pytest.fixture
def db_fixture() -> Connection:
    """
    Fixture returning a connection to database.
    """

    return connect(":memory:", check_same_thread=False)
