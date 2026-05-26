from contextlib import AsyncExitStack
from typing import Any, override

import pytest

from pytest_resttest import Suite
from pytest_resttest.test_types.base import BaseTest
from pytest_resttest.test_types.wait_for_success import WaitForSuccess


class _AlwaysFailTest(BaseTest):
    """Test helper that records x_grid_attempt from context on each call then raises."""

    attempts_seen: list[int | None] = []  # noqa: RUF012  # Pydantic creates fresh list per instance

    @override
    async def __call__(self, suite: Suite, exit_stack: AsyncExitStack, context: dict[str, Any]) -> None:
        self.attempts_seen.append(context.get("x_grid_attempt"))
        raise AssertionError("always fails")


@pytest.mark.asyncio
async def test_wait_for_success_sets_x_grid_attempt_1indexed() -> None:
    """WaitForSuccess sets context["x_grid_attempt"] = 1 on first attempt, 2 on second, etc."""
    suite = Suite(name="s")
    inner = _AlwaysFailTest(name="inner")

    wfs = WaitForSuccess(name="wfs", max_attempts=3, wait_for=inner)

    with pytest.raises(AssertionError, match="always fails"):
        await wfs(suite, AsyncExitStack(), {"x_grid_id": "s/0/wfs"})

    assert inner.attempts_seen == [1, 2, 3]


@pytest.mark.asyncio
async def test_wait_for_success_x_grid_attempt_starts_at_1_with_empty_context() -> None:
    """x_grid_attempt starts at 1 even when context has no pre-existing x_grid_attempt."""
    suite = Suite(name="s")
    inner = _AlwaysFailTest(name="inner")

    wfs = WaitForSuccess(name="wfs", max_attempts=2, wait_for=inner)

    with pytest.raises(AssertionError):
        await wfs(suite, AsyncExitStack(), {})  # no x_grid_id or x_grid_attempt in context

    assert inner.attempts_seen == [1, 2]
