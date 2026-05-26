# X-Grid Request Identifier Header Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Automatically inject a human-readable `X-Grid` request identifier header into every HTTP request, surfacing it in pytest output for failed tests (always) and passing tests (with `-v`).

**Architecture:** X-Grid is generated per `YamlTest` item in `_run_test()` as `{suite_safe_name}/{test_index}/{test_safe_name}`. It flows via `context["x_grid_id"]` into `HttpTestBase.build_request_args()`, which prepends it as the first header source so user headers can override it. `WaitForSuccess` sets `context["x_grid_attempt"]` (1-indexed) before each retry; `HttpTestBase` appends `/attempt` to the header value when present. A `pytest_runtest_makereport` hookimpl attaches the ID to `report.sections`.

**Tech Stack:** Python 3.13, pytest ≥9, httpx, pydantic v2, pytest-asyncio.

---

## File Map

| File | Change |
|---|---|
| `pytest_resttest/pytest_hooks.py` | `YamlFile.collect()` adds flat idx counter; `YamlTest.__init__` gains `test_index: int`; `YamlTest._run_test()` generates + stores xgrid_id; new `pytest_runtest_makereport` hookimpl |
| `pytest_resttest/test_types/http/base.py` | `HttpTestBase.build_request_args()` prepends x-grid header from context |
| `pytest_resttest/test_types/wait_for_success.py` | `WaitForSuccess.__call__()` sets `context["x_grid_attempt"]` before each inner call |
| `tests/test_http.py` | New tests for x-grid header injection |
| `tests/test_wait_for.py` | New file — tests for x_grid_attempt context setting |

---

## Task 1: X-Grid header injection in HttpTestBase

**Files:**
- Modify: `pytest_resttest/test_types/http/base.py` (method `build_request_args`, lines ~306–400)
- Test: `tests/test_http.py`

- [ ] **Step 1: Write failing tests**

Add at the end of `tests/test_http.py`:

```python
@pytest.mark.asyncio
async def test_x_grid_header_injected_from_context() -> None:
    """x_grid_id in context → x-grid header prepended before user headers."""
    s = Suite(name="test_suite")
    t = HttpTestBase(
        name="my_test",
        endpoint="/",
        method="GET",
        headers={"Authorization": "Bearer token"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {"x_grid_id": "test_suite/0/my_test"})

    headers = params["headers"]
    # x-grid must be present
    assert ("x-grid", "test_suite/0/my_test") in headers
    # user header must also be present
    assert ("authorization", "Bearer token") in headers
    # x-grid must appear before user headers (first entry)
    x_grid_pos = next(i for i, (k, _) in enumerate(headers) if k == "x-grid")
    auth_pos = next(i for i, (k, _) in enumerate(headers) if k == "authorization")
    assert x_grid_pos < auth_pos


@pytest.mark.asyncio
async def test_x_grid_header_with_attempt_suffix() -> None:
    """x_grid_attempt in context → header value gets /{attempt} suffix."""
    s = Suite(name="test_suite")
    t = HttpTestBase(name="my_test", endpoint="/", method="GET")

    params = await t.build_request_args(
        s, AsyncExitStack(), {"x_grid_id": "test_suite/0/my_test", "x_grid_attempt": 2}
    )

    assert ("x-grid", "test_suite/0/my_test/2") in params["headers"]


@pytest.mark.asyncio
async def test_x_grid_header_absent_when_no_context_key() -> None:
    """No x_grid_id in context → no x-grid header injected."""
    s = Suite(name="test_suite")
    t = HttpTestBase(name="my_test", endpoint="/", method="GET")

    params = await t.build_request_args(s, AsyncExitStack(), {})

    headers = params.get("headers", [])
    assert not any(k == "x-grid" for k, _ in headers)


@pytest.mark.asyncio
async def test_x_grid_header_user_dict_overrides_auto() -> None:
    """User dict header x-grid overrides auto-injected value (dict-merge semantics)."""
    s = Suite(name="test_suite")
    t = HttpTestBase(
        name="my_test",
        endpoint="/",
        method="GET",
        headers={"x-grid": "custom-value"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {"x_grid_id": "test_suite/0/my_test"})

    x_grid_values = [v for k, v in params["headers"] if k == "x-grid"]
    assert x_grid_values == ["custom-value"]
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/michal.kuchta/projects/pytest-resttest
poetry run pytest tests/test_http.py::test_x_grid_header_injected_from_context tests/test_http.py::test_x_grid_header_with_attempt_suffix tests/test_http.py::test_x_grid_header_absent_when_no_context_key tests/test_http.py::test_x_grid_header_user_dict_overrides_auto -v
```

Expected: all 4 FAIL — `AssertionError` because `x-grid` header is not present.

- [ ] **Step 3: Implement X-Grid injection in `build_request_args`**

In `pytest_resttest/test_types/http/base.py`, locate `build_request_args` (around line 306). Find the `params["headers"] = await self._process_headers(...)` block (around line 363) and replace it:

```python
        try:
            x_grid_id = context.get("x_grid_id")
            x_grid_sources: list[tuple[list[str | int], Any]] = []
            if x_grid_id is not None:
                attempt = context.get("x_grid_attempt")
                x_grid_value = f"{x_grid_id}/{attempt}" if attempt is not None else str(x_grid_id)
                x_grid_sources = [(["x_grid"], {"x-grid": x_grid_value})]

            params["headers"] = await self._process_headers(
                [
                    *x_grid_sources,
                    (["defaults", "headers"], suite.defaults.headers or []),
                    (["headers"], self.headers or []),
                ],
                context,
            )

            if not params["headers"]:
                params.pop("headers", None)

        except TestMalformed as exc:
            errors.extend(exc.errors)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
poetry run pytest tests/test_http.py -v
```

Expected: all tests PASS including the 4 new ones.

- [ ] **Step 5: Commit**

```bash
git add tests/test_http.py pytest_resttest/test_types/http/base.py
git commit -m "feat: inject X-Grid header from context in HttpTestBase"
```

---

## Task 2: WaitForSuccess sets x_grid_attempt

**Files:**
- Modify: `pytest_resttest/test_types/wait_for_success.py`
- Test: `tests/test_wait_for.py` (new file)

- [ ] **Step 1: Write failing test**

Create `tests/test_wait_for.py`:

```python
from contextlib import AsyncExitStack
from typing import Any, override

import pytest

from pytest_resttest import Suite
from pytest_resttest.test_types.base import BaseTest
from pytest_resttest.test_types.wait_for_success import WaitForSuccess


class _AlwaysFailTest(BaseTest):
    """Test helper that records x_grid_attempt from context on each call then raises."""

    attempts_seen: list[int] = []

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
```

- [ ] **Step 2: Run test to verify it fails**

```bash
poetry run pytest tests/test_wait_for.py -v
```

Expected: FAIL — `AssertionError: assert [None, None, None] == [1, 2, 3]` (x_grid_attempt not being set yet).

- [ ] **Step 3: Implement x_grid_attempt in WaitForSuccess**

In `pytest_resttest/test_types/wait_for_success.py`, locate the `while` loop in `__call__` (around line 77). Add one line before the inner `await self.wait_for(...)`:

```python
        while (attempt < max_attempts) if max_attempts is not None else True:
            try:
                context["x_grid_attempt"] = attempt + 1
                await self.wait_for(suite, exit_stack, context)
                return  # noqa: TRY300  # Success
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
poetry run pytest tests/test_wait_for.py -v
```

Expected: both tests PASS.

- [ ] **Step 5: Run full test suite to check no regressions**

```bash
poetry run pytest tests/ -v
```

Expected: all tests PASS.

- [ ] **Step 6: Commit**

```bash
git add tests/test_wait_for.py pytest_resttest/test_types/wait_for_success.py
git commit -m "feat: set x_grid_attempt in context per WaitForSuccess retry"
```

---

## Task 3: YamlTest generates and stores xgrid_id; pytest output hook

**Files:**
- Modify: `pytest_resttest/pytest_hooks.py`

This task modifies pytest internals (`YamlFile`, `YamlTest`, hooks). Unit testing requires pytest's `pytester` which would add significant test infrastructure. Verify via existing e2e tests and a manual smoke check in Step 5.

- [ ] **Step 1: Add `test_index` to `YamlTest.__init__`**

In `pytest_resttest/pytest_hooks.py`, locate `YamlTest.__init__` (around line 174). Add `test_index: int = 0` to the explicit keyword parameters and store it:

```python
    def __init__(
        self,
        name: str,
        parent: YamlFile,
        *args: Any,
        suite: Suite,
        spec: BaseTest,
        lineno: int | None = None,
        test_index: int = 0,
        **kwargs: Any,
    ) -> None:
        super().__init__(name, parent, *args, callobj=self._run_test, originalname=name, **kwargs)  # type: ignore[misc]

        self.suite = suite
        self.spec = spec
        self.lineno = lineno
        self.test_index = test_index
        self.xgrid_id: str | None = None
        self.add_marker(pytest.mark.asyncio(loop_scope="module"), append=False)
        # ... rest of __init__ unchanged
```

- [ ] **Step 2: Update `YamlTest._run_test()` to generate and store xgrid_id**

Locate `_run_test` in `YamlTest` (around line 206). Replace the method body:

```python
    async def _run_test(self) -> None:
        stack, context = cast(tuple[AsyncExitStack, dict[str, Any]], self.funcargs.get("_setup_suite"))
        context["fixtures"] = self.funcargs

        x_grid_id = f"{self.suite.safe_name}/{self.test_index}/{self.spec.safe_name}"
        self.xgrid_id = x_grid_id
        context["x_grid_id"] = x_grid_id

        await self.suite.run_test(self.spec, stack, context)
```

- [ ] **Step 3: Update `YamlFile.collect()` to pass `test_index`**

Locate `collect` in `YamlFile` (around line 134). Replace the method:

```python
    def collect(self) -> Generator[YamlTest]:
        idx = 0
        for spec in self.rest_suite.tests:
            expanded = spec.expand(self.path.parent)
            if expanded is not None:
                for sub_spec in expanded:
                    yield YamlTest.from_parent(
                        self,
                        name=sub_spec.safe_name,
                        suite=self.rest_suite,
                        spec=sub_spec,
                        test_index=idx,
                    )
                    idx += 1
            else:
                yield YamlTest.from_parent(
                    self,
                    name=spec.safe_name,
                    suite=self.rest_suite,
                    spec=spec,
                    test_index=idx,
                )
                idx += 1
```

- [ ] **Step 4: Add `pytest_runtest_makereport` hookimpl**

At the module level in `pytest_resttest/pytest_hooks.py`, after the imports and before the class definitions, add:

```python
from collections.abc import Generator

import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo) -> Generator[None, None, None]:
    outcome = yield
    if call.when == "call" and hasattr(item, "xgrid_id") and item.xgrid_id is not None:
        report = outcome.get_result()
        report.sections.append(("X-Grid", item.xgrid_id))
```

Note: `Generator` is already imported at the top of the file (`from collections.abc import AsyncGenerator, Callable, Generator`). Add this function after the imports, before `class YamlFile`.

- [ ] **Step 5: Run full test suite to verify no regressions**

```bash
poetry run pytest tests/ -v
```

Expected: all tests PASS.

- [ ] **Step 6: Smoke test — verify X-Grid appears in failure output**

Run one of the existing example e2e tests with forced failure to see the X-Grid section. Or run any existing yaml-based test with `-v`:

```bash
poetry run pytest tests/test_e2e.py -v 2>&1 | head -60
```

Expected: test runs complete. If any yaml test fails, the output includes an `X-Grid` section with a value like `test_suite_name/0/test_name`.

- [ ] **Step 7: Commit**

```bash
git add pytest_resttest/pytest_hooks.py
git commit -m "feat: generate X-Grid id per YamlTest, attach to pytest report sections"
```

---

## Task 4: Final integration check

- [ ] **Step 1: Run the full test suite**

```bash
poetry run pytest tests/ -v
```

Expected: all tests PASS. Zero failures. Zero errors.

- [ ] **Step 2: Run linters**

```bash
poetry run ruff check pytest_resttest/pytest_hooks.py pytest_resttest/test_types/http/base.py pytest_resttest/test_types/wait_for_success.py tests/test_http.py tests/test_wait_for.py
poetry run ruff format --check pytest_resttest/ tests/
```

Fix any issues reported.

- [ ] **Step 3: Final commit if linter fixes were needed**

```bash
git add -u
git commit -m "fix: linters"
```
