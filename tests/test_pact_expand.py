from pathlib import Path

import pytest

from pytest_resttest.test_types.base import BaseTest


class NonExpandableTest(BaseTest):
    """Stub test that is not expandable."""

    async def __call__(self, suite, exit_stack, context):  # type: ignore[override]
        pass


def test_base_test_expand_returns_none() -> None:
    t = NonExpandableTest(name="t")
    assert t.expand(Path(".")) is None
