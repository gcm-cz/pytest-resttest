"""Tests for the --pact-record CLI flag and its CI guard."""

from __future__ import annotations

import pytest

from pytest_resttest.pytest_hooks import RECORD_OPTION, is_ci

pytest_plugins = ["pytester"]


def test_record_option_name() -> None:
    """The flag name is stable — docs and error messages quote it."""
    assert RECORD_OPTION == "--pact-record"


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes"])
def test_ci_detected_for_truthy_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """Common truthy CI values are recognised."""
    monkeypatch.setenv("CI", value)
    assert is_ci() is True


@pytest.mark.parametrize("value", ["", "0", "false", "no"])
def test_ci_not_detected_for_falsy_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """Explicitly falsy CI values do not count as CI."""
    monkeypatch.setenv("CI", value)
    assert is_ci() is False


def test_ci_not_detected_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unset CI variable means not CI."""
    monkeypatch.delenv("CI", raising=False)
    assert is_ci() is False


def test_record_under_ci_is_refused(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    """Passing --pact-record under CI aborts the session instead of writing contracts."""
    monkeypatch.setenv("CI", "true")
    pytester.makepyfile(test_noop="def test_noop() -> None:\n    assert True\n")
    result = pytester.runpytest_subprocess("--pact-record")
    assert result.ret != 0
    assert "refusing to record" in result.stderr.str() + result.stdout.str()
