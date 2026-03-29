from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import cast

from starlette.concurrency import run_in_threadpool

type MaybeAwaitable[T] = T | Awaitable[T]


async def resolve_awaitable[Tret, **Args](
    call: Callable[Args, MaybeAwaitable[Tret]], *args: Args.args, **kwargs: Args.kwargs
) -> Tret:
    """
    Resolve a value that may be awaitable. Non-awaitable call is run in thread pool to not block main loop. Awaitable call
    is run on main loop.
    """
    if inspect.iscoroutinefunction(call):
        return await call(*args, **kwargs)

    return await run_in_threadpool(cast(Callable[Args, Tret], call), *args, **kwargs)
