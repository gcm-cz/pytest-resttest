from __future__ import annotations

import os
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import AsyncExitStack
from functools import partial
from inspect import Parameter, Signature
from pathlib import Path, PosixPath
from typing import Any, cast, override

import pytest
from _pytest._code.code import ExceptionInfo, TerminalRepr, TracebackStyle
from pytest_asyncio.plugin import Coroutine, _make_asyncio_fixture_function  # noqa: PLC2701

from pytest_resttest import FixtureType
from pytest_resttest.models import Suite
from pytest_resttest.models.exceptions import RestAssertionError, TestMalformed
from pytest_resttest.models.fixture import ParametrizedFixture
from pytest_resttest.test_types.base import BaseTest
from pytest_resttest.test_types.pact.record import RECORD_OPTION


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]) -> Generator[None, Any]:
    """Attach X-Grid identifier to test report sections when available."""
    outcome = yield
    if call.when == "call" and hasattr(item, "xgrid_id") and item.xgrid_id is not None:
        report = outcome.get_result()
        report.sections.append(("X-Grid", item.xgrid_id))


class YamlFile(pytest.Module):
    """Represents a pytest node for a YAML test suite."""

    # pylint: disable=too-many-ancestors

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.rest_suite: Suite = Suite.load_suite_from_file(self.path)
        self.rest_context: dict[str, Any] = {}

        if self.rest_suite.skip:
            self.add_marker(pytest.mark.skip(reason="Suite skipped." if self.rest_suite.skip is True else self.rest_suite.skip))

        self.add_marker(pytest.mark.asyncio(loop_scope="module"), append=False)

        _make_asyncio_fixture_function(self._setup_suite, loop_scope="module")

        self.session._fixturemanager._register_fixture(  # noqa: SLF001
            name="_setup_suite",
            scope="module",
            func=self._setup_suite,
            nodeid=self.nodeid,
            autouse=True,
        )

        self.session._fixturemanager._register_fixture(  # noqa: SLF001
            name="exit_stack",
            scope="module",
            func=lambda: self.rest_suite.stack,
            nodeid=self.nodeid,
        )

        for name, (scope, fixture_callable, params_type) in Suite.__fixture_types__.items():
            if params_type is not None:
                # Try to find fixture in the suite's requested fixtures, and if found, prepare that fixture to be
                # evaluated.
                for idx, fixture in enumerate(self.rest_suite.fixtures):
                    if isinstance(fixture, ParametrizedFixture) and fixture.name == name:
                        fixture.name = f"_suite_fixture_{name}_{idx}"

                        def _fixture_wrapper(
                            suite: Suite,
                            fixture: ParametrizedFixture,
                            fixture_callable: Callable[..., Any],
                            context: dict[str, Any],
                        ) -> Callable[..., Any]:
                            async def _wrapper(**fixture_data: Any) -> AsyncGenerator[Any]:
                                fixtures = {**context.get("fixtures", {}), **fixture_data}

                                out = fixture_callable(
                                    suite=suite,
                                    context={
                                        **{key: val for key, val in context.items() if key != "fixtures"},
                                        "fixtures": fixtures,
                                    },
                                    params=fixture.params,
                                    exit_stack=suite.stack,
                                )

                                async for item in out:
                                    yield item

                            _wrapper.__signature__ = Signature([  # type: ignore[attr-defined]
                                Parameter(name=fixture_name, kind=Parameter.POSITIONAL_OR_KEYWORD)
                                for fixture_name in fixture.params.required_fixtures(suite=self.rest_suite)
                            ])
                            _wrapper.__name__ = fixture.name

                            return _wrapper

                        wrapper = _fixture_wrapper(self.rest_suite, fixture, fixture_callable, self.rest_context)
                        _make_asyncio_fixture_function(wrapper, loop_scope="module")

                        self.session._fixturemanager._register_fixture(  # noqa: SLF001
                            name=fixture.name,
                            scope="module" if scope == FixtureType.SUITE else "function",
                            func=wrapper,
                            nodeid=self.nodeid,
                        )

            # Register parameter-less fixture to be used when requested.
            if params_type is None:
                func = partial(
                    fixture_callable,
                    suite=self.rest_suite,
                    context=self.rest_context,
                )
                func.__name__ = name  # type: ignore[attr-defined]
                _make_asyncio_fixture_function(func, loop_scope="module")

                self.session._fixturemanager._register_fixture(  # noqa: SLF001
                    name=name,
                    scope="module" if scope == FixtureType.SUITE else "function",
                    func=func,
                    nodeid=self.nodeid,
                )

    async def _setup_suite(self) -> AsyncGenerator[tuple[AsyncExitStack, dict[str, Any]]]:
        """
        Fixture used to do async setup and teardown of the suite.

        Yields:
            A tuple containing the AsyncExitStack for managing async context and a dictionary for storing context data across
            fixtures and tests, for Jinja templates.
        """
        async with AsyncExitStack() as stack:
            self.rest_context.update(await self.rest_suite.setup(stack))
            try:
                yield stack, self.rest_context
            finally:
                await self.rest_suite.teardown(stack)

    def collect(self) -> Generator[YamlTest]:
        """
        Collect YAML files.

        Yields:
            The collected YAML test cases.

        """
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

    def reportinfo(self) -> tuple[os.PathLike[str] | str, int | None, str]:
        """
        Return the file path and the number of tests.

        Returns:
            A tuple containing the file path, line number (0), and suite name.

        """
        return self.path, 0, self.rest_suite.name


class YamlTest(Coroutine):
    """Represents a single test case within a YAML test suite."""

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

        if self.spec.skip:
            self.add_marker(pytest.mark.skip(reason="Skipped." if self.spec.skip is True else self.spec.skip))

        self.fixturenames = [
            *self.session._fixturemanager._getautousenames(self),  # noqa: SLF001
            *(
                subfixture
                for fixture in self.suite.fixtures
                if isinstance(fixture, ParametrizedFixture)
                for subfixture in fixture.params.required_fixtures(suite)
            ),
            *(fixture if isinstance(fixture, str) else fixture.name for fixture in self.suite.fixtures),
            *(fixture for fixture in self.spec.required_fixtures(suite)),
        ]

    async def _run_test(self) -> None:
        stack, context = cast(tuple[AsyncExitStack, dict[str, Any]], self.funcargs.get("_setup_suite"))
        context["fixtures"] = self.funcargs

        x_grid_id = f"{self.suite.safe_name}/{self.test_index}/{self.spec.safe_name}"
        self.xgrid_id = x_grid_id
        context["x_grid_id"] = x_grid_id

        context["pact_record"] = bool(self.config.getoption(RECORD_OPTION))
        context["suite_dir"] = Path(self.parent.path).parent

        await self.suite.run_test(self.spec, stack, context)

    @override
    def repr_failure(
        self,
        excinfo: ExceptionInfo[BaseException],
        style: TracebackStyle | None = None,
    ) -> str | TerminalRepr:
        """
        Return a string representation of the failure.

        Args:
            excinfo: Information about the exception that occurred.
            style: The style of traceback to use (optional).

        Returns:
            A string or TerminalRepr representing the failure.

        """
        if isinstance(excinfo.value, RestAssertionError):
            return str(excinfo.value)

        if isinstance(excinfo.value, TestMalformed):
            return str(excinfo.value)

        return super().repr_failure(excinfo)

    @override
    def reportinfo(self) -> tuple[os.PathLike[str] | str, int | None, str]:
        """
        Report information about the test case.

        Returns:
            A tuple containing the file path, line number, and test name of this test case.

        """
        return (
            self.parent.path,
            self.lineno + 1 if self.lineno else None,
            self.spec.safe_name,
        )


_FALSY = frozenset({"", "0", "false", "no", "off"})


def is_ci() -> bool:
    """Return True when the CI environment variable is set to a non-falsy value."""
    return os.environ.get("CI", "").strip().lower() not in _FALSY


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register the Pact recording flag."""
    parser.addoption(
        RECORD_OPTION,
        action="store_true",
        default=False,
        help="Record Pact interactions for tests carrying a 'pact' annotation instead of verifying them.",
    )


def pytest_configure(config: pytest.Config) -> None:
    """
    Refuse to record Pact contracts under CI.

    Raises:
        pytest.UsageError: If recording is requested while CI is detected.
    """
    if config.getoption(RECORD_OPTION) and is_ci():
        raise pytest.UsageError(
            f"refusing to record Pact contracts under CI. {RECORD_OPTION} rewrites the files it "
            "would otherwise verify; run it locally and commit the reviewed diff."
        )


def pytest_collect_file(parent: pytest.Item, file_path: PosixPath) -> YamlFile | None:
    """
    Pytest hook to collect pytest-resttest test suites.

    Args:
        parent: The parent pytest item.
        file_path: The path to the file being collected.

    Returns:
        A YamlFile instance if the file is a valid test suite, otherwise None.

    """
    if file_path.suffix == ".yaml" and file_path.name.startswith("test_"):
        return YamlFile.from_parent(parent, path=file_path)
    return None
