import logging
from collections.abc import AsyncGenerator, Generator

import pytest
import pytest_asyncio


@pytest.fixture
def my_fixture() -> str:
    logging.warning("Fixture called.")
    return "fixture value"


@pytest.fixture
def fixture_with_yield() -> Generator[str]:
    yield "yielded fixture value"


@pytest_asyncio.fixture
async def async_fixture() -> str:
    return "async fixture value"


@pytest_asyncio.fixture
async def async_fixture_with_yield() -> AsyncGenerator[str]:
    yield "async yielded fixture value"
